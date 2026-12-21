from __future__ import annotations

import asyncio
import hashlib
import json
import math
import struct
import subprocess
import time
import uuid
import wave
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from app.core.config import get_settings
from app.core.errors import StructuredOutputValidationError
from app.core.media_probe import find_media_binary, probe_media_file
from app.providers.base import (
    AudioTTSAdapter,
    GeneratedMediaArtifact,
    ImageAdapter,
    LLMAdapter,
    ModelTier,
    MusicSFXAdapter,
    ProviderPingResult,
    SceneBeatDNA,
    TModel,
    UsageCost,
    VideoAdapter,
    VideoStructureDNA,
    VisionUnderstandAdapter,
    VoiceProfile,
    extract_json_payload,
)
from app.providers.pricing import calculate_token_cost_cny, calculate_unit_cost_cny, estimate_text_tokens


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _resolve_output_dir(output_dir: Path | None, subdir: str) -> Path:
    base = output_dir or (get_settings().resolved_storage_dir / "renders" / subdir)
    base.mkdir(parents=True, exist_ok=True)
    return base


def _synthesize_schema_value(
    schema: dict[str, Any],
    defs: dict[str, Any],
    *,
    field_name: str = "item",
    prompt_hint: str = "",
) -> Any:
    """按 Pydantic JSON Schema 递归构造 100% 合法的确定性离线对象。"""
    if "$ref" in schema:
        ref_key = schema["$ref"].split("/")[-1]
        return _synthesize_schema_value(defs.get(ref_key, {}), defs, field_name=field_name, prompt_hint=prompt_hint)

    if "default" in schema and schema["default"] is not None:
        return schema["default"]

    if "const" in schema:
        return schema["const"]

    if "enum" in schema and schema["enum"]:
        return schema["enum"][0]

    if "anyOf" in schema:
        non_null = [s for s in schema["anyOf"] if s.get("type") != "null"]
        chosen = non_null[0] if non_null else schema["anyOf"][0]
        return _synthesize_schema_value(chosen, defs, field_name=field_name, prompt_hint=prompt_hint)

    stype = schema.get("type")
    if stype == "object" or "properties" in schema:
        props = schema.get("properties", {})
        result: dict[str, Any] = {}
        for k, sub in props.items():
            result[k] = _synthesize_schema_value(sub, defs, field_name=k, prompt_hint=prompt_hint)
        return result

    if stype == "array":
        min_items = max(1, int(schema.get("minItems", 1)))
        item_schema = schema.get("items", {"type": "string"})
        return [
            _synthesize_schema_value(item_schema, defs, field_name=f"{field_name}_{i + 1}", prompt_hint=prompt_hint)
            for i in range(min_items)
        ]

    if stype == "integer":
        low = schema.get("minimum")
        ex_low = schema.get("exclusiveMinimum")
        val = 1
        if low is not None:
            val = int(math.ceil(low))
        if ex_low is not None:
            val = max(val, int(math.floor(ex_low)) + 1)
        high = schema.get("maximum")
        if high is not None:
            val = min(val, int(high))
        return val

    if stype == "number":
        low = schema.get("minimum")
        ex_low = schema.get("exclusiveMinimum")
        val_f = 1.0
        if low is not None:
            val_f = float(low)
        if ex_low is not None:
            val_f = max(val_f, float(ex_low) + 0.5)
        high = schema.get("maximum")
        if high is not None:
            val_f = min(val_f, float(high))
        return round(val_f, 2)

    if stype == "boolean":
        return True

    # string fallback
    min_len = int(schema.get("minLength", 1))
    max_len = int(schema.get("maxLength", 240))
    hint_clean = " ".join(prompt_hint.strip().split())[:36]
    text = f"[离线确定性生成:{field_name}] {hint_clean or 'AIVS商业制片方案'}"
    if len(text) < min_len:
        text = text + ("·" * (min_len - len(text)))
    return text[:max_len]


class MockLLMAdapter(LLMAdapter):
    """高保真离线确定性 LLM 驱动：支持任意 Pydantic Schema 自动合法化与红队故障注入。"""

    provider_name = "mock_offline"
    is_mock = True

    def __init__(
        self,
        model_name: str = "mock-llm-v2",
        *,
        scripted_raw_responses: list[str] | None = None,
        simulated_delay_sec: float = 0.0,
    ) -> None:
        self.model_name = model_name
        self._scripted = list(scripted_raw_responses or [])
        self._delay_sec = max(0.0, simulated_delay_sec)

    def estimate_cost_cny(self, prompt: str, *, max_output_tokens: int = 1200) -> float:
        in_tok = estimate_text_tokens(prompt)
        return calculate_token_cost_cny(self.model_name, in_tok, max_output_tokens)

    async def ping(self) -> ProviderPingResult:
        t0 = time.perf_counter()
        if self._delay_sec > 0:
            await asyncio.sleep(min(self._delay_sec, 0.05))
        return ProviderPingResult(
            ok=True,
            slot="llm",
            provider=self.provider_name,
            model_name=self.model_name,
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
            message="离线确定性 LLM 引擎就绪（支持强 Schema 校验与真实 CNY 账本联调）",
            is_mock=True,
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
        usages: list[UsageCost] = []
        last_error = ""
        total_attempts = 1 + max(0, max_schema_retries)
        base_prompt_tokens = estimate_text_tokens(f"{system_prompt or ''}\n{prompt}")

        for attempt in range(total_attempts):
            t0 = time.perf_counter()
            if self._delay_sec > 0:
                await asyncio.sleep(self._delay_sec)

            if self._scripted:
                raw_text = self._scripted.pop(0)
            else:
                json_schema = response_schema.model_json_schema()
                defs = json_schema.get("$defs", {})
                synthesized = _synthesize_schema_value(json_schema, defs, prompt_hint=prompt)
                raw_text = json.dumps(synthesized, ensure_ascii=False)

            in_tok = base_prompt_tokens + attempt * 180
            out_tok = max(64, estimate_text_tokens(raw_text))
            cost_cny = calculate_token_cost_cny(self.model_name, in_tok, out_tok)
            latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
            usages.append(
                UsageCost(
                    adapter_type="llm",
                    provider=self.provider_name,
                    model_name=self.model_name,
                    usage_units=float(in_tok + out_tok),
                    unit_name="tokens",
                    amount_cny=cost_cny,
                    prompt_tokens=in_tok,
                    completion_tokens=out_tok,
                    latency_ms=latency_ms,
                    is_retry=(attempt > 0),
                    raw_meta={"attempt": attempt + 1, "model_tier": model_tier, "temperature": temperature},
                )
            )

            try:
                extracted = extract_json_payload(raw_text)
                parsed = response_schema.model_validate_json(extracted)
                return parsed, usages
            except (ValueError, ValidationError) as exc:
                last_error = str(exc)

        err = StructuredOutputValidationError(response_schema.__name__, total_attempts, last_error)
        err.detail["usages"] = [u.__dict__ for u in usages]
        # 挂载原始 UsageCost 列表供计费包装器将失败重试的损耗也精确入账
        setattr(err, "incurred_usages", usages)
        raise err


class MockVisionAdapter(VisionUnderstandAdapter):
    """离线多模态视频拆解驱动：真实调用 FFprobe 解析原片参数并输出合法节奏 DNA。"""

    provider_name = "mock_offline"
    is_mock = True

    def __init__(self, model_name: str = "mock-vision-v2") -> None:
        self.model_name = model_name

    def estimate_cost_cny(self, duration_ms: int = 30_000) -> float:
        seconds = max(1.0, duration_ms / 1000.0)
        return calculate_unit_cost_cny(self.model_name, seconds, fallback_unit="seconds", fallback_unit_cny=0.01)

    async def ping(self) -> ProviderPingResult:
        return ProviderPingResult(
            ok=True,
            slot="vision",
            provider=self.provider_name,
            model_name=self.model_name,
            latency_ms=1,
            message="离线视频拆解引擎就绪（联动本机 FFprobe 真实参数探测）",
            is_mock=True,
        )

    async def analyze_video(
        self,
        video_path: Path,
        prompt: str,
        *,
        model_tier: ModelTier = "balanced",
    ) -> tuple[VideoStructureDNA, UsageCost]:
        t0 = time.perf_counter()
        duration_ms = 15_000
        resolution = "1080x1920"
        fps = 30.0
        if video_path.exists():
            meta = probe_media_file(video_path, "video", get_settings())
            if meta.duration_ms and meta.duration_ms > 0:
                duration_ms = meta.duration_ms
            if meta.width and meta.height:
                resolution = f"{meta.width}x{meta.height}"
            if meta.fps and meta.fps > 0:
                fps = round(meta.fps, 2)

        beat_count = max(2, min(12, int(round(duration_ms / 3000.0))))
        step_ms = max(1500, duration_ms // beat_count)
        scales = ["特写", "近景", "中景", "全景"]
        motions = ["微推镜头", "水平横移", "固定特写", "缓慢拉远"]
        beats: list[SceneBeatDNA] = []
        cursor = 0
        for idx in range(beat_count):
            end = duration_ms if idx == beat_count - 1 else min(duration_ms, cursor + step_ms)
            if end <= cursor:
                end = cursor + 1500
            beats.append(
                SceneBeatDNA(
                    beat_index=idx + 1,
                    start_ms=cursor,
                    end_ms=end,
                    shot_scale=scales[idx % len(scales)],
                    camera_motion=motions[idx % len(motions)],
                    visual_focus="核心产品高光特写" if idx == 0 else f"视觉卖点承接段 #{idx + 1}",
                    emotion_beat="3秒黄金钩子" if idx == 0 else ("价值爆发" if idx == beat_count - 1 else "节奏推进"),
                )
            )
            cursor = end

        dna = VideoStructureDNA(
            duration_ms=duration_ms,
            resolution=resolution,
            fps=fps,
            hook_window_ms=min(3000, duration_ms),
            hook_summary="前 3 秒高对比产品微距切入，快速制造视觉反差并锁定停留。",
            pacing_style="商业快节奏（均镜 2.5–3.5s）",
            average_shot_ms=max(1500, duration_ms // len(beats)),
            scene_beats=beats,
            visual_keywords=["黑金影棚光", "材质微距", "清晰卖点卡"],
            audio_notes="人声紧凑贴画，首拍伴随短促拟音转场。",
        )

        seconds = max(1.0, duration_ms / 1000.0)
        usage = UsageCost(
            adapter_type="vision",
            provider=self.provider_name,
            model_name=self.model_name,
            usage_units=round(seconds, 2),
            unit_name="seconds",
            amount_cny=calculate_unit_cost_cny(self.model_name, seconds, fallback_unit="seconds", fallback_unit_cny=0.01),
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
            raw_meta={"model_tier": model_tier, "video_path": str(video_path), "prompt_len": len(prompt)},
        )
        return dna, usage


def _write_minimal_png(path: Path) -> None:
    """无 FFmpeg 时的极简合法 1x1 暗金 PNG 兜底。"""
    import zlib

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack("!IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\x12\x13\x17")
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    path.write_bytes(png)


class MockImageAdapter(ImageAdapter):
    """离线关键帧生图驱动：用本机 FFmpeg 生成真实高清 PNG 故事板关键帧。"""

    provider_name = "mock_offline"
    is_mock = True

    def __init__(self, model_name: str = "mock-image-v2") -> None:
        self.model_name = model_name

    def estimate_cost_cny(self, count: int = 1) -> float:
        return calculate_unit_cost_cny(self.model_name, float(max(1, count)), fallback_unit="images", fallback_unit_cny=0.15)

    async def ping(self) -> ProviderPingResult:
        ffmpeg = find_media_binary("ffmpeg")
        return ProviderPingResult(
            ok=True,
            slot="image",
            provider=self.provider_name,
            model_name=self.model_name,
            latency_ms=1,
            message=f"离线关键帧生成器就绪（FFmpeg={'已连接' if ffmpeg else '极简兜底'}）",
            is_mock=True,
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
        t0 = time.perf_counter()
        out_dir = _resolve_output_dir(output_dir, "mock_frames")
        target = out_dir / f"frame_{uuid.uuid4().hex[:12]}.png"

        ffmpeg = find_media_binary("ffmpeg")
        if ffmpeg:
            valid_anchor = next((p for p in (anchor_images or []) if p and Path(p).is_file()), None)
            if valid_anchor is not None:
                # 优先基于圣经真实锚图做等比裁切与电影感取景框融合
                vf = (
                    f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                    f"crop={width}:{height},"
                    f"drawbox=x={int(width * 0.06)}:y={int(height * 0.06)}:w={int(width * 0.88)}:h={int(height * 0.88)}:color=#f2c94c@0.42:t=4"
                )
                cmd = [
                    ffmpeg, "-y", "-v", "error",
                    "-i", str(valid_anchor),
                    "-vf", vf,
                    "-frames:v", "1",
                    str(target),
                ]
            else:
                # 6 套高定电影厂暗黑调色板（确保每镜视觉迥异且在 Ken Burns 运镜下动感鲜明、绝不触发黑帧误判）
                palettes = [
                    ("#1d1a14", "#f2c94c", "#8a6820", "#3a2f1c"),
                    ("#121d2d", "#60a5fa", "#1e40af", "#1e2e46"),
                    ("#23171d", "#f472b6", "#831843", "#36202a"),
                    ("#11221d", "#34d399", "#065f46", "#1a352c"),
                    ("#1c1f28", "#cbd5e1", "#475569", "#2c3140"),
                    ("#241b14", "#fb923c", "#9a3412", "#3b281c"),
                ]
                digest = hashlib.sha256(f"{prompt}|{control_opts}".encode("utf-8")).digest()
                bg, accent, mid, rim = palettes[digest[0] % len(palettes)]
                shift_x = int((digest[1] / 255.0 - 0.5) * width * 0.14)
                shift_y = int((digest[2] / 255.0 - 0.5) * height * 0.10)
                bx = max(20, int(width * 0.24) + shift_x)
                by = max(20, int(height * 0.22) + shift_y)
                bw = int(width * 0.52)
                bh = int(height * 0.44)
                vf = (
                    f"drawgrid=w={max(60, width // 3)}:h={max(60, height // 3)}:t=1:c=white@0.09,"
                    f"drawbox=x={int(width * 0.08)}:y={int(height * 0.08)}:w={int(width * 0.84)}:h={int(height * 0.84)}:color={rim}@0.85:t=fill,"
                    f"drawbox=x={bx}:y={by}:w={bw}:h={bh}:color={mid}@0.92:t=fill,"
                    f"drawbox=x={bx + 26}:y={by + 26}:w={max(40, bw - 52)}:h={max(40, bh - 52)}:color={accent}@0.82:t=6,"
                    f"drawbox=x={int(width * 0.14)}:y={int(height * 0.72)}:w={int(width * 0.72)}:h={max(10, int(height * 0.015))}:color={accent}@0.90:t=fill"
                )
                cmd = [
                    ffmpeg, "-y", "-v", "error",
                    "-f", "lavfi", "-i", f"color=c={bg}:s={width}x{height}:d=0.1",
                    "-vf", vf,
                    "-frames:v", "1",
                    str(target),
                ]
            await asyncio.to_thread(subprocess.run, cmd, check=True)
        else:
            _write_minimal_png(target)

        artifact = GeneratedMediaArtifact(
            local_path=target,
            mime_type="image/png",
            sha256=_sha256_file(target),
            size_bytes=target.stat().st_size,
            width=width,
            height=height,
            provider_meta={
                "prompt": prompt[:200],
                "anchor_count": len(anchor_images or []),
                "control_opts": control_opts or {},
            },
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


def _write_pcm_wav(path: Path, duration_s: float, freq_hz: float = 220.0, sample_rate: int = 24000) -> int:
    """纯标准库高速生成柔和低音量 16-bit PCM WAV（精准时长、带自然句间呼吸气口、零外网依赖）。"""
    from array import array

    n_frames = max(1, int(round(duration_s * sample_rate)))
    amp = 2400.0
    two_pi_f = 2.0 * math.pi * freq_hz / sample_rate
    # 每 3.2 秒留一个 0.24 秒柔和呼吸气口（仅对 >= 4s 较长配音生效），便于声学静音切口对齐验证
    cycle_len = int(sample_rate * 3.2)
    pause_len = int(sample_rate * 0.24)
    has_pauses = duration_s >= 4.0 and freq_hz >= 220.0

    buf = array("h", [0]) * n_frames
    for i in range(n_frames):
        if has_pauses and i > sample_rate and (n_frames - i) > sample_rate:
            pos_in_cycle = i % cycle_len
            if pos_in_cycle >= (cycle_len - pause_len):
                buf[i] = 0
                continue
        env = 1.0
        if i < 400:
            env = i / 400.0
        elif (n_frames - i) < 400:
            env = (n_frames - i) / 400.0
        buf[i] = int(amp * env * math.sin(two_pi_f * i))

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(buf.tobytes())
    return int(round(n_frames * 1000.0 / sample_rate))


class MockAudioTTSAdapter(AudioTTSAdapter):
    """离线确定性配音引擎：按中文正常商业播音语速（~4.2 字/秒）合成精确时长 WAV。"""

    provider_name = "mock_offline"
    is_mock = True

    def __init__(self, model_name: str = "mock-tts-v2") -> None:
        self.model_name = model_name

    def estimate_cost_cny(self, text: str) -> float:
        chars = max(1, len(text.strip()))
        return calculate_unit_cost_cny(self.model_name, float(chars), per_1k=True, fallback_unit="chars", fallback_unit_cny=0.05)

    async def ping(self) -> ProviderPingResult:
        return ProviderPingResult(
            ok=True,
            slot="tts",
            provider=self.provider_name,
            model_name=self.model_name,
            latency_ms=1,
            message="离线配音合成引擎就绪（按 4.2 字/秒输出精确时长 24kHz WAV）",
            is_mock=True,
        )

    async def synthesize(
        self,
        text: str,
        *,
        voice_profile: VoiceProfile | dict[str, Any] | None = None,
        output_dir: Path | None = None,
    ) -> tuple[GeneratedMediaArtifact, UsageCost]:
        t0 = time.perf_counter()
        profile = (
            voice_profile
            if isinstance(voice_profile, VoiceProfile)
            else VoiceProfile.model_validate(voice_profile or {})
        )
        cleaned = text.strip() or "商业视频配音测试"
        duration_s = max(1.5, min(120.0, (len(cleaned) / 4.2) / profile.speed))

        out_dir = _resolve_output_dir(output_dir, "mock_audio")
        target = out_dir / f"tts_{uuid.uuid4().hex[:12]}.wav"
        actual_ms = await asyncio.to_thread(_write_pcm_wav, target, duration_s, 260.0)

        artifact = GeneratedMediaArtifact(
            local_path=target,
            mime_type="audio/wav",
            sha256=_sha256_file(target),
            size_bytes=target.stat().st_size,
            duration_ms=actual_ms,
            provider_meta={"voice_id": profile.voice_id, "char_count": len(cleaned)},
        )
        usage = UsageCost(
            adapter_type="tts",
            provider=self.provider_name,
            model_name=self.model_name,
            usage_units=float(len(cleaned)),
            unit_name="chars",
            amount_cny=self.estimate_cost_cny(cleaned),
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
        )
        return artifact, usage


class MockMusicSFXAdapter(MusicSFXAdapter):
    """离线 SFX/BGM 音频合成引擎。"""

    provider_name = "mock_offline"
    is_mock = True

    def __init__(self, model_name: str = "mock-sfx-v2") -> None:
        self.model_name = model_name

    def estimate_cost_cny(self, duration_s: float = 4.0, kind: Literal["sfx", "bgm"] = "sfx") -> float:
        mult = 1.4 if kind == "bgm" else 1.0
        return calculate_unit_cost_cny(
            self.model_name, max(1.0, duration_s), multiplier=mult, fallback_unit="seconds", fallback_unit_cny=0.05
        )

    async def ping(self) -> ProviderPingResult:
        return ProviderPingResult(
            ok=True,
            slot="music_sfx",
            provider=self.provider_name,
            model_name=self.model_name,
            latency_ms=1,
            message="离线 SFX/BGM 音频引擎就绪",
            is_mock=True,
        )

    async def generate_audio(
        self,
        prompt: str,
        *,
        duration_s: float = 4.0,
        kind: Literal["sfx", "bgm"] = "sfx",
        output_dir: Path | None = None,
    ) -> tuple[GeneratedMediaArtifact, UsageCost]:
        t0 = time.perf_counter()
        safe_dur = max(1.0, min(120.0, duration_s))
        out_dir = _resolve_output_dir(output_dir, f"mock_{kind}")
        target = out_dir / f"{kind}_{uuid.uuid4().hex[:12]}.wav"
        freq = 180.0 if kind == "bgm" else 440.0
        actual_ms = await asyncio.to_thread(_write_pcm_wav, target, safe_dur, freq)

        artifact = GeneratedMediaArtifact(
            local_path=target,
            mime_type="audio/wav",
            sha256=_sha256_file(target),
            size_bytes=target.stat().st_size,
            duration_ms=actual_ms,
            provider_meta={"kind": kind, "prompt": prompt[:160]},
        )
        usage = UsageCost(
            adapter_type=kind,
            provider=self.provider_name,
            model_name=self.model_name,
            usage_units=round(safe_dur, 2),
            unit_name="seconds",
            amount_cny=self.estimate_cost_cny(safe_dur, kind=kind),
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
        )
        return artifact, usage


class MockVideoAdapter(VideoAdapter):
    """离线视频镜头工厂驱动（严格受 Animatic-First 硬门禁保护）。"""

    provider_name = "mock_offline"
    is_mock = True

    def __init__(self, model_name: str = "mock-video-v2") -> None:
        self.model_name = model_name

    def estimate_cost_cny(
        self,
        duration_s: float = 3.0,
        tier: Literal["draft_720p", "standard_1080p", "hero_4k"] = "draft_720p",
    ) -> float:
        tier_mult = {"draft_720p": 1.0, "standard_1080p": 1.6, "hero_4k": 2.8}[tier]
        return calculate_unit_cost_cny(
            self.model_name,
            max(1.0, duration_s),
            multiplier=tier_mult,
            fallback_unit="seconds",
            fallback_unit_cny=0.40,
        )

    async def ping(self) -> ProviderPingResult:
        return ProviderPingResult(
            ok=True,
            slot="video",
            provider=self.provider_name,
            model_name=self.model_name,
            latency_ms=1,
            message="离线视频工厂仿真驱动就绪（受 Animatic 锁稿硬门禁保护）",
            is_mock=True,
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
        t0 = time.perf_counter()
        safe_dur = max(1.5, min(10.0, duration_s))
        dims = {"draft_720p": (1280, 720), "standard_1080p": (1920, 1080), "hero_4k": (3840, 2160)}[tier]
        out_dir = _resolve_output_dir(output_dir, "mock_video")
        target = out_dir / f"take_{uuid.uuid4().hex[:12]}.mp4"

        ffmpeg = find_media_binary("ffmpeg")
        if ffmpeg:
            cmd = [
                ffmpeg,
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"color=c=#12151d:s={dims[0]}x{dims[1]}:r=24:d={safe_dur:.2f}",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(target),
            ]
            await asyncio.to_thread(subprocess.run, cmd, check=True)
        else:
            target.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom")

        artifact = GeneratedMediaArtifact(
            local_path=target,
            mime_type="video/mp4",
            sha256=_sha256_file(target),
            size_bytes=target.stat().st_size,
            duration_ms=int(round(safe_dur * 1000)),
            width=dims[0],
            height=dims[1],
            fps=24.0,
            provider_meta={
                "tier": tier,
                "has_first_frame": bool(first_frame),
                "has_last_frame": bool(last_frame),
                "prompt": prompt[:160],
            },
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
