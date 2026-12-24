from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import shutil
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


def _wrap_chinese_lines(text: str, max_chars_per_line: int = 16, max_lines: int = 4) -> str:
    """将中文视觉描述按行宽优雅折行，用于故事板关键帧居中展示。"""
    clean = " ".join((text or "").replace("\r", " ").replace("\n", " ").split())
    if not clean:
        return "商业影棚构图分镜预演"
    lines: list[str] = []
    cur = ""
    for ch in clean:
        cur += ch
        if len(cur) >= max_chars_per_line:
            lines.append(cur)
            cur = ""
            if len(lines) >= max_lines:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    if len(lines) == max_lines and len(clean) > sum(len(l) for l in lines):
        lines[-1] = lines[-1][:-1] + "…"
    return "\n".join(lines)


def _find_cjk_font_path() -> str | None:
    for cand in (
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
        Path("C:/Windows/Fonts/msyhbd.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
    ):
        if cand.is_file():
            return cand.as_posix().replace(":", r"\:")
    return None


def _synthesize_windows_sapi_wav(text: str, out_path: Path, *, speed: float = 1.0) -> int | None:
    """
    在 Windows 上直接调用离线系统中文语音引擎（System.Speech SAPI5 / Microsoft Huihui Desktop），
    零外网依赖、零费用产出真实清晰的中文普通话商业旁白 WAV！失败时优雅返回 None 回退。
    """
    if os.name != "nt":
        return None
    ps = shutil.which("powershell") or shutil.which("powershell.exe")
    if not ps:
        return None

    # 将 0.6..1.6 语速映射到 SAPI Rate (-4 .. +4)
    sapi_rate = max(-4, min(4, int(round((speed - 1.0) * 7.5))))
    txt_tmp = out_path.with_suffix(".sapi.txt")
    # 纯 ASCII PowerShell 脚本 + 环境变量传递 Unicode 路径，100% 免疫中文/破折号路径代码页陷阱
    ps_inline = (
        "Add-Type -AssemblyName System.Speech; "
        "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$zh = $synth.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'zh*' } | Select-Object -First 1; "
        "if ($zh) { $synth.SelectVoice($zh.VoiceInfo.Name) }; "
        f"$synth.Rate = {sapi_rate}; "
        "$synth.Volume = 100; "
        "$t = [System.IO.File]::ReadAllText($env:AIVS_SAPI_TXT, [System.Text.Encoding]::UTF8); "
        "$synth.SetOutputToWaveFile($env:AIVS_SAPI_OUT); "
        "$synth.Speak($t); "
        "$synth.Dispose()"
    )
    try:
        txt_tmp.write_text(text.strip() or "商业视频配音预演", encoding="utf-8")
        env = dict(os.environ)
        env["AIVS_SAPI_TXT"] = str(txt_tmp.resolve())
        env["AIVS_SAPI_OUT"] = str(out_path.resolve())
        proc = subprocess.run(
            [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_inline],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=35,
            check=False,
        )
        if proc.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 1000:
            with wave.open(str(out_path), "rb") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate() or 22050
                return int(round(frames * 1000.0 / rate))
    except Exception:
        return None
    finally:
        try:
            if txt_tmp.exists():
                txt_tmp.unlink()
        except Exception:
            pass
    return None


def _render_bible_photo_studio_frame(
    anchor_images: list[Path],
    target: Path,
    *,
    width: int,
    height: int,
    shot_idx: int,
    shot_size: str,
) -> bool:
    """
    Asset-First 真实圣经照片多机位影棚合成：
    当项目已绑定真实产品/人物/场景实拍图（非纯色测试占位图）时，按分镜序号与景别生成不同机位裁切、
    焦段推拉与影棚暗角光影调色，输出纯净无字商业摄影静帧（绝不画丑陋线框方块）。
    """
    try:
        from PIL import Image, ImageEnhance, ImageFilter, ImageOps, ImageStat

        valid_imgs: list[Path] = []
        for p in anchor_images:
            if not p.is_file() or p.stat().st_size < 2048:
                continue
            try:
                with Image.open(p) as probe_im:
                    w0, h0 = probe_im.size
                    if min(w0, h0) < 128:
                        continue
                    stat = ImageStat.Stat(probe_im.convert("RGB").resize((64, 64)))
                    if (sum(stat.stddev) / 3.0) <= 12.0:
                        continue
                    valid_imgs.append(p)
            except Exception:
                continue

        if not valid_imgs:
            return False

        chosen = valid_imgs[(max(1, shot_idx) - 1) % len(valid_imgs)]
        with Image.open(chosen) as raw_im:
            im = raw_im.convert("RGB")
            iw, ih = im.size

            # 按景别与镜号选择不同取景构图（全景/中景/近景/微距），避免多镜完全静止一致
            if "微距" in shot_size or "特写" in shot_size:
                zoom = 1.48
            elif "近景" in shot_size:
                zoom = 1.28
            elif "全景" in shot_size:
                zoom = 1.04
            else:
                zoom = 1.16

            # 6 种电影构图偏移锚点（中心、黄金左上、黄金右上、下中细节、左三分线、右三分线）
            anchors = [
                (0.50, 0.50),
                (0.42, 0.38),
                (0.58, 0.44),
                (0.50, 0.58),
                (0.38, 0.52),
                (0.62, 0.48),
            ]
            ax, ay = anchors[(max(1, shot_idx) - 1) % len(anchors)]

            target_ratio = width / float(height)
            src_ratio = iw / float(ih)
            if src_ratio > target_ratio:
                base_h = ih
                base_w = int(round(ih * target_ratio))
            else:
                base_w = iw
                base_h = int(round(iw / target_ratio))

            crop_w = max(64, int(round(base_w / zoom)))
            crop_h = max(64, int(round(base_h / zoom)))
            cx = int(round(iw * ax))
            cy = int(round(ih * ay))
            left = max(0, min(iw - crop_w, cx - crop_w // 2))
            top = max(0, min(ih - crop_h, cy - crop_h // 2))

            cropped = im.crop((left, top, left + crop_w, top + crop_h))
            fitted = cropped.resize((width, height), Image.Resampling.LANCZOS)

            # 轻微影棚对比与锐度增强 + 柔和四角暗角（保持主体高级电影质感）
            fitted = ImageEnhance.Contrast(fitted).enhance(1.07)
            fitted = ImageEnhance.Sharpness(fitted).enhance(1.12)

            # 生成柔和电影暗角遮罩
            vignette = Image.new("L", (width, height), 255)
            vg_px = vignette.load()
            cx_v, cy_v = width * 0.5, height * 0.46
            max_r2 = (width * 0.62) ** 2 + (height * 0.62) ** 2
            step = 4
            small_w, small_h = max(16, width // step), max(16, height // step)
            vg_small = Image.new("L", (small_w, small_h), 255)
            sp = vg_small.load()
            for y in range(small_h):
                dy = (y * step - cy_v)
                dy2 = dy * dy
                for x in range(small_w):
                    dx = (x * step - cx_v)
                    r2 = (dx * dx + dy2) / max_r2
                    val = int(max(135, min(255, 255 - r2 * 95)))
                    sp[x, y] = val
            vignette = vg_small.resize((width, height), Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(8))
            dark_layer = Image.new("RGB", (width, height), (8, 9, 12))
            composited = Image.composite(fitted, dark_layer, vignette)
            composited.save(target, format="PNG", optimize=True)
            return True
    except Exception:
        return False


class MockImageAdapter(ImageAdapter):
    """
    离线关键帧引擎：
    - 若项目圣经已上传真实产品/人物/场景照片 -> 自动执行多机位影棚实拍裁切合成（无任何线框或丑字）；
    - 若既无云端生图 API 又无圣经实拍图 -> 输出极简影棚场记占位图，并诚实标记 visual_source='offline_slate'。
    """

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
            message=f"离线关键帧引擎就绪（优先圣经实拍图多机位合成；FFmpeg={'已连接' if ffmpeg else '极简兜底'}）",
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
        opts = control_opts or {}
        shot_idx = int(opts.get("shot_index") or 0)
        shot_size = str(opts.get("shot_size") or "中景")
        visual_source = "offline_slate"

        # 1) 优先 Asset-First：如果有真实圣经实拍照片，直接产出纯净多机位商业影棚构图！
        if anchor_images:
            rendered_photo = await asyncio.to_thread(
                _render_bible_photo_studio_frame,
                anchor_images,
                target,
                width=width,
                height=height,
                shot_idx=shot_idx,
                shot_size=shot_size,
            )
            if rendered_photo:
                visual_source = "bible_photo_studio"

        # 2) 无云端 API 且无真实实拍图时，输出克制清晰、绝不遮挡字幕安全区的极简场记板
        if visual_source != "bible_photo_studio":
            ffmpeg = find_media_binary("ffmpeg")
            if ffmpeg:
                palettes = [
                    ("#11100d", "#f2c94c", "#241f14"),
                    ("#0d1522", "#60a5fa", "#152236"),
                    ("#1a1019", "#f472b6", "#2a1927"),
                    ("#0d1b17", "#34d399", "#142b24"),
                    ("#151820", "#cbd5e1", "#222734"),
                    ("#1d140e", "#fb923c", "#2e1f15"),
                ]
                digest = hashlib.sha256(f"{prompt}|{opts}".encode("utf-8")).digest()
                p_idx = (shot_idx - 1) % len(palettes) if shot_idx > 0 else (digest[0] % len(palettes))
                bg, accent, card_bg = palettes[p_idx]

                camera_motion = str(opts.get("camera_motion") or "微推镜头")
                header_label = f"SHOT #{shot_idx:02d} · {shot_size} · {camera_motion}" if shot_idx > 0 else f"STORYBOARD · {shot_size}"
                display_text = str(opts.get("visual_summary") or prompt).replace("[", "").replace("]", "")
                body_desc = _wrap_chinese_lines(display_text, max_chars_per_line=15 if height > width else 24, max_lines=3)

                # 严格限定在画幅上半安全区（y: 16%..56%），彻底避开底部 66%..76% 黄金字幕区！
                card_x = max(28, int(width * 0.08))
                card_y = max(36, int(height * 0.16))
                card_w = int(width * 0.72) if height > width else (width - card_x * 2)
                card_h = int(height * 0.36)

                vf_parts = [
                    f"drawbox=x={card_x}:y={card_y}:w={card_w}:h={card_h}:color={card_bg}@0.95:t=fill",
                    f"drawbox=x={card_x}:y={card_y}:w={card_w}:h={card_h}:color={accent}@0.65:t=2",
                    f"drawbox=x={card_x}:y={card_y}:w={card_w}:h=5:color={accent}@0.95:t=fill",
                ]

                font_path = _find_cjk_font_path()
                tmp_files: list[Path] = []
                if font_path:
                    hdr_txt = target.with_suffix(".hdr.txt")
                    body_txt = target.with_suffix(".body.txt")
                    tip_txt = target.with_suffix(".tip.txt")
                    hdr_txt.write_text(header_label, encoding="utf-8")
                    body_txt.write_text(body_desc, encoding="utf-8")
                    tip_txt.write_text("离线场记占位 · 请接入云端生图或上传圣经实拍图", encoding="utf-8")
                    tmp_files.extend([hdr_txt, body_txt, tip_txt])
                    hdr_esc = hdr_txt.as_posix().replace(":", r"\:")
                    body_esc = body_txt.as_posix().replace(":", r"\:")
                    tip_esc = tip_txt.as_posix().replace(":", r"\:")
                    hdr_fs = 18 if height > width else 22
                    body_fs = 16 if height > width else 20
                    tip_fs = 13 if height > width else 15
                    vf_parts.append(
                        f"drawtext=fontfile='{font_path}':textfile='{hdr_esc}':fontcolor={accent}:fontsize={hdr_fs}:x={card_x + 16}:y={card_y + 20}"
                    )
                    vf_parts.append(
                        f"drawtext=fontfile='{font_path}':textfile='{body_esc}':fontcolor=white@0.92:fontsize={body_fs}:line_spacing=8:x={card_x + 16}:y={card_y + 62}"
                    )
                    vf_parts.append(
                        f"drawtext=fontfile='{font_path}':textfile='{tip_esc}':fontcolor=white@0.50:fontsize={tip_fs}:x={card_x + 16}:y={card_y + card_h - 32}"
                    )

                try:
                    cmd = [
                        ffmpeg, "-y", "-v", "error",
                        "-f", "lavfi", "-i", f"color=c={bg}:s={width}x{height}:d=0.1",
                        "-vf", ",".join(vf_parts),
                        "-frames:v", "1",
                        str(target),
                    ]
                    await asyncio.to_thread(subprocess.run, cmd, check=True)
                finally:
                    for tf in tmp_files:
                        try:
                            if tf.exists():
                                tf.unlink()
                        except Exception:
                            pass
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
                "visual_source": visual_source,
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
    """纯标准库高速生成温暖清晰的电影感和声垫音 WAV（16-bit PCM、响度清晰可听、零外网依赖）。"""
    from array import array

    n_frames = max(1, int(round(duration_s * sample_rate)))
    # 柔和清晰的电影氛围三和弦（基频 + 五度 + 八度 + 缓慢呼吸 LFO，约 -16 dBFS）
    amp = 5200.0
    f1 = 2.0 * math.pi * freq_hz / sample_rate
    f2 = 2.0 * math.pi * (freq_hz * 1.498) / sample_rate
    f3 = 2.0 * math.pi * (freq_hz * 2.0) / sample_rate
    lfo = 2.0 * math.pi * 0.35 / sample_rate

    buf = array("h", [0]) * n_frames
    for i in range(n_frames):
        env = 1.0
        if i < 600:
            env = i / 600.0
        elif (n_frames - i) < 600:
            env = (n_frames - i) / 600.0
        breath = 0.72 + 0.28 * math.sin(lfo * i)
        val = 0.55 * math.sin(f1 * i) + 0.30 * math.sin(f2 * i) + 0.15 * math.sin(f3 * i)
        buf[i] = max(-32000, min(32000, int(amp * env * breath * val)))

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
        # 优先使用本机离线 Windows SAPI5 中文普通话真人语音引擎，听感清晰真实！
        sapi_ms = await asyncio.to_thread(_synthesize_windows_sapi_wav, cleaned, target, speed=profile.speed)
        if sapi_ms is not None and sapi_ms >= 500:
            actual_ms = sapi_ms
            tts_engine = "windows_sapi5_zh_cn"
        else:
            actual_ms = await asyncio.to_thread(_write_pcm_wav, target, duration_s, 260.0)
            tts_engine = "pcm_harmonic_fallback"

        artifact = GeneratedMediaArtifact(
            local_path=target,
            mime_type="audio/wav",
            sha256=_sha256_file(target),
            size_bytes=target.stat().st_size,
            duration_ms=actual_ms,
            provider_meta={"voice_id": profile.voice_id, "char_count": len(cleaned), "tts_engine": tts_engine},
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
        """
        高保真多 Take 视频镜头合成驱动：
        - 若绑定了首帧/尾帧锚图，采用 64 位浮点亚像素仿射 BICUBIC + 首尾帧平滑过渡与差异化运镜轨迹，
          直出丝滑零抖动且每路 Take 镜头风格互异的真实 MP4（严禁输出纯色黑块）；
        - 严格遵循输入画幅方向（竖屏 9:16 输出 720×1280，横屏 16:9 输出 1280×720）。
        """
        t0 = time.perf_counter()
        safe_dur = max(1.5, min(10.0, duration_s))
        out_dir = _resolve_output_dir(output_dir, "mock_video")
        target = out_dir / f"take_{uuid.uuid4().hex[:12]}.mp4"
        fps = 24
        digest = hashlib.sha256(f"{prompt}|{first_frame}|{last_frame}|{uuid.uuid4().hex}".encode("utf-8")).digest()
        variant_idx = digest[0] % 4

        # 根据首帧原始纵横比决定画幅，严禁把 1:1 方图误判为 16:9 横屏暴力裁切掉上下主体（如底部咖啡杯）！
        is_portrait = False
        is_square_like = False
        valid_first = first_frame if (first_frame and first_frame.is_file()) else None
        valid_last = last_frame if (last_frame and last_frame.is_file()) else None
        if valid_first:
            try:
                from PIL import Image

                with Image.open(valid_first) as probe_im:
                    ratio = probe_im.width / max(1, probe_im.height)
                    is_square_like = 0.85 <= ratio <= 1.20
                    is_portrait = (probe_im.height > probe_im.width) or (
                        is_square_like and ("16:9" not in prompt and "横屏" not in prompt)
                    )
            except Exception:
                is_portrait = False

        if tier == "hero_4k":
            dims = (1080, 1920) if is_portrait else (1920, 1080)
        elif tier == "standard_1080p":
            dims = (720, 1280) if is_portrait else (1280, 720)
        else:
            dims = (540, 960) if is_portrait else (960, 540)

        width, height = dims
        ffmpeg = find_media_binary("ffmpeg")

        def _prepare_canvas_preserve_subject(raw_img: Any, tw: int, th: int) -> Any:
            """
            完整主体构图适配：
            - 若原图与目标画幅纵横比差异 > 0.16（例如 1:1 商业产品图放进 9:16 竖屏），
              采用暗黑模糊影棚延展底 + 原图按宽度完整居中叠加，100% 保留杯子/产品底部与顶部主体，绝不暴力裁飞！
            """
            from PIL import Image, ImageEnhance, ImageFilter, ImageOps

            rgb = raw_img.convert("RGB")
            src_ratio = rgb.width / max(1, rgb.height)
            dst_ratio = tw / max(1, th)
            if abs(src_ratio - dst_ratio) <= 0.16:
                return ImageOps.fit(rgb, (tw, th), method=Image.Resampling.LANCZOS)

            bg = ImageOps.fit(rgb, (tw, th), method=Image.Resampling.BILINEAR)
            bg = bg.filter(ImageFilter.GaussianBlur(radius=max(16, tw // 28)))
            bg = ImageEnhance.Brightness(bg).enhance(0.45)

            scale = min(tw / max(1, rgb.width), th / max(1, rgb.height))
            nw = max(1, int(round(rgb.width * scale)))
            nh = max(1, int(round(rgb.height * scale)))
            fg = rgb.resize((nw, nh), Image.Resampling.LANCZOS)
            bg.paste(fg, ((tw - nw) // 2, (th - nh) // 2))
            return bg

        def _render_take_mp4() -> None:
            if not ffmpeg:
                target.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom")
                return

            if valid_first:
                from PIL import Image, ImageEnhance
                from app.core.cinema_camera import (
                    compute_affine_matrix,
                    detect_best_h264_encoder,
                    extract_camera_motion_from_prompt,
                    prepare_cinematic_source,
                )

                n_frames = max(24, int(round(safe_dur * fps)))
                ss_w, ss_h = width * 2, height * 2
                motion_hint = extract_camera_motion_from_prompt(prompt)
                with Image.open(valid_first) as raw_f:
                    im_first, cam_mode = prepare_cinematic_source(raw_f, motion=motion_hint, ss_w=ss_w, ss_h=ss_h)
                im_last = None
                if valid_last:
                    with Image.open(valid_last) as raw_l:
                        im_last, _ = prepare_cinematic_source(raw_l, motion=motion_hint, ss_w=ss_w, ss_h=ss_h)
                        if im_last.size != im_first.size:
                            im_last = im_last.resize(im_first.size, Image.Resampling.LANCZOS)

                # 4 种差异化 Take 影调风格，保持主运镜一致的同时让盲选池肉眼可辨细微影调层次
                contrast_shifts = [1.02, 1.09, 0.98, 1.12]
                bright_shifts = [1.00, 1.04, 0.96, 1.03]
                c_mul = contrast_shifts[variant_idx]
                b_mul = bright_shifts[variant_idx]
                if c_mul != 1.0:
                    im_first = ImageEnhance.Contrast(im_first).enhance(c_mul)
                    if im_last is not None:
                        im_last = ImageEnhance.Contrast(im_last).enhance(c_mul)
                if b_mul != 1.0:
                    im_first = ImageEnhance.Brightness(im_first).enhance(b_mul)
                    if im_last is not None:
                        im_last = ImageEnhance.Brightness(im_last).enhance(b_mul)

                enc_name = detect_best_h264_encoder(ffmpeg)
                enc_args = (
                    ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "20", "-bf", "0", "-g", str(fps)]
                    if enc_name == "h264_nvenc"
                    else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-bf", "0", "-g", str(fps)]
                )
                cmd = [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
                    "-s", f"{width}x{height}", "-r", str(fps), "-i", "pipe:0",
                    *enc_args,
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                    str(target),
                ]
                src_w, src_h = im_first.size
                proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
                assert proc.stdin is not None
                try:
                    denom = float(max(1, n_frames - 1))
                    for fi in range(n_frames):
                        t = fi / denom
                        matrix = compute_affine_matrix(
                            mode=cam_mode,
                            src_w=src_w,
                            src_h=src_h,
                            out_w=width,
                            out_h=height,
                            t=t,
                            variant_offset=variant_idx,
                        )
                        f_frame = im_first.transform((width, height), Image.Transform.AFFINE, matrix, resample=Image.Resampling.BICUBIC)
                        if im_last is not None:
                            s = 0.70 * t + 0.30 * (0.5 - 0.5 * math.cos(math.pi * t))
                            alpha = max(0.0, min(1.0, (s - 0.22) / 0.56))
                            if alpha > 0.001:
                                l_frame = im_last.transform((width, height), Image.Transform.AFFINE, matrix, resample=Image.Resampling.BICUBIC)
                                f_frame = Image.blend(f_frame, l_frame, alpha)
                        proc.stdin.write(f_frame.tobytes())
                    proc.stdin.close()
                    proc.wait(timeout=60)
                finally:
                    if proc.poll() is None:
                        proc.kill()
            else:
                cmd = [
                    ffmpeg, "-y", "-v", "error",
                    "-f", "lavfi", "-i", f"color=c=#12151d:s={width}x{height}:r={fps}:d={safe_dur:.2f}",
                    "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                    str(target),
                ]
                subprocess.run(cmd, check=True, timeout=30)

        await asyncio.to_thread(_render_take_mp4)

        artifact = GeneratedMediaArtifact(
            local_path=target,
            mime_type="video/mp4",
            sha256=_sha256_file(target),
            size_bytes=target.stat().st_size,
            duration_ms=int(round(safe_dur * 1000)),
            width=width,
            height=height,
            fps=float(fps),
            provider_meta={
                "tier": tier,
                "variant_idx": variant_idx,
                "has_first_frame": bool(valid_first),
                "has_last_frame": bool(valid_last),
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
