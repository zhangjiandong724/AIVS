from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Literal
from uuid import uuid4

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.ad_law_radar import auto_sanitize_ad_law_text, scan_ad_law
from app.core.animatic_renderer import run_animatic_render_pipeline
from app.core.audio_aligner import execute_audio_lock_pipeline
from app.core.config import Settings
from app.core.creative_experts import _load_project_bible_map
from app.core.database import DatabaseManager
from app.core.errors import ConflictError, NotFoundError
from app.core.media_probe import probe_media_file
from app.core.shootability_linter import (
    ShotSpecInput,
    auto_fix_shots,
    compile_model_dialect_prompts,
    run_shootability_linter,
)
from app.core.web_researcher import ResearchDossier, run_topic_research
from app.models.domain import BibleAsset, MediaFile, PlanVersion, Project, Shot, utc_now_iso
from app.providers.billing import BillableProviderGateway

AutopilotStageId = Literal[
    "stage1_research",
    "stage2_script",
    "stage3_bible",
    "stage4_storyboard",
    "stage5_animatic",
]

ALL_AUTOPILOT_STAGES: tuple[AutopilotStageId, ...] = (
    "stage1_research",
    "stage2_script",
    "stage3_bible",
    "stage4_storyboard",
    "stage5_animatic",
)

STAGE_META: dict[AutopilotStageId, dict[str, str]] = {
    "stage1_research": {"title": "01 · 联网搜资料与考据", "desc": "检索权威史实/行业资料，锁定服化道与视觉红线"},
    "stage2_script": {"title": "02 · 完整提示词与剧本扩写", "desc": "将一句话扩写为电影总纲、3幕冲突与全篇台词剧本"},
    "stage3_bible": {"title": "03 · 自动建圣经与定妆图", "desc": "自动入库角色/场景/道具圣经并生成跨镜锁脸锚定图"},
    "stage4_storyboard": {"title": "04 · 完整分镜与四模型 Prompt", "desc": "拆分 2–5s 原子镜头，为每镜编译生图+视频完整提示词"},
    "stage5_animatic": {"title": "05 · 配音对齐与动态预演", "desc": "真人配音毫秒定长并合成带声预演片（停在付费门禁）"},
}

ProgressCallback = Callable[[int, str, dict[str, Any] | None], None]
CancelCheckCallback = Callable[[], None]


class AutopilotStageState(BaseModel):
    stage_id: AutopilotStageId
    title: str
    desc: str
    status: Literal["pending", "running", "completed", "failed"] = "pending"
    summary: str = ""
    cost_cny: float = 0.0
    updated_at: str | None = None


class AutopilotScriptPackage(BaseModel):
    episode_title: str = Field(..., min_length=2, max_length=120)
    logline: str = Field(..., min_length=6, max_length=320)
    master_director_prompt: str = Field(..., min_length=15, max_length=900)
    three_act_beats: list[str] = Field(..., min_length=3, max_length=5)
    script_text: str = Field(..., min_length=20, max_length=12000)
    plan_version_id: str | None = None
    version_no: int = 0
    ad_law_sanitized_count: int = 0
    provider: str = ""
    model_name: str = ""


class AutopilotBibleAssetSummary(BaseModel):
    bible_asset_id: str
    asset_type: str
    name: str
    canonical_prompt: str
    locked: bool
    anchor_media_id: str | None = None
    anchor_stream_url: str | None = None
    ocr_required_texts: list[str] = Field(default_factory=list)


class AutopilotShotCard(BaseModel):
    shot_id: str
    order_index: int
    beat_label: str
    duration_ms: int
    shot_size: str
    camera_motion: str
    visual_desc: str
    narration_text: str
    image_prompt: str
    video_prompt: str
    bound_bible_names: list[str] = Field(default_factory=list)
    keyframe_media_id: str | None = None
    keyframe_stream_url: str | None = None


class AutopilotAnimaticSummary(BaseModel):
    render_id: str
    video_media_id: str
    video_stream_url: str
    video_duration_ms: int
    audio_stream_url: str | None = None
    audio_duration_ms: int | None = None
    sync_delta_ms: int = 0
    shot_count: int = 0
    has_audio: bool = True
    rendered_at: str = Field(default_factory=utc_now_iso)


class AutopilotStateRecord(BaseModel):
    project_id: str
    project_title: str
    blueprint_type: str
    seed_prompt: str
    last_job_id: str | None = None
    awaiting_human_gate: bool = False
    animatic_locked: bool = False
    total_cost_cny: float = 0.0
    stages: list[AutopilotStageState] = Field(default_factory=list)
    dossier: ResearchDossier | None = None
    script_package: AutopilotScriptPackage | None = None
    bible_assets: list[AutopilotBibleAssetSummary] = Field(default_factory=list)
    storyboard_shots: list[AutopilotShotCard] = Field(default_factory=list)
    animatic: AutopilotAnimaticSummary | None = None
    updated_at: str = Field(default_factory=utc_now_iso)


def _autopilot_file(settings: Settings, project_id: str) -> Path:
    d = settings.resolved_storage_dir / "autopilot"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{project_id}.json"


def _default_stages() -> list[AutopilotStageState]:
    return [
        AutopilotStageState(
            stage_id=sid,
            title=STAGE_META[sid]["title"],
            desc=STAGE_META[sid]["desc"],
            status="pending",
        )
        for sid in ALL_AUTOPILOT_STAGES
    ]


def load_autopilot_state(db: Session, settings: Settings, project: Project) -> AutopilotStateRecord:
    p = _autopilot_file(settings, project.id)
    if p.is_file():
        try:
            rec = AutopilotStateRecord.model_validate_json(p.read_text(encoding="utf-8"))
            rec.project_title = project.title
            rec.animatic_locked = bool(project.animatic_locked)
            if not rec.stages or len(rec.stages) != len(ALL_AUTOPILOT_STAGES):
                rec.stages = _default_stages()
            return rec
        except Exception:
            pass
    return AutopilotStateRecord(
        project_id=project.id,
        project_title=project.title,
        blueprint_type=project.blueprint_type,
        seed_prompt=project.brief_text or project.title,
        animatic_locked=bool(project.animatic_locked),
        stages=_default_stages(),
    )


def save_autopilot_state(settings: Settings, rec: AutopilotStateRecord) -> None:
    rec.updated_at = utc_now_iso()
    rec.total_cost_cny = round(sum(float(s.cost_cny) for s in rec.stages), 4)
    p = _autopilot_file(settings, rec.project_id)
    p.write_text(rec.model_dump_json(indent=2), encoding="utf-8")


def _set_stage_state(
    rec: AutopilotStateRecord,
    stage_id: AutopilotStageId,
    *,
    status: Literal["pending", "running", "completed", "failed"],
    summary: str = "",
    cost_cny: float | None = None,
) -> None:
    for st in rec.stages:
        if st.stage_id == stage_id:
            st.status = status
            if summary:
                st.summary = summary
            if cost_cny is not None:
                st.cost_cny = round(float(cost_cny), 4)
            st.updated_at = utc_now_iso()
            break


# ============================================================================
# Stage 2：完整导演提示词与剧本扩写
# ============================================================================
class _ScriptLLMOut(BaseModel):
    episode_title: str = Field(..., min_length=2, max_length=100)
    logline: str = Field(..., min_length=8, max_length=300)
    master_director_prompt: str = Field(..., min_length=20, max_length=800)
    three_act_beats: list[str] = Field(..., min_length=3, max_length=4)
    script_text: str = Field(..., min_length=40, max_length=8000)


async def _run_stage2_script(
    db: Session,
    *,
    project: Project,
    gateway: BillableProviderGateway,
    seed_prompt: str,
    dossier: ResearchDossier,
) -> tuple[AutopilotScriptPackage, float]:
    target_sec = max(15, min(180, int(round((project.target_duration_ms or 30_000) / 1000.0))))
    target_chars = max(55, min(420, int(target_sec * 3.8)))
    llm_adapter = gateway.registry.get_llm()
    cost = 0.0

    if llm_adapter.is_mock:
        is_qin = any(k in f"{project.title} {seed_prompt}" for k in ("始皇", "嬴政", "秦朝", "秦王", "咸阳", "大秦"))
        if is_qin:
            ep_title = f"《{project.title} · 玄黑铁血登基路》"
            logline = "从邯郸质子到横扫六合：九年隐忍一朝拔剑，嬴政以玄黑大秦铁骑开启千古一统。"
            master_prompt = (
                f"{dossier.master_style_prompt} "
                "Master Narrative Tone: solemn, intense, epic historical drama. "
                "Keep Ying Zheng facial identity and black bronze-gold imperial armor 100% consistent across every shot."
            )
            acts = [
                "第一幕（0-7s · 质子归秦与隐忍觉醒）：暴雨咸阳阶下，青年嬴政冷眼抬头，拔剑破局。",
                "第二幕（7-20s · 蕲年宫亲政与铁骑灭六国）：青铜虎符定兵权，玄黑秦军黑甲铁骑横扫六合。",
                "第三幕（20-30s · 称帝一统与史诗落版）：十二旒冕冠加身，登咸阳大殿俯瞰山河，书同文车同轨。",
            ]
            raw_script = (
                "暴雨夜，咸阳宫阶下，少年嬴政缓缓抬头。十三岁登基，九年隐忍，今夜起，大秦只听一人的剑。\n"
                "蕲年宫火光冲天，青铜长剑出鞘，错金虎符高举，他雷霆亲政，执掌万里山河兵权。\n"
                "玄黑铁甲卷起漫天烽烟，六国战旗接连倒下，十年征伐，终结五百年乱世纷争。\n"
                "十二旒冕冠珠帘轻晃，他身着玄黑龙纹帝服步上高台，俯瞰灯火万里。\n"
                "书同文，车同轨，统一度量衡。从此华夏一统，朕为始皇帝！"
            )
        else:
            ep_title = f"《{project.title} · 电影级故事短剧》"
            logline = dossier.core_premise[:220]
            master_prompt = dossier.master_style_prompt
            acts = [
                f"第一幕（前3秒强钩子）：{dossier.dramatic_hooks[0]}",
                f"第二幕（核心冲突升级）：围绕「{seed_prompt}」展开密集视觉反转与情绪递进。",
                f"第三幕（高潮定格收尾）：金句落版强化「{project.title}」核心记忆锚点。",
            ]
            fact_lines = [f"{tf.phase}：{tf.fact}" for tf in dossier.timeline_facts[:4]]
            raw_script = "\n".join(fact_lines) + f"\n这就是{project.title}，一段值得铭记的传奇篇章。"
    else:
        timeline_txt = "\n".join(f"- {t.phase}: {t.fact}（戏剧点：{t.dramatic_value}）" for t in dossier.timeline_facts)
        rules_txt = "\n".join(f"- {r}" for r in dossier.visual_authenticity_rules)
        forbid_txt = "\n".join(f"- {f}" for f in dossier.forbidden_anachronisms)
        prompt = (
            f"你是顶级爆款历史/商业短剧总编剧兼导演。请基于以下权威考据白皮书，把用户的一句话提示词扩写成可直接开拍的完整导演总纲与口播/台词剧本。\n"
            f"- 项目：{project.title} | 蓝图：{project.blueprint_type} | 时长：{target_sec}秒（总口播字数严格控制在 {target_chars - 15}~{target_chars + 25} 字，确保配音刚好贴合 {target_sec} 秒！）\n"
            f"- 用户原始一句话：{seed_prompt}\n"
            f"- 核心前提：{dossier.core_premise}\n"
            f"【史实/叙事时间线】\n{timeline_txt}\n"
            f"【服化道与视觉考据红线】\n{rules_txt}\n"
            f"【严禁穿帮项】\n{forbid_txt}\n\n"
            "【要求】\n"
            "1. script_text 直接写纯净可朗读的电影感旁白与台词（每句换行，不写括号舞台说明，严禁出现《广告法》极限词如『第一/最好/唯一/顶级/国家级』，历史称谓可用『千古一帝/始皇帝/华夏一统』）；\n"
            "2. master_director_prompt 用英文写出全片统一的电影视觉总提示词（含时代色彩、服化道质感、光影镜头规格）；\n"
            "3. three_act_beats 列出清晰的 3 幕剧情起承转合。"
        )
        parsed, ledgers = await gateway.invoke_llm_structured(
            db,
            project_id=project.id,
            stage="SCRIPT_APPROVED",
            prompt=prompt,
            response_schema=_ScriptLLMOut,
            system_prompt="你是兼具爆款短剧节奏与电影史诗质感的金牌总编剧，严格输出合法 JSON。",
            model_tier="pro",
        )
        cost = round(sum(float(r.amount_cny) for r in ledgers), 4)
        ep_title = parsed.episode_title
        logline = parsed.logline
        master_prompt = parsed.master_director_prompt
        acts = parsed.three_act_beats
        raw_script = parsed.script_text

    # 自动广告法合规安全清洗，避免后续配音锁稿被 409 拦下
    san_res = auto_sanitize_ad_law_text(raw_script)
    cleaned_script = san_res.sanitized_text
    replaced_cnt = san_res.replaced_count
    ad_warnings = san_res.warnings_after

    max_ver = (
        db.execute(select(func.coalesce(func.max(PlanVersion.version_no), 0)).where(PlanVersion.project_id == project.id))
        .scalar_one()
    )
    direction_payload = [
        {
            "direction_index": 0,
            "style_tag": "AIVS 3.1 全自动总控剧本",
            "title": ep_title,
            "hook_3s": acts[0] if acts else logline,
            "narrative_arc": " → ".join(acts),
            "visual_tone": master_prompt[:120],
            "cta_line": project.title,
        }
    ]
    pv = PlanVersion(
        project_id=project.id,
        version_no=int(max_ver) + 1,
        direction_index=0,
        directions_json=json.dumps(direction_payload, ensure_ascii=False),
        script_text=cleaned_script,
        ad_law_warnings_json=json.dumps([w.model_dump() for w in ad_warnings], ensure_ascii=False),
        created_by=f"autopilot_v31 ({llm_adapter.provider_name}/{llm_adapter.model_name})",
        created_at=utc_now_iso(),
    )
    db.add(pv)
    db.flush()

    # 将扩写后的完整世界观简报回写项目（保留用户原始一句话在最前）
    if seed_prompt.strip() not in (project.brief_text or ""):
        project.brief_text = f"{seed_prompt.strip()}\n\n【AI 考据扩写总纲】{logline}"
    elif len((project.brief_text or "").strip()) < 60:
        project.brief_text = f"{seed_prompt.strip()}\n\n【AI 考据扩写总纲】{logline}\n【视觉考据红线】" + "；".join(
            dossier.visual_authenticity_rules[:2]
        )
    project.active_plan_version_id = pv.id
    project.updated_at = utc_now_iso()
    db.add(project)
    db.commit()

    pkg = AutopilotScriptPackage(
        episode_title=ep_title,
        logline=logline,
        master_director_prompt=master_prompt,
        three_act_beats=acts,
        script_text=cleaned_script,
        plan_version_id=pv.id,
        version_no=pv.version_no,
        ad_law_sanitized_count=replaced_cnt,
        provider=llm_adapter.provider_name,
        model_name=llm_adapter.model_name,
    )
    return pkg, cost


# ============================================================================
# Stage 3：自动孵化角色/场景/道具圣经（Asset-First）并生成定妆锚图
# ============================================================================
async def _run_stage3_bible(
    db: Session,
    *,
    project: Project,
    gateway: BillableProviderGateway,
    settings: Settings,
    dossier: ResearchDossier,
    auto_lock_bible: bool = True,
    generate_bible_images: bool = True,
) -> tuple[list[AutopilotBibleAssetSummary], float]:
    existing_rows = (
        db.execute(select(BibleAsset).where(BibleAsset.project_id == project.id)).scalars().all()
    )
    existing_by_name = {a.name.strip(): a for a in existing_rows}

    out_dir = (settings.resolved_storage_dir / "renders" / "autopilot_bible" / project.id).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    valid_types = {"character", "product", "scene", "voice", "style_lut", "brand_kit"}

    summaries: list[AutopilotBibleAssetSummary] = []
    total_cost = 0.0

    for idx, ent in enumerate(dossier.key_entities[:5]):
        a_type = ent.asset_type if ent.asset_type in valid_types else "character"
        row = existing_by_name.get(ent.name.strip())
        anchor_media_id: str | None = None

        if row is not None:
            try:
                old_anchors = json.loads(row.anchor_media_ids_json or "[]")
                if isinstance(old_anchors, list) and old_anchors:
                    anchor_media_id = str(old_anchors[0])
            except Exception:
                anchor_media_id = None

        if generate_bible_images and not anchor_media_id:
            try:
                art, ledgers = await gateway.invoke_image_generate(
                    db,
                    project_id=project.id,
                    stage="BIBLE_LOCKED",
                    prompt=f"{ent.visual_anchor_prompt}. {dossier.master_style_prompt}",
                    width=720,
                    height=1280 if project.aspect_ratio == "9:16" else 720,
                    output_dir=out_dir,
                )
                total_cost += sum(float(r.amount_cny) for r in ledgers)
                probe = probe_media_file(art.local_path, "image", settings)
                mf = MediaFile(
                    sha256=art.sha256,
                    original_name=f"bible_{idx + 1:02d}_{ent.name[:16]}.png",
                    storage_mode="generated",
                    abs_path=str(art.local_path.resolve()),
                    mime_type=art.mime_type or "image/png",
                    size_bytes=art.size_bytes,
                    width=probe.width or art.width,
                    height=probe.height or art.height,
                    license_status="owned",
                    license_holder="AIVS 3.1 全自动定妆圣经",
                    metadata_json=json.dumps(
                        {"visual_source": "autopilot_bible_anchor", "entity_name": ent.name},
                        ensure_ascii=False,
                    ),
                    created_at=utc_now_iso(),
                )
                db.add(mf)
                db.flush()
                anchor_media_id = mf.id
            except Exception:
                anchor_media_id = None

        if row is None:
            row = BibleAsset(
                project_id=project.id,
                asset_type=a_type,
                name=ent.name.strip(),
                canonical_prompt=ent.visual_anchor_prompt.strip(),
                anchor_media_ids_json=json.dumps([anchor_media_id] if anchor_media_id else [], ensure_ascii=False),
                ocr_required_texts_json=json.dumps(ent.ocr_required_texts, ensure_ascii=False),
                locked=1 if auto_lock_bible else 0,
                created_at=utc_now_iso(),
            )
            db.add(row)
            db.flush()
        else:
            row.canonical_prompt = ent.visual_anchor_prompt.strip()
            if anchor_media_id:
                row.anchor_media_ids_json = json.dumps([anchor_media_id], ensure_ascii=False)
            if auto_lock_bible:
                row.locked = 1
            db.add(row)
            db.flush()

        summaries.append(
            AutopilotBibleAssetSummary(
                bible_asset_id=row.id,
                asset_type=row.asset_type,
                name=row.name,
                canonical_prompt=row.canonical_prompt,
                locked=bool(row.locked),
                anchor_media_id=anchor_media_id,
                anchor_stream_url=f"/api/v1/media/{anchor_media_id}/stream" if anchor_media_id else None,
                ocr_required_texts=ent.ocr_required_texts,
            )
        )

    if auto_lock_bible and project.stage == "INTAKE":
        project.stage = "BIBLE_LOCKED"
        project.updated_at = utc_now_iso()
        db.add(project)
    db.commit()
    return summaries, round(total_cost, 4)


# ============================================================================
# Stage 4：完整分镜表 + 四模型原生完整提示词编译
# ============================================================================
class _AutopilotShotLLM(BaseModel):
    beat_label: str = Field(..., min_length=1, max_length=60)
    duration_ms: int = Field(..., ge=2000, le=5000)
    shot_size: str = Field(default="近景", max_length=24)
    camera_motion: str = Field(default="缓慢推进", max_length=32)
    visual_desc: str = Field(..., min_length=10, max_length=500)
    narration_text: str = Field(default="", max_length=200)
    image_prompt_en: str = Field(..., min_length=15, max_length=700)
    video_prompt_en: str = Field(..., min_length=15, max_length=700)
    referenced_entity_names: list[str] = Field(default_factory=list, max_length=3)


class _AutopilotStoryboardLLM(BaseModel):
    shots: list[_AutopilotShotLLM] = Field(..., min_length=4, max_length=24)


async def _run_stage4_storyboard(
    db: Session,
    *,
    project: Project,
    gateway: BillableProviderGateway,
    dossier: ResearchDossier,
    script_pkg: AutopilotScriptPackage,
    bible_summaries: list[AutopilotBibleAssetSummary],
) -> tuple[list[AutopilotShotCard], float]:
    pv = db.get(PlanVersion, script_pkg.plan_version_id or project.active_plan_version_id or "")
    if not pv:
        raise ConflictError("尚未生成剧本版本，请先执行 Stage 2。")

    target_dur_ms = int(project.target_duration_ms or 30_000)
    est_shots = max(6, min(18, int(round(target_dur_ms / 3400.0))))
    llm_adapter = gateway.registry.get_llm()
    cost = 0.0

    bible_map = _load_project_bible_map(db, project)
    bible_by_name = {b.name: b for b in bible_summaries}

    if llm_adapter.is_mock:
        sentences = [ln.strip() for ln in script_pkg.script_text.splitlines() if ln.strip()]
        # 按目标镜数把台词均匀切分成电影感原子镜头
        raw_shots: list[_AutopilotShotLLM] = []
        motions = ["低机位仰拍微推", "环绕运镜", "推近特写", "水平横摇", "缓拉全景", "升格慢动作"]
        sizes = ["近景特写", "中景", "微距特写", "宏大全景", "中近景", "史诗远景"]
        avg_dur = max(2400, min(4600, int(round(target_dur_ms / est_shots))))
        for i in range(est_shots):
            line = sentences[i % len(sentences)] if sentences else script_pkg.logline
            ent = bible_summaries[i % len(bible_summaries)] if bible_summaries else None
            motion = motions[i % len(motions)]
            size = sizes[i % len(sizes)]
            dur = avg_dur if i < est_shots - 1 else max(2400, min(4800, target_dur_ms - avg_dur * (est_shots - 1)))
            ent_name = ent.name if ent else project.title
            ent_prompt = ent.canonical_prompt if ent else dossier.master_style_prompt
            beat = f"第 {i + 1} 镜 · {'开场强钩子' if i == 0 else ('史诗终章定格' if i == est_shots - 1 else ent_name[:10])}"
            img_p = (
                f"{ent_prompt} Shot composition: {size}, focal point matching '{line}'. "
                f"{script_pkg.master_director_prompt} Ultra-sharp 8K cinema still, strictly no anachronisms."
            )
            vid_p = (
                f"[{motion}, {dur / 1000:.1f}s, {project.aspect_ratio}] Starting strictly from anchored keyframe of {ent_name}. "
                f"Subtle realistic motion: billowing robes, flickering torch embers, resolute eye micro-expression, "
                f"smooth {motion} camera trajectory, cinematic 24fps film grain, zero face morphing."
            )
            raw_shots.append(
                _AutopilotShotLLM(
                    beat_label=beat,
                    duration_ms=dur,
                    shot_size=size,
                    camera_motion=motion,
                    visual_desc=f"{size}展现「{ent_name}」，采用{motion}，呼应台词「{line[:36]}」，严格遵守秦代/题材视觉考据光影。",
                    narration_text=line if i < len(sentences) else "",
                    image_prompt_en=img_p[:690],
                    video_prompt_en=vid_p[:690],
                    referenced_entity_names=[ent_name] if ent else [],
                )
            )
    else:
        entity_lines = "\n".join(
            f"- {b.name} ({b.asset_type}): {b.canonical_prompt[:180]}" for b in bible_summaries
        )
        prompt = (
            f"你是顶级电影分镜导演与 AI 提示词工程师。请把以下完整剧本拆分为 {est_shots} 个严格 2000~4800ms 的原子分镜，"
            f"总时长接近 {target_dur_ms}ms，并为**每一镜**写出专业级首帧生图 Prompt（image_prompt_en）与视频动态 Prompt（video_prompt_en）。\n\n"
            f"【完整剧本】\n{script_pkg.script_text}\n\n"
            f"【全片统一风格总纲】\n{script_pkg.master_director_prompt}\n\n"
            f"【已锁定角色/场景/道具圣经（每镜必须在 referenced_entity_names 中准确引用）】\n{entity_lines}\n\n"
            "【硬性工业规范】\n"
            "1. 遵循 180° 轴线不越轴原则，相邻镜头景别必须交替变化（特写/中景/全景）；\n"
            "2. image_prompt_en 必须完整融合对应角色的服化道锚定词 + 景别 + 构图 + 电影光影，杜绝抽象词；\n"
            "3. video_prompt_en 必须描述清晰的物理微动态（衣袂、火光、雨丝、眼神、运镜轨迹），禁止高败率复杂打斗穿模动作。"
        )
        parsed, ledgers = await gateway.invoke_llm_structured(
            db,
            project_id=project.id,
            stage="SCRIPT_APPROVED",
            prompt=prompt,
            response_schema=_AutopilotStoryboardLLM,
            system_prompt="你是资深商业短剧分镜总监与 Seedance/Kling/Flux 提示词专家，严格输出合法 JSON。",
            model_tier="pro",
        )
        cost = round(sum(float(r.amount_cny) for r in ledgers), 4)
        raw_shots = parsed.shots

    # 清除该版本旧分镜，过 10 条可拍性 Linter 后精准落盘
    old_shots = db.execute(select(Shot).where(Shot.plan_version_id == pv.id)).scalars().all()
    for os_row in old_shots:
        db.delete(os_row)
    db.flush()

    specs: list[ShotSpecInput] = []
    for idx, rs in enumerate(raw_shots):
        matched_ids: list[str] = []
        for ename in rs.referenced_entity_names:
            b = bible_by_name.get(ename)
            if b:
                matched_ids.append(b.bible_asset_id)
        if not matched_ids and bible_summaries:
            matched_ids.append(bible_summaries[idx % len(bible_summaries)].bible_asset_id)
        specs.append(
            ShotSpecInput(
                order_index=idx,
                beat_label=rs.beat_label,
                start_ms=0,
                duration_ms=rs.duration_ms,
                shot_size=rs.shot_size,
                camera_motion=rs.camera_motion,
                visual_desc=rs.visual_desc,
                narration_text=rs.narration_text,
                bible_asset_ids=matched_ids,
            )
        )

    fixed_specs, _ = auto_fix_shots(
        specs,
        blueprint_type=project.blueprint_type,
        target_duration_ms=target_dur_ms,
        bible_assets_by_id=bible_map,
        aspect_ratio=project.aspect_ratio,
    )
    lint_report = run_shootability_linter(
        fixed_specs,
        blueprint_type=project.blueprint_type,
        target_duration_ms=target_dur_ms,
        bible_assets_by_id=bible_map,
    )

    cursor_ms = 0
    cards: list[AutopilotShotCard] = []
    bible_by_id = {b.bible_asset_id: b for b in bible_summaries}

    for idx, sp in enumerate(fixed_specs):
        origin = raw_shots[min(idx, len(raw_shots) - 1)]
        dialects = compile_model_dialect_prompts(sp, bible_assets_by_id=bible_map, aspect_ratio=project.aspect_ratio)
        dialects["flux"] = origin.image_prompt_en
        dialects["seedance"] = origin.video_prompt_en
        dialects["kling"] = origin.video_prompt_en
        dialects["veo"] = origin.video_prompt_en

        # 自动优先把关联圣经的定妆锚图作为初始关键帧（若有）
        kf_mid: str | None = None
        bound_names: list[str] = []
        for bid in sp.bible_asset_ids:
            bs = bible_by_id.get(bid)
            if bs:
                bound_names.append(bs.name)
                if not kf_mid and bs.anchor_media_id:
                    kf_mid = bs.anchor_media_id

        row = Shot(
            plan_version_id=pv.id,
            order_index=idx,
            beat_label=sp.beat_label,
            start_ms=cursor_ms,
            duration_ms=sp.duration_ms,
            shot_size=sp.shot_size,
            camera_motion=sp.camera_motion,
            visual_desc=sp.visual_desc,
            narration_text=sp.narration_text,
            bible_asset_ids_json=json.dumps(sp.bible_asset_ids, ensure_ascii=False),
            keyframe_media_id=kf_mid,
            model_prompts_json=json.dumps(dialects, ensure_ascii=False),
            lint_warnings_json=json.dumps(
                [iss.model_dump() for iss in lint_report.issues if iss.shot_index == idx],
                ensure_ascii=False,
            ),
            qc_status="pending",
        )
        db.add(row)
        db.flush()
        cursor_ms += sp.duration_ms

        cards.append(
            AutopilotShotCard(
                shot_id=row.id,
                order_index=idx,
                beat_label=row.beat_label,
                duration_ms=row.duration_ms,
                shot_size=row.shot_size,
                camera_motion=row.camera_motion,
                visual_desc=row.visual_desc,
                narration_text=row.narration_text,
                image_prompt=origin.image_prompt_en,
                video_prompt=origin.video_prompt_en,
                bound_bible_names=bound_names,
                keyframe_media_id=kf_mid,
                keyframe_stream_url=f"/api/v1/media/{kf_mid}/stream" if kf_mid else None,
            )
        )

    if project.stage in ("INTAKE", "BIBLE_LOCKED"):
        project.stage = "SCRIPT_APPROVED"
        project.updated_at = utc_now_iso()
        db.add(project)
    db.commit()
    return cards, cost


# ============================================================================
# Stage 5：自动配音毫秒对齐 + 动态故事板预演片（死守 Animatic-First 门禁不越权）
# ============================================================================
async def _run_stage5_animatic(
    *,
    project_id: str,
    plan_version_id: str,
    stage4_cards: list[AutopilotShotCard],
    db_manager: DatabaseManager,
    settings: Settings,
    gateway: BillableProviderGateway,
    report_progress: ProgressCallback | None = None,
    check_cancelled: CancelCheckCallback | None = None,
) -> tuple[AutopilotAnimaticSummary, list[AutopilotShotCard], float]:
    total_cost = 0.0
    # 1. 执行真人配音合成 + 毫秒级对齐（Audio-Locked）
    with db_manager.session_factory() as db:
        project = db.get(Project, project_id)
        pv = db.get(PlanVersion, plan_version_id)
        assert project is not None and pv is not None

        # 记住 Stage 4 精心编写的视觉描述、四模型提示词与定妆锚图，对齐时长后无损回填！
        old_shots = (
            db.execute(select(Shot).where(Shot.plan_version_id == pv.id).order_by(Shot.order_index.asc()))
            .scalars()
            .all()
        )
        preserved = [
            {
                "beat_label": s.beat_label,
                "shot_size": s.shot_size,
                "camera_motion": s.camera_motion,
                "visual_desc": s.visual_desc,
                "bible_asset_ids_json": s.bible_asset_ids_json,
                "keyframe_media_id": s.keyframe_media_id,
                "model_prompts_json": s.model_prompts_json,
            }
            for s in old_shots
        ]

        align_payload, aligned_shots, _, audio_ledgers = await execute_audio_lock_pipeline(
            db,
            project=project,
            plan_version=pv,
            settings=settings,
            gateway=gateway,
            source_mode="ai_tts",
            voice_id="zh_commercial_warm_male",
            speed=1.0,
            include_bgm=True,
            bgm_mood="史诗电影感低沉弦乐与战鼓氛围" if project.blueprint_type == "short_drama" else "暗黑影棚高定电子律动",
            allow_ad_law_override=True,
        )
        total_cost += sum(float(r.amount_cny) for r in audio_ledgers)

        # 将 Stage 4 的高精 Prompt 与圣经定妆图无损回填到音画对齐后的镜头
        updated_cards: list[AutopilotShotCard] = []
        if preserved:
            for idx, sh in enumerate(aligned_shots):
                src = preserved[min(idx, len(preserved) - 1)]
                sh.beat_label = src["beat_label"]
                sh.shot_size = src["shot_size"]
                sh.camera_motion = src["camera_motion"]
                sh.visual_desc = src["visual_desc"]
                sh.bible_asset_ids_json = src["bible_asset_ids_json"]
                sh.keyframe_media_id = src["keyframe_media_id"]
                sh.model_prompts_json = src["model_prompts_json"]
                db.add(sh)
                try:
                    mp = json.loads(sh.model_prompts_json or "{}")
                except Exception:
                    mp = {}
                origin_card = stage4_cards[min(idx, len(stage4_cards) - 1)] if stage4_cards else None
                updated_cards.append(
                    AutopilotShotCard(
                        shot_id=sh.id,
                        order_index=sh.order_index,
                        beat_label=sh.beat_label,
                        duration_ms=sh.duration_ms,
                        shot_size=sh.shot_size,
                        camera_motion=sh.camera_motion,
                        visual_desc=sh.visual_desc,
                        narration_text=sh.narration_text,
                        image_prompt=str(mp.get("flux") or (origin_card.image_prompt if origin_card else sh.visual_desc)),
                        video_prompt=str(mp.get("seedance") or (origin_card.video_prompt if origin_card else sh.visual_desc)),
                        bound_bible_names=origin_card.bound_bible_names if origin_card else [],
                        keyframe_media_id=sh.keyframe_media_id,
                        keyframe_stream_url=f"/api/v1/media/{sh.keyframe_media_id}/stream" if sh.keyframe_media_id else None,
                    )
                )
            db.commit()
        audio_stream_url = align_payload.audio_stream_url
        audio_duration_ms = align_payload.audio_duration_ms

    # 2. 合成带声带字幕的动态故事板预演片 MP4（同步复用 run_animatic_render_pipeline）
    render_id = f"ap_anim_{uuid4().hex[:10]}"
    anim_res = await asyncio.to_thread(
        run_animatic_render_pipeline,
        render_id=render_id,
        project_id=project_id,
        plan_version_id=plan_version_id,
        db_manager=db_manager,
        settings=settings,
        provider_gateway=gateway,
        regenerate_keyframes=False,
        fps=24,
        report_progress=report_progress,
        check_cancelled=check_cancelled,
    )
    total_cost += float(anim_res.total_cost_cny)

    # 将阶段推进至 ANIMATIC_REVIEW，但严守 Animatic-First 红线：绝不自动设 animatic_locked=1！
    with db_manager.session_factory() as db:
        proj = db.get(Project, project_id)
        if proj and proj.stage in ("INTAKE", "BIBLE_LOCKED", "SCRIPT_APPROVED", "AUDIO_LOCKED"):
            proj.stage = "ANIMATIC_REVIEW"
            proj.updated_at = utc_now_iso()
            db.add(proj)
            db.commit()

    summary = AutopilotAnimaticSummary(
        render_id=anim_res.render_id,
        video_media_id=anim_res.video_media_id,
        video_stream_url=anim_res.video_stream_url,
        video_duration_ms=anim_res.video_duration_ms,
        audio_stream_url=audio_stream_url,
        audio_duration_ms=audio_duration_ms,
        sync_delta_ms=anim_res.sync_delta_ms,
        shot_count=anim_res.shot_count,
        has_audio=anim_res.has_audio,
        rendered_at=anim_res.rendered_at,
    )
    return summary, updated_cards or stage4_cards, round(total_cost, 4)


# ============================================================================
# 主总控调度入口（支持全自动 Stage 1→5 连跑，或单步精修/重跑）
# ============================================================================
def run_autopilot_pipeline(
    *,
    job_id: str,
    project_id: str,
    seed_prompt: str,
    mode: Literal["full_to_animatic", "single_stage"],
    target_stage: AutopilotStageId | None,
    enable_web_search: bool,
    auto_lock_bible: bool,
    generate_bible_images: bool,
    db_manager: DatabaseManager,
    settings: Settings,
    provider_gateway: BillableProviderGateway,
    report_progress: ProgressCallback | None = None,
    check_cancelled: CancelCheckCallback | None = None,
) -> dict[str, Any]:
    def _emit(pct: int, msg: str, detail: dict[str, Any] | None = None) -> None:
        if check_cancelled:
            check_cancelled()
        if report_progress:
            report_progress(pct, msg, detail)

    with db_manager.session_factory() as db:
        project = db.get(Project, project_id)
        if not project:
            raise NotFoundError("制片项目", project_id)
        rec = load_autopilot_state(db, settings, project)
        resolved_seed = seed_prompt.strip() or rec.seed_prompt or project.brief_text or project.title
        rec.seed_prompt = resolved_seed
        rec.last_job_id = job_id
        save_autopilot_state(settings, rec)

    if mode == "single_stage":
        if not target_stage or target_stage not in ALL_AUTOPILOT_STAGES:
            raise ConflictError("单步模式必须指定合法的 target_stage。")
        stages_to_run: list[AutopilotStageId] = [target_stage]
    else:
        stages_to_run = list(ALL_AUTOPILOT_STAGES)

    async def _execute_sequence() -> AutopilotStateRecord:
        nonlocal rec
        total_steps = len(stages_to_run)
        for idx, st_id in enumerate(stages_to_run):
            base_pct = int((idx / max(1, total_steps)) * 90) + 5
            _set_stage_state(rec, st_id, status="running", summary="正在执行中...")
            save_autopilot_state(settings, rec)
            _emit(base_pct, f"正在执行 {STAGE_META[st_id]['title']}...", {"stage": st_id})

            try:
                if st_id == "stage1_research":
                    with db_manager.session_factory() as db:
                        proj = db.get(Project, project_id)
                        assert proj is not None
                        dossier, cost = await run_topic_research(
                            db,
                            project=proj,
                            gateway=provider_gateway,
                            seed_prompt=resolved_seed,
                            enable_web_search=enable_web_search,
                        )
                    rec.dossier = dossier
                    _set_stage_state(
                        rec,
                        st_id,
                        status="completed",
                        summary=f"已整合 {dossier.live_sources_found} 条网络检索源、{len(dossier.timeline_facts)} 个史实/叙事节点与 {len(dossier.key_entities)} 项核心视觉实体",
                        cost_cny=cost,
                    )

                elif st_id == "stage2_script":
                    if rec.dossier is None:
                        with db_manager.session_factory() as db:
                            proj = db.get(Project, project_id)
                            assert proj is not None
                            dossier, c1 = await run_topic_research(
                                db,
                                project=proj,
                                gateway=provider_gateway,
                                seed_prompt=resolved_seed,
                                enable_web_search=enable_web_search,
                            )
                        rec.dossier = dossier
                        _set_stage_state(rec, "stage1_research", status="completed", summary="自动补齐前置考据", cost_cny=c1)

                    with db_manager.session_factory() as db:
                        proj = db.get(Project, project_id)
                        assert proj is not None
                        script_pkg, cost = await _run_stage2_script(
                            db,
                            project=proj,
                            gateway=provider_gateway,
                            seed_prompt=resolved_seed,
                            dossier=rec.dossier,
                        )
                    rec.script_package = script_pkg
                    _set_stage_state(
                        rec,
                        st_id,
                        status="completed",
                        summary=f"已生成《{script_pkg.episode_title}》v{script_pkg.version_no} 与完整电影总风格提示词",
                        cost_cny=cost,
                    )

                elif st_id == "stage3_bible":
                    if rec.dossier is None:
                        raise ConflictError("请先完成 Stage 1 联网搜资料与考据。")
                    with db_manager.session_factory() as db:
                        proj = db.get(Project, project_id)
                        assert proj is not None
                        bibles, cost = await _run_stage3_bible(
                            db,
                            project=proj,
                            gateway=provider_gateway,
                            settings=settings,
                            dossier=rec.dossier,
                            auto_lock_bible=auto_lock_bible,
                            generate_bible_images=generate_bible_images,
                        )
                    rec.bible_assets = bibles
                    _set_stage_state(
                        rec,
                        st_id,
                        status="completed",
                        summary=f"已自动入库 {len(bibles)} 项角色/场景/道具圣经并生成定妆锚图",
                        cost_cny=cost,
                    )

                elif st_id == "stage4_storyboard":
                    if rec.dossier is None or rec.script_package is None:
                        raise ConflictError("请先完成 Stage 1 考据与 Stage 2 剧本扩写。")
                    with db_manager.session_factory() as db:
                        proj = db.get(Project, project_id)
                        assert proj is not None
                        cards, cost = await _run_stage4_storyboard(
                            db,
                            project=proj,
                            gateway=provider_gateway,
                            dossier=rec.dossier,
                            script_pkg=rec.script_package,
                            bible_summaries=rec.bible_assets,
                        )
                    rec.storyboard_shots = cards
                    _set_stage_state(
                        rec,
                        st_id,
                        status="completed",
                        summary=f"已编译 {len(cards)} 个 2–5s 原子镜头，每镜均配齐生图+视频完整 Prompt 并关联圣经",
                        cost_cny=cost,
                    )

                elif st_id == "stage5_animatic":
                    if rec.script_package is None or not rec.script_package.plan_version_id:
                        raise ConflictError("请先完成 Stage 4 分镜编译。")
                    anim_summary, synced_cards, cost = await _run_stage5_animatic(
                        project_id=project_id,
                        plan_version_id=rec.script_package.plan_version_id,
                        stage4_cards=rec.storyboard_shots,
                        db_manager=db_manager,
                        settings=settings,
                        gateway=provider_gateway,
                        report_progress=lambda p, m, d=None: _emit(
                            min(96, base_pct + int(p * 0.18)), f"[动态预演] {m}", d
                        ),
                        check_cancelled=check_cancelled,
                    )
                    rec.animatic = anim_summary
                    rec.storyboard_shots = synced_cards
                    rec.awaiting_human_gate = True
                    _set_stage_state(
                        rec,
                        st_id,
                        status="completed",
                        summary=f"已合成 {anim_summary.video_duration_ms / 1000:.1f}s 带声动态预演片（同步误差 {anim_summary.sync_delta_ms}ms），等待人工终审锁稿放行",
                        cost_cny=cost,
                    )

                save_autopilot_state(settings, rec)
            except Exception as exc:
                _set_stage_state(rec, st_id, status="failed", summary=f"阶段中断：{str(exc)[:180]}")
                save_autopilot_state(settings, rec)
                raise

        return rec

    final_rec = asyncio.run(_execute_sequence())
    _emit(99, "AIVS 3.1 全自动制片流水线执行完成，已自动停在人工终审门禁前等待确认！")
    return final_rec.model_dump()
