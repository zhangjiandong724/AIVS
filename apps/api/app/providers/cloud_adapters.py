from __future__ import annotations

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
        raise ProviderInvocationError(
            "image",
            self.provider_name,
            self.model_name,
            "本地 ComfyUI 工作流模板封装将在 Phase 2 Step 2.5 / Phase 3 Step 3.1 接通，请先使用云端生图或离线确定性模式。",
        )


class OpenAICompatImageAdapter(ImageAdapter):
    """OpenAI 兼容 `/v1/images/generations` 生图驱动。"""

    provider_name = "openai_compat"
    is_mock = False

    def __init__(self, *, base_url: str, api_key: str, model_name: str = "gpt-image-1", timeout_sec: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model_name = model_name
        self.timeout_sec = timeout_sec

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
        body = {"model": self.model_name, "prompt": prompt, "size": f"{width}x{height}", "response_format": "b64_json"}
        async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
            resp = await client.post(
                f"{self.base_url}/images/generations",
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                json=body,
            )
            if resp.status_code >= 400:
                raise ProviderInvocationError("image", self.provider_name, self.model_name, resp.text[:300], http_status=resp.status_code)
            item = (resp.json().get("data") or [{}])[0]
            if item.get("b64_json"):
                img_bytes = base64.b64decode(item["b64_json"])
            elif item.get("url"):
                dl = await client.get(item["url"])
                dl.raise_for_status()
                img_bytes = dl.content
            else:
                raise ProviderInvocationError("image", self.provider_name, self.model_name, "响应缺少 b64_json 或 url 字段")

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
        raise ProviderInvocationError(
            "video",
            self.provider_name,
            self.model_name,
            "云端视频抽卡轮询管线归属 Phase 3 Step 3.2，当前请先锁定 Animatic 预演或使用离线仿真驱动。",
        )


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
