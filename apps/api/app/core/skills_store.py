from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import Settings, get_settings
from app.core.errors import DomainError


@dataclass
class SkillRecipe:
    id: str
    name: str
    summary: str
    scope: str          # video | image | audio | director | script | compliance
    category: str       # 商业广告 | 专业影视 | 短剧漫剧 | 声音与混音 | 合规门禁
    recommended_model: str
    body_markdown: str
    tags: list[str] = field(default_factory=list)
    builtin: bool = False
    usage_count: int = 0
    created_at: str = ""


BUILTIN_SKILLS: list[SkillRecipe] = [
    SkillRecipe(
        id="skill-commercial-lighting",
        name="商业产品微距光影导演",
        summary="针对高端家电、3C、香水与食品广告，锁定暗调轮廓光、金属拉丝高光与微距焦外散景。",
        scope="video",
        category="商业广告",
        recommended_model="seedance-2.5 / kling-4.5-preview",
        tags=["产品广告", "暗调棚拍", "高定质感"],
        builtin=True,
        usage_count=1280,
        body_markdown=(
            "## 视觉核心约束\n"
            "- **主光比**：1:4 暗调影棚伦勃朗光 + 45° 暖金轮廓 Rim Light，严禁平光发灰。\n"
            "- **材质物理**：明确写出拉丝阳极氧化铝、冷萃液面张力与微米级水雾折射。\n"
            "- **镜头节拍**：单镜 2.5s–4.0s，仅允许单一物理运镜（微距推镜或 90° 缓慢环绕）。\n"
            "- **严禁项**：禁止在 AI 画面内直接生成中文小字或畸形 Logo，品牌角标交由后期矢量叠层。"
        ),
    ),
    SkillRecipe(
        id="skill-ad-law-zero-tolerance",
        name="广告法违禁词与极限词零容忍审查",
        summary="自动拦截国家级、最高级、第一、根治、100%有效等高危违禁表达，并给出合规商业改写方案。",
        scope="compliance",
        category="合规门禁",
        recommended_model="deepseek-chat / gemini-2.5-flash",
        tags=["广告法", "合规拦截", "商业交付"],
        builtin=True,
        usage_count=2140,
        body_markdown=(
            "## 合规红线规则\n"
            "1. **绝对化用语一票否决**：拦截「最」「第一」「顶级」「全网销量冠军」「独家」等词。\n"
            "2. **功效承诺替代**：将绝对功效改写为「实验室条件下实测」「用户口碑推荐」「匠心专研」。\n"
            "3. **版权与肖像核查**：输出前强制核对圣经资产授权状态（`license_status = verified`）。"
        ),
    ),
    SkillRecipe(
        id="skill-3s-golden-hook",
        name="3 秒黄金钩子结构拆解",
        summary="按信息流广告完播率第一性原理，在前 3 秒强行植入视觉奇观、痛点反差或声音爆点。",
        scope="script",
        category="商业广告",
        recommended_model="deepseek-chat / qwen-max",
        tags=["前3秒留存", "短视频钩子", "爆款拆解"],
        builtin=True,
        usage_count=1890,
        body_markdown=(
            "## 前 3 秒结构公式\n"
            "- **0.0s–1.2s（视觉奇观）**：特写冲击镜头 + 瞬态音效（金属咔哒 / 蒸汽喷涌 / 碎冰脆响）。\n"
            "- **1.2s–3.0s（核心价值锚点）**：一句 ≤ 14 字的直白利益点，直击客户决策痛点。\n"
            "- **Audio-Locked**：首句配音必须 ≤ 2.8s，确保 3 秒内完成第一次镜头切换。"
        ),
    ),
    SkillRecipe(
        id="skill-camera-dialect-seedance",
        name="Seedance / 可灵运镜方言配方",
        summary="把中文导演分镜术语翻译为 Seedance 2.5 与可灵 4.5 稳定响应的物理机位与运动锚点描述。",
        scope="video",
        category="专业影视",
        recommended_model="seedance-2.5 / kling-4.5-preview",
        tags=["运镜方言", "物理一致", "抽卡提效"],
        builtin=True,
        usage_count=3420,
        body_markdown=(
            "## 提示词物理结构\n"
            "`[景别与焦段] + [主体材质与精确动作] + [单一明确运镜方向与速度] + [光影与环境气氛] + [稳定性负向约束]`\n\n"
            "- 推镜用 `slow steady dolly-in at 50mm` 替代抽象的「震撼靠近」。\n"
            "- 配合 **3D 导演台白模预演 MP4** 时，在提示词首句加入：`严格参考白模预演视频的机位构图、焦距变化与主体走位节奏`。"
        ),
    ),
    SkillRecipe(
        id="skill-3d-director-lock",
        name="3D 白模预演精准锁镜指南",
        summary="配合 AIVS 浏览器端 3D 导演台，将白模多机位视频转化为可稳定复现构图的视频模型参考指令。",
        scope="director",
        category="专业影视",
        recommended_model="3D Director (Zero-Cost WebGL)",
        tags=["3D导演台", "白模预演", "Animatic-First"],
        builtin=True,
        usage_count=960,
        body_markdown=(
            "## 白模锁镜标准流程\n"
            "1. 在 **3D 导演台** 用素体与几何体确定主体占画幅比例（16:9 / 9:16 安全框）与 0–24h 太阳主光方向。\n"
            "2. 编排 Camera A（全景建立）→ Camera B（中景交互）→ Camera C（特写微距）镜头时间轴。\n"
            "3. 浏览器端 **¥0 免费导出白模 MP4**，送入视频工坊「参考视频/首尾帧」锁死运镜，拒绝盲抽！"
        ),
    ),
    SkillRecipe(
        id="skill-elastic-drama-cuts",
        name="短剧弹性拆镜与首尾状态锁",
        summary="将长对白剧本自动拆解为 2–5 秒原子镜头，并记录每一镜首尾人物朝向、道具持握与视线轴线。",
        scope="script",
        category="短剧漫剧",
        recommended_model="deepseek-chat / gemini-2.5-flash",
        tags=["短剧拆镜", "180度轴线", "连戏锁"],
        builtin=True,
        usage_count=2750,
        body_markdown=(
            "## 连戏与弹性拆镜法则\n"
            "- 单镜严格控制在 `2.0s–5.0s`（符合 Shootability Linter `SL-001`）。\n"
            "- 严格遵守 **180° 轴线定律**：双人正反打时锁定左右画面位置与视线方向。\n"
            "- 为每个镜头附加 `start_state` 与 `end_state`，防止换镜后服装/道具凭空消失。"
        ),
    ),
    SkillRecipe(
        id="skill-lufs14-voice-mix",
        name="商业母版 -14 LUFS 声画闪避规范",
        summary="定义商业片人声配音、环境 SFX 与 BGM 三轨混音电平、侧链闪避与词级字幕对齐红线。",
        scope="audio",
        category="声音与混音",
        recommended_model="hailuo-voice-2.8 / doubao-tts-3.0",
        tags=["Audio-Locked", "-14 LUFS", "侧链闪避"],
        builtin=True,
        usage_count=1120,
        body_markdown=(
            "## 三轨响度工业标准\n"
            "- **综合响度**：成片严格归一化至 `-14.0 LUFS ± 1.0 dB`，真峰值 `≤ -1.0 dBTP`。\n"
            "- **侧链闪避**：人声轨道激活时，BGM 自动压低 `-10 dB ~ -12 dB`，攻/释时间 `40ms / 280ms`。\n"
            "- **口播节奏**：商业广告推荐语速 `4.2 ~ 4.8 字/秒`，留出 0.25s 呼吸气口。"
        ),
    ),
    SkillRecipe(
        id="skill-ecommerce-hero-pack",
        name="高转化商品套图与三视图锚点",
        summary="锁定产品正面、45° 侧仰与细节微距三视图，保证后续所有视频抽卡中商品外观 100% 一致。",
        scope="image",
        category="商业广告",
        recommended_model="comfyui-flux-fp8 / seedream-5.5",
        tags=["Asset-First", "商品圣经", "三视图"],
        builtin=True,
        usage_count=1540,
        body_markdown=(
            "## 商品圣经锁死要点\n"
            "1. 优先用本机 **RTX 4080 ComfyUI Flux FP8（¥0/张）** 或 Seedream 5.5 锁定产品标准三视图。\n"
            "2. 固定色温 `3800K–4500K`、统一暗黑无影棚背景，登记进入 **圣经资产库（Asset Bible）**。\n"
            "3. 禁止在未锁圣经资产前进入批量分镜渲染。"
        ),
    ),
]


class SkillStore:
    """本地可热插拔 Skill 配方库（内置 8 套商业高定官方 Skill + 自定义 Skill 原子 JSON 持久化）。"""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._lock = threading.RLock()
        self._custom_skills: dict[str, SkillRecipe] = {}
        self._load()

    @property
    def storage_path(self) -> Path:
        return self._settings.skills_config_path

    def _load(self) -> None:
        path = self.storage_path
        if not path.exists():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return
        items = raw.get("skills", []) if isinstance(raw, dict) else []
        if not isinstance(items, list):
            return
        for item in items:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            self._custom_skills[str(item["id"])] = SkillRecipe(
                id=str(item["id"]),
                name=str(item.get("name") or "未命名 Skill"),
                summary=str(item.get("summary") or ""),
                scope=str(item.get("scope") or "video"),
                category=str(item.get("category") or "商业广告"),
                recommended_model=str(item.get("recommended_model") or "deepseek-chat"),
                body_markdown=str(item.get("body_markdown") or ""),
                tags=[str(t) for t in item.get("tags", []) if str(t).strip()],
                builtin=False,
                usage_count=int(item.get("usage_count") or 0),
                created_at=str(item.get("created_at") or ""),
            )

    def _save(self) -> None:
        self._settings.ensure_storage_layout()
        path = self.storage_path
        tmp = path.with_suffix(".json.tmp")
        payload = {
            "version": 1,
            "skills": [asdict(s) for s in self._custom_skills.values()],
        }
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def list_skills(
        self,
        *,
        scope: str | None = None,
        category: str | None = None,
        q: str | None = None,
    ) -> list[dict[str, Any]]:
        with self._lock:
            combined = list(self._custom_skills.values()) + list(BUILTIN_SKILLS)

        keyword = (q or "").strip().lower()
        results: list[dict[str, Any]] = []
        for s in combined:
            if scope and scope != "all" and s.scope != scope:
                continue
            if category and category != "all" and s.category != category:
                continue
            if keyword:
                hay = f"{s.name} {s.summary} {s.body_markdown} {' '.join(s.tags)}".lower()
                if keyword not in hay:
                    continue
            results.append(asdict(s))
        return results

    def create_skill(
        self,
        *,
        name: str,
        summary: str,
        scope: str,
        category: str,
        recommended_model: str,
        body_markdown: str,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            sid = f"skill-custom-{uuid.uuid4().hex[:8]}"
            recipe = SkillRecipe(
                id=sid,
                name=name.strip(),
                summary=summary.strip(),
                scope=scope.strip(),
                category=category.strip(),
                recommended_model=recommended_model.strip() or "deepseek-chat",
                body_markdown=body_markdown.strip(),
                tags=[t.strip() for t in (tags or []) if t.strip()][:8],
                builtin=False,
                usage_count=1,
                created_at=datetime.now(timezone.utc).isoformat(),
            )
            self._custom_skills[sid] = recipe
            self._save()
            return asdict(recipe)

    def delete_skill(self, skill_id: str) -> dict[str, Any]:
        with self._lock:
            if any(b.id == skill_id for b in BUILTIN_SKILLS):
                raise DomainError(
                    code="BUILTIN_SKILL_PROTECTED",
                    message="官方内置商业 Skill 受保护，不可删除（可新建自定义配方覆盖）。",
                    status_code=403,
                    detail={"skill_id": skill_id},
                )
            removed = self._custom_skills.pop(skill_id, None)
            if removed is None:
                raise DomainError(
                    code="SKILL_NOT_FOUND",
                    message=f"未找到指定 Skill：{skill_id}",
                    status_code=404,
                    detail={"skill_id": skill_id},
                )
            self._save()
            return {"deleted": True, "id": skill_id}
