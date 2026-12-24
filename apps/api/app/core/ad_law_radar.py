from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field


AdLawCategory = Literal[
    "extreme_superlative",
    "medical_efficacy",
    "absolute_guarantee",
    "authority_misuse",
    "false_scarcity",
    "exaggerated_ratio",
]


class AdLawWarning(BaseModel):
    """《中华人民共和国广告法》合规扫描命中条目（对应规则 SL-008）。"""

    rule_code: str = "SL-008"
    severity: Literal["ERROR", "WARN"] = "ERROR"
    category: AdLawCategory
    category_label: str
    matched_text: str
    start_offset: int = Field(..., ge=0)
    end_offset: int = Field(..., ge=0)
    context_snippet: str
    reason: str
    suggested_replacement: str


class AdLawSanitizeResult(BaseModel):
    original_text: str
    sanitized_text: str
    replaced_count: int
    warnings_before: list[AdLawWarning] = Field(default_factory=list)
    warnings_after: list[AdLawWarning] = Field(default_factory=list)


@dataclass(frozen=True)
class _RulePattern:
    pattern: re.Pattern[str]
    category: AdLawCategory
    category_label: str
    severity: Literal["ERROR", "WARN"]
    reason: str
    replacement: str


_AD_LAW_RULES: tuple[_RulePattern, ...] = (
    # 1. 绝对化百分比/数值正则（优先匹配长串，避免被短词截断）
    _RulePattern(
        pattern=re.compile(r"100%\s*(?:根治|治愈|彻底治愈|见效|有效|安全|无副作用|回本|满意)"),
        category="exaggerated_ratio",
        category_label="绝对化数值承诺",
        severity="ERROR",
        reason="《广告法》禁止对功效、安全性或收益作出 100% 绝对化保证",
        replacement="实测表现稳定可靠",
    ),
    _RulePattern(
        pattern=re.compile(r"(?:百分百|百分之百)\s*(?:有效|根治|治愈|见效|安全|满意|正品)"),
        category="exaggerated_ratio",
        category_label="绝对化数值承诺",
        severity="ERROR",
        reason="《广告法》禁止使用百分百/百分之百绝对化功效承诺",
        replacement="严苛质检与口碑验证",
    ),
    # 2. 极限绝对化用语（《广告法》第九条）
    _RulePattern(
        pattern=re.compile(r"全网第一|全城第一|全市第一|全省第一|全区第一|本地第一|全网销量第一|销量第一|行业第一|世界第一|全球第一|全国第一|第一品牌|NO\.?\s*1", re.IGNORECASE),
        category="extreme_superlative",
        category_label="极限绝对化用语",
        severity="ERROR",
        reason="《广告法》第九条明确禁止使用“第一/NO.1”等无法佐证排他性的绝对化用语",
        replacement="品牌人气热销口碑之选",
    ),
    _RulePattern(
        pattern=re.compile(r"国家级|最高级|最佳|最优|最强|最顶级|最先进|最便宜|最好用|独一无二|史无前例|绝无仅有|万能|顶级旗舰"),
        category="extreme_superlative",
        category_label="极限绝对化用语",
        severity="ERROR",
        reason="《广告法》第九条禁止使用“国家级/最高级/最佳/独一无二”等绝对化宣传词",
        replacement="高标准匠心优选",
    ),
    _RulePattern(
        pattern=re.compile(r"极致|顶级|王牌|领袖品牌|世界领先|全球领先|行业领先"),
        category="extreme_superlative",
        category_label="绝对化/高风险夸大词",
        severity="WARN",
        reason="抖音/小红书审核对“极致/顶级/领先”易触发限流或要求提供第三方权威检测报告",
        replacement="高阶质感标杆",
    ),
    # 3. 医疗功效与根治违禁宣称（《广告法》第十七条）
    _RulePattern(
        pattern=re.compile(r"彻底根治|根治|包治百病|药到病除|彻底治愈|永不复发|替代药物|防癌抗癌|延年益寿|零副作用|无任何副作用"),
        category="medical_efficacy",
        category_label="违规医疗功效宣称",
        severity="ERROR",
        reason="《广告法》第十七条严禁非医疗器械/药品广告使用“根治/治愈/药到病除/永不复发”等医疗用语",
        replacement="日常舒缓养护体验",
    ),
    # 4. 绝对效果与金融收益承诺
    _RulePattern(
        pattern=re.compile(r"绝对有效|绝对安全|立竿见影|一抹即消|三天见效|七天换肤|稳赚不赔|保证回本|零风险|保本保息|躺赚"),
        category="absolute_guarantee",
        category_label="绝对效果/收益保证",
        severity="ERROR",
        reason="《广告法》禁止对产品效果或投资收益作出绝对化、无条件承诺",
        replacement="口碑实测表现出色",
    ),
    # 5. 权威/官方违规背书
    _RulePattern(
        pattern=re.compile(r"国家认证|国务院推荐|央视推荐|国家免检|特供|专供|驰名商标|权威专家认证"),
        category="authority_misuse",
        category_label="违规权威/官方背书",
        severity="ERROR",
        reason="《广告法》严禁借国家机关名义、“特供/专供”或违规使用“驰名商标”进行商业宣传",
        replacement="符合严苛品控标准",
    ),
    # 6. 虚假稀缺与诱导话术
    _RulePattern(
        pattern=re.compile(r"错过永无|假一赔命|永久免费|全网最低价|史上最低价|随时涨价"),
        category="false_scarcity",
        category_label="虚假稀缺/违规低价诱导",
        severity="WARN",
        reason="平台投流规范禁止无法核验的“全网最低价/史上最低价”等绝对价格宣传",
        replacement="限时礼遇优选价",
    ),
)


def scan_ad_law(text: str) -> list[AdLawWarning]:
    """扫描文案/脚本/字幕中的《广告法》红线词，按原文偏移排序并去重重叠区间。"""
    if not text or not text.strip():
        return []

    raw_hits: list[AdLawWarning] = []
    occupied: list[tuple[int, int]] = []

    for rule in _AD_LAW_RULES:
        for match in rule.pattern.finditer(text):
            start, end = match.span()
            if any(not (end <= s or start >= e) for s, e in occupied):
                continue
            occupied.append((start, end))
            ctx_left = max(0, start - 14)
            ctx_right = min(len(text), end + 14)
            snippet = text[ctx_left:ctx_right].replace("\n", " ")
            raw_hits.append(
                AdLawWarning(
                    rule_code="SL-008",
                    severity=rule.severity,
                    category=rule.category,
                    category_label=rule.category_label,
                    matched_text=match.group(0),
                    start_offset=start,
                    end_offset=end,
                    context_snippet=snippet,
                    reason=rule.reason,
                    suggested_replacement=rule.replacement,
                )
            )

    raw_hits.sort(key=lambda w: w.start_offset)
    return raw_hits


def auto_sanitize_ad_law_text(text: str) -> AdLawSanitizeResult:
    """将命中的所有《广告法》红线词替换为合规商业替代词，并返回清洗前后对比。"""
    before = scan_ad_law(text)
    if not before:
        return AdLawSanitizeResult(
            original_text=text,
            sanitized_text=text,
            replaced_count=0,
            warnings_before=[],
            warnings_after=[],
        )

    # 从后往前替换，避免偏移失效
    chars = list(text)
    for hit in sorted(before, key=lambda w: w.start_offset, reverse=True):
        chars[hit.start_offset : hit.end_offset] = list(hit.suggested_replacement)
    sanitized = "".join(chars)
    after = scan_ad_law(sanitized)
    return AdLawSanitizeResult(
        original_text=text,
        sanitized_text=sanitized,
        replaced_count=len(before),
        warnings_before=before,
        warnings_after=after,
    )
