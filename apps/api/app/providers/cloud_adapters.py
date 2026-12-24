from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import mimetypes
import time
import uuid
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import ValidationError

from app.core.config import get_settings
from app.core.errors import ProviderConfigError, ProviderInvocationError, StructuredOutputValidationError
from app.core.media_probe import probe_media_file
from app.providers.base import (
    AudioTTSAdapter,
    GeneratedMediaArtifact,
    ImageAdapter,
    LLMAdapter,
    ModelTier,
    MusicSFXAdapter,
    ProviderPingResult,
    TModel,
    UsageCost,
    VideoAdapter,
    VideoStructureDNA,
    VisionUnderstandAdapter,
    VoiceProfile,
    extract_json_payload,
)
from app.providers.pricing import calculate_token_cost_cny, calculate_unit_cost_cny, estimate_text_tokens


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _resolve_dir(output_dir: Path | None, subdir: str) -> Path:
    base = output_dir or (get_settings().resolved_storage_dir / "renders" / subdir)
    base.mkdir(parents=True, exist_ok=True)
    return base


def _schema_system_instruction(response_schema: type[TModel], base_system: str | None) -> str:
    schema_json = json.dumps(response_schema.model_json_schema(), ensure_ascii=False)
    prefix = (base_system or "你是 AIVS 2.0 商业影视制片工业专家。").strip()
    return (
        f"{prefix}\n\n"
        "【强契约输出要求】你必须仅返回一个合法的 JSON 对象，严禁输出任何解释文字或额外字段，"
        f"严格符合以下 JSON Schema：\n{schema_json}"
    )


class OpenAICompatLLMAdapter(LLMAdapter):
    """通用 OpenAI 兼容 REST 驱动（直连 DeepSeek / 通义千问 / 豆包方舟 / 硅基流动 / OpenAI / OpenRouter / Ollama）。"""

    provider_name = "openai_compat"
    is_mock = False

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model_name: str,
        timeout_sec: float = 90.0,
        provider_label: str = "openai_compat",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model_name = model_name
        self.timeout_sec = timeout_sec
        self.provider_name = provider_label

    def _require_ready(self) -> None:
        if not self.base_url:
            raise ProviderConfigError("llm", self.provider_name, "缺少 base_url")
        if not self.api_key and "127.0.0.1" not in self.base_url and "localhost" not in self.base_url:
            raise ProviderConfigError("llm", self.provider_name, "缺少 API Key，请在模型路由配置中填入或切换离线引擎")

    def estimate_cost_cny(self, prompt: str, *, max_output_tokens: int = 1200) -> float:
        return calculate_token_cost_cny(self.model_name, estimate_text_tokens(prompt), max_output_tokens)

    async def ping(self) -> ProviderPingResult:
        self._require_ready()
        t0 = time.perf_counter()
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        url = f"{self.base_url}/models"
        try:
            async with httpx.AsyncClient(timeout=min(15.0, self.timeout_sec)) as client:
                resp = await client.get(url, headers=headers)
            latency = max(1, int((time.perf_counter() - t0) * 1000))
            if resp.status_code < 400:
                return ProviderPingResult(
                    ok=True,
                    slot="llm",
                    provider=self.provider_name,
                    model_name=self.model_name,
                    latency_ms=latency,
                    message=f"OpenAI 兼容接口连通正常（HTTP {resp.status_code}）",
                )
            return ProviderPingResult(
                ok=False,
                slot="llm",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=latency,
                message=f"鉴权或接口返回异常 HTTP {resp.status_code}: {resp.text[:160]}",
            )
        except Exception as exc:
            return ProviderPingResult(
                ok=False,
                slot="llm",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                message=f"网络不可达：{exc}",
            )

    async def generate_structured(
        self,
        prompt: str,
        response_schema: type[TModel],
        *,
        system_prompt: str | None = None,
        model_tier: ModelTier = "balanced",
        temperature: float = 0.35,
        max_schema_retries: int = 2,
    ) -> tuple[TModel, list[UsageCost]]:
        self._require_ready()
        usages: list[UsageCost] = []
        messages: list[dict[str, str]] = [
            {"role": "system", "content": _schema_system_instruction(response_schema, system_prompt)},
            {"role": "user", "content": prompt},
        ]
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        url = f"{self.base_url}/chat/completions"
        total_attempts = 1 + max(0, max_schema_retries)
        last_error = ""

        async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
            for attempt in range(total_attempts):
                t0 = time.perf_counter()
                body: dict[str, Any] = {
                    "model": self.model_name,
                    "messages": messages,
                    "temperature": temperature,
                    "response_format": {"type": "json_object"},
                }
                try:
                    resp = await client.post(url, headers=headers, json=body)
                except Exception as exc:
                    err = ProviderInvocationError("llm", self.provider_name, self.model_name, f"请求异常：{exc}")
                    setattr(err, "incurred_usages", usages)
                    raise err from exc

                latency = max(1, int((time.perf_counter() - t0) * 1000))
                if resp.status_code >= 400:
                    err = ProviderInvocationError(
                        "llm",
                        self.provider_name,
                        self.model_name,
                        resp.text[:300],
                        http_status=resp.status_code,
                    )
                    setattr(err, "incurred_usages", usages)
                    raise err

                data = resp.json()
                raw_text = str(data.get("choices", [{}])[0].get("message", {}).get("content", ""))
                usage_obj = data.get("usage") or {}
                in_tok = int(usage_obj.get("prompt_tokens") or estimate_text_tokens(prompt))
                out_tok = int(usage_obj.get("completion_tokens") or estimate_text_tokens(raw_text))
                usages.append(
                    UsageCost(
                        adapter_type="llm",
                        provider=self.provider_name,
                        model_name=self.model_name,
                        usage_units=float(in_tok + out_tok),
                        unit_name="tokens",
                        amount_cny=calculate_token_cost_cny(self.model_name, in_tok, out_tok),
                        prompt_tokens=in_tok,
                        completion_tokens=out_tok,
                        latency_ms=latency,
                        is_retry=(attempt > 0),
                        raw_meta={"attempt": attempt + 1, "model_tier": model_tier},
                    )
                )

                try:
                    extracted = extract_json_payload(raw_text)
                    parsed = response_schema.model_validate_json(extracted)
                    return parsed, usages
                except (ValueError, ValidationError) as exc:
                    last_error = str(exc)
                    messages.append({"role": "assistant", "content": raw_text})
                    messages.append(
                        {
                            "role": "user",
                            "content": f"上一次输出未通过严格 JSON Schema 校验，请仅输出修复后的纯 JSON：\n{last_error}",
                        }
                    )

        err = StructuredOutputValidationError(response_schema.__name__, total_attempts, last_error)
        setattr(err, "incurred_usages", usages)
        raise err


class GeminiLLMAdapter(LLMAdapter):
    """Google Gemini 原生 REST 驱动（v1beta generateContent + responseMimeType=application/json）。"""

    provider_name = "gemini"
    is_mock = False

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "gemini-2.5-flash",
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        timeout_sec: float = 90.0,
    ) -> None:
        self.api_key = api_key
        self.model_name = model_name
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec

    def _require_ready(self) -> None:
        if not self.api_key:
            raise ProviderConfigError("llm", self.provider_name, "缺少 Gemini API Key")

    def estimate_cost_cny(self, prompt: str, *, max_output_tokens: int = 1200) -> float:
        return calculate_token_cost_cny(self.model_name, estimate_text_tokens(prompt), max_output_tokens)

    async def ping(self) -> ProviderPingResult:
        self._require_ready()
        t0 = time.perf_counter()
        url = f"{self.base_url}/models/{self.model_name}?key={self.api_key}"
        try:
            async with httpx.AsyncClient(timeout=min(15.0, self.timeout_sec)) as client:
                resp = await client.get(url)
            latency = max(1, int((time.perf_counter() - t0) * 1000))
            ok = resp.status_code < 400
            return ProviderPingResult(
                ok=ok,
                slot="llm",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=latency,
                message="Gemini 原生模型连通正常" if ok else f"Gemini 返回 HTTP {resp.status_code}: {resp.text[:160]}",
            )
        except Exception as exc:
            return ProviderPingResult(
                ok=False,
                slot="llm",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                message=f"Gemini 网络不可达：{exc}",
            )

    async def generate_structured(
        self,
        prompt: str,
        response_schema: type[TModel],
        *,
        system_prompt: str | None = None,
        model_tier: ModelTier = "balanced",
        temperature: float = 0.35,
        max_schema_retries: int = 2,
    ) -> tuple[TModel, list[UsageCost]]:
        self._require_ready()
        usages: list[UsageCost] = []
        sys_text = _schema_system_instruction(response_schema, system_prompt)
        contents: list[dict[str, Any]] = [{"role": "user", "parts": [{"text": prompt}]}]
        url = f"{self.base_url}/models/{self.model_name}:generateContent?key={self.api_key}"
        total_attempts = 1 + max(0, max_schema_retries)
        last_error = ""

        async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
            for attempt in range(total_attempts):
                t0 = time.perf_counter()
                payload = {
                    "systemInstruction": {"parts": [{"text": sys_text}]},
                    "contents": contents,
                    "generationConfig": {
                        "temperature": temperature,
                        "responseMimeType": "application/json",
                    },
                }
                try:
                    resp = await client.post(url, json=payload)
                except Exception as exc:
                    err = ProviderInvocationError("llm", self.provider_name, self.model_name, f"Gemini 请求异常：{exc}")
                    setattr(err, "incurred_usages", usages)
                    raise err from exc

                latency = max(1, int((time.perf_counter() - t0) * 1000))
                if resp.status_code >= 400:
                    err = ProviderInvocationError(
                        "llm", self.provider_name, self.model_name, resp.text[:300], http_status=resp.status_code
                    )
                    setattr(err, "incurred_usages", usages)
                    raise err

                data = resp.json()
                candidates = data.get("candidates") or [{}]
                parts = (candidates[0].get("content") or {}).get("parts") or [{}]
                raw_text = str(parts[0].get("text", ""))
                um = data.get("usageMetadata") or {}
                in_tok = int(um.get("promptTokenCount") or estimate_text_tokens(prompt))
                out_tok = int(um.get("candidatesTokenCount") or estimate_text_tokens(raw_text))
                usages.append(
                    UsageCost(
                        adapter_type="llm",
                        provider=self.provider_name,
                        model_name=self.model_name,
                        usage_units=float(in_tok + out_tok),
                        unit_name="tokens",
                        amount_cny=calculate_token_cost_cny(self.model_name, in_tok, out_tok),
                        prompt_tokens=in_tok,
                        completion_tokens=out_tok,
                        latency_ms=latency,
                        is_retry=(attempt > 0),
                        raw_meta={"attempt": attempt + 1, "model_tier": model_tier},
                    )
                )

                try:
                    extracted = extract_json_payload(raw_text)
                    parsed = response_schema.model_validate_json(extracted)
                    return parsed, usages
                except (ValueError, ValidationError) as exc:
                    last_error = str(exc)
                    contents.append({"role": "model", "parts": [{"text": raw_text}]})
                    contents.append(
                        {"role": "user", "parts": [{"text": f"请修复 JSON Schema 校验错误并仅返回纯 JSON：\n{last_error}"}]}
                    )

        err = StructuredOutputValidationError(response_schema.__name__, total_attempts, last_error)
        setattr(err, "incurred_usages", usages)
        raise err


class AnthropicLLMAdapter(LLMAdapter):
    """Anthropic Claude 原生 REST 驱动。"""

    provider_name = "anthropic"
    is_mock = False

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "claude-sonnet-4-20250514",
        base_url: str = "https://api.anthropic.com/v1",
        timeout_sec: float = 90.0,
    ) -> None:
        self.api_key = api_key
        self.model_name = model_name
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec

    def _require_ready(self) -> None:
        if not self.api_key:
            raise ProviderConfigError("llm", self.provider_name, "缺少 Anthropic API Key")

    def estimate_cost_cny(self, prompt: str, *, max_output_tokens: int = 1200) -> float:
        return calculate_token_cost_cny(self.model_name, estimate_text_tokens(prompt), max_output_tokens)

    async def ping(self) -> ProviderPingResult:
        self._require_ready()
        t0 = time.perf_counter()
        headers = {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}
        try:
            async with httpx.AsyncClient(timeout=min(15.0, self.timeout_sec)) as client:
                resp = await client.get(f"{self.base_url}/models", headers=headers)
            latency = max(1, int((time.perf_counter() - t0) * 1000))
            ok = resp.status_code < 400
            return ProviderPingResult(
                ok=ok,
                slot="llm",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=latency,
                message="Anthropic 接口连通正常" if ok else f"Anthropic 返回 HTTP {resp.status_code}",
            )
        except Exception as exc:
            return ProviderPingResult(
                ok=False,
                slot="llm",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                message=f"Anthropic 网络不可达：{exc}",
            )

    async def generate_structured(
        self,
        prompt: str,
        response_schema: type[TModel],
        *,
        system_prompt: str | None = None,
        model_tier: ModelTier = "balanced",
        temperature: float = 0.35,
        max_schema_retries: int = 2,
    ) -> tuple[TModel, list[UsageCost]]:
        self._require_ready()
        usages: list[UsageCost] = []
        sys_text = _schema_system_instruction(response_schema, system_prompt)
        messages: list[dict[str, str]] = [{"role": "user", "content": prompt}]
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        total_attempts = 1 + max(0, max_schema_retries)
        last_error = ""

        async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
            for attempt in range(total_attempts):
                t0 = time.perf_counter()
                body = {
                    "model": self.model_name,
                    "max_tokens": 4096,
                    "temperature": temperature,
                    "system": sys_text,
                    "messages": messages,
                }
                try:
                    resp = await client.post(f"{self.base_url}/messages", headers=headers, json=body)
                except Exception as exc:
                    err = ProviderInvocationError("llm", self.provider_name, self.model_name, f"Anthropic 请求异常：{exc}")
                    setattr(err, "incurred_usages", usages)
                    raise err from exc

                latency = max(1, int((time.perf_counter() - t0) * 1000))
                if resp.status_code >= 400:
                    err = ProviderInvocationError(
                        "llm", self.provider_name, self.model_name, resp.text[:300], http_status=resp.status_code
                    )
                    setattr(err, "incurred_usages", usages)
                    raise err

                data = resp.json()
                blocks = data.get("content") or [{}]
                raw_text = str(blocks[0].get("text", ""))
                u = data.get("usage") or {}
                in_tok = int(u.get("input_tokens") or estimate_text_tokens(prompt))
                out_tok = int(u.get("output_tokens") or estimate_text_tokens(raw_text))
                usages.append(
                    UsageCost(
                        adapter_type="llm",
                        provider=self.provider_name,
                        model_name=self.model_name,
                        usage_units=float(in_tok + out_tok),
                        unit_name="tokens",
                        amount_cny=calculate_token_cost_cny(self.model_name, in_tok, out_tok),
                        prompt_tokens=in_tok,
                        completion_tokens=out_tok,
                        latency_ms=latency,
                        is_retry=(attempt > 0),
                        raw_meta={"attempt": attempt + 1, "model_tier": model_tier},
                    )
                )

                try:
                    extracted = extract_json_payload(raw_text)
                    parsed = response_schema.model_validate_json(extracted)
                    return parsed, usages
                except (ValueError, ValidationError) as exc:
                    last_error = str(exc)
                    messages.append({"role": "assistant", "content": raw_text})
                    messages.append({"role": "user", "content": f"请修复 JSON Schema 错误并仅返回纯 JSON：\n{last_error}"})

        err = StructuredOutputValidationError(response_schema.__name__, total_attempts, last_error)
        setattr(err, "incurred_usages", usages)
        raise err


class GeminiVisionAdapter(VisionUnderstandAdapter):
    """Gemini 原生视频理解驱动（直传参考片 + 强 Schema 节奏骨架输出）。"""

    provider_name = "gemini"
    is_mock = False

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "gemini-2.5-flash",
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        timeout_sec: float = 120.0,
    ) -> None:
        self.api_key = api_key
        self.model_name = model_name
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec

    def estimate_cost_cny(self, duration_ms: int = 30_000) -> float:
        return calculate_unit_cost_cny(self.model_name, max(1.0, duration_ms / 1000.0), fallback_unit="seconds", fallback_unit_cny=0.015)

    async def ping(self) -> ProviderPingResult:
        if not self.api_key:
            raise ProviderConfigError("vision", self.provider_name, "缺少 Gemini API Key")
        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(f"{self.base_url}/models/{self.model_name}?key={self.api_key}")
            ok = resp.status_code < 400
            return ProviderPingResult(
                ok=ok,
                slot="vision",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                message="Gemini 原生视频理解连通正常" if ok else f"HTTP {resp.status_code}: {resp.text[:140]}",
            )
        except Exception as exc:
            return ProviderPingResult(
                ok=False,
                slot="vision",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                message=f"Gemini Vision 网络异常：{exc}",
            )

    async def analyze_video(
        self,
        video_path: Path,
        prompt: str,
        *,
        model_tier: ModelTier = "balanced",
    ) -> tuple[VideoStructureDNA, UsageCost]:
        if not self.api_key:
            raise ProviderConfigError("vision", self.provider_name, "缺少 Gemini API Key")
        if not video_path.exists():
            raise ProviderInvocationError("vision", self.provider_name, self.model_name, f"视频文件不存在：{video_path}")

        t0 = time.perf_counter()
        meta = probe_media_file(video_path, "video", get_settings())
        guessed_mime = mimetypes.guess_type(str(video_path))[0] or "video/mp4"
        raw_bytes = video_path.read_bytes()
        if len(raw_bytes) > 18 * 1024 * 1024:
            raise ProviderInvocationError(
                "vision",
                self.provider_name,
                self.model_name,
                "视频体积超过内联 18MB 限制，请在 Step 2.2 切分代理低码率流后上传",
            )

        schema_hint = json.dumps(VideoStructureDNA.model_json_schema(), ensure_ascii=False)
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"inlineData": {"mimeType": guessed_mime, "data": base64.b64encode(raw_bytes).decode("ascii")}},
                        {"text": f"{prompt}\n\n仅返回严格匹配以下 JSON Schema 的纯 JSON：\n{schema_hint}"},
                    ],
                }
            ],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
        }
        url = f"{self.base_url}/models/{self.model_name}:generateContent?key={self.api_key}"
        async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
            resp = await client.post(url, json=payload)
        if resp.status_code >= 400:
            raise ProviderInvocationError("vision", self.provider_name, self.model_name, resp.text[:300], http_status=resp.status_code)

        data = resp.json()
        raw_text = str(((data.get("candidates") or [{}])[0].get("content") or {}).get("parts", [{}])[0].get("text", ""))
        dna = VideoStructureDNA.model_validate_json(extract_json_payload(raw_text))
        dur_s = max(1.0, (meta.duration_ms or dna.duration_ms) / 1000.0)
        usage = UsageCost(
            adapter_type="vision",
            provider=self.provider_name,
            model_name=self.model_name,
            usage_units=round(dur_s, 2),
            unit_name="seconds",
            amount_cny=self.estimate_cost_cny(meta.duration_ms or dna.duration_ms),
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
            raw_meta={"model_tier": model_tier},
        )
        return dna, usage

    async def inspect_images_structured(
        self,
        image_data_uris: list[tuple[str, str]],
        prompt: str,
        response_schema: type[TModel],
    ) -> tuple[TModel, UsageCost]:
        """使用 Gemini 原生接口批量看图（或原片抽帧拼图）并返回强 Schema JSON。"""
        if not self.api_key:
            raise ProviderConfigError("vision", self.provider_name, "缺少 Gemini API Key")
        t0 = time.perf_counter()
        parts: list[dict[str, Any]] = []
        for label, data_uri in image_data_uris:
            if label:
                parts.append({"text": f"[素材标识：{label}]"})
            if ";base64," in data_uri:
                head, b64 = data_uri.split(";base64,", 1)
                mime = head.replace("data:", "") or "image/jpeg"
                parts.append({"inlineData": {"mimeType": mime, "data": b64}})
        schema_hint = json.dumps(response_schema.model_json_schema(), ensure_ascii=False)
        parts.append({"text": f"{prompt}\n\n仅返回严格匹配以下 JSON Schema 的纯 JSON：\n{schema_hint}"})
        payload = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
        }
        url = f"{self.base_url}/models/{self.model_name}:generateContent?key={self.api_key}"
        async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
            resp = await client.post(url, json=payload)
        if resp.status_code >= 400:
            raise ProviderInvocationError("vision", self.provider_name, self.model_name, resp.text[:300], http_status=resp.status_code)
        data = resp.json()
        raw_text = str(((data.get("candidates") or [{}])[0].get("content") or {}).get("parts", [{}])[0].get("text", ""))
        parsed = response_schema.model_validate_json(extract_json_payload(raw_text))
        usage = UsageCost(
            adapter_type="vision",
            provider=self.provider_name,
            model_name=self.model_name,
            usage_units=float(max(1, len(image_data_uris))),
            unit_name="images",
            amount_cny=calculate_unit_cost_cny(self.model_name, float(max(1, len(image_data_uris))), fallback_unit="images", fallback_unit_cny=0.02),
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
        )
        return parsed, usage


def encode_image_to_jpeg_data_uri(image_path: Path, *, max_edge: int = 768, quality: int = 82) -> str:
    """将本地图片无损比例缩放到 max_edge 以内并转为 JPEG data URI，供聚合站多模态接口极速低成本看图。"""
    from io import BytesIO
    from PIL import Image, ImageOps

    with Image.open(image_path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
        buf = BytesIO()
        im.save(buf, format="JPEG", quality=quality, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def build_video_contact_sheet_data_uri(
    video_path: Path,
    *,
    num_frames: int = 6,
    tile_w: int = 420,
    tile_h: int = 236,
) -> tuple[str, list[int]]:
    """
    用 FFmpeg 从实拍原片等距抽取关键帧，拼成带精确时间戳（mm:ss）的 3×2 网格高清 Contact Sheet，
    让任意聚合站视觉模型（Gemini/GPT-4o/Qwen-VL/Doubao-Vision）看懂整段视频并精准指出高光裁剪秒数。
    """
    import subprocess
    import tempfile
    from io import BytesIO
    from PIL import Image, ImageDraw, ImageOps

    from app.core.media_probe import find_media_binary

    settings = get_settings()
    meta = probe_media_file(video_path, "video", settings)
    dur_ms = max(2000, int(meta.duration_ms or 10_000))
    n = max(2, min(6, int(num_frames)))
    # 避开绝对黑帧的 0ms 和尾帧，在 6% ~ 92% 间均匀采样
    sample_ms = [int(dur_ms * (0.06 + (0.86 * i / max(1, n - 1)))) for i in range(n)]
    ffmpeg_bin = find_media_binary("ffmpeg") or "ffmpeg"

    cols = 3 if n >= 3 else n
    rows = (n + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tile_w, rows * tile_h), (12, 13, 17))
    draw = ImageDraw.Draw(sheet)

    with tempfile.TemporaryDirectory(prefix="aivs_cs_") as td:
        for idx, ts_ms in enumerate(sample_ms):
            frame_file = Path(td) / f"f_{idx}.jpg"
            cmd = [
                ffmpeg_bin,
                "-y",
                "-ss",
                f"{ts_ms / 1000.0:.3f}",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                "-q:v",
                "4",
                str(frame_file),
            ]
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=20)
            col = idx % cols
            row = idx // cols
            ox, oy = col * tile_w, row * tile_h
            if frame_file.is_file() and frame_file.stat().st_size > 200:
                try:
                    with Image.open(frame_file) as fim:
                        fitted = ImageOps.fit(fim.convert("RGB"), (tile_w, tile_h), method=Image.Resampling.LANCZOS)
                        sheet.paste(fitted, (ox, oy))
                except Exception:
                    pass
            # 在每格左上角打上清晰时间戳与毫秒标注
            sec = ts_ms / 1000.0
            mm = int(sec // 60)
            ss = sec % 60
            tag = f"#{idx + 1} {mm:02d}:{ss:04.1f} ({ts_ms}ms)"
            draw.rectangle([ox + 6, oy + 6, ox + 178, oy + 28], fill=(10, 12, 16))
            draw.text((ox + 12, oy + 11), tag, fill=(242, 201, 76))

    buf = BytesIO()
    sheet.save(buf, format="JPEG", quality=84, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}", sample_ms


class OpenAICompatVisionAdapter(VisionUnderstandAdapter):
    """通用 OpenAI 兼容多模态视觉驱动：全面打通聚合中继站（Token6688 / OpenRouter / Qwen-VL / Doubao-Vision / GPT-4o / Gemini 中转）。"""

    provider_name = "aggregator_gateway"
    is_mock = False

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model_name: str = "gemini-2.5-flash",
        timeout_sec: float = 120.0,
        provider_label: str = "aggregator_gateway",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model_name = model_name
        self.timeout_sec = timeout_sec
        self.provider_name = provider_label

    def estimate_cost_cny(self, duration_ms: int = 30_000) -> float:
        return calculate_unit_cost_cny(self.model_name, max(1.0, duration_ms / 1000.0), fallback_unit="seconds", fallback_unit_cny=0.015)

    async def ping(self) -> ProviderPingResult:
        if not self.base_url or not self.api_key:
            raise ProviderConfigError("vision", self.provider_name, "缺少聚合站 Vision Base URL 或 API Key")
        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{self.base_url}/models",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                )
            ok = resp.status_code < 400
            return ProviderPingResult(
                ok=ok,
                slot="vision",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                message="聚合站多模态视觉接口连通正常" if ok else f"HTTP {resp.status_code}: {resp.text[:140]}",
            )
        except Exception as exc:
            return ProviderPingResult(
                ok=False,
                slot="vision",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                message=f"网络异常：{exc}",
            )

    async def inspect_images_structured(
        self,
        image_data_uris: list[tuple[str, str]],
        prompt: str,
        response_schema: type[TModel],
        *,
        max_retries: int = 1,
    ) -> tuple[TModel, UsageCost]:
        """通过标准 OpenAI /chat/completions + image_url 协议发送图片或原片抽帧拼图，返回强 Schema 结构化结果。"""
        if not self.base_url or not self.api_key:
            raise ProviderConfigError("vision", self.provider_name, "缺少聚合站 Vision Base URL 或 API Key")

        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        schema_json = json.dumps(response_schema.model_json_schema(), ensure_ascii=False)
        user_content: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": (
                    f"{prompt}\n\n"
                    "【强契约输出】仅返回严格符合以下 JSON Schema 的合法 JSON，不要输出任何额外说明或 Markdown 围栏：\n"
                    f"{schema_json}"
                ),
            }
        ]
        for label, data_uri in image_data_uris:
            if label:
                user_content.append({"type": "text", "text": f"▼ 对应素材：{label}"})
            user_content.append({"type": "image_url", "image_url": {"url": data_uri}})

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": "你是顶级商业广告视觉总监与剪辑指导，擅长看懂实拍图与视频抽帧并输出精准 JSON。"},
            {"role": "user", "content": user_content},
        ]

        last_err = ""
        t0 = time.perf_counter()
        async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
            for attempt in range(1 + max(0, max_retries)):
                body: dict[str, Any] = {
                    "model": self.model_name,
                    "messages": messages,
                    "temperature": 0.2,
                }
                if attempt == 0:
                    body["response_format"] = {"type": "json_object"}
                resp = await client.post(f"{self.base_url}/chat/completions", headers=headers, json=body)
                if resp.status_code == 400 and "response_format" in body:
                    body.pop("response_format", None)
                    resp = await client.post(f"{self.base_url}/chat/completions", headers=headers, json=body)
                if resp.status_code >= 400:
                    raise ProviderInvocationError(
                        "vision", self.provider_name, self.model_name, resp.text[:300], http_status=resp.status_code
                    )
                data = resp.json()
                raw_text = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content", ""))
                u = data.get("usage") or {}
                in_tok = int(u.get("prompt_tokens") or (estimate_text_tokens(prompt) + len(image_data_uris) * 650))
                out_tok = int(u.get("completion_tokens") or estimate_text_tokens(raw_text))
                try:
                    parsed = response_schema.model_validate_json(extract_json_payload(raw_text))
                    usage = UsageCost(
                        adapter_type="vision",
                        provider=self.provider_name,
                        model_name=self.model_name,
                        usage_units=float(in_tok + out_tok),
                        unit_name="tokens",
                        amount_cny=calculate_token_cost_cny(self.model_name, in_tok, out_tok),
                        prompt_tokens=in_tok,
                        completion_tokens=out_tok,
                        latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                    )
                    return parsed, usage
                except (ValueError, ValidationError) as exc:
                    last_err = str(exc)
                    messages.append({"role": "assistant", "content": raw_text})
                    messages.append({"role": "user", "content": f"JSON 校验失败，请仅输出修复后的纯 JSON：\n{last_err}"})

        raise StructuredOutputValidationError(response_schema.__name__, 1 + max_retries, last_err)

    async def analyze_video(
        self,
        video_path: Path,
        prompt: str,
        *,
        model_tier: ModelTier = "balanced",
    ) -> tuple[VideoStructureDNA, UsageCost]:
        if not video_path.exists():
            raise ProviderInvocationError("vision", self.provider_name, self.model_name, f"视频文件不存在：{video_path}")
        meta = probe_media_file(video_path, "video", get_settings())
        dur_ms = int(meta.duration_ms or 15_000)
        sheet_uri, sample_ms = await asyncio.to_thread(build_video_contact_sheet_data_uri, video_path, num_frames=6)
        full_prompt = (
            f"{prompt}\n"
            f"该视频总时长 {dur_ms}ms，以下拼图按时间顺序展示了 6 个关键时间点（毫秒：{sample_ms}）。"
            f"请结合画面内容输出完整的 VideoStructureDNA JSON（duration_ms={dur_ms}）。"
        )
        dna, usage = await self.inspect_images_structured(
            [(f"{video_path.name} (6帧时间轴拼图)", sheet_uri)],
            full_prompt,
            VideoStructureDNA,
        )
        usage.raw_meta["model_tier"] = model_tier
        return dna, usage


class ComfyUILocalImageAdapter(ImageAdapter):
    """本地 RTX 4080 ComfyUI 无头图像生成驱动（边际云费用 ¥0.00）。"""

    provider_name = "comfyui_local"
    is_mock = False

    def __init__(self, *, base_url: str = "http://127.0.0.1:8188", model_name: str = "comfyui-flux-fp8") -> None:
        self.base_url = base_url.rstrip("/")
        self.model_name = model_name

    def estimate_cost_cny(self, count: int = 1) -> float:
        return 0.0

    async def ping(self) -> ProviderPingResult:
        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{self.base_url}/system_stats")
            latency = max(1, int((time.perf_counter() - t0) * 1000))
            ok = resp.status_code < 400
            return ProviderPingResult(
                ok=ok,
                slot="image",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=latency,
                message="本地 4080 ComfyUI 服务在线（¥0.00 边际成本）" if ok else f"ComfyUI 返回 HTTP {resp.status_code}",
            )
        except Exception as exc:
            return ProviderPingResult(
                ok=False,
                slot="image",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                message=f"本地 ComfyUI 未启动（{self.base_url}）：{exc}",
            )

    async def generate_frame(
        self,
        prompt: str,
        *,
        anchor_images: list[Path] | None = None,
        control_opts: dict[str, Any] | None = None,
        width: int = 1280,
        height: int = 720,
        output_dir: Path | None = None,
    ) -> tuple[GeneratedMediaArtifact, UsageCost]:
        from app.core.comfyui_workflows import run_comfyui_studio_render
        from app.core.vram_arbiter import VRAMLeaseManager

        opts = control_opts or {}
        anchor = next((p for p in (anchor_images or []) if p and p.is_file()), None)
        raw_tpl = str(opts.get("template_id") or "").strip()
        if raw_tpl in ("flux_keyframe", "pulid_face_lock", "iclight_product_relight"):
            template_id = raw_tpl
        elif anchor is not None:
            template_id = "iclight_product_relight"
        else:
            template_id = "flux_keyframe"

        lighting = str(opts.get("lighting_preset") or "obsidian_gold")
        if lighting not in ("obsidian_gold", "left_rim", "right_amber", "top_aurora"):
            lighting = "obsidian_gold"

        cfg = get_settings()
        arbiter = VRAMLeaseManager(cfg)
        res = await asyncio.to_thread(
            run_comfyui_studio_render,
            settings=cfg,
            vram_arbiter=arbiter,
            template_id=template_id,  # type: ignore[arg-type]
            prompt=prompt,
            anchor_path=anchor,
            width=width,
            height=height,
            lighting_preset=lighting,  # type: ignore[arg-type]
            output_dir=output_dir,
        )
        artifact = GeneratedMediaArtifact(
            local_path=Path(res.output_path),
            mime_type="image/png",
            sha256=res.sha256,
            size_bytes=res.size_bytes,
            width=res.width,
            height=res.height,
            provider_meta={
                "visual_source": "comfyui_local" if res.execution_backend == "comfyui_live" else "studio_photography",
                "template_id": res.template_id,
                "execution_backend": res.execution_backend,
                "lighting_preset": res.lighting_preset,
                "vram_free_after_mib": res.vram_free_after_mib,
            },
        )
        usage = UsageCost(
            adapter_type="image",
            provider=self.provider_name,
            model_name=self.model_name,
            usage_units=1.0,
            unit_name="images",
            amount_cny=0.0,
            latency_ms=res.elapsed_ms,
            raw_meta={"template_id": res.template_id, "backend": res.execution_backend},
        )
        return artifact, usage


def _normalize_image_bytes(img_bytes: bytes, width: int, height: int) -> bytes:
    """将云端返回的任意比例图像无变形居中裁切并高质量缩放至目标画幅 PNG。"""
    try:
        from io import BytesIO
        from PIL import Image, ImageOps

        with Image.open(BytesIO(img_bytes)) as im:
            rgb = im.convert("RGB")
            fitted = ImageOps.fit(rgb, (width, height), method=Image.Resampling.LANCZOS)
            buf = BytesIO()
            fitted.save(buf, format="PNG", optimize=True)
            return buf.getvalue()
    except Exception:
        return img_bytes


def _select_openai_image_size(width: int, height: int) -> str:
    if height > width:
        return "1024x1536"
    if width > height:
        return "1536x1024"
    return "1024x1024"


class GeminiNativeImageAdapter(ImageAdapter):
    """Google Gemini 原生图像生成驱动：支持 gemini-2.5-flash-image（含圣经锚图参考图生图）与 Imagen 3。"""

    provider_name = "gemini"
    is_mock = False

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "gemini-2.5-flash-image",
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        timeout_sec: float = 120.0,
    ) -> None:
        self.api_key = api_key
        self.model_name = model_name
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec

    def estimate_cost_cny(self, count: int = 1) -> float:
        return calculate_unit_cost_cny(self.model_name, float(max(1, count)), fallback_unit="images", fallback_unit_cny=0.20)

    async def ping(self) -> ProviderPingResult:
        if not self.api_key:
            raise ProviderConfigError("image", self.provider_name, "缺少 Gemini 图像 API Key")
        t0 = time.perf_counter()
        url = f"{self.base_url}/models/{self.model_name}?key={self.api_key}"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(url)
            ok = resp.status_code < 400
            return ProviderPingResult(
                ok=ok,
                slot="image",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                message="Google Gemini 原生生图模型连通正常" if ok else f"HTTP {resp.status_code}: {resp.text[:160]}",
            )
        except Exception as exc:
            return ProviderPingResult(
                ok=False,
                slot="image",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                message=f"网络异常：{exc}",
            )

    async def generate_frame(
        self,
        prompt: str,
        *,
        anchor_images: list[Path] | None = None,
        control_opts: dict[str, Any] | None = None,
        width: int = 1280,
        height: int = 720,
        output_dir: Path | None = None,
    ) -> tuple[GeneratedMediaArtifact, UsageCost]:
        if not self.api_key:
            raise ProviderConfigError("image", self.provider_name, "缺少 Gemini 图像 API Key")
        t0 = time.perf_counter()
        aspect = "9:16" if height > width else ("16:9" if width > height else "1:1")
        img_bytes: bytes | None = None

        async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
            if "imagen" in self.model_name.lower():
                url = f"{self.base_url}/models/{self.model_name}:predict?key={self.api_key}"
                body = {
                    "instances": [{"prompt": f"{prompt}, commercial studio photography, ultra crisp, no text watermark"}],
                    "parameters": {"sampleCount": 1, "aspectRatio": aspect},
                }
                resp = await client.post(url, json=body)
                if resp.status_code >= 400:
                    raise ProviderInvocationError("image", self.provider_name, self.model_name, resp.text[:300], http_status=resp.status_code)
                preds = resp.json().get("predictions") or []
                b64 = preds[0].get("bytesBase64Encoded") if preds else None
                if b64:
                    img_bytes = base64.b64decode(b64)
            else:
                url = f"{self.base_url}/models/{self.model_name}:generateContent?key={self.api_key}"
                parts: list[dict[str, Any]] = []
                # Asset-First：注入最多 2 张圣经实拍锚图保持产品外观一致
                for ap in (anchor_images or [])[:2]:
                    if ap.is_file() and ap.stat().st_size < 10 * 1024 * 1024:
                        mime = "image/jpeg" if ap.suffix.lower() in (".jpg", ".jpeg") else "image/png"
                        parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(ap.read_bytes()).decode("ascii")}})
                parts.append(
                    {
                        "text": (
                            f"Generate a single photorealistic commercial studio film still ({aspect} framing, no overlaid text or subtitles): "
                            f"{prompt}"
                        )
                    }
                )
                body = {
                    "contents": [{"parts": parts}],
                    "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
                }
                resp = await client.post(url, json=body)
                if resp.status_code >= 400:
                    raise ProviderInvocationError("image", self.provider_name, self.model_name, resp.text[:300], http_status=resp.status_code)
                cands = resp.json().get("candidates") or []
                for cand in cands:
                    for part in (cand.get("content") or {}).get("parts") or []:
                        inline = part.get("inlineData") or part.get("inline_data")
                        if inline and inline.get("data"):
                            img_bytes = base64.b64decode(inline["data"])
                            break
                    if img_bytes:
                        break

        if not img_bytes:
            raise ProviderInvocationError("image", self.provider_name, self.model_name, "Gemini 响应中未包含有效图像二进制数据")

        img_bytes = _normalize_image_bytes(img_bytes, width, height)
        out_dir = _resolve_dir(output_dir, "cloud_frames")
        target = out_dir / f"gemini_{uuid.uuid4().hex[:12]}.png"
        target.write_bytes(img_bytes)
        artifact = GeneratedMediaArtifact(
            local_path=target,
            mime_type="image/png",
            sha256=_sha256_bytes(img_bytes),
            size_bytes=len(img_bytes),
            width=width,
            height=height,
            provider_meta={"visual_source": "cloud_image", "provider": self.provider_name, "model": self.model_name},
        )
        usage = UsageCost(
            adapter_type="image",
            provider=self.provider_name,
            model_name=self.model_name,
            usage_units=1.0,
            unit_name="images",
            amount_cny=self.estimate_cost_cny(1),
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
        )
        return artifact, usage


class OpenAICompatImageAdapter(ImageAdapter):
    """OpenAI / Token6688 聚合网关多协议生图驱动（支持 /images/generations 与多模态 /chat/completions 双路回退）。"""

    provider_name = "openai_compat"
    is_mock = False

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model_name: str = "gpt-image-1",
        timeout_sec: float = 120.0,
        provider_label: str = "openai_compat",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model_name = model_name
        self.timeout_sec = timeout_sec
        self.provider_name = provider_label

    def estimate_cost_cny(self, count: int = 1) -> float:
        return calculate_unit_cost_cny(self.model_name, float(max(1, count)), fallback_unit="images", fallback_unit_cny=0.25)

    async def ping(self) -> ProviderPingResult:
        if not self.api_key:
            raise ProviderConfigError("image", self.provider_name, "缺少图像服务 API Key")
        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(f"{self.base_url}/models", headers={"Authorization": f"Bearer {self.api_key}"})
            ok = resp.status_code < 400
            return ProviderPingResult(
                ok=ok,
                slot="image",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                message="云端图像生成接口连通正常" if ok else f"HTTP {resp.status_code}",
            )
        except Exception as exc:
            return ProviderPingResult(
                ok=False,
                slot="image",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                message=f"网络异常：{exc}",
            )

    async def generate_frame(
        self,
        prompt: str,
        *,
        anchor_images: list[Path] | None = None,
        control_opts: dict[str, Any] | None = None,
        width: int = 1280,
        height: int = 720,
        output_dir: Path | None = None,
    ) -> tuple[GeneratedMediaArtifact, UsageCost]:
        if not self.api_key:
            raise ProviderConfigError("image", self.provider_name, "缺少图像服务 API Key")
        t0 = time.perf_counter()
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        req_size = _select_openai_image_size(width, height)
        img_bytes: bytes | None = None
        last_err = ""

        async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
            # 1) 优先标准 /images/generations（兼容 OpenAI / Seedream / Token6688 / Flux 中转）
            body = {"model": self.model_name, "prompt": prompt, "size": req_size, "response_format": "b64_json"}
            resp = await client.post(f"{self.base_url}/images/generations", headers=headers, json=body)
            if resp.status_code < 400:
                item = (resp.json().get("data") or [{}])[0]
                if item.get("b64_json"):
                    img_bytes = base64.b64decode(item["b64_json"])
                elif item.get("url"):
                    dl = await client.get(item["url"])
                    dl.raise_for_status()
                    img_bytes = dl.content
            else:
                last_err = f"/images/generations HTTP {resp.status_code}: {resp.text[:220]}"

            # 2) 若中转站以多模态 /chat/completions 承载生图模型（如 gemini-2.5-flash-image / nano-banana），自动降级提取
            if img_bytes is None:
                import re as _re

                user_content: list[dict[str, Any]] = []
                for ap in (anchor_images or [])[:2]:
                    if ap.is_file() and ap.stat().st_size < 8 * 1024 * 1024:
                        mime = "image/jpeg" if ap.suffix.lower() in (".jpg", ".jpeg") else "image/png"
                        b64 = base64.b64encode(ap.read_bytes()).decode("ascii")
                        user_content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
                aspect_hint = "9:16 vertical" if height > width else ("16:9 widescreen" if width > height else "1:1 square")
                user_content.append(
                    {"type": "text", "text": f"Generate a photorealistic {aspect_hint} commercial studio image (no text): {prompt}"}
                )
                chat_resp = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json={"model": self.model_name, "messages": [{"role": "user", "content": user_content}]},
                )
                if chat_resp.status_code < 400:
                    msg = ((chat_resp.json().get("choices") or [{}])[0].get("message") or {})
                    raw_content = msg.get("content")
                    text_blob = raw_content if isinstance(raw_content, str) else json.dumps(raw_content, ensure_ascii=False)
                    m_b64 = _re.search(r"data:image/[a-zA-Z0-9+.-]+;base64,([A-Za-z0-9+/=]+)", text_blob)
                    if m_b64:
                        img_bytes = base64.b64decode(m_b64.group(1))
                    else:
                        m_url = _re.search(r"https?://[^\s)\"']+\.(?:png|jpg|jpeg|webp)(?:\?[^\s)\"']*)?", text_blob, _re.I)
                        if m_url:
                            dl = await client.get(m_url.group(0))
                            dl.raise_for_status()
                            img_bytes = dl.content
                else:
                    last_err = f"{last_err} | /chat/completions HTTP {chat_resp.status_code}: {chat_resp.text[:160]}"

        if not img_bytes:
            raise ProviderInvocationError("image", self.provider_name, self.model_name, last_err or "云端生图未返回有效图像")

        img_bytes = _normalize_image_bytes(img_bytes, width, height)
        out_dir = _resolve_dir(output_dir, "cloud_frames")
        target = out_dir / f"img_{uuid.uuid4().hex[:12]}.png"
        target.write_bytes(img_bytes)
        artifact = GeneratedMediaArtifact(
            local_path=target,
            mime_type="image/png",
            sha256=_sha256_bytes(img_bytes),
            size_bytes=len(img_bytes),
            width=width,
            height=height,
            provider_meta={"visual_source": "cloud_image", "provider": self.provider_name, "model": self.model_name},
        )
        usage = UsageCost(
            adapter_type="image",
            provider=self.provider_name,
            model_name=self.model_name,
            usage_units=1.0,
            unit_name="images",
            amount_cny=self.estimate_cost_cny(1),
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
        )
        return artifact, usage


EDGE_NEURAL_VOICE_MAP: dict[str, tuple[str, int]] = {
    "zh_commercial_warm_male": ("zh-CN-YunxiNeural", -6),
    "zh_luxury_calm_female": ("zh-CN-XiaoxiaoNeural", -4),
    "zh_founder_storyteller": ("zh-CN-YunjianNeural", -8),
    "zh_energetic_promo": ("zh-CN-YunyangNeural", 4),
}


class EdgeNeuralTTSAdapter(AudioTTSAdapter):
    """
    微软神经网络免费中文商业配音驱动（edge-tts）：
    免 API Key、¥0.00 边际成本、真人广播级中文男/女声，输出 44.1kHz 立体声 WAV；
    断网时自动降级至本机 Windows SAPI5，确保离线容灾不中断。
    """

    provider_name = "edge_tts"
    is_mock = False

    def __init__(self, *, model_name: str = "edge-tts-free") -> None:
        self.model_name = model_name

    def estimate_cost_cny(self, text: str) -> float:
        return 0.0

    async def ping(self) -> ProviderPingResult:
        t0 = time.perf_counter()
        try:
            import edge_tts  # noqa: F401

            return ProviderPingResult(
                ok=True,
                slot="tts",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                message="微软神经网络中文商业配音引擎就绪（免 Key · 支持沉稳男声/优雅女声）",
                is_mock=False,
            )
        except Exception as exc:
            return ProviderPingResult(
                ok=False,
                slot="tts",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                message=f"edge-tts 未安装或不可用：{exc}",
                is_mock=False,
            )

    async def synthesize(
        self,
        text: str,
        *,
        voice_profile: VoiceProfile | dict[str, Any] | None = None,
        output_dir: Path | None = None,
    ) -> tuple[GeneratedMediaArtifact, UsageCost]:
        import subprocess
        from app.core.media_probe import find_media_binary
        from app.providers.mock_adapters import _synthesize_windows_sapi_wav, _write_pcm_wav

        profile = voice_profile if isinstance(voice_profile, VoiceProfile) else VoiceProfile.model_validate(voice_profile or {})
        cleaned = text.strip() or "商业视频神经网络配音测试"
        t0 = time.perf_counter()
        out_dir = _resolve_dir(output_dir, "neural_audio")
        target_wav = out_dir / f"neural_{uuid.uuid4().hex[:12]}.wav"
        tmp_mp3 = out_dir / f"neural_{uuid.uuid4().hex[:12]}.mp3"

        raw_vid = (profile.voice_id or "zh_commercial_warm_male").strip()
        if raw_vid.endswith("Neural"):
            edge_voice, base_rate = raw_vid, -4
        else:
            edge_voice, base_rate = EDGE_NEURAL_VOICE_MAP.get(raw_vid, ("zh-CN-YunxiNeural", -6))

        delta_pct = max(-40, min(60, int(round((profile.speed - 1.0) * 100)) + base_rate))
        rate_str = f"{delta_pct:+d}%"
        tts_engine = f"edge_neural:{edge_voice}"
        actual_ms: int | None = None

        try:
            import edge_tts

            comm = edge_tts.Communicate(cleaned, voice=edge_voice, rate=rate_str)
            await asyncio.wait_for(comm.save(str(tmp_mp3)), timeout=35.0)
            if tmp_mp3.is_file() and tmp_mp3.stat().st_size > 1000:
                ffmpeg = find_media_binary("ffmpeg", get_settings().ffmpeg_bin)
                if ffmpeg:
                    await asyncio.to_thread(
                        subprocess.run,
                        [
                            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                            "-i", str(tmp_mp3),
                            "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le",
                            str(target_wav),
                        ],
                        check=True,
                        timeout=30,
                    )
                    probe = probe_media_file(target_wav, "audio", get_settings())
                    actual_ms = probe.duration_ms
                else:
                    target_wav = tmp_mp3
                    probe = probe_media_file(target_wav, "audio", get_settings())
                    actual_ms = probe.duration_ms
        except Exception:
            actual_ms = None
        finally:
            if tmp_mp3.exists() and tmp_mp3 != target_wav:
                try:
                    tmp_mp3.unlink()
                except Exception:
                    pass

        if not actual_ms or actual_ms < 400 or not target_wav.is_file():
            # 网络异常时优雅降级至本机 Windows SAPI5，绝不让流程崩溃
            sapi_ms = await asyncio.to_thread(_synthesize_windows_sapi_wav, cleaned, target_wav, speed=profile.speed)
            if sapi_ms and sapi_ms >= 400:
                actual_ms = sapi_ms
                tts_engine = "windows_sapi5_fallback"
            else:
                dur_s = max(1.5, min(120.0, (len(cleaned) / 4.2) / profile.speed))
                actual_ms = await asyncio.to_thread(_write_pcm_wav, target_wav, dur_s, 260.0)
                tts_engine = "pcm_harmonic_fallback"

        data_bytes = target_wav.read_bytes()
        mime = "audio/mpeg" if target_wav.suffix.lower() == ".mp3" else "audio/wav"
        artifact = GeneratedMediaArtifact(
            local_path=target_wav,
            mime_type=mime,
            sha256=_sha256_bytes(data_bytes),
            size_bytes=len(data_bytes),
            duration_ms=actual_ms,
            provider_meta={
                "voice_id": raw_vid,
                "edge_voice": edge_voice,
                "rate": rate_str,
                "tts_engine": tts_engine,
                "char_count": len(cleaned),
            },
        )
        usage = UsageCost(
            adapter_type="tts",
            provider=self.provider_name,
            model_name=self.model_name,
            usage_units=float(len(cleaned)),
            unit_name="chars",
            amount_cny=0.0,
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
            raw_meta={"edge_voice": edge_voice, "tts_engine": tts_engine},
        )
        return artifact, usage


class OpenAICompatTTSAdapter(AudioTTSAdapter):
    """OpenAI 兼容 `/v1/audio/speech` 语音合成驱动。"""

    provider_name = "openai_compat"
    is_mock = False

    def __init__(self, *, base_url: str, api_key: str, model_name: str = "tts-1", timeout_sec: float = 90.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model_name = model_name
        self.timeout_sec = timeout_sec

    def estimate_cost_cny(self, text: str) -> float:
        return calculate_unit_cost_cny(
            self.model_name, float(max(1, len(text.strip()))), per_1k=True, fallback_unit="chars", fallback_unit_cny=0.05
        )

    async def ping(self) -> ProviderPingResult:
        if not self.api_key:
            raise ProviderConfigError("tts", self.provider_name, "缺少 TTS API Key")
        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(f"{self.base_url}/models", headers={"Authorization": f"Bearer {self.api_key}"})
            ok = resp.status_code < 400
            return ProviderPingResult(
                ok=ok,
                slot="tts",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                message="云端 TTS 语音接口连通正常" if ok else f"HTTP {resp.status_code}",
            )
        except Exception as exc:
            return ProviderPingResult(
                ok=False,
                slot="tts",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
                message=f"网络异常：{exc}",
            )

    async def synthesize(
        self,
        text: str,
        *,
        voice_profile: VoiceProfile | dict[str, Any] | None = None,
        output_dir: Path | None = None,
    ) -> tuple[GeneratedMediaArtifact, UsageCost]:
        if not self.api_key:
            raise ProviderConfigError("tts", self.provider_name, "缺少 TTS API Key")
        profile = voice_profile if isinstance(voice_profile, VoiceProfile) else VoiceProfile.model_validate(voice_profile or {})
        t0 = time.perf_counter()
        body = {
            "model": self.model_name,
            "input": text,
            "voice": profile.voice_id or "alloy",
            "speed": profile.speed,
            "response_format": "wav",
        }
        async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
            resp = await client.post(
                f"{self.base_url}/audio/speech",
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                json=body,
            )
        if resp.status_code >= 400:
            raise ProviderInvocationError("tts", self.provider_name, self.model_name, resp.text[:300], http_status=resp.status_code)

        out_dir = _resolve_dir(output_dir, "cloud_audio")
        target = out_dir / f"tts_{uuid.uuid4().hex[:12]}.wav"
        target.write_bytes(resp.content)
        meta = probe_media_file(target, "audio", get_settings())
        artifact = GeneratedMediaArtifact(
            local_path=target,
            mime_type="audio/wav",
            sha256=_sha256_bytes(resp.content),
            size_bytes=len(resp.content),
            duration_ms=meta.duration_ms,
        )
        usage = UsageCost(
            adapter_type="tts",
            provider=self.provider_name,
            model_name=self.model_name,
            usage_units=float(len(text)),
            unit_name="chars",
            amount_cny=self.estimate_cost_cny(text),
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
        )
        return artifact, usage


class HttpVideoRouterAdapter(VideoAdapter):
    """多供应商视频工厂 REST 路由适配器（Phase 3 接入可灵 / 即梦 / Veo / 小云雀实跑）。"""

    provider_name = "video_http_router"
    is_mock = False

    def __init__(self, *, base_url: str, api_key: str, model_name: str = "kling-2.0-draft", provider_label: str = "kling") -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model_name = model_name
        self.provider_name = provider_label

    def estimate_cost_cny(
        self,
        duration_s: float = 3.0,
        tier: Literal["draft_720p", "standard_1080p", "hero_4k"] = "draft_720p",
    ) -> float:
        mult = {"draft_720p": 1.0, "standard_1080p": 1.6, "hero_4k": 2.8}[tier]
        return calculate_unit_cost_cny(self.model_name, max(1.0, duration_s), multiplier=mult, fallback_unit="seconds", fallback_unit_cny=0.55)

    async def ping(self) -> ProviderPingResult:
        if not self.base_url or not self.api_key:
            return ProviderPingResult(
                ok=False,
                slot="video",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=1,
                message="尚未配置视频供应商 Base URL / API Key（Phase 3 实跑阶段配置）",
            )
        return ProviderPingResult(
            ok=True,
            slot="video",
            provider=self.provider_name,
            model_name=self.model_name,
            latency_ms=1,
            message=f"视频工厂路由 [{self.provider_name}/{self.model_name}] 凭据已就绪",
        )

    async def submit_and_poll(
        self,
        prompt: str,
        *,
        first_frame: Path | None = None,
        last_frame: Path | None = None,
        duration_s: float = 3.0,
        tier: Literal["draft_720p", "standard_1080p", "hero_4k"] = "draft_720p",
        output_dir: Path | None = None,
    ) -> tuple[GeneratedMediaArtifact, UsageCost]:
        """
        多供应商云端视频生成提交-轮询-下载统一管线：
        支持 Token6688 聚合网关 / Kling / Seedance / Veo / Runway 的标准异步视频接口，
        自动编码首尾帧（First-Last Frame）并校验落盘 MP4。
        """
        if not self.base_url or not self.api_key:
            raise ProviderConfigError("video", self.provider_name, f"缺少视频供应商 [{self.provider_name}] 的 Base URL 或 API Key")

        t0 = time.perf_counter()
        safe_dur = max(1.5, min(10.0, duration_s))
        res_map = {"draft_720p": "720p", "standard_1080p": "1080p", "hero_4k": "4k"}
        from app.core.cinema_camera import extract_camera_motion_from_prompt

        motion_hint = extract_camera_motion_from_prompt(prompt)
        b64_first = (
            f"data:image/png;base64,{base64.b64encode(first_frame.read_bytes()).decode('ascii')}"
            if first_frame and first_frame.is_file()
            else None
        )
        b64_last = (
            f"data:image/png;base64,{base64.b64encode(last_frame.read_bytes()).decode('ascii')}"
            if last_frame and last_frame.is_file()
            else None
        )

        # 按主流真实厂商官方异步协议自适应路由（火山方舟 Seedance / 可灵 Kling / 通用聚合网关）
        prov_l = (self.provider_name or "").lower()
        if prov_l in ("seedance", "volcengine_ark"):
            submit_url = f"{self.base_url}/contents/generations/tasks"
            poll_url_tpl = f"{self.base_url}/contents/generations/tasks/{{task_id}}"
            content_items: list[dict[str, Any]] = [{"type": "text", "text": f"{prompt} --dur {int(round(safe_dur))}"}]
            if b64_first:
                content_items.append({"type": "image_url", "image_url": {"url": b64_first}, "role": "first_frame"})
            if b64_last:
                content_items.append({"type": "image_url", "image_url": {"url": b64_last}, "role": "last_frame"})
            payload: dict[str, Any] = {"model": self.model_name, "content": content_items}
        elif prov_l == "kling":
            is_i2v = bool(b64_first)
            ep = "image2video" if is_i2v else "text2video"
            submit_url = f"{self.base_url}/videos/{ep}"
            poll_url_tpl = f"{self.base_url}/videos/{ep}/{{task_id}}"
            payload = {
                "model_name": self.model_name,
                "prompt": prompt,
                "duration": "5" if safe_dur <= 5.5 else "10",
                "mode": "pro" if tier in ("standard_1080p", "hero_4k") else "std",
            }
            if b64_first:
                payload["image"] = b64_first
            if b64_last:
                payload["image_tail"] = b64_last
            if motion_hint:
                cam_type = "simple"
                cfg: dict[str, Any] = {}
                if "平推" in motion_hint or "横移" in motion_hint or "摇" in motion_hint:
                    cfg["horizontal"] = -5 if "右→左" in motion_hint else 5
                elif "拉远" in motion_hint:
                    cfg["zoom"] = -5
                elif "环绕" in motion_hint:
                    cfg["pan"] = 5
                else:
                    cfg["zoom"] = 5
                payload["camera_control"] = {"type": cam_type, "config": cfg}
        else:
            submit_url = f"{self.base_url}/videos/generations"
            poll_url_tpl = f"{self.base_url}/videos/generations/{{task_id}}"
            payload = {
                "model": self.model_name,
                "prompt": prompt,
                "duration": int(round(safe_dur)),
                "resolution": res_map.get(tier, "720p"),
            }
            if b64_first:
                payload["image"] = b64_first
                payload["first_frame_image"] = b64_first
            if b64_last:
                payload["tail_image"] = b64_last
                payload["last_frame_image"] = b64_last

        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        video_bytes: bytes | None = None
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(submit_url, headers=headers, json=payload)
            if resp.status_code >= 400:
                raise ProviderInvocationError(
                    "video", self.provider_name, self.model_name, resp.text[:300], http_status=resp.status_code
                )
            data = resp.json()
            inner = data.get("data") if isinstance(data.get("data"), dict) else {}
            # 1) 同步直接返回 video_url
            direct_url = (
                data.get("video_url")
                or (data.get("content") or {}).get("video_url")
                or ((data.get("data") or [{}])[0].get("url") if isinstance(data.get("data"), list) else None)
            )
            task_id = data.get("task_id") or data.get("id") or inner.get("task_id")
            if direct_url:
                dl = await client.get(direct_url)
                dl.raise_for_status()
                video_bytes = dl.content
            elif task_id:
                # 2) 异步轮询至成片下载
                deadline = time.perf_counter() + 240.0
                while time.perf_counter() < deadline:
                    await asyncio.sleep(3.0)
                    poll = await client.get(poll_url_tpl.format(task_id=task_id), headers=headers)
                    if poll.status_code >= 400:
                        continue
                    pdata = poll.json()
                    pinner = pdata.get("data") if isinstance(pdata.get("data"), dict) else {}
                    st = str(pdata.get("status") or pinner.get("task_status") or "").lower()
                    if st in ("succeeded", "completed", "success", "succeed"):
                        kling_videos = (pinner.get("task_result") or {}).get("videos") or []
                        vurl = (
                            pdata.get("video_url")
                            or (pdata.get("content") or {}).get("video_url")
                            or (pdata.get("output") or {}).get("video_url")
                            or (kling_videos[0].get("url") if kling_videos else None)
                        )
                        if vurl:
                            dl = await client.get(vurl)
                            dl.raise_for_status()
                            video_bytes = dl.content
                            break
                    elif st in ("failed", "error", "cancelled"):
                        raise ProviderInvocationError(
                            "video", self.provider_name, self.model_name, str(pdata.get("error") or pinner.get("task_status_msg") or f"任务失败: {st}")
                        )

        if not video_bytes:
            raise ProviderInvocationError("video", self.provider_name, self.model_name, "视频供应商轮询超时或未返回有效视频流")

        out_dir = _resolve_dir(output_dir, "cloud_video")
        target = out_dir / f"take_{uuid.uuid4().hex[:12]}.mp4"
        target.write_bytes(video_bytes)
        meta = probe_media_file(target, "video", get_settings())
        artifact = GeneratedMediaArtifact(
            local_path=target,
            mime_type="video/mp4",
            sha256=_sha256_bytes(video_bytes),
            size_bytes=len(video_bytes),
            duration_ms=meta.duration_ms or int(round(safe_dur * 1000)),
            width=meta.width,
            height=meta.height,
            fps=meta.fps or 24.0,
            provider_meta={"tier": tier, "has_first_frame": bool(first_frame), "has_last_frame": bool(last_frame)},
        )
        usage = UsageCost(
            adapter_type="video",
            provider=self.provider_name,
            model_name=self.model_name,
            usage_units=round(safe_dur, 2),
            unit_name="seconds",
            amount_cny=self.estimate_cost_cny(safe_dur, tier=tier),
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
        )
        return artifact, usage


class HttpMusicSFXAdapter(MusicSFXAdapter):
    """SFX / BGM 云端音频生成路由适配器（Phase 4 接入 ElevenLabs SFX / Suno）。"""

    provider_name = "audio_http_router"
    is_mock = False

    def __init__(self, *, base_url: str, api_key: str, model_name: str = "elevenlabs-sfx", provider_label: str = "elevenlabs") -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model_name = model_name
        self.provider_name = provider_label

    def estimate_cost_cny(self, duration_s: float = 4.0, kind: Literal["sfx", "bgm"] = "sfx") -> float:
        mult = 1.4 if kind == "bgm" else 1.0
        return calculate_unit_cost_cny(self.model_name, max(1.0, duration_s), multiplier=mult, fallback_unit="seconds", fallback_unit_cny=0.12)

    async def ping(self) -> ProviderPingResult:
        if not self.base_url or not self.api_key:
            return ProviderPingResult(
                ok=False,
                slot="music_sfx",
                provider=self.provider_name,
                model_name=self.model_name,
                latency_ms=1,
                message="尚未配置音效/配乐供应商凭据（Phase 4 实跑阶段配置）",
            )
        return ProviderPingResult(
            ok=True,
            slot="music_sfx",
            provider=self.provider_name,
            model_name=self.model_name,
            latency_ms=1,
            message=f"音频路由 [{self.provider_name}/{self.model_name}] 凭据已就绪",
        )

    async def generate_audio(
        self,
        prompt: str,
        *,
        duration_s: float = 4.0,
        kind: Literal["sfx", "bgm"] = "sfx",
        output_dir: Path | None = None,
    ) -> tuple[GeneratedMediaArtifact, UsageCost]:
        raise ProviderInvocationError(
            "music_sfx",
            self.provider_name,
            self.model_name,
            "云端 SFX/BGM 混音管线归属 Phase 4 Step 4.1，当前请使用离线音频合成驱动。",
        )
