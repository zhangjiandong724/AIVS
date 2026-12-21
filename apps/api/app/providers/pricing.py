from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")


@dataclass(frozen=True)
class ModelPriceRule:
    """人民币 CNY 计价规则（Decimal 精确计费，用于预占估算与真实落账）。"""

    model_name: str
    unit_name: str
    input_cny_per_1k: Decimal = Decimal("0.00")
    output_cny_per_1k: Decimal = Decimal("0.00")
    unit_cny: Decimal = Decimal("0.00")
    min_charge_cny: Decimal = Decimal("0.00")
    is_local_free: bool = False


# 覆盖主流商用云模型与本地 RTX 4080 零边际成本模型
PRICING_CATALOG: dict[str, ModelPriceRule] = {
    # LLM 编剧与策略大脑（按 1K tokens 计价，CNY）
    "mock-llm-v2": ModelPriceRule(
        "mock-llm-v2", "tokens", input_cny_per_1k=Decimal("0.01"), output_cny_per_1k=Decimal("0.02"), min_charge_cny=Decimal("0.02")
    ),
    "deepseek-chat": ModelPriceRule(
        "deepseek-chat", "tokens", input_cny_per_1k=Decimal("0.002"), output_cny_per_1k=Decimal("0.008"), min_charge_cny=Decimal("0.01")
    ),
    "deepseek-reasoner": ModelPriceRule(
        "deepseek-reasoner", "tokens", input_cny_per_1k=Decimal("0.004"), output_cny_per_1k=Decimal("0.016"), min_charge_cny=Decimal("0.01")
    ),
    "qwen-max": ModelPriceRule(
        "qwen-max", "tokens", input_cny_per_1k=Decimal("0.02"), output_cny_per_1k=Decimal("0.06"), min_charge_cny=Decimal("0.01")
    ),
    "qwen-plus": ModelPriceRule(
        "qwen-plus", "tokens", input_cny_per_1k=Decimal("0.004"), output_cny_per_1k=Decimal("0.012"), min_charge_cny=Decimal("0.01")
    ),
    "doubao-1-5-pro-32k": ModelPriceRule(
        "doubao-1-5-pro-32k", "tokens", input_cny_per_1k=Decimal("0.0008"), output_cny_per_1k=Decimal("0.002"), min_charge_cny=Decimal("0.01")
    ),
    "gemini-2.5-flash": ModelPriceRule(
        "gemini-2.5-flash", "tokens", input_cny_per_1k=Decimal("0.0022"), output_cny_per_1k=Decimal("0.018"), min_charge_cny=Decimal("0.01")
    ),
    "gemini-2.5-pro": ModelPriceRule(
        "gemini-2.5-pro", "tokens", input_cny_per_1k=Decimal("0.009"), output_cny_per_1k=Decimal("0.072"), min_charge_cny=Decimal("0.02")
    ),
    "gpt-4o": ModelPriceRule(
        "gpt-4o", "tokens", input_cny_per_1k=Decimal("0.018"), output_cny_per_1k=Decimal("0.072"), min_charge_cny=Decimal("0.02")
    ),
    "gpt-4o-mini": ModelPriceRule(
        "gpt-4o-mini", "tokens", input_cny_per_1k=Decimal("0.0011"), output_cny_per_1k=Decimal("0.0044"), min_charge_cny=Decimal("0.01")
    ),
    "claude-sonnet-4-20250514": ModelPriceRule(
        "claude-sonnet-4-20250514", "tokens", input_cny_per_1k=Decimal("0.022"), output_cny_per_1k=Decimal("0.11"), min_charge_cny=Decimal("0.02")
    ),
    # Vision 视频理解（按视频秒计价）
    "mock-vision-v2": ModelPriceRule("mock-vision-v2", "seconds", unit_cny=Decimal("0.01"), min_charge_cny=Decimal("0.05")),
    "qwen-vl-max": ModelPriceRule("qwen-vl-max", "seconds", unit_cny=Decimal("0.015"), min_charge_cny=Decimal("0.05")),
    # Image 关键帧生图（按张计价）
    "mock-image-v2": ModelPriceRule("mock-image-v2", "images", unit_cny=Decimal("0.15"), min_charge_cny=Decimal("0.15")),
    "comfyui-flux-fp8": ModelPriceRule("comfyui-flux-fp8", "images", unit_cny=Decimal("0.00"), is_local_free=True),
    "imagen-3.0-generate-002": ModelPriceRule("imagen-3.0-generate-002", "images", unit_cny=Decimal("0.22"), min_charge_cny=Decimal("0.22")),
    "gemini-2.5-flash-image": ModelPriceRule("gemini-2.5-flash-image", "images", unit_cny=Decimal("0.20"), min_charge_cny=Decimal("0.20")),
    "nano-banana-pro": ModelPriceRule("nano-banana-pro", "images", unit_cny=Decimal("0.22"), min_charge_cny=Decimal("0.22")),
    "gpt-image-1": ModelPriceRule("gpt-image-1", "images", unit_cny=Decimal("0.30"), min_charge_cny=Decimal("0.30")),
    "flux-pro-1.1": ModelPriceRule("flux-pro-1.1", "images", unit_cny=Decimal("0.29"), min_charge_cny=Decimal("0.29")),
    "seedream-5.5": ModelPriceRule("seedream-5.5", "images", unit_cny=Decimal("0.14"), min_charge_cny=Decimal("0.14")),
    "kling-image-4.0": ModelPriceRule("kling-image-4.0", "images", unit_cny=Decimal("0.20"), min_charge_cny=Decimal("0.20")),
    # Video 多路由抽卡（按秒计价）
    "mock-video-v2": ModelPriceRule("mock-video-v2", "seconds", unit_cny=Decimal("0.40"), min_charge_cny=Decimal("0.80")),
    "kling-2.0-draft": ModelPriceRule("kling-2.0-draft", "seconds", unit_cny=Decimal("0.55"), min_charge_cny=Decimal("1.50")),
    "kling-4.5-preview": ModelPriceRule("kling-4.5-preview", "seconds", unit_cny=Decimal("0.42"), min_charge_cny=Decimal("1.68")),
    "seedance-1.0-lite": ModelPriceRule("seedance-1.0-lite", "seconds", unit_cny=Decimal("0.45"), min_charge_cny=Decimal("1.20")),
    "seedance-2.5": ModelPriceRule("seedance-2.5", "seconds", unit_cny=Decimal("0.22"), min_charge_cny=Decimal("1.10")),
    "happy-wan": ModelPriceRule("happy-wan", "seconds", unit_cny=Decimal("0.17"), min_charge_cny=Decimal("0.85")),
    "minimax-h3": ModelPriceRule("minimax-h3", "seconds", unit_cny=Decimal("0.35"), min_charge_cny=Decimal("1.40")),
    "veo-3-fast": ModelPriceRule("veo-3-fast", "seconds", unit_cny=Decimal("1.10"), min_charge_cny=Decimal("3.00")),
    "wan-2.1-4080-local": ModelPriceRule("wan-2.1-4080-local", "seconds", unit_cny=Decimal("0.00"), is_local_free=True),
    # TTS 配音（按 1K 字符计价）
    "mock-tts-v2": ModelPriceRule("mock-tts-v2", "chars", input_cny_per_1k=Decimal("0.20"), min_charge_cny=Decimal("0.05")),
    "cosyvoice2-4080-local": ModelPriceRule("cosyvoice2-4080-local", "chars", input_cny_per_1k=Decimal("0.00"), is_local_free=True),
    "edge-tts-free": ModelPriceRule("edge-tts-free", "chars", input_cny_per_1k=Decimal("0.00"), is_local_free=True),
    "tts-1": ModelPriceRule("tts-1", "chars", input_cny_per_1k=Decimal("0.11"), min_charge_cny=Decimal("0.02")),
    "hailuo-voice-2.8": ModelPriceRule("hailuo-voice-2.8", "chars", input_cny_per_1k=Decimal("0.42"), min_charge_cny=Decimal("0.08")),
    "doubao-tts-3.0": ModelPriceRule("doubao-tts-3.0", "chars", input_cny_per_1k=Decimal("0.18"), min_charge_cny=Decimal("0.04")),
    "eleven_multilingual_v2": ModelPriceRule("eleven_multilingual_v2", "chars", input_cny_per_1k=Decimal("1.45"), min_charge_cny=Decimal("0.10")),
    # SFX / BGM（按秒计价）
    "mock-sfx-v2": ModelPriceRule("mock-sfx-v2", "seconds", unit_cny=Decimal("0.05"), min_charge_cny=Decimal("0.10")),
    "audiocraft-4080-local": ModelPriceRule("audiocraft-4080-local", "seconds", unit_cny=Decimal("0.00"), is_local_free=True),
    "elevenlabs-sfx": ModelPriceRule("elevenlabs-sfx", "seconds", unit_cny=Decimal("0.12"), min_charge_cny=Decimal("0.20")),
    "suno-v4": ModelPriceRule("suno-v4", "seconds", unit_cny=Decimal("0.08"), min_charge_cny=Decimal("0.50")),
    "suno-v6": ModelPriceRule("suno-v6", "seconds", unit_cny=Decimal("0.05"), min_charge_cny=Decimal("0.50")),
}


def _round_cny(val: Decimal) -> float:
    return float(val.quantize(CENT, rounding=ROUND_HALF_UP))


def get_price_rule(model_name: str, *, fallback_unit: str = "call", fallback_unit_cny: float = 0.05) -> ModelPriceRule:
    if model_name in PRICING_CATALOG:
        return PRICING_CATALOG[model_name]
    lowered = model_name.lower()
    for key, rule in PRICING_CATALOG.items():
        if key in lowered:
            return rule
    return ModelPriceRule(
        model_name=model_name,
        unit_name=fallback_unit,
        input_cny_per_1k=Decimal("0.01"),
        output_cny_per_1k=Decimal("0.03"),
        unit_cny=Decimal(str(fallback_unit_cny)),
        min_charge_cny=Decimal("0.01"),
    )


def calculate_token_cost_cny(model_name: str, prompt_tokens: int, completion_tokens: int) -> float:
    rule = get_price_rule(model_name, fallback_unit="tokens")
    if rule.is_local_free:
        return 0.0
    in_cost = (Decimal(max(0, prompt_tokens)) / Decimal("1000")) * rule.input_cny_per_1k
    out_cost = (Decimal(max(0, completion_tokens)) / Decimal("1000")) * rule.output_cny_per_1k
    total = max(rule.min_charge_cny, in_cost + out_cost)
    return _round_cny(total)


def calculate_unit_cost_cny(
    model_name: str,
    units: float,
    *,
    per_1k: bool = False,
    multiplier: float = 1.0,
    fallback_unit: str = "call",
    fallback_unit_cny: float = 0.10,
) -> float:
    rule = get_price_rule(model_name, fallback_unit=fallback_unit, fallback_unit_cny=fallback_unit_cny)
    if rule.is_local_free:
        return 0.0
    qty = Decimal(str(max(0.0, units)))
    mult = Decimal(str(max(0.0, multiplier)))
    if per_1k:
        raw = (qty / Decimal("1000")) * rule.input_cny_per_1k * mult
    else:
        raw = qty * rule.unit_cny * mult
    total = max(rule.min_charge_cny, raw)
    return _round_cny(total)


def estimate_text_tokens(text: str) -> int:
    """中英混合文本的保守 Token 估算（中文约 1 字 ≈ 1.3 token，英文约 4 字符 ≈ 1 token）。"""
    if not text:
        return 1
    ascii_chars = sum(1 for ch in text if ord(ch) < 128)
    non_ascii = len(text) - ascii_chars
    return max(16, int(ascii_chars / 3.8 + non_ascii * 1.35))


STRATEGY_MULTIPLIERS: dict[str, tuple[float, float, str]] = {
    "local_first": (1.00, 1.15, "优先调度本机 RTX 4080（零边际费），云端作为回退"),
    "stable": (1.00, 1.25, "主备多渠道高可用路由，优先高成功率通道"),
    "price": (0.85, 1.05, "低价特惠渠道优先，严控单镜头算力成本"),
    "speed": (1.12, 1.35, "极速低延迟渠道优先，缩短审片等待"),
    "quality": (1.25, 1.50, "最高画质 / 官方满血渠道优先，适合终稿母版"),
}


def estimate_modality_cost_cny(
    *,
    slot: str,
    model_name: str,
    routing_strategy: str = "local_first",
    quantity: int = 1,
    duration_s: float = 5.0,
    resolution: str = "720p",
    text_chars: int = 180,
) -> dict[str, float | bool | str]:
    """为前端单模态悬浮胶囊实时计算单次预估价（estimated_cny）与最高上限价（max_cny）。"""
    rule = get_price_rule(model_name)
    strat_min, strat_max, strat_note = STRATEGY_MULTIPLIERS.get(
        routing_strategy, STRATEGY_MULTIPLIERS["stable"]
    )
    qty = max(1, min(50, int(quantity)))

    if rule.is_local_free:
        return {
            "model_name": model_name,
            "estimated_cny": 0.0,
            "max_cny": 0.0,
            "is_local_free": True,
            "unit_breakdown": f"本地 RTX 4080 零边际算力费 × {qty}",
            "strategy_note": strat_note,
        }

    res_mult = 1.0
    res_lower = resolution.lower()
    if "4k" in res_lower or "2160" in res_lower:
        res_mult = 1.8
    elif "2k" in res_lower or "1080" in res_lower:
        res_mult = 1.35

    if slot == "video":
        base = calculate_unit_cost_cny(model_name, max(1.0, duration_s) * qty, multiplier=res_mult, fallback_unit="seconds")
        breakdown = f"{duration_s:.0f}s × {qty} 镜 · {resolution}"
    elif slot == "image":
        base = calculate_unit_cost_cny(model_name, float(qty), multiplier=res_mult, fallback_unit="images")
        breakdown = f"{qty} 张 · {resolution}"
    elif slot == "tts":
        base = calculate_unit_cost_cny(model_name, float(max(20, text_chars)) * qty, per_1k=True, fallback_unit="chars")
        breakdown = f"约 {max(20, text_chars)} 字 × {qty}"
    elif slot == "music_sfx":
        base = calculate_unit_cost_cny(model_name, max(3.0, duration_s) * qty, fallback_unit="seconds")
        breakdown = f"{duration_s:.0f}s 音轨 × {qty}"
    elif slot == "vision":
        base = calculate_unit_cost_cny(model_name, max(5.0, duration_s) * qty, fallback_unit="seconds")
        breakdown = f"{duration_s:.0f}s 原片拆解"
    else:
        tokens = max(200, int(text_chars * 1.4))
        base = calculate_token_cost_cny(model_name, tokens, tokens * 2) * qty
        breakdown = f"约 {tokens} 输入 / {tokens * 2} 输出 Token"

    est = _round_cny(Decimal(str(base)) * Decimal(str(strat_min)))
    hi = max(est, _round_cny(Decimal(str(base)) * Decimal(str(strat_max))))
    return {
        "model_name": model_name,
        "estimated_cny": est,
        "max_cny": hi,
        "is_local_free": False,
        "unit_breakdown": breakdown,
        "strategy_note": strat_note,
    }
