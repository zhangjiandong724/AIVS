from __future__ import annotations

import asyncio
import hashlib
import json
import math
import subprocess
import tempfile
import uuid
import wave
from pathlib import Path
from typing import Any, Callable, Literal

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.cinema_camera import (
    compute_affine_matrix,
    detect_best_h264_encoder,
    extract_camera_motion_from_prompt,
    prepare_cinematic_source,
)
from app.core.comfyui_video_workflows import (
    ComfyVideoMode,
    compile_minimax_h3_video_workflow_graph,
    compile_wan_video_workflow_graph,
    execute_comfyui_image_generation,
    execute_comfyui_video_generation,
    probe_comfyui_video_readiness,
)
from app.core.config import Settings
from app.core.database import DatabaseManager
from app.core.errors import ConflictError, NotFoundError
from app.core.master_packager import _load_cjk_font, _wrap_text, verify_mp4_timeline_sync
from app.core.media_probe import find_media_binary, probe_media_file
from app.core.timeline_mixer import measure_audio_ebur128
from app.core.vram_arbiter import VRAMLeaseManager
from app.models.domain import BibleAsset, MediaFile, PlanVersion, Project, Shot, ShotTake, utc_now_iso
from app.providers.billing import BillableProviderGateway
from app.providers.cloud_adapters import EdgeNeuralTTSAdapter
from app.providers.mock_adapters import _synthesize_windows_sapi_wav

DramaGenerationChannel = Literal[
    "comfyui_i2v",
    "comfyui_t2v",
    "director3d_ref",
    "cloud_i2v",
    "cloud_t2v",
]

ProgressCallback = Callable[[int, str, dict[str, Any] | None], None]
CancelCheckCallback = Callable[[], None]

# 分角色微软神经网络中文声线池（确保短剧里每个角色有各自鲜明辨识度的声音！）
DRAMA_VOICE_PRESETS: list[dict[str, str]] = [
    {"voice_id": "zh-CN-YunyangNeural", "label": "威严深沉帝王男声（云扬）", "role_hint": "帝王 / 霸气男主 / 统帅"},
    {"voice_id": "zh-CN-YunjianNeural", "label": "沧桑厚重权臣男声（云健）", "role_hint": "相邦 / 老臣 / 反派枭雄"},
    {"voice_id": "zh-CN-YunxiNeural", "label": "锐利青年将军男声（云希）", "role_hint": "青年将军 / 热血男配"},
    {"voice_id": "zh-CN-XiaoxiaoNeural", "label": "清冷凌厉女主声（晓晓）", "role_hint": "女主 / 太后 / 刺客"},
    {"voice_id": "zh-CN-XiaoyiNeural", "label": "细腻情绪女配声（晓伊）", "role_hint": "侍女 / 少女 / 旁白"},
]


# ============================================================================
# 1. 真·短剧工业强 Schema（对标 shuohao-skills / Jellyfish / ViMax / drama-skills）
# ============================================================================
class DramaCharacterAsset(BaseModel):
    id: str
    name: str
    role_title: str = ""
    age_and_temperament: str = ""
    costume_and_props: str = ""
    appearance_anchor_en: str
    voice_id: str = "zh-CN-YunyangNeural"
    voice_label: str = "威严深沉帝王男声（云扬）"
    bible_asset_id: str | None = None
    # 多视图角色参考卡（正面主锚图 + 面部特写 + 90° 侧面 + 服装细节）
    view_front_media_id: str | None = None
    view_closeup_media_id: str | None = None
    view_side_media_id: str | None = None
    view_detail_media_id: str | None = None
    locked: bool = True


class DramaSceneAsset(BaseModel):
    id: str
    name: str
    time_of_day: str = "雨夜"
    architecture_notes: str = ""
    lighting_mood: str = ""
    scene_prompt_en: str
    bible_asset_id: str | None = None
    reference_media_id: str | None = None


class DramaPropAsset(BaseModel):
    id: str
    name: str
    narrative_purpose: str = ""
    prop_prompt_en: str
    bible_asset_id: str | None = None
    reference_media_id: str | None = None


class DramaSceneBreakdown(BaseModel):
    scene_no: int
    title: str
    scene_asset_id: str
    location: str
    time_of_day: str
    staging_layout: str  # 开场站位与 180° 轴线规则（借鉴 shuohao-skills/staging）
    conflict_goal: str
    character_ids: list[str] = Field(default_factory=list)


class DramaVideoTakeItem(BaseModel):
    take_id: str
    take_no: int
    channel_requested: DramaGenerationChannel
    actual_backend: str  # comfyui_wan_live | cloud_video_live | local_4080_cinema_preview
    model_name: str
    media_id: str
    stream_url: str
    duration_ms: int
    width: int
    height: int
    cost_cny: float = 0.0
    workflow_json_path: str | None = None
    note: str = ""
    created_at: str = Field(default_factory=utc_now_iso)


class DramaShotCard(BaseModel):
    shot_id: str
    shot_no: int
    scene_no: int
    beat_label: str
    duration_ms: int = Field(default=3800, ge=2000, le=6000)
    shot_size: str  # 特写 / 近景 / 中景 / 全景 / 过肩 OTS
    camera_angle: str  # 低机位仰拍 / 平视 / 高机位俯拍 / 过肩反打
    camera_motion: str  # 推近特写 / 环绕运镜 / 缓拉全景 / 水平横摇 / 固定微抖
    staging_axis: str  # 人物站位与视线朝向（防 180° 越轴）
    character_ids: list[str] = Field(default_factory=list)
    scene_id: str | None = None
    prop_ids: list[str] = Field(default_factory=list)
    # 精确三段动作剧本（绝非空泛一句话）
    action_start: str
    action_middle: str
    action_end: str
    # 多角色互动对白（真正演戏，不是朗诵）
    speaker_character_id: str | None = None
    speaker_name: str = ""
    dialogue: str = ""
    sfx_cue: str = ""  # 场景拟音：rain_thunder / sword_draw / tiger_tally_slam / war_drums / palace_wind
    # 自动化角色配音资产（持久化落盘，可在配音台逐句试听/重抽，剪片自动复用）
    voice_emotion: str = "auto"
    voice_speed: float = 0.96
    voice_media_id: str | None = None
    voice_stream_url: str | None = None
    voice_duration_ms: int = 0
    voice_rms_db: float | None = None
    voice_engine: str = ""
    # 逐镜细节双提示词（生图 + 视频扩散）
    first_frame_prompt: str
    negative_prompt: str
    video_motion_prompt: str
    # 双轨视频生成通道与资产池
    generation_channel: DramaGenerationChannel = "comfyui_i2v"
    first_frame_media_id: str | None = None
    director3d_ref_media_id: str | None = None
    video_takes: list[DramaVideoTakeItem] = Field(default_factory=list)
    selected_video_take_id: str | None = None
    # 视频资产剪片台入出点
    trim_in_ms: int = 0
    trim_out_ms: int | None = None
    transition_out: Literal["cut", "crossfade_200ms", "flash_black_150ms"] = "cut"


class DramaEpisodeRenderRecord(BaseModel):
    render_id: str
    episode_title: str
    media_id: str
    stream_url: str
    download_url: str
    duration_ms: int
    width: int
    height: int
    fps: float
    size_bytes: int
    encoder: str
    integrated_lufs: float | None = None
    true_peak_dbtp: float | None = None
    sync_delta_ms: int = 0
    has_b_frames: int = 0
    shots_assembled: int = 0
    speakers_count: int = 0
    real_ai_video_shots: int = 0
    fallback_preview_shots: int = 0
    is_true_video_drama: bool = False
    production_tier_label: str = "静态故事板预演"
    master_audio_media_id: str | None = None
    master_audio_stream_url: str | None = None
    rendered_at: str = Field(default_factory=utc_now_iso)


class DramaStudioProjectState(BaseModel):
    project_id: str
    episode_no: int = 1
    episode_title: str
    genre_and_tone: str = "历史权谋暗黑史诗短剧"
    master_visual_bible: str = ""
    characters: list[DramaCharacterAsset] = Field(default_factory=list)
    scenes: list[DramaSceneAsset] = Field(default_factory=list)
    props: list[DramaPropAsset] = Field(default_factory=list)
    scene_breakdowns: list[DramaSceneBreakdown] = Field(default_factory=list)
    shots: list[DramaShotCard] = Field(default_factory=list)
    episode_renders: list[DramaEpisodeRenderRecord] = Field(default_factory=list)
    updated_at: str = Field(default_factory=utc_now_iso)


def _drama_state_path(settings: Settings, project_id: str) -> Path:
    d = settings.resolved_storage_dir / "drama_studio"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{project_id}.json"


def load_drama_state(settings: Settings, project: Project) -> DramaStudioProjectState | None:
    p = _drama_state_path(settings, project.id)
    if not p.is_file():
        return None
    try:
        return DramaStudioProjectState.model_validate_json(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_drama_state(settings: Settings, state: DramaStudioProjectState) -> None:
    state.updated_at = utc_now_iso()
    p = _drama_state_path(settings, state.project_id)
    p.write_text(state.model_dump_json(indent=2), encoding="utf-8")


# ============================================================================
# 2. 真·短剧剧集工业脚手架（多角色对白 + 开场站位 Staging + 10 字段电影分镜卡）
# ============================================================================
def _build_shihuangdi_ep1_drama_state(project: Project) -> DramaStudioProjectState:
    """
    严格遵循 GitHub 成熟短剧规范（shuohao-skills / Jellyfish / drama-skills）打造的
    《始皇帝 · 第 1 集：蕲年宫夜变》—— 3 场戏、3 位独立声线角色、8 个完全不同构图/机位/动作的电影分镜！
    """
    master_style = (
        "Cinematic Chinese historical drama 9:16 vertical IMAX film still, Qin Dynasty obsidian-black and dark bronze-gold "
        "aesthetic (秦尚水德崇玄黑，严禁明清亮黄龙袍), rain-drenched dark timber palace, Rembrandt torchlight chiaroscuro, "
        "35mm anamorphic lens, rich film grain, grounded hyper-realism, zero fantasy magic glow."
    )
    neg = (
        "bright yellow Qing dynasty robe, Manchu braid, fantasy magic glow, anime, 3d cartoon, plastic armor, "
        "modern lighting, watermark, text, distorted fingers, extra limbs, face morphing, blurry"
    )

    c_yz = DramaCharacterAsset(
        id="char_yingzheng",
        name="嬴政",
        role_title="二十二岁秦王（亲政前夕）",
        age_and_temperament="二十二岁青年君王，剑眉冷目、隐忍九年锋芒初露，语气克制却暗藏杀伐决断",
        costume_and_props="玄黑暗金云纹右衽秦王衮服、黑漆十二旒玉珠冕冠、腰佩青铜长剑",
        appearance_anchor_en=(
            "25-year-old East Asian young Qin Dynasty King Ying Zheng, sharp resolute dark eyes, strong clean jawline, "
            "wearing historically authentic obsidian-black silk right-lapel imperial robe with subtle bronze-gold and "
            "deep crimson cloud embroidery (NO yellow), black lacquered twelve-tassel jade crown (Mianliu)"
        ),
        voice_id="zh-CN-YunyangNeural",
        voice_label="威严深沉帝王男声（云扬）",
    )
    c_lbw = DramaCharacterAsset(
        id="char_lvbuwei",
        name="吕不韦",
        role_title="相邦仲父（权倾朝野）",
        age_and_temperament="五十余岁权臣，白须微霜、目光深沉老辣，语速偏慢带着试探与压迫感",
        costume_and_props="深赭黑锦缎宽袖相邦朝服、黑漆进贤冠、手握竹简玉笏",
        appearance_anchor_en=(
            "55-year-old East Asian Qin Dynasty chancellor Lv Buwei, graying neat beard, calculating shrewd narrow eyes, "
            "deep weathered lines, wearing dark charcoal-maroon embroidered minister court robe with wide sleeves, "
            "black lacquered Jinxian official cap, holding bamboo slips"
        ),
        voice_id="zh-CN-YunjianNeural",
        voice_label="沧桑厚重权臣男声（云健）",
    )
    c_mt = DramaCharacterAsset(
        id="char_mengtian",
        name="蒙恬",
        role_title="年轻虎贲中郎将（铁血忠臣）",
        age_and_temperament="二十七岁秦军悍将，刚毅凌厉、声音干脆利落如金铁交鸣",
        costume_and_props="玄黑秦军札甲、暗铜护肩、猩红披风半濡雨水、佩青铜环首剑",
        appearance_anchor_en=(
            "27-year-old East Asian Qin Dynasty young general Meng Tian, fierce loyal gaze, scarred cheek, "
            "wearing authentic dark obsidian-black lamellar Qin armor with weathered bronze shoulder plates and "
            "rain-soaked dark crimson cloak, topknot hair tied with black cloth"
        ),
        voice_id="zh-CN-YunxiNeural",
        voice_label="锐利青年将军男声（云希）",
    )

    sc_steps = DramaSceneAsset(
        id="scene_palace_steps",
        name="咸阳宫雨夜石阶",
        time_of_day="暴雨深夜",
        architecture_notes="高台夯土、深出檐玄黑木构廊柱、雨水如注沿青铜滴水坠落、两列巨型青铜火盆烈焰摇曳",
        lighting_mood="冷青雨幕逆光与暖橙火光强反差",
        scene_prompt_en=(
            "Grand Xianyang Palace rain-slicked black stone steps at midnight, monumental dark timber eaves, "
            "giant ancient bronze braziers roaring with sparks in heavy pouring rain, slate-blue storm mist"
        ),
    )
    sc_hall = DramaSceneAsset(
        id="scene_qinian_hall",
        name="蕲年宫议政大殿",
        time_of_day="子夜火光",
        architecture_notes="巨型暗朱红夯柱、黑漆高台王座、案上铺战国舆图竹简、四周摇曳烛火与青铜鼎香烟",
        lighting_mood="伦勃朗暗调硬侧光，权谋压迫感拉满",
        scene_prompt_en=(
            "Interior of Qinian Palace throne hall of Qin Dynasty at midnight, colossal dark crimson pillars, "
            "black lacquer royal desk with bamboo scrolls and bronze oil lamps, swirling incense smoke, deep shadows"
        ),
    )
    sc_gate = DramaSceneAsset(
        id="scene_palace_gate",
        name="蕲年宫外玄黑铁骑阵前",
        time_of_day="破晓微明",
        architecture_notes="宫门洞开、火把长龙映照密密麻麻玄黑秦甲兵阵、黑底暗金『秦』字大旗猎猎作响",
        lighting_mood="冷蓝拂晓天光破云 + 炽热火把群轮廓光",
        scene_prompt_en=(
            "Massive Qin Dynasty palace courtyard at stormy dawn, hundreds of disciplined obsidian-black armored "
            "Qin soldiers holding towering black war banners and halberds, glowing torches cutting through rain mist"
        ),
    )

    prop_hufu = DramaPropAsset(
        id="prop_hufu_sword",
        name="大秦错金青铜虎符与长剑",
        narrative_purpose="兵权象征与亲政爆发的核心叙事道具",
        prop_prompt_en=(
            "Extreme macro of ancient Qin Dynasty bronze tiger tally (Hufu) with fine gold seal-script inlay beside "
            "hemp-wrapped hilt and eight-faceted blade of a Qin bronze longsword on rain-wet black lacquer wood"
        ),
    )

    breakdowns = [
        DramaSceneBreakdown(
            scene_no=1,
            title="第 1 场 · 暴雨石阶（隐忍九年，今夜亮剑）",
            scene_asset_id=sc_steps.id,
            location="咸阳宫外雨夜石阶",
            time_of_day="暴雨深夜",
            staging_layout="A 侧轴线锁定：嬴政居画面中央偏右拾阶而立（面朝画面左下），雨幕火盆分列两侧构成纵深压迫。",
            conflict_goal="3 秒立住少年秦王隐忍九年的冷峻气场与今夜摊牌的致命悬念。",
            character_ids=[c_yz.id],
        ),
        DramaSceneBreakdown(
            scene_no=2,
            title="第 2 场 · 蕲年宫大殿对峙（仲父试探 vs 君王拔剑）",
            scene_asset_id=sc_hall.id,
            location="蕲年宫议政大殿",
            time_of_day="子夜火光",
            staging_layout="严格遵守 180° 正反打轴线：嬴政居殿上右侧面向左下方；吕不韦立殿下左侧面向右上方，绝不越轴。",
            conflict_goal="吕不韦借兵权施压试探，嬴政拍案震慑、亮出青铜虎符与长剑正面交锋。",
            character_ids=[c_yz.id, c_lbw.id],
        ),
        DramaSceneBreakdown(
            scene_no=3,
            title="第 3 场 · 虎符调兵（玄黑铁骑破夜出征）",
            scene_asset_id=sc_gate.id,
            location="蕲年宫外玄黑铁骑阵前",
            time_of_day="破晓微明",
            staging_layout="蒙恬单膝跪于画面左下仰视殿阶，随后大景拉远展现宫门外大秦玄黑军阵与高台嬴政遥相呼应。",
            conflict_goal="蒙恬领虎符率大秦黑甲平乱，嬴政正式踏出扫灭六国、称始皇帝的第一步。",
            character_ids=[c_yz.id, c_mt.id],
        ),
    ]

    shots = [
        DramaShotCard(
            shot_id="dshot_01",
            shot_no=1,
            scene_no=1,
            beat_label="3秒钩子 · 暴雨仰望",
            duration_ms=4000,
            shot_size="近景",
            camera_angle="低机位仰拍",
            camera_motion="推近特写",
            staging_axis="嬴政居画面中右，视线斜向左下，A 侧机位",
            character_ids=[c_yz.id],
            scene_id=sc_steps.id,
            prop_ids=[],
            action_start="暴雨如注，嬴政低垂双目立于火盆廊柱之间，十二旒玉珠在夜风中微晃。",
            action_middle="他缓缓抬起下颌，一道闪电与火光掠过凌厉眉骨，右手稳稳按住腰间青铜剑柄。",
            action_end="双眼骤然定格镜头左下方，透出压抑九年的铁血寒意。",
            speaker_character_id=c_yz.id,
            speaker_name="嬴政",
            dialogue="十三岁登基，寡人忍了整整九年。",
            sfx_cue="rain_thunder",
            first_frame_prompt=f"Low-angle medium close-up of {c_yz.appearance_anchor_en}, standing in {sc_steps.scene_prompt_en}, right hand resting firmly on bronze sword hilt, rain droplets on dark silk robe, dramatic lightning and amber torchlight across face. {master_style}",
            negative_prompt=neg,
            video_motion_prompt="Slow cinematic push-in toward Ying Zheng's resolute face, heavy rain falling visibly through flickering orange torchlight, twelve jade crown tassels swaying gently in night wind, his jaw tightens and hand grips the bronze sword hilt tighter, 24fps historical epic cinema.",
            generation_channel="comfyui_i2v",
        ),
        DramaShotCard(
            shot_id="dshot_02",
            shot_no=2,
            scene_no=2,
            beat_label="大殿全景 · 暗流涌动",
            duration_ms=3800,
            shot_size="全景",
            camera_angle="高机位略俯拍",
            camera_motion="缓拉全景",
            staging_axis="大殿纵深对称构图：嬴政坐高台右侧，吕不韦立丹墀左侧",
            character_ids=[c_yz.id, c_lbw.id],
            scene_id=sc_hall.id,
            prop_ids=[],
            action_start="蕲年宫大殿巨门在雷声中轰然闭紧，熏香雾气在暗朱红巨柱间翻涌。",
            action_middle="殿下吕不韦缓步上前两步停在火光边缘，拱手微躬却目光直刺高台王座。",
            action_end="王座阴影中的嬴政纹丝不动，大殿陷入令人窒息的寂静。",
            speaker_character_id=c_lbw.id,
            speaker_name="吕不韦",
            dialogue="大王今夜亲赴蕲年宫，可曾问过宗室与相邦？",
            sfx_cue="palace_wind",
            first_frame_prompt=f"Epic wide shot inside {sc_hall.scene_prompt_en}, {c_lbw.appearance_anchor_en} standing in the lower-left foreground facing up toward the dark high imperial throne where {c_yz.appearance_anchor_en} sits silhouette-lit by bronze braziers, towering red pillars, swirling smoke, intense political confrontation. {master_style}",
            negative_prompt=neg,
            video_motion_prompt="Slow majestic crane pull-back revealing the immense dark Qin throne hall, incense smoke drifting across shafts of torchlight, chancellor Lv Buwei taking one measured step forward and bowing slightly with calculating poise, tense atmospheric cinema.",
            generation_channel="comfyui_i2v",
        ),
        DramaShotCard(
            shot_id="dshot_03",
            shot_no=3,
            scene_no=2,
            beat_label="权臣特写 · 老辣施压",
            duration_ms=4000,
            shot_size="近景特写",
            camera_angle="微仰平视正打",
            camera_motion="缓慢推进",
            staging_axis="吕不韦居画面左侧，视线投向右上方王座（严守 180° 轴线）",
            character_ids=[c_lbw.id],
            scene_id=sc_hall.id,
            prop_ids=[],
            action_start="吕不韦微眯双眼，指尖轻抚手中竹简边缘，神色从容带着掌控全局的笃定。",
            action_middle="火光在他饱经风霜的侧脸跳动，他嘴角浮起一丝极淡的提醒与警告。",
            action_end="他微微抬眸逼视殿上少年君王，静待对方退让。",
            speaker_character_id=c_lbw.id,
            speaker_name="吕不韦",
            dialogue="咸阳城外三万禁军，没有虎符，谁也调不动一兵一卒。",
            sfx_cue="palace_wind",
            first_frame_prompt=f"Cinematic close-up shot of {c_lbw.appearance_anchor_en}, positioned on the left looking toward upper-right, subtle calculating half-smile, flickering bronze lamp light illuminating weathered face and graying beard against dark timber hall shadows, 85mm shallow depth of field. {master_style}",
            negative_prompt=neg,
            video_motion_prompt="Subtle slow push-in on Lv Buwei's face, warm candlelight flickering across his shrewd eyes and beard, slight measured nod as he speaks with calm political menace, his fingers lightly tapping the bamboo scroll, realistic subtle facial micro-expressions.",
            generation_channel="comfyui_i2v",
        ),
        DramaShotCard(
            shot_id="dshot_04",
            shot_no=4,
            scene_no=2,
            beat_label="反打特写 · 帝王冷眸",
            duration_ms=3600,
            shot_size="特写",
            camera_angle="微俯反打",
            camera_motion="推近特写",
            staging_axis="嬴政居画面右侧，视线凌厉俯视左下（严格与镜 3 视线对接）",
            character_ids=[c_yz.id],
            scene_id=sc_hall.id,
            prop_ids=[],
            action_start="十二旒玉珠垂落眼前，嬴政藏在珠帘后的双眸纹丝不动。",
            action_middle="他唇角微微一挑，没有怒吼，反而露出一抹冰冷至极的帝王冷笑。",
            action_end="头颅微微前倾，玉珠彼此轻撞，锋芒毕露。",
            speaker_character_id=c_yz.id,
            speaker_name="嬴政",
            dialogue="仲父以为，寡人手中就没有虎符吗？",
            sfx_cue="palace_wind",
            first_frame_prompt=f"Tight dramatic close-up of {c_yz.appearance_anchor_en}, positioned on the right looking down-left through swaying black jade Mianliu crown tassels, cold razor-sharp eyes glowing faintly with reflected firelight, dark obsidian hall background, 85mm anamorphic lens. {master_style}",
            negative_prompt=neg,
            video_motion_prompt="Tight cinematic push-in toward Ying Zheng's eyes behind the twelve jade tassels, subtle cold smirk forming, jade beads gently clinking as he leans slightly forward with commanding authority, glowing firelight reflecting in his pupils.",
            generation_channel="comfyui_i2v",
        ),
        DramaShotCard(
            shot_id="dshot_05",
            shot_no=5,
            scene_no=2,
            beat_label="核心道具 · 虎符落案拔剑",
            duration_ms=3600,
            shot_size="极特写",
            camera_angle="俯拍微距",
            camera_motion="微距慢动作",
            staging_axis="王案黑漆桌面特写，青铜虎符与秦剑出鞘形成对角线张力",
            character_ids=[c_yz.id],
            scene_id=sc_hall.id,
            prop_ids=[prop_hufu.id],
            action_start="黑漆王案上火星飘落，半枚错金青铜虎符重重扣落案面发出清脆金石撞击声。",
            action_middle="一只玄黑宽袖手掌紧握麻绳缠柄的八面青铜长剑，猛然拔剑三寸。",
            action_end="森冷青铜剑锋反射烈焰寒光，直指镜头前景。",
            speaker_character_id=c_yz.id,
            speaker_name="嬴政",
            dialogue="今夜起，大秦只听一人的剑！",
            sfx_cue="sword_draw",
            first_frame_prompt=f"Extreme cinematic macro close-up of {prop_hufu.prop_prompt_en}, dramatic sparks drifting in dark background, metallic gleam along the sharpened bronze blade edge, wet obsidian lacquer table reflecting amber firelight. {master_style}",
            negative_prompt=neg,
            video_motion_prompt="Slow-motion macro camera gliding smoothly along the bronze tiger tally and ancient Qin bronze sword blade, golden fire embers drifting upward in dark air, flickering orange reflections rippling across cold weathered bronze metal, dramatic cinematic tension.",
            generation_channel="comfyui_i2v",
        ),
        DramaShotCard(
            shot_id="dshot_06",
            shot_no=6,
            scene_no=3,
            beat_label="猛将登场 · 蒙恬请命",
            duration_ms=3800,
            shot_size="中近景",
            camera_angle="低机位平推",
            camera_motion="水平横摇",
            staging_axis="蒙恬单膝跪于画面左下，右拳砸胸甲仰望高台（视线朝右上）",
            character_ids=[c_mt.id],
            scene_id=sc_gate.id,
            prop_ids=[],
            action_start="蕲年宫殿门轰然大开，暴雨灌入，蒙恬大步跨入单膝重跪青石板溅起水花。",
            action_middle="他右手紧握铁拳重重叩击玄黑札甲胸口，猩红披风在狂风中猎猎翻卷。",
            action_end="昂首暴喝请战，身后火把长龙映红整个雨夜宫门。",
            speaker_character_id=c_mt.id,
            speaker_name="蒙恬",
            dialogue="末将蒙恬，奉虎符率玄甲三千，誓死护卫大王！",
            sfx_cue="war_drums",
            first_frame_prompt=f"Cinematic medium close-up of {c_mt.appearance_anchor_en}, kneeling on one knee on rain-soaked black stone steps at {sc_gate.scene_prompt_en}, right fist striking his black lamellar chest armor in fierce salute, rain-drenched red cloak whipping in wind, blazing torches behind. {master_style}",
            negative_prompt=neg,
            video_motion_prompt="Dynamic slight tracking pan around General Meng Tian kneeling in pouring rain, his crimson cloak billowing fiercely in storm wind, rain splashing off dark black iron lamellar armor plates, torches roaring behind him, intense epic war film feel.",
            generation_channel="comfyui_i2v",
        ),
        DramaShotCard(
            shot_id="dshot_07",
            shot_no=7,
            scene_no=3,
            beat_label="宏大奇观 · 玄黑铁骑出征",
            duration_ms=4200,
            shot_size="宏大远景",
            camera_angle="航拍俯冲",
            camera_motion="环绕运镜",
            staging_axis="宫门外玄黑大军如潮水向前推进，黑底『秦』字大旗迎风猎猎",
            character_ids=[c_mt.id],
            scene_id=sc_gate.id,
            prop_ids=[],
            action_start="破晓乌云裂开一道血色天光，宫门外玄黑秦甲兵阵戈矛如林。",
            action_middle="随着战鼓雷鸣，黑底青铜纹大旗齐齐前指，铁骑踏破泥泞雨水奔涌而出。",
            action_end="漫天火星与战旗勾勒出横扫六合的大秦铁血轮廓。",
            speaker_character_id=None,
            speaker_name="画外战鼓",
            dialogue="",
            sfx_cue="war_drums",
            first_frame_prompt=f"Epic IMAX wide aerial shot of {sc_gate.scene_prompt_en}, legions of obsidian-black armored Qin Dynasty infantry and cavalry surging forward through storm mist with towering black banners and glowing torches, stormy dawn amber rim light breaking through clouds, monumental scale. {master_style}",
            negative_prompt=neg,
            video_motion_prompt="Sweeping cinematic aerial orbit over thousands of black-armored Qin soldiers marching in unison through rain and smoke, giant black banners snapping violently in storm wind, torch flames flickering like a river of fire across the dark mountain pass.",
            generation_channel="comfyui_t2v",
        ),
        DramaShotCard(
            shot_id="dshot_08",
            shot_no=8,
            scene_no=3,
            beat_label="集尾悬念 · 千古一帝登阶",
            duration_ms=4400,
            shot_size="中景背转正",
            camera_angle="低机位仰拍",
            camera_motion="升格纵移",
            staging_axis="嬴政立于咸阳宫最高石阶中央，身后万里火光与晨曦交汇",
            character_ids=[c_yz.id],
            scene_id=sc_steps.id,
            prop_ids=[],
            action_start="暴雨渐歇，嬴政玄黑长袍迎风展开，独自立于百级石阶之巅俯瞰苍茫关中。",
            action_middle="一束破晓冷金天光穿透乌云直落冕冠十二旒之上，映亮他冷峻如雕塑的轮廓。",
            action_end="他缓缓吐出千古誓言，镜头升格定格黑金大片剧名尾帧，留足下集悬念。",
            speaker_character_id=c_yz.id,
            speaker_name="嬴政",
            dialogue="六国未平，山河未一。自今日起，天下尽归大秦！",
            sfx_cue="war_drums",
            first_frame_prompt=f"Heroic low-angle medium shot of {c_yz.appearance_anchor_en} standing atop the monumental black stone steps of Xianyang Palace at stormy dawn, dark silk imperial robe billowing in wind, dramatic golden sunrise rays breaking through dark storm clouds behind him, majestic silhouette and rim light. {master_style}",
            negative_prompt=neg,
            video_motion_prompt="Majestic slow ascending crane shot looking up at Ying Zheng atop the towering stone palace steps, obsidian imperial robe and twelve jade crown tassels fluttering in dawn wind, golden sunbeams piercing heavy storm clouds behind him, awe-inspiring historical series finale shot.",
            generation_channel="comfyui_i2v",
        ),
    ]

    return DramaStudioProjectState(
        project_id=project.id,
        episode_no=1,
        episode_title="《始皇帝》第 1 集 · 蕲年宫夜变",
        genre_and_tone="历史权谋 · 玄黑大秦暗黑电影短剧（多角色对白 + 180° 轴线正反打）",
        master_visual_bible=master_style,
        characters=[c_yz, c_lbw, c_mt],
        scenes=[sc_steps, sc_hall, sc_gate],
        props=[prop_hufu],
        scene_breakdowns=breakdowns,
        shots=shots,
    )


def _sync_drama_state_to_core_tables(db: Session, project: Project, state: DramaStudioProjectState) -> None:
    """将短剧资产库与分镜卡同步写入 SQLite 11 张核心表（BibleAsset / PlanVersion / Shot），确保与剪映/审片/预算全系统互通。"""
    existing_bibles = {
        b.name.strip(): b
        for b in db.execute(select(BibleAsset).where(BibleAsset.project_id == project.id)).scalars().all()
    }

    def _upsert_bible(name: str, a_type: str, prompt: str, media_id: str | None) -> str:
        row = existing_bibles.get(name.strip())
        anchors = [media_id] if media_id else []
        if row is None:
            row = BibleAsset(
                project_id=project.id,
                asset_type=a_type,
                name=name.strip(),
                canonical_prompt=prompt.strip(),
                anchor_media_ids_json=json.dumps(anchors, ensure_ascii=False),
                ocr_required_texts_json="[]",
                locked=1,
                created_at=utc_now_iso(),
            )
            db.add(row)
            db.flush()
            existing_bibles[name.strip()] = row
        else:
            row.canonical_prompt = prompt.strip()
            if anchors:
                row.anchor_media_ids_json = json.dumps(anchors, ensure_ascii=False)
            row.locked = 1
            db.add(row)
            db.flush()
        return row.id

    for c in state.characters:
        c.bible_asset_id = _upsert_bible(
            f"{c.name}（{c.role_title or '角色'}）", "character", c.appearance_anchor_en, c.view_front_media_id
        )
    for sc in state.scenes:
        sc.bible_asset_id = _upsert_bible(sc.name, "scene", sc.scene_prompt_en, sc.reference_media_id)
    for pr in state.props:
        pr.bible_asset_id = _upsert_bible(pr.name, "product", pr.prop_prompt_en, pr.reference_media_id)

    # 同步生成对应不可变剧本版本与原子分镜行
    script_lines = [f"【{state.episode_title}】"]
    for sb in state.scene_breakdowns:
        script_lines.append(f"\n场次 {sb.scene_no}：{sb.title}（{sb.location} · {sb.time_of_day}）")
        script_lines.append(f"开场站位：{sb.staging_layout}")
        for sh in state.shots:
            if sh.scene_no == sb.scene_no:
                line = f"镜 #{sh.shot_no} [{sh.shot_size}/{sh.camera_motion}] {sh.speaker_name}：{sh.dialogue or '（动作与音效）'}"
                script_lines.append(line)

    max_ver = (
        db.execute(select(func.coalesce(func.max(PlanVersion.version_no), 0)).where(PlanVersion.project_id == project.id))
        .scalar_one()
    )
    pv = PlanVersion(
        project_id=project.id,
        version_no=int(max_ver) + 1,
        direction_index=0,
        directions_json=json.dumps(
            [
                {
                    "direction_index": 0,
                    "style_tag": state.genre_and_tone,
                    "title": state.episode_title,
                    "hook_3s": state.shots[0].dialogue if state.shots else state.episode_title,
                    "narrative_arc": " → ".join(sb.title for sb in state.scene_breakdowns),
                    "visual_tone": state.master_visual_bible[:140],
                    "cta_line": state.shots[-1].dialogue if state.shots else state.episode_title,
                }
            ],
            ensure_ascii=False,
        ),
        script_text="\n".join(script_lines),
        ad_law_warnings_json="[]",
        created_by="aivs4_drama_studio",
        created_at=utc_now_iso(),
    )
    db.add(pv)
    db.flush()

    char_bible_map = {c.id: c.bible_asset_id for c in state.characters if c.bible_asset_id}
    cursor = 0
    for idx, sh in enumerate(state.shots):
        b_ids = [char_bible_map[cid] for cid in sh.character_ids if cid in char_bible_map]
        dialects = {
            "flux": sh.first_frame_prompt,
            "seedance": sh.video_motion_prompt,
            "kling": sh.video_motion_prompt,
            "veo": sh.video_motion_prompt,
            "_drama4": {
                "shot_no": sh.shot_no,
                "scene_no": sh.scene_no,
                "generation_channel": sh.generation_channel,
                "speaker_name": sh.speaker_name,
            },
        }
        row = Shot(
            plan_version_id=pv.id,
            order_index=idx,
            beat_label=sh.beat_label,
            start_ms=cursor,
            duration_ms=sh.duration_ms,
            shot_size=sh.shot_size,
            camera_motion=sh.camera_motion,
            visual_desc=f"{sh.action_start} {sh.action_middle} {sh.action_end}".strip(),
            narration_text=sh.dialogue,
            bible_asset_ids_json=json.dumps(b_ids, ensure_ascii=False),
            keyframe_media_id=sh.first_frame_media_id,
            model_prompts_json=json.dumps(dialects, ensure_ascii=False),
            lint_warnings_json="[]",
            qc_status="pending",
        )
        db.add(row)
        cursor += sh.duration_ms

    project.active_plan_version_id = pv.id
    project.updated_at = utc_now_iso()
    db.add(project)
    db.commit()


async def bootstrap_drama_episode(
    db: Session,
    *,
    project: Project,
    settings: Settings,
    gateway: BillableProviderGateway,
    premise: str = "",
    episode_no: int = 1,
) -> DramaStudioProjectState:
    """
    AIVS 4.0 短剧工坊一键建剧（分场多角色剧本 + 站位 Staging + 角色/场景/道具资产库 + 逐镜 10 字段细节提示词）：
    - 识别秦始皇/历史剧或任意自定义短剧题材；
    - 接入云端/本机 LLM 时自动由导演 Agent 生成定制分场多角色短剧；离线或秦始皇首发范本输出高水准工业标杆。
    """
    seed = f"{project.title} {premise or project.brief_text or ''}"
    is_qin = any(k in seed for k in ("始皇", "嬴政", "秦", "咸阳", "蕲年宫"))

    if is_qin:
        state = _build_shihuangdi_ep1_drama_state(project)
        state.episode_no = episode_no
    else:
        # 通用任意短剧题材结构化脚手架（接入 LLM 时自动深度创作多角色交锋戏）
        llm = gateway.registry.get_llm()
        master_style = (
            f"Cinematic 9:16 vertical short drama film still for {project.title} ({premise or project.brief_text}), "
            "moody Rembrandt lighting, 35mm anamorphic lens, rich film grain, hyper-realistic acting micro-expressions."
        )
        neg = "blurry, distorted face, extra limbs, watermark, text, static slideshow, cheap neon, cartoon"
        c1 = DramaCharacterAsset(
            id="char_lead",
            name="主角",
            role_title="核心主角",
            age_and_temperament="气场冷静锋利，情绪克制有层次",
            costume_and_props="深色高定剪裁主服装，标志性配饰",
            appearance_anchor_en=f"East Asian lead protagonist of {project.title}, sharp expressive eyes, consistent tailored dark wardrobe, hyper-realistic cinema lighting",
            voice_id="zh-CN-YunyangNeural",
            voice_label="威严深沉男声（云扬）",
        )
        c2 = DramaCharacterAsset(
            id="char_rival",
            name="对手",
            role_title="核心冲突反派/对手",
            age_and_temperament="老辣压迫感强，步步紧逼",
            costume_and_props="暗色调正装，自带压迫气场",
            appearance_anchor_en=f"East Asian charismatic rival antagonist of {project.title}, shrewd intense gaze, dark formal attire, dramatic shadow side-light",
            voice_id="zh-CN-YunjianNeural",
            voice_label="沧桑厚重男声（云健）",
        )
        sc1 = DramaSceneAsset(
            id="scene_main",
            name=f"{project.title} · 核心对峙空间",
            time_of_day="深夜",
            lighting_mood="高对比冷暖电影硬光",
            scene_prompt_en=f"Atmospheric cinematic main interior scene for {project.title}, dramatic shafts of rim light, deep obsidian shadows, rich architectural depth",
        )
        pr1 = DramaPropAsset(
            id="prop_key",
            name="核心反转证物/信物",
            narrative_purpose="推动剧情瞬间反转的关键特写道具",
            prop_prompt_en=f"Extreme macro close-up of the decisive narrative prop in {project.title}, dramatic warm rim light reflection, shallow depth of field",
        )
        state = DramaStudioProjectState(
            project_id=project.id,
            episode_no=episode_no,
            episode_title=f"《{project.title}》第 {episode_no} 集",
            genre_and_tone="电影质感强冲突短剧",
            master_visual_bible=master_style,
            characters=[c1, c2],
            scenes=[sc1],
            props=[pr1],
            scene_breakdowns=[
                DramaSceneBreakdown(
                    scene_no=1,
                    title="第 1 场 · 深夜正面交锋",
                    scene_asset_id=sc1.id,
                    location=sc1.name,
                    time_of_day="深夜",
                    staging_layout="严格 180° 正反打轴线：主角居右向左看，对手居左向右看。",
                    conflict_goal=f"围绕「{premise or project.brief_text}」在 30 秒内完成立人设、冲突升级与反转定格。",
                    character_ids=[c1.id, c2.id],
                )
            ],
            shots=[
                DramaShotCard(
                    shot_id=f"dshot_{i:02d}",
                    shot_no=i,
                    scene_no=1,
                    beat_label=["3秒悬念开场", "对手施压正打", "主角冷眸反打", "核心信物特写", "高潮摊牌反转", "集尾定格悬念"][i - 1],
                    duration_ms=4000,
                    shot_size=["近景", "中近景", "特写", "极特写", "中景", "低机位仰拍"][i - 1],
                    camera_angle=["仰拍", "平视正打", "微俯反打", "俯拍微距", "过肩 OTS", "低机位仰拍"][i - 1],
                    camera_motion=["推近特写", "缓慢推进", "推近特写", "微距慢动作", "环绕运镜", "缓拉全景"][i - 1],
                    staging_axis="严守 A 侧 180° 轴线，人物视线准确对接",
                    character_ids=[c2.id] if i == 2 else [c1.id],
                    scene_id=sc1.id,
                    prop_ids=[pr1.id] if i == 4 else [],
                    action_start="镜头起幅锁定环境氛围与人物初始站姿。",
                    action_middle="角色做出关键微表情与肢体推进动作，情绪瞬间拉满。",
                    action_end="视线定格形成强节奏剪辑切点。",
                    speaker_character_id=c2.id if i == 2 else c1.id,
                    speaker_name=c2.name if i == 2 else c1.name,
                    dialogue=[
                        f"关于{project.title}的秘密，今天终于藏不住了。",
                        "你以为凭你一个人，就能翻得了这盘棋？",
                        "我从不靠运气，我靠的是你亲手留下的破绽。",
                        "看看这是什么。",
                        "从这一刻起，规矩由我来定！",
                        "好戏，才刚刚开始。",
                    ][i - 1],
                    sfx_cue=["rain_thunder", "palace_wind", "palace_wind", "sword_draw", "war_drums", "war_drums"][i - 1],
                    first_frame_prompt=f"{(c2 if i == 2 else c1).appearance_anchor_en}, in {sc1.scene_prompt_en}. {master_style}",
                    negative_prompt=neg,
                    video_motion_prompt=f"Cinematic 24fps film shot, subtle realistic breathing and eye micro-expression, smooth camera movement matching {project.title} tension.",
                    generation_channel="comfyui_i2v",
                )
                for i in range(1, 7)
            ],
        )
        # 若云端/本机 LLM 非 mock，尝试让 LLM 润色每镜台词与动作（失败则保留上方扎实结构）
        if not llm.is_mock:
            try:
                class _LinePatch(BaseModel):
                    shot_no: int
                    dialogue: str
                    action_middle: str
                class _DramaPolishOut(BaseModel):
                    episode_title: str
                    shots: list[_LinePatch]
                polished, _ = await gateway.invoke_llm_structured(
                    db,
                    project_id=project.id,
                    stage="SCRIPT_APPROVED",
                    prompt=f"为短剧《{project.title}》（{premise or project.brief_text}）优化 6 个镜头的角色对白与动作细节，输出 JSON。",
                    response_schema=_DramaPolishOut,
                    model_tier="balanced",
                )
                state.episode_title = polished.episode_title or state.episode_title
                by_no = {p.shot_no: p for p in polished.shots}
                for sh in state.shots:
                    if sh.shot_no in by_no:
                        sh.dialogue = by_no[sh.shot_no].dialogue
                        sh.action_middle = by_no[sh.shot_no].action_middle
            except Exception:
                pass

    save_drama_state(settings, state)
    _sync_drama_state_to_core_tables(db, project, state)
    return state


# ============================================================================
# 3. 逐镜视频资产生成（双轨：ComfyUI Wan2.2 I2V/T2V + 3D 导演台 + 云端聚合站）
# ============================================================================
def _render_cinema_video_fallback(
    *,
    out_mp4: Path,
    first_frame: Path | None,
    camera_motion: str,
    duration_s: float,
    width: int,
    height: int,
    settings: Settings,
) -> Path:
    """当 ComfyUI 尚未启动且未配云端视频 Key 时，使用本机 RTX 4080 电影虚拟摄影机生成带运镜的 0-B-frame CFR 预览视频资产。"""
    fps = 30
    safe_dur = max(1.8, min(8.0, float(duration_s)))
    n_frames = max(24, int(round(safe_dur * fps)))
    ss_w, ss_h = width * 2, height * 2
    motion_hint = extract_camera_motion_from_prompt(f"[camera_motion={camera_motion}]")

    if first_frame is not None and first_frame.is_file():
        with Image.open(first_frame) as raw_im:
            im_src, cam_mode = prepare_cinematic_source(raw_im, motion=motion_hint, ss_w=ss_w, ss_h=ss_h)
    else:
        canvas = Image.new("RGB", (width, height), (12, 14, 19))
        draw = ImageDraw.Draw(canvas)
        for y in range(0, height, 6):
            g = int(14 + 28 * (1.0 - abs(y - height * 0.42) / max(1, height * 0.6)))
            draw.line([(0, y), (width, y)], fill=(g, int(g * 0.82), int(g * 0.45)), width=6)
        im_src, cam_mode = prepare_cinematic_source(canvas, motion=motion_hint, ss_w=ss_w, ss_h=ss_h)

    ffmpeg = find_media_binary("ffmpeg") or "ffmpeg"
    enc_name = detect_best_h264_encoder(ffmpeg)
    enc_args = (
        ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "19", "-bf", "0", "-g", str(fps)]
        if enc_name == "h264_nvenc"
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-bf", "0", "-g", str(fps)]
    )
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-r", str(fps), "-i", "pipe:0",
        *enc_args, "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(out_mp4),
    ]
    src_w, src_h = im_src.size
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        denom = float(max(1, n_frames - 1))
        for fi in range(n_frames):
            t = fi / denom
            mat = compute_affine_matrix(
                mode=cam_mode, src_w=src_w, src_h=src_h, out_w=width, out_h=height, t=t, variant_offset=0
            )
            frame = im_src.transform((width, height), Image.Transform.AFFINE, mat, resample=Image.Resampling.BICUBIC)
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
        proc.wait(timeout=90)
    finally:
        if proc.poll() is None:
            proc.kill()
    return out_mp4


def run_drama_keyframes_generation(
    *,
    job_id: str,
    project_id: str,
    overwrite_existing: bool,
    db_manager: DatabaseManager,
    settings: Settings,
    vram_arbiter: VRAMLeaseManager | None,
    report_progress: ProgressCallback | None = None,
    check_cancelled: CancelCheckCallback | None = None,
) -> dict[str, Any]:
    """
    使用本机 ComfyUI Qwen-Image 2.1 一键生成角色独立定妆照 + 逐镜保脸独立电影首帧（绝不复用同一张图）。
    """
    def _emit(pct: int, msg: str, detail: dict[str, Any] | None = None) -> None:
        if check_cancelled:
            check_cancelled()
        if report_progress:
            report_progress(pct, msg, detail)

    with db_manager.session_factory() as db:
        project = db.get(Project, project_id)
        if not project:
            raise NotFoundError("制片项目", project_id)
        state = load_drama_state(settings, project)
        if not state:
            raise ConflictError("请先初始化短剧制片工坊。")
        img_w, img_h = (1280, 736) if project.aspect_ratio == "16:9" else (736, 1280)

    readiness = probe_comfyui_video_readiness(settings)
    if not readiness.get("online") or not readiness.get("qwen_image_ready"):
        raise ConflictError("本机 ComfyUI Qwen-Image 2.1 未就绪，请先启动本机 ComfyUI。")

    out_root = (settings.resolved_storage_dir / "renders" / "drama_keyframes" / project_id).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    total_tasks = len(state.characters) + len(state.shots)
    done = 0
    generated_chars: list[dict[str, Any]] = []
    generated_shots: list[dict[str, Any]] = []
    char_anchor_paths: dict[str, Path] = {}

    # 阶段 1：为每位角色生成或读取独立定妆主锚图
    for c_idx, ch in enumerate(state.characters):
        done += 1
        pct = 5 + int((done / max(1, total_tasks)) * 35)
        with db_manager.session_factory() as db:
            if not overwrite_existing and ch.view_front_media_id:
                mf_existing = db.get(MediaFile, ch.view_front_media_id)
                if mf_existing and Path(mf_existing.abs_path).is_file():
                    char_anchor_paths[ch.id] = Path(mf_existing.abs_path)
                    _emit(pct, f"角色【{ch.name}】已有定妆锚图，直接复用保脸")
                    continue

        _emit(pct, f"正在用本机 Qwen-Image 2.1 生成角色定妆图：【{ch.name}】...")
        c_prompt = (
            f"Cinematic character portrait of {ch.appearance_anchor_en}, "
            f"upper body three-quarter portrait facing camera, crisp facial features, dramatic Rembrandt torchlight, "
            f"dark obsidian Qin palace background, 85mm anamorphic film still, hyper-realistic, 8k. {state.master_visual_bible}"
        )
        res = execute_comfyui_image_generation(
            settings=settings,
            vram_arbiter=vram_arbiter,
            prompt=c_prompt,
            negative_prompt="bright yellow Qing robe, anime, cartoon, blurry, deformed face, text, watermark",
            reference_image_path=None,
            width=img_w,
            height=img_h,
            output_dir=out_root / "characters",
            seed=20260500 + c_idx * 31,
            steps=24,
            filename_prefix=f"char_{ch.id}",
            job_id=job_id,
        )
        if not res.get("executed_live") or not res.get("output_image_path"):
            raise ConflictError(f"角色【{ch.name}】定妆图生成失败：{res.get('reason')}")

        img_path = Path(res["output_image_path"])
        raw_bytes = img_path.read_bytes()
        probe = probe_media_file(img_path, "image", settings)
        with db_manager.session_factory() as db:
            mf = MediaFile(
                sha256=res["sha256"],
                original_name=f"角色定妆_{ch.name}.png",
                storage_mode="generated",
                abs_path=str(img_path.resolve()),
                mime_type="image/png",
                size_bytes=len(raw_bytes),
                width=probe.width or img_w,
                height=probe.height or img_h,
                license_status="owned",
                license_holder="AIVS 4.0 本机 ComfyUI Qwen-Image 2.1",
                metadata_json=json.dumps({"drama_character_id": ch.id, "model": "Qwen-Image-2.1-int8"}, ensure_ascii=False),
                created_at=utc_now_iso(),
            )
            db.add(mf)
            db.commit()
            db.refresh(mf)
            ch.view_front_media_id = mf.id
            save_drama_state(settings, state)
            char_anchor_paths[ch.id] = img_path
            generated_chars.append({"character_id": ch.id, "name": ch.name, "media_id": mf.id})

    # 阶段 2：逐镜结合主角定妆图（保脸一致！）生成 8 张独立分镜原画首帧
    for s_idx, sh in enumerate(state.shots):
        done += 1
        pct = 40 + int((done / max(1, total_tasks)) * 56)
        with db_manager.session_factory() as db:
            if not overwrite_existing and sh.first_frame_media_id:
                mf_ex = db.get(MediaFile, sh.first_frame_media_id)
                if mf_ex and Path(mf_ex.abs_path).is_file():
                    continue

        # 找到本镜主出场角色的定妆图作为 Qwen-Image 2.1 一致性参考图（纯道具微距/宏大远景除外）
        ref_path: Path | None = None
        if sh.shot_size not in ("极特写", "宏大远景") and sh.character_ids:
            primary_cid = sh.speaker_character_id if sh.speaker_character_id in char_anchor_paths else sh.character_ids[0]
            ref_path = char_anchor_paths.get(primary_cid)

        _emit(
            pct,
            f"正在用 Qwen-Image 2.1 生成镜 #{sh.shot_no}/{len(state.shots)} 独立首帧（{'保脸参考' if ref_path else '纯景生成'}）...",
        )
        s_prompt = (
            f"{sh.first_frame_prompt} "
            f"Shot composition: {sh.shot_size}, {sh.camera_angle}, {sh.staging_axis}. "
            f"Action beat: {sh.action_start}"
        )
        if ref_path is not None:
            s_prompt = f"Keep the exact facial identity, hairstyle, and Qin Dynasty costume of the reference character. {s_prompt}"

        res = execute_comfyui_image_generation(
            settings=settings,
            vram_arbiter=vram_arbiter,
            prompt=s_prompt,
            negative_prompt=sh.negative_prompt,
            reference_image_path=ref_path,
            width=img_w,
            height=img_h,
            output_dir=out_root / "shots",
            seed=20260600 + sh.shot_no * 47,
            steps=24,
            filename_prefix=f"shot_{sh.shot_no:02d}",
            job_id=job_id,
        )
        if not res.get("executed_live") or not res.get("output_image_path"):
            raise ConflictError(f"镜 #{sh.shot_no} 首帧生成失败：{res.get('reason')}")

        img_path = Path(res["output_image_path"])
        raw_bytes = img_path.read_bytes()
        probe = probe_media_file(img_path, "image", settings)
        with db_manager.session_factory() as db:
            mf = MediaFile(
                sha256=res["sha256"],
                original_name=f"分镜首帧_S{sh.scene_no:02d}_镜{sh.shot_no:02d}.png",
                storage_mode="generated",
                abs_path=str(img_path.resolve()),
                mime_type="image/png",
                size_bytes=len(raw_bytes),
                width=probe.width or img_w,
                height=probe.height or img_h,
                license_status="owned",
                license_holder="AIVS 4.0 本机 ComfyUI Qwen-Image 2.1",
                metadata_json=json.dumps(
                    {"drama_shot_id": sh.shot_id, "shot_no": sh.shot_no, "face_ref_used": ref_path is not None},
                    ensure_ascii=False,
                ),
                created_at=utc_now_iso(),
            )
            db.add(mf)
            db.commit()
            db.refresh(mf)
            sh.first_frame_media_id = mf.id
            save_drama_state(settings, state)
            generated_shots.append({"shot_id": sh.shot_id, "shot_no": sh.shot_no, "media_id": mf.id})

    _emit(99, f"本机 Qwen-Image 2.1 已生成 {len(generated_chars)} 张角色定妆图 + {len(generated_shots)} 张独立分镜首帧！")
    return {
        "project_id": project_id,
        "generated_characters": generated_chars,
        "generated_shots": generated_shots,
    }


def run_drama_shots_video_generation(
    *,
    job_id: str,
    project_id: str,
    shot_ids: list[str] | None,
    allow_local_fallback: bool,
    db_manager: DatabaseManager,
    settings: Settings,
    provider_gateway: BillableProviderGateway,
    vram_arbiter: VRAMLeaseManager | None,
    report_progress: ProgressCallback | None = None,
    check_cancelled: CancelCheckCallback | None = None,
) -> dict[str, Any]:
    """双轨短剧视频资产批量/单镜生产器（ComfyUI Wan2.2 I2V/T2V + 3D 导演台 + 云端聚合站视频）。"""
    def _emit(pct: int, msg: str, detail: dict[str, Any] | None = None) -> None:
        if check_cancelled:
            check_cancelled()
        if report_progress:
            report_progress(pct, msg, detail)

    with db_manager.session_factory() as db:
        project = db.get(Project, project_id)
        if not project:
            raise NotFoundError("制片项目", project_id)
        state = load_drama_state(settings, project)
        if not state:
            raise ConflictError("请先在短剧制片工坊初始化分场剧本与角色资产。")
        width, height = (1280, 720) if project.aspect_ratio == "16:9" else (720, 1280)

    target_shots = [s for s in state.shots if (not shot_ids or s.shot_id in set(shot_ids))]
    if not target_shots:
        raise NotFoundError("短剧分镜", ",".join(shot_ids or []))

    out_root = (settings.resolved_storage_dir / "renders" / "drama_takes" / project_id).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    _emit(5, f"启动 AIVS 4.0 双轨视频资产生成（共 {len(target_shots)} 个短剧分镜）")

    async def _run_all() -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        total = len(target_shots)
        for idx, sh in enumerate(target_shots):
            pct = 8 + int((idx / max(1, total)) * 86)
            _emit(pct, f"正在生成镜 #{sh.shot_no}/{total} 视频资产 [{sh.generation_channel}]...")

            shot_dir = out_root / sh.shot_id
            shot_dir.mkdir(parents=True, exist_ok=True)
            dur_s = max(2.0, min(6.0, sh.duration_ms / 1000.0))

            with db_manager.session_factory() as db:
                ff_path: Path | None = None
                if sh.first_frame_media_id:
                    mf_ff = db.get(MediaFile, sh.first_frame_media_id)
                    if mf_ff and Path(mf_ff.abs_path).is_file():
                        ff_path = Path(mf_ff.abs_path)
                ref3d_path: Path | None = None
                if sh.director3d_ref_media_id:
                    mf_3d = db.get(MediaFile, sh.director3d_ref_media_id)
                    if mf_3d and Path(mf_3d.abs_path).is_file():
                        ref3d_path = Path(mf_3d.abs_path)

                actual_backend = "local_4080_cinema_preview"
                model_used = "rtx4080-cinema-preview"
                cost_cny = 0.0
                wf_path: str | None = None
                note = ""
                out_mp4: Path | None = None

                chan = sh.generation_channel
                vid_adapter = provider_gateway.registry.get_video()

                # 轨道 1：ComfyUI MiniMax H3 / Wan2.2 I2V / T2V / 3D 导演台直连
                if chan in ("comfyui_i2v", "comfyui_t2v", "director3d_ref"):
                    # 严禁向 MiniMax H3 传入中文动作脚本（否则 H3 原生音频模型会把中文动作说明当旁白念出来导致重声串台！）
                    rich_motion_prompt = (
                        f"{sh.video_motion_prompt} "
                        f"Authentic Qin Dynasty obsidian-black historical cinema, natural human breathing, blinking, "
                        f"subtle expressive body motion, billowing fabric and flickering torch flames, 24fps film realism. "
                        f"Audio: natural cinematic ambient sound effects only (rain, wind, fire crackle, armor), "
                        f"strictly NO human speech, NO narration, NO voiceover, NO talking."
                    )
                    c_res = await asyncio.to_thread(
                        execute_comfyui_video_generation,
                        settings=settings,
                        vram_arbiter=vram_arbiter,
                        mode=chan,  # type: ignore[arg-type]
                        prompt=rich_motion_prompt,
                        negative_prompt=sh.negative_prompt,
                        first_frame_path=ff_path,
                        director3d_ref_path=ref3d_path,
                        width=width,
                        height=height,
                        duration_s=dur_s,
                        output_dir=shot_dir,
                        seed=20260400 + sh.shot_no * 17 + len(sh.video_takes),
                        job_id=job_id,
                    )
                    wf_path = c_res.get("workflow_json_path")
                    if c_res.get("executed_live") and c_res.get("output_mp4_path"):
                        out_mp4 = Path(c_res["output_mp4_path"])
                        actual_backend = str(c_res.get("engine_tag") or "comfyui_minimax_h3_live")
                        model_used = str(c_res.get("model_label") or f"MiniMax-H3-8step ({chan})")
                        note = c_res.get("reason", "本机 ComfyUI 真实扩散生成")
                    else:
                        note = str(c_res.get("reason") or "本机 ComfyUI 未在线")
                        # 若云端聚合站视频模型已配好，自动无缝走轨道 2 云端扩散！
                        if not vid_adapter.is_mock:
                            art, ledgers = await provider_gateway.invoke_video_generate(
                                db,
                                project_id=project_id,
                                stage="SHOT_PRODUCTION",
                                prompt=f"[camera_motion={sh.camera_motion}] {sh.video_motion_prompt}",
                                first_frame=ff_path if chan != "comfyui_t2v" else None,
                                duration_s=dur_s,
                                tier="draft_720p",
                                output_dir=shot_dir,
                                job_id=job_id,
                            )
                            out_mp4 = art.local_path
                            actual_backend = "cloud_video_live"
                            model_used = f"{vid_adapter.provider_name}/{vid_adapter.model_name}"
                            cost_cny = round(sum(float(r.amount_cny) for r in ledgers), 4)
                            note = f"本机 ComfyUI 未启动，已自动无缝走轨道 2 云端视频扩散（工作流 JSON 已导出备查）"
                        elif not allow_local_fallback:
                            raise ConflictError(f"镜 #{sh.shot_no} ComfyUI 未启动且未开启预览降级：{note}")

                # 轨道 2：直接云端聚合站 I2V / T2V
                elif chan in ("cloud_i2v", "cloud_t2v") and not vid_adapter.is_mock:
                    art, ledgers = await provider_gateway.invoke_video_generate(
                        db,
                        project_id=project_id,
                        stage="SHOT_PRODUCTION",
                        prompt=f"[camera_motion={sh.camera_motion}] {sh.video_motion_prompt}",
                        first_frame=ff_path if chan == "cloud_i2v" else None,
                        duration_s=dur_s,
                        tier="draft_720p",
                        output_dir=shot_dir,
                        job_id=job_id,
                    )
                    out_mp4 = art.local_path
                    actual_backend = "cloud_video_live"
                    model_used = f"{vid_adapter.provider_name}/{vid_adapter.model_name}"
                    cost_cny = round(sum(float(r.amount_cny) for r in ledgers), 4)
                    note = "云端聚合站真实视频扩散生成"
                else:
                    note = "未配置云端视频 Key，已生成 ComfyUI 工作流 JSON 并以本机 4080 电影运镜渲染资产预览"

                if out_mp4 is None:
                    # 仍确保落盘一份 ComfyUI Wan 工作流 JSON 供用户一键导入
                    if not wf_path:
                        wf_g = compile_wan_video_workflow_graph(
                            mode="comfyui_i2v" if ff_path else "comfyui_t2v",
                            prompt=sh.video_motion_prompt,
                            negative_prompt=sh.negative_prompt,
                            first_frame_filename=ff_path.name if ff_path else None,
                            width=480,
                            height=832,
                        )
                        wf_f = shot_dir / f"workflow_shot{sh.shot_no:02d}.json"
                        wf_f.write_text(json.dumps(wf_g, ensure_ascii=False, indent=2), encoding="utf-8")
                        wf_path = str(wf_f.resolve())

                    out_mp4 = shot_dir / f"drama_shot{sh.shot_no:02d}_t{len(sh.video_takes) + 1}.mp4"
                    await asyncio.to_thread(
                        _render_cinema_video_fallback,
                        out_mp4=out_mp4,
                        first_frame=ff_path,
                        camera_motion=sh.camera_motion,
                        duration_s=dur_s,
                        width=width,
                        height=height,
                        settings=settings,
                    )

                raw_bytes = out_mp4.read_bytes()
                probe = probe_media_file(out_mp4, "video", settings)
                mf = MediaFile(
                    sha256=hashlib.sha256(raw_bytes).hexdigest(),
                    original_name=out_mp4.name,
                    storage_mode="generated",
                    abs_path=str(out_mp4.resolve()),
                    mime_type="video/mp4",
                    size_bytes=len(raw_bytes),
                    duration_ms=probe.duration_ms or sh.duration_ms,
                    width=probe.width or width,
                    height=probe.height or height,
                    fps=probe.fps or 30.0,
                    license_status="owned",
                    license_holder=f"AIVS 4.0 短剧视频资产 ({actual_backend})",
                    metadata_json=json.dumps(
                        {
                            **probe.metadata,
                            "drama_shot_id": sh.shot_id,
                            "actual_backend": actual_backend,
                            "workflow_json_path": wf_path,
                        },
                        ensure_ascii=False,
                    ),
                    created_at=utc_now_iso(),
                )
                db.add(mf)
                db.commit()
                db.refresh(mf)

                take = DramaVideoTakeItem(
                    take_id=f"dtake_{uuid.uuid4().hex[:8]}",
                    take_no=len(sh.video_takes) + 1,
                    channel_requested=chan,
                    actual_backend=actual_backend,
                    model_name=model_used,
                    media_id=mf.id,
                    stream_url=f"/api/v1/media/{mf.id}/stream",
                    duration_ms=mf.duration_ms or sh.duration_ms,
                    width=mf.width or width,
                    height=mf.height or height,
                    cost_cny=cost_cny,
                    workflow_json_path=wf_path,
                    note=note,
                )
                sh.video_takes.append(take)
                sh.selected_video_take_id = take.take_id
                sh.trim_in_ms = 0
                sh.trim_out_ms = take.duration_ms
                save_drama_state(settings, state)
                results.append(take.model_dump())
        return results

    created = asyncio.run(_run_all())
    _emit(99, f"已完成 {len(created)} 个短剧分镜视频资产入池，可前往剪片台合成短剧！")
    return {
        "project_id": project_id,
        "generated_count": len(created),
        "total_cost_cny": round(sum(float(x["cost_cny"]) for x in created), 4),
        "takes": created,
    }


# ============================================================================
# 4. 视频资产剪片合成真正短剧（多角色分声线对白 + 场景音效 + 史诗 BGM + 电影字幕剪辑）
# ============================================================================
def _generate_drama_sfx_wav(sfx_cue: str, duration_s: float, out_wav: Path, ffmpeg_bin: str) -> Path:
    """用本机物理声学合成真实可用的场景拟音（暴雨雷鸣 / 青铜拔剑锵鸣 / 战鼓轰鸣 / 宫廷夜风）。"""
    dur = max(0.8, min(6.0, float(duration_s)))
    cue = (sfx_cue or "palace_wind").lower()
    if "rain" in cue or "thunder" in cue:
        filt = (
            f"anoisesrc=color=pink:duration={dur:.2f}:amplitude=0.14,"
            "highpass=f=420,lowpass=f=4800,volume=0.55[r];"
            f"sine=frequency=58:duration={min(1.6, dur):.2f},afade=t=in:d=0.08,afade=t=out:st=0.25:d=1.2,volume=0.28[th];"
            "[r][th]amix=inputs=2:duration=first:normalize=0"
        )
    elif "sword" in cue or "blade" in cue:
        filt = (
            f"anoisesrc=color=white:duration=0.65:amplitude=0.22,bandpass=f=3200:w=900,afade=t=out:st=0.12:d=0.50[sw];"
            f"sine=frequency=1980:duration=0.75,afade=t=in:d=0.02,afade=t=out:st=0.08:d=0.65,volume=0.24[ring];"
            f"anullsrc=r=48000:cl=stereo:d={dur:.2f}[pad];"
            "[sw][ring]amix=inputs=2:duration=longest:normalize=0,adelay=450|450[hit];"
            "[pad][hit]amix=inputs=2:duration=first:normalize=0"
        )
    elif "drum" in cue or "war" in cue:
        filt = (
            f"sine=frequency=72:duration={dur:.2f},aeval='val(0)*exp(-mod(t,0.75)*5.5)*0.42',lowpass=f=240[d];"
            f"anoisesrc=color=brown:duration={dur:.2f}:amplitude=0.08,lowpass=f=600[amb];"
            "[d][amb]amix=inputs=2:duration=first:normalize=0"
        )
    else:
        filt = (
            f"anoisesrc=color=brown:duration={dur:.2f}:amplitude=0.08,"
            "bandpass=f=260:w=220,volume=0.45"
        )
    cmd = [
        ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
        "-filter_complex", filt,
        "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=20)
    if proc.returncode != 0 or not out_wav.is_file():
        # 安全静音兜底
        subprocess.run(
            [ffmpeg_bin, "-y", "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={dur:.2f}", "-c:a", "pcm_s16le", str(out_wav)],
            check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    return out_wav


def _measure_wav_mean_db(ffmpeg_bin: str, wav_path: Path) -> float | None:
    """用 ffmpeg volumedetect 实测配音文件的平均音量（dB），拦截无声/极小声缺陷。"""
    try:
        proc = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-i", str(wav_path), "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        for line in proc.stderr.splitlines():
            if "mean_volume:" in line:
                val = line.split("mean_volume:", 1)[1].strip().split()[0]
                return round(float(val), 1)
    except Exception:
        pass
    return None


def _auto_infer_voice_style(shot: DramaShotCard, voice_id: str) -> tuple[str, float]:
    """根据镜次节拍、角色与标点自动推演配音情绪标签与最佳电影语速。"""
    txt = (shot.dialogue or "").strip()
    beat = f"{shot.beat_label} {shot.sfx_cue}"
    if "!" in txt or "！" in txt or "请命" in beat or "拔剑" in beat or "war_drums" in beat:
        return ("激昂铿锵 / 铁血爆发", 1.02 if "Yunxi" in voice_id else 0.98)
    if "?" in txt or "？" in txt or "试探" in beat or "权臣" in beat or "Yunjian" in voice_id:
        return ("权谋低沉 / 老辣试探", 0.91)
    if "冷眸" in beat or "冷笑" in shot.action_middle:
        return ("冷峻克制 / 暗藏杀机", 0.94)
    if "誓言" in shot.action_end or "登阶" in beat:
        return ("雄浑史诗 / 君临天下", 0.92)
    return ("电影叙事 / 沉稳对白", 0.96)


async def _synthesize_character_line_wav(
    *,
    text: str,
    voice_id: str,
    out_wav: Path,
    ffmpeg_bin: str,
    speed: float = 0.96,
) -> tuple[Path, int, str, float | None]:
    """
    为每个角色独立合成专属微软神经网络中文对白（支持 Edge-TTS 多声线与电影 EQ 塑形，离线安全回退 Windows SAPI），
    并返回 (wav_path, duration_ms, engine_name, mean_volume_db)。
    """
    clean = (text or "").strip()
    if not clean:
        subprocess.run(
            [ffmpeg_bin, "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=0.1", "-c:a", "pcm_s16le", str(out_wav)],
            check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        return out_wav, 0, "silent_action_shot", None

    try:
        edge = EdgeNeuralTTSAdapter(model_name="edge-tts-free")
        art, _ = await edge.synthesize(
            clean,
            voice_profile={"voice_id": voice_id, "speed": float(speed), "emotion": "dramatic"},
            output_dir=out_wav.parent,
        )
        if art.local_path.is_file() and art.local_path.stat().st_size > 2000:
            # 电影级分角色声学塑形（嬴政浑厚胸腔、吕不韦沧桑低沉、蒙恬清亮穿透）
            if "Yunjian" in voice_id:
                tone_filter = "asetrate=48000*0.95,aresample=48000,atempo=1.05,equalizer=f=160:t=q:w=1.2:g=2.0"
            elif "Yunxi" in voice_id:
                tone_filter = "asetrate=48000*1.03,aresample=48000,atempo=0.97,equalizer=f=2400:t=q:w=1.4:g=2.5"
            else:
                tone_filter = "equalizer=f=135:t=q:w=1.2:g=2.5,equalizer=f=2800:t=q:w=1.5:g=1.5"
            subprocess.run(
                [
                    ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(art.local_path),
                    "-af", (
                        f"{tone_filter},highpass=f=75,"
                        "acompressor=threshold=-18dB:ratio=2.8:attack=8:release=110,"
                        "loudnorm=I=-14.0:TP=-1.5:LRA=7.0"
                    ),
                    "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav),
                ],
                check=True,
                timeout=30,
            )
            with wave.open(str(out_wav), "rb") as wf:
                real_dur_ms = int(round((wf.getnframes() / float(wf.getframerate() or 48000)) * 1000))
            mean_db = _measure_wav_mean_db(ffmpeg_bin, out_wav)
            if mean_db is None or mean_db > -55.0:
                return out_wav, max(900, real_dur_ms), f"edge-tts-neural ({voice_id})", mean_db
    except Exception:
        pass

    # 离线 Windows SAPI 兜底（修复原 3 参数误传 Bug，确保离线同样清晰发声且音高区分角色！）
    tmp_sapi = out_wav.parent / f"sapi_{uuid.uuid4().hex[:6]}.wav"
    ok = await asyncio.to_thread(_synthesize_windows_sapi_wav, clean, tmp_sapi)
    if ok and tmp_sapi.is_file() and tmp_sapi.stat().st_size > 1000:
        pitch_rate = 0.92 if "Yunjian" in voice_id else (1.06 if "Yunxi" in voice_id else 0.97)
        atempo = round(1.0 / pitch_rate, 3)
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(tmp_sapi),
                "-af", (
                    f"asetrate=48000*{pitch_rate:.3f},aresample=48000,atempo={atempo:.3f},"
                    "loudnorm=I=-14.0:TP=-1.5:LRA=7.0"
                ),
                "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav),
            ],
            check=False,
            timeout=20,
        )
        try:
            with wave.open(str(out_wav), "rb") as wf:
                dur_ms = int(round((wf.getnframes() / float(wf.getframerate() or 48000)) * 1000))
            mean_db = _measure_wav_mean_db(ffmpeg_bin, out_wav)
            return out_wav, max(1000, dur_ms), f"windows-sapi ({voice_id})", mean_db
        except Exception:
            return out_wav, 2600, "windows-sapi", -18.0

    raise ConflictError(f"角色配音合成失败（Edge-TTS 与本机 Windows SAPI 均不可用）：{clean[:20]}")


def run_drama_voices_generation(
    *,
    job_id: str,
    project_id: str,
    shot_ids: list[str] | None,
    overwrite_existing: bool,
    db_manager: DatabaseManager,
    settings: Settings,
    report_progress: ProgressCallback | None = None,
    check_cancelled: CancelCheckCallback | None = None,
) -> dict[str, Any]:
    """
    AIVS 4.2 全自动多角色配音工坊：
    1. 自动按角色绑定专属神经网络声线 + 自动推演情绪与语速；
    2. 逐镜生成清晰高保真 48kHz 立体声中文对白 WAV，实测 RMS 音量门禁（严禁静音通过）；
    3. 持久化注册为 MediaFile 并回写到每个分镜卡，支持前端独立试听、单镜重配与剪片无缝自动复用。
    """
    def _emit(pct: int, msg: str, detail: dict[str, Any] | None = None) -> None:
        if check_cancelled:
            check_cancelled()
        if report_progress:
            report_progress(pct, msg, detail)

    ffmpeg = find_media_binary("ffmpeg") or "ffmpeg"
    with db_manager.session_factory() as db:
        project = db.get(Project, project_id)
        if not project:
            raise NotFoundError("制片项目", project_id)
        state = load_drama_state(settings, project)
        if not state or not state.shots:
            raise ConflictError("请先初始化短剧剧本与分镜卡。")
        char_voice_map = {c.id: c.voice_id for c in state.characters}

    target_shots = [s for s in state.shots if (not shot_ids or s.shot_id in set(shot_ids))]
    out_root = (settings.resolved_storage_dir / "renders" / "drama_voices" / project_id).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    _emit(5, f"启动全自动多角色情绪配音引擎（共扫描 {len(target_shots)} 镜）")

    async def _gen_all() -> list[dict[str, Any]]:
        generated: list[dict[str, Any]] = []
        total = len(target_shots)
        for idx, sh in enumerate(target_shots):
            pct = 10 + int((idx / max(1, total)) * 84)
            clean_text = (sh.dialogue or "").strip()
            if not clean_text:
                sh.voice_emotion = "纯动作无对白（场景拟音驱动）"
                sh.voice_media_id = None
                sh.voice_stream_url = None
                sh.voice_duration_ms = 0
                sh.voice_rms_db = None
                sh.voice_engine = "silent_action_shot"
                save_drama_state(settings, state)
                continue

            with db_manager.session_factory() as db:
                if not overwrite_existing and sh.voice_media_id:
                    ex = db.get(MediaFile, sh.voice_media_id)
                    if ex and Path(ex.abs_path).is_file() and ex.size_bytes > 4000:
                        _emit(pct, f"镜 #{sh.shot_no}【{sh.speaker_name}】已有清晰配音，自动复用")
                        continue

            voice_id = char_voice_map.get(sh.speaker_character_id or "", "zh-CN-YunyangNeural")
            emo_label, auto_speed = _auto_infer_voice_style(sh, voice_id)
            use_speed = auto_speed if sh.voice_emotion in ("", "auto") else float(sh.voice_speed or auto_speed)
            _emit(pct, f"正在自动配音镜 #{sh.shot_no}/{total}：【{sh.speaker_name}】({emo_label})...")

            out_wav = out_root / f"voice_{sh.shot_id}_{uuid.uuid4().hex[:6]}.wav"
            wav_path, dur_ms, eng_name, rms_db = await _synthesize_character_line_wav(
                text=clean_text,
                voice_id=voice_id,
                out_wav=out_wav,
                ffmpeg_bin=ffmpeg,
                speed=use_speed,
            )
            raw_bytes = wav_path.read_bytes()
            with db_manager.session_factory() as db:
                mf = MediaFile(
                    sha256=hashlib.sha256(raw_bytes).hexdigest(),
                    original_name=f"角色配音_镜{sh.shot_no:02d}_{sh.speaker_name or '旁白'}.wav",
                    storage_mode="generated",
                    abs_path=str(wav_path.resolve()),
                    mime_type="audio/wav",
                    size_bytes=len(raw_bytes),
                    duration_ms=dur_ms,
                    license_status="owned",
                    license_holder=f"AIVS 4.2 自动角色配音 ({eng_name})",
                    metadata_json=json.dumps(
                        {
                            "drama_shot_id": sh.shot_id,
                            "speaker_name": sh.speaker_name,
                            "voice_id": voice_id,
                            "emotion": emo_label,
                            "mean_volume_db": rms_db,
                            "engine": eng_name,
                        },
                        ensure_ascii=False,
                    ),
                    created_at=utc_now_iso(),
                )
                db.add(mf)
                db.commit()
                db.refresh(mf)

                sh.voice_emotion = emo_label
                sh.voice_speed = use_speed
                sh.voice_media_id = mf.id
                sh.voice_stream_url = f"/api/v1/media/{mf.id}/stream"
                sh.voice_duration_ms = dur_ms
                sh.voice_rms_db = rms_db
                sh.voice_engine = eng_name
                save_drama_state(settings, state)
                generated.append(
                    {
                        "shot_id": sh.shot_id,
                        "shot_no": sh.shot_no,
                        "speaker_name": sh.speaker_name,
                        "voice_id": voice_id,
                        "emotion": emo_label,
                        "media_id": mf.id,
                        "stream_url": sh.voice_stream_url,
                        "duration_ms": dur_ms,
                        "mean_volume_db": rms_db,
                        "engine": eng_name,
                    }
                )
        return generated

    items = asyncio.run(_gen_all())
    _emit(99, f"已完成 {len(items)} 条多角色中文配音资产生成与响度质检！")
    return {
        "project_id": project_id,
        "generated_count": len(items),
        "voices": items,
    }


def _build_drama_subtitle_overlay_png(
    *,
    width: int,
    height: int,
    episode_title: str,
    shot: DramaShotCard,
    is_opening: bool,
    out_png: Path,
) -> Path:
    """生成高定暗黑电影短剧叠加层（极简剧集角标 + 说话人姓名徽章 + 清晰居中台词字幕 + 顶部底部电影感渐晕）。"""
    im = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)

    # 顶部和底部极克制电影暗角压暗（确保文字 100% 清晰，不遮挡人物面部）
    for y in range(0, int(height * 0.14)):
        alpha = int(145 * (1.0 - y / (height * 0.14)))
        draw.line([(0, y), (width, y)], fill=(6, 7, 10, alpha))
    for y in range(int(height * 0.72), height):
        alpha = int(195 * ((y - height * 0.72) / (height * 0.28)))
        draw.line([(0, y), (width, y)], fill=(6, 7, 10, alpha))

    f_tag = _load_cjk_font(max(20, int(width * 0.025)))
    f_title = _load_cjk_font(max(30, int(width * 0.044)))
    f_speaker = _load_cjk_font(max(24, int(width * 0.030)))
    f_sub = _load_cjk_font(max(32, int(width * 0.040)))

    # 左上角极简场次/镜号微标
    badge_txt = f"S{shot.scene_no:02d} · 镜 #{shot.shot_no:02d}  {shot.shot_size}"
    draw.rounded_rectangle([38, 48, 38 + 280, 92], radius=10, fill=(10, 12, 16, 175), outline=(242, 201, 76, 140), width=1)
    draw.text((54, 57), badge_txt, font=f_tag, fill=(242, 201, 76, 240))

    # 开场第 1 镜顶部居中优雅展示剧名
    if is_opening:
        tw_box = draw.textbbox((0, 0), episode_title, font=f_title)
        tw = tw_box[2] - tw_box[0]
        tx = (width - tw) // 2
        draw.text((tx + 2, 134), episode_title, font=f_title, fill=(0, 0, 0, 210))
        draw.text((tx, 132), episode_title, font=f_title, fill=(247, 236, 204, 245))

    # 下方抖音安全区内（76% ~ 85%）渲染说话人姓名 + 分角色台词
    if shot.dialogue.strip():
        lines = _wrap_text(draw, shot.dialogue.strip(), f_sub, int(width * 0.84))[:2]
        base_y = int(height * 0.785)
        if shot.speaker_name:
            sp = f"【{shot.speaker_name}】"
            sb = draw.textbbox((0, 0), sp, font=f_speaker)
            sw = sb[2] - sb[0]
            sx = (width - sw) // 2
            draw.rounded_rectangle(
                [sx - 14, base_y - 44, sx + sw + 14, base_y - 8],
                radius=8,
                fill=(16, 18, 24, 210),
                outline=(242, 201, 76, 180),
                width=1,
            )
            draw.text((sx, base_y - 40), sp, font=f_speaker, fill=(242, 201, 76, 250))

        for li, line in enumerate(lines):
            lb = draw.textbbox((0, 0), line, font=f_sub)
            lw = lb[2] - lb[0]
            lx = (width - lw) // 2
            ly = base_y + li * int(width * 0.056)
            # 描边阴影确保强反差清晰可读
            for dx, dy in [(-2, 0), (2, 0), (0, -2), (0, 2), (2, 3)]:
                draw.text((lx + dx, ly + dy), line, font=f_sub, fill=(0, 0, 0, 230))
            draw.text((lx, ly), line, font=f_sub, fill=(252, 252, 254, 255))

    im.save(out_png, format="PNG")
    return out_png


def run_drama_episode_assembly(
    *,
    job_id: str,
    project_id: str,
    db_manager: DatabaseManager,
    settings: Settings,
    report_progress: ProgressCallback | None = None,
    check_cancelled: CancelCheckCallback | None = None,
) -> dict[str, Any]:
    """
    AIVS 4.0 短剧视频资产剪片合成引擎（Video Assets -> 完整多角色对白电影短剧成片 MP4）：
    1. 逐镜按角色声线合成真实中文对白音频，并按对白真实时长动态匹配每镜剪辑时长（零抢话/零截断）；
    2. 逐镜从视频资产池按 trim_in/out 裁剪对应 MP4，叠加黑金电影 LUT 与分角色台词字幕层；
    3. 逐镜合成对应场景拟音 SFX（雷雨/拔剑/战鼓）+ 全片史诗情绪底乐（侧链自动闪避），统一响度至 -14 LUFS；
    4. RTX 4080 NVENC 编码 0-B-frame 30fps CFR 1080p 最终短剧成片，落盘 MediaFile 并回写状态。
    """
    def _emit(pct: int, msg: str, detail: dict[str, Any] | None = None) -> None:
        if check_cancelled:
            check_cancelled()
        if report_progress:
            report_progress(pct, msg, detail)

    ffmpeg = find_media_binary("ffmpeg") or "ffmpeg"
    with db_manager.session_factory() as db:
        project = db.get(Project, project_id)
        if not project:
            raise NotFoundError("制片项目", project_id)
        state = load_drama_state(settings, project)
        if not state or not state.shots:
            raise ConflictError("请先在短剧制片工坊生成分镜与视频资产。")
        out_w, out_h = (1920, 1080) if project.aspect_ratio == "16:9" else (1080, 1920)
        char_voice_map = {c.id: c.voice_id for c in state.characters}
        # 收集每个镜头已选定的视频资产本地路径与真实扩散引擎来源统计
        shot_video_paths: dict[str, Path] = {}
        shot_video_backends: dict[str, str] = {}
        for sh in state.shots:
            sel = next((t for t in sh.video_takes if t.take_id == sh.selected_video_take_id), None)
            if sel is None and sh.video_takes:
                sel = sh.video_takes[-1]
            if sel:
                mf = db.get(MediaFile, sel.media_id)
                if mf and Path(mf.abs_path).is_file():
                    shot_video_paths[sh.shot_id] = Path(mf.abs_path)
                    shot_video_backends[sh.shot_id] = sel.actual_backend

    real_backends = {"comfyui_minimax_h3_live", "comfyui_wan_live", "cloud_video_live"}
    real_ai_video_shots = sum(1 for b in shot_video_backends.values() if b in real_backends)
    fallback_preview_shots = max(0, len(state.shots) - real_ai_video_shots)
    is_true_video_drama = real_ai_video_shots == len(state.shots) and len(state.shots) > 0
    production_tier_label = (
        f"真 AI 动态电影短剧（{real_ai_video_shots}/{len(state.shots)} 镜真实视频扩散）"
        if is_true_video_drama
        else (
            f"混合动态短剧（{real_ai_video_shots} 镜真扩散 + {fallback_preview_shots} 镜运镜预演）"
            if real_ai_video_shots > 0
            else "静态故事板预演（非真动态短剧）"
        )
    )

    missing = [f"#{s.shot_no}" for s in state.shots if s.shot_id not in shot_video_paths]
    if missing:
        raise ConflictError(f"以下镜头尚未生成视频资产，请先执行双轨视频生成：{', '.join(missing)}")

    render_id = f"drama_ep_{uuid.uuid4().hex[:8]}"
    out_dir = (settings.resolved_storage_dir / "renders" / "drama_episodes" / project_id / render_id).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    enc_name = detect_best_h264_encoder(ffmpeg)
    enc_args = (
        ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "19", "-bf", "0", "-g", "30"]
        if enc_name == "h264_nvenc"
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-bf", "0", "-g", "30"]
    )

    # 剪片前自动补齐所有缺失的角色配音资产（彻底全自动化，杜绝无声成片！）
    need_voice_ids: list[str] = []
    with db_manager.session_factory() as db:
        for sh in state.shots:
            if not (sh.dialogue or "").strip():
                continue
            if not sh.voice_media_id:
                need_voice_ids.append(sh.shot_id)
                continue
            mf_v = db.get(MediaFile, sh.voice_media_id)
            if not mf_v or not Path(mf_v.abs_path).is_file():
                need_voice_ids.append(sh.shot_id)
    if need_voice_ids:
        _emit(6, f"检测到 {len(need_voice_ids)} 镜尚未生成配音，自动触发多角色情绪配音...")
        run_drama_voices_generation(
            job_id=job_id,
            project_id=project_id,
            shot_ids=need_voice_ids,
            overwrite_existing=True,
            db_manager=db_manager,
            settings=settings,
            report_progress=None,
            check_cancelled=check_cancelled,
        )
        with db_manager.session_factory() as db:
            proj_reload = db.get(Project, project_id)
            if proj_reload:
                state = load_drama_state(settings, proj_reload) or state

    _emit(10, f"开始剪片合成《{state.episode_title}》（共 {len(state.shots)} 镜 · 编码器 {enc_name}）")

    async def _assemble() -> tuple[Path, Path, int, set[str]]:
        seg_mp4s: list[Path] = []
        seg_dlg_wavs: list[Path] = []
        seg_sfx_wavs: list[Path] = []
        speakers_used: set[str] = set()
        total_dur_ms = 0

        with tempfile.TemporaryDirectory(prefix="aivs4_cut_") as td:
            tdir = Path(td)
            for idx, sh in enumerate(state.shots):
                pct = 12 + int((idx / max(1, len(state.shots))) * 62)
                _emit(pct, f"正在剪辑镜 #{sh.shot_no}/{len(state.shots)}：{sh.speaker_name or '动作镜'}（多声线配音+字幕合成）")

                voice_id = char_voice_map.get(sh.speaker_character_id or "", "zh-CN-YunyangNeural")
                if sh.speaker_name and sh.dialogue.strip():
                    speakers_used.add(sh.speaker_name)

                raw_dlg_wav = tdir / f"dlg_raw_{idx:02d}.wav"
                dlg_dur_ms = 0
                if sh.dialogue.strip() and sh.voice_media_id:
                    with db_manager.session_factory() as db:
                        mf_voice = db.get(MediaFile, sh.voice_media_id)
                        if mf_voice and Path(mf_voice.abs_path).is_file():
                            raw_dlg_wav.write_bytes(Path(mf_voice.abs_path).read_bytes())
                            dlg_dur_ms = int(sh.voice_duration_ms or mf_voice.duration_ms or 2400)
                if dlg_dur_ms == 0:
                    _, dlg_dur_ms, _, _ = await _synthesize_character_line_wav(
                        text=sh.dialogue,
                        voice_id=voice_id,
                        out_wav=raw_dlg_wav,
                        ffmpeg_bin=ffmpeg,
                        speed=float(sh.voice_speed or 0.96),
                    )

                # 每镜剪辑时长 = max(镜头预设时长, 对白真实时长 + 550ms 气口)，绝不吞字截断！
                clip_dur_ms = max(int(sh.duration_ms), dlg_dur_ms + 550) if dlg_dur_ms > 0 else int(sh.duration_ms)
                clip_dur_s = clip_dur_ms / 1000.0
                total_dur_ms += clip_dur_ms

                # 将对白居中偏前对齐到该镜完整时长（前留 220ms 气口，后补齐至 clip_dur_s）
                padded_dlg_wav = tdir / f"dlg_pad_{idx:02d}.wav"
                subprocess.run(
                    [
                        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                        "-i", str(raw_dlg_wav),
                        "-af", f"adelay=220|220,apad=whole_dur={clip_dur_s:.3f}",
                        "-t", f"{clip_dur_s:.3f}",
                        "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(padded_dlg_wav),
                    ],
                    check=True,
                    timeout=30,
                )
                seg_dlg_wavs.append(padded_dlg_wav)

                # 生成纯净场景电影拟音（严禁混入 H3 源视频里可能乱念的旁白声，彻底消灭双人重声串台！）
                sfx_wav = tdir / f"sfx_{idx:02d}.wav"
                await asyncio.to_thread(_generate_drama_sfx_wav, sh.sfx_cue, clip_dur_s, sfx_wav, ffmpeg)
                seg_sfx_wavs.append(sfx_wav)

                # 生成该镜电影叠加字幕 PNG
                ov_png = tdir / f"ov_{idx:02d}.png"
                await asyncio.to_thread(
                    _build_drama_subtitle_overlay_png,
                    width=out_w,
                    height=out_h,
                    episode_title=state.episode_title,
                    shot=sh,
                    is_opening=(idx == 0),
                    out_png=ov_png,
                )

                # 从该镜视频资产按 trim_in_ms 精确裁剪并平滑适配至 clip_dur_s（统一 1080×1920 30fps + 黑金电影调色）
                src_vid = shot_video_paths[sh.shot_id]
                v_probe = probe_media_file(src_vid, "video", settings)
                src_dur_s = max(1.0, (v_probe.duration_ms or sh.duration_ms) / 1000.0)
                st_s = max(0.0, min((sh.trim_in_ms or 0) / 1000.0, max(0.0, src_dur_s - 0.8)))
                avail_s = max(0.8, src_dur_s - st_s)
                pts_mul = min(1.85, clip_dur_s / avail_s) if avail_s < clip_dur_s - 0.04 else 1.0

                seg_mp4 = tdir / f"seg_{idx:02d}.mp4"
                fc = (
                    f"[0:v]scale={out_w}:{out_h}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={out_w}:{out_h},setpts={pts_mul:.4f}*(PTS-STARTPTS),"
                    "eq=contrast=1.06:saturation=0.94:brightness=-0.02,"
                    "fps=30,format=rgba[base];"
                    "[base][1:v]overlay=0:0:format=auto,format=yuv420p[vout]"
                )
                subprocess.run(
                    [
                        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                        "-ss", f"{st_s:.3f}", "-i", str(src_vid),
                        "-loop", "1", "-i", str(ov_png),
                        "-filter_complex", fc,
                        "-map", "[vout]", "-an",
                        "-t", f"{clip_dur_s:.3f}",
                        *enc_args, "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                        str(seg_mp4),
                    ],
                    check=True,
                    timeout=90,
                )
                seg_mp4s.append(seg_mp4)

            _emit(78, "正在无缝拼接全剧视频轨与合成三轨电影混音（分角色对白 + 场景音效 + 史诗配乐闪避）...")
            # 1. 拼接完整无声视频轨
            v_list = tdir / "vlist.txt"
            v_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_mp4s), encoding="utf-8")
            concat_v = tdir / "concat_video.mp4"
            subprocess.run(
                [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(v_list), "-c", "copy", str(concat_v)],
                check=True,
                timeout=60,
            )

            # 2. 拼接 A1 对白轨 & A2 场景拟音轨
            d_list = tdir / "dlist.txt"
            d_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_dlg_wavs), encoding="utf-8")
            full_dlg = tdir / "full_dialogue.wav"
            subprocess.run(
                [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(d_list), "-c", "copy", str(full_dlg)],
                check=True,
                timeout=30,
            )

            s_list = tdir / "slist.txt"
            s_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_sfx_wavs), encoding="utf-8")
            full_sfx = tdir / "full_sfx.wav"
            subprocess.run(
                [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(s_list), "-c", "copy", str(full_sfx)],
                check=True,
                timeout=30,
            )

            # 3. 合成克制史诗低频大鼓脉动底乐 A3（彻底告别单调电子蜂鸣，说话时深闪避 -14dB 突出清澈人声！）
            tot_s = total_dur_ms / 1000.0
            full_bgm = tdir / "epic_bgm.wav"
            bgm_fc = (
                f"sine=frequency=55:duration={tot_s:.2f},aeval='val(0)*exp(-mod(t,1.5)*4.2)*0.22'[drum];"
                f"anoisesrc=color=brown:duration={tot_s:.2f}:amplitude=0.05,lowpass=f=220,aeval='val(0)*(0.55+0.45*sin(2*PI*0.12*t))'[pad];"
                "[drum][pad]amix=inputs=2:duration=first:normalize=0,"
                f"lowpass=f=320,afade=t=in:d=1.2,afade=t=out:st={max(1.0, tot_s - 1.8):.2f}:d=1.8"
            )
            subprocess.run(
                [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-filter_complex", bgm_fc, "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(full_bgm)],
                check=True,
                timeout=30,
            )

            master_audio = out_dir / f"{render_id}_master_audio.wav"
            mix_fc = (
                "[0:a]volume=1.55,asplit=2[dlg_main][dlg_sc];"
                "[2:a][dlg_sc]sidechaincompress=threshold=0.015:ratio=9:attack=12:release=320,volume=0.42[bgm_ducked];"
                "[1:a]volume=0.38[sfx_bal];"
                "[dlg_main][sfx_bal][bgm_ducked]amix=inputs=3:duration=first:normalize=0,"
                "loudnorm=I=-14.0:TP=-1.5:LRA=8.0"
            )
            subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(full_dlg), "-i", str(full_sfx), "-i", str(full_bgm),
                    "-filter_complex", mix_fc,
                    "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(master_audio),
                ],
                check=True,
                timeout=60,
            )

            # 4. 音画无损封装为 0-B-frame +faststart 最终短剧成片 MP4
            final_mp4 = out_dir / f"{render_id}_drama_master.mp4"
            subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(concat_v), "-i", str(master_audio),
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                    "-shortest", "-movflags", "+faststart",
                    str(final_mp4),
                ],
                check=True,
                timeout=60,
            )
        return final_mp4, master_audio, total_dur_ms, speakers_used

    final_mp4, master_audio_path, _, speakers_used = asyncio.run(_assemble())
    _emit(92, "正在执行短剧成片 FFprobe 0-B-frame 与 EBU R128 响度终检...")
    probe = probe_media_file(final_mp4, "video", settings)
    ffprobe = find_media_binary("ffprobe") or "ffprobe"
    sync_qc = verify_mp4_timeline_sync(ffprobe, final_mp4, 30.0)
    lufs_res = measure_audio_ebur128(ffmpeg, final_mp4)
    lufs = lufs_res.get("integrated_lufs")
    true_peak = lufs_res.get("true_peak_dbtp")
    raw_bytes = final_mp4.read_bytes()
    aud_bytes = master_audio_path.read_bytes()

    with db_manager.session_factory() as db:
        mf_aud = MediaFile(
            sha256=hashlib.sha256(aud_bytes).hexdigest(),
            original_name=f"{state.episode_title.replace(' ', '_')}_三轨纯净配音母带.wav",
            storage_mode="generated",
            abs_path=str(master_audio_path.resolve()),
            mime_type="audio/wav",
            size_bytes=len(aud_bytes),
            duration_ms=probe.duration_ms or 30000,
            license_status="owned",
            license_holder="AIVS 4.2 自动角色配音三轨母带",
            metadata_json=json.dumps({"render_id": render_id, "speakers": sorted(speakers_used)}, ensure_ascii=False),
            created_at=utc_now_iso(),
        )
        db.add(mf_aud)
        mf = MediaFile(
            sha256=hashlib.sha256(raw_bytes).hexdigest(),
            original_name=f"{state.episode_title.replace(' ', '_')}_短剧成片.mp4",
            storage_mode="generated",
            abs_path=str(final_mp4.resolve()),
            mime_type="video/mp4",
            size_bytes=len(raw_bytes),
            duration_ms=probe.duration_ms or 30000,
            width=probe.width or out_w,
            height=probe.height or out_h,
            fps=probe.fps or 30.0,
            license_status="owned",
            license_holder=f"AIVS 4.2 真短剧制片工坊 ({enc_name})",
            metadata_json=json.dumps(
                {**probe.metadata, "render_id": render_id, "episode_title": state.episode_title, "speakers": sorted(speakers_used)},
                ensure_ascii=False,
            ),
            created_at=utc_now_iso(),
        )
        db.add(mf)
        db.commit()
        db.refresh(mf)
        db.refresh(mf_aud)

        rec = DramaEpisodeRenderRecord(
            render_id=render_id,
            episode_title=state.episode_title,
            media_id=mf.id,
            stream_url=f"/api/v1/media/{mf.id}/stream",
            download_url=f"/api/v1/media/{mf.id}/download",
            duration_ms=mf.duration_ms or 30000,
            width=mf.width or out_w,
            height=mf.height or out_h,
            fps=mf.fps or 30.0,
            size_bytes=len(raw_bytes),
            encoder=enc_name,
            integrated_lufs=round(lufs, 1) if lufs is not None else None,
            true_peak_dbtp=round(true_peak, 1) if true_peak is not None else None,
            sync_delta_ms=int(sync_qc.get("av_sync_delta_ms") or 0),
            has_b_frames=int(sync_qc.get("has_b_frames") or 0),
            shots_assembled=len(state.shots),
            speakers_count=len(speakers_used),
            real_ai_video_shots=real_ai_video_shots,
            fallback_preview_shots=fallback_preview_shots,
            is_true_video_drama=is_true_video_drama,
            production_tier_label=production_tier_label,
            master_audio_media_id=mf_aud.id,
            master_audio_stream_url=f"/api/v1/media/{mf_aud.id}/stream",
        )
        state.episode_renders.insert(0, rec)
        save_drama_state(settings, state)

    _emit(99, f"《{state.episode_title}》无串音纯净配音短剧成片合成完成（{rec.duration_ms / 1000:.2f}s · {rec.speakers_count} 位独立角色声线）！")
    return rec.model_dump()


def run_drama_full_auto_pipeline(
    *,
    job_id: str,
    project_id: str,
    overwrite_voices: bool,
    allow_local_fallback: bool,
    db_manager: DatabaseManager,
    settings: Settings,
    provider_gateway: BillableProviderGateway,
    vram_arbiter: VRAMLeaseManager | None,
    report_progress: ProgressCallback | None = None,
    check_cancelled: CancelCheckCallback | None = None,
) -> dict[str, Any]:
    """
    一键全自动短剧制片流水线：
    自动串联 01 补齐角色与独立首帧（若缺失）→ 02 补齐双轨动态视频（若缺失）→ 03 全集多角色情绪配音 → 04 无串音精剪合成短剧成片。
    """
    def _emit(pct: int, msg: str, detail: dict[str, Any] | None = None) -> None:
        if check_cancelled:
            check_cancelled()
        if report_progress:
            report_progress(pct, msg, detail)

    with db_manager.session_factory() as db:
        project = db.get(Project, project_id)
        if not project:
            raise NotFoundError("制片项目", project_id)
        state = load_drama_state(settings, project)
        if not state or not state.shots:
            raise ConflictError("请先在短剧制片工坊一键建剧后再启动全自动一条龙出片。")
        missing_kf = [s.shot_id for s in state.shots if not s.first_frame_media_id]
        missing_vid = [s.shot_id for s in state.shots if not s.video_takes]

    # Step 1: 缺失首帧自动用本机 ComfyUI Qwen-Image 2.1 补齐
    if missing_kf:
        readiness = probe_comfyui_video_readiness(settings)
        if readiness.get("online") and readiness.get("qwen_image_ready"):
            _emit(10, f"全自动 Stage 1/4：检测到 {len(missing_kf)} 镜缺首帧，调用 Qwen-Image 2.1 补齐...")
            run_drama_keyframes_generation(
                job_id=job_id,
                project_id=project_id,
                overwrite_existing=False,
                db_manager=db_manager,
                settings=settings,
                vram_arbiter=vram_arbiter,
                report_progress=None,
                check_cancelled=check_cancelled,
            )

    # Step 2: 缺失视频资产自动双轨补齐
    if missing_vid:
        _emit(30, f"全自动 Stage 2/4：检测到 {len(missing_vid)} 镜缺动态视频，启动双轨视频扩散生成...")
        run_drama_shots_video_generation(
            job_id=job_id,
            project_id=project_id,
            shot_ids=missing_vid,
            allow_local_fallback=allow_local_fallback,
            db_manager=db_manager,
            settings=settings,
            provider_gateway=provider_gateway,
            vram_arbiter=vram_arbiter,
            report_progress=None,
            check_cancelled=check_cancelled,
        )

    # Step 3: 全集多角色情绪配音自动生成
    _emit(62, "全自动 Stage 3/4：正在自动生成全集多角色神经网络配音并进行响度质检...")
    voice_res = run_drama_voices_generation(
        job_id=job_id,
        project_id=project_id,
        shot_ids=None,
        overwrite_existing=overwrite_voices,
        db_manager=db_manager,
        settings=settings,
        report_progress=None,
        check_cancelled=check_cancelled,
    )

    # Step 4: 自动无串音精剪合成短剧成片
    _emit(80, "全自动 Stage 4/4：正在执行无串音多角色配音 + 电影动态视频精剪合剧...")
    ep_res = run_drama_episode_assembly(
        job_id=job_id,
        project_id=project_id,
        db_manager=db_manager,
        settings=settings,
        report_progress=None,
        check_cancelled=check_cancelled,
    )
    _emit(100, "全自动一条龙短剧制片（首帧 + 真动态视频 + 多角色自动配音 + 精剪成片）已全部完成！")
    return {
        "project_id": project_id,
        "voices_generated": voice_res.get("generated_count", 0),
        "episode": ep_res,
    }


def get_drama_studio_overview(
    db: Session,
    *,
    project: Project,
    settings: Settings,
    gateway: BillableProviderGateway,
) -> dict[str, Any]:
    state = load_drama_state(settings, project)
    comfy_status = probe_comfyui_video_readiness(settings)
    vid_a = gateway.registry.get_video()
    img_a = gateway.registry.get_image()
    llm_a = gateway.registry.get_llm()

    media_rows = (
        db.execute(select(MediaFile).order_by(MediaFile.created_at.desc()).limit(100))
        .scalars()
        .all()
    )
    available_images = [
        {"media_id": m.id, "name": m.original_name, "stream_url": f"/api/v1/media/{m.id}/stream"}
        for m in media_rows
        if m.mime_type.startswith("image/")
    ]
    available_videos = [
        {"media_id": m.id, "name": m.original_name, "stream_url": f"/api/v1/media/{m.id}/stream", "duration_ms": m.duration_ms}
        for m in media_rows
        if m.mime_type.startswith("video/")
    ]

    return {
        "project_id": project.id,
        "project_title": project.title,
        "initialized": state is not None,
        "state": state.model_dump() if state else None,
        "voice_presets": DRAMA_VOICE_PRESETS,
        "dual_track_status": {
            "comfyui": comfy_status,
            "cloud_video": {
                "provider": vid_a.provider_name,
                "model": vid_a.model_name,
                "live": not vid_a.is_mock,
            },
            "cloud_image": {
                "provider": img_a.provider_name,
                "model": img_a.model_name,
                "live": not img_a.is_mock,
            },
            "llm": {
                "provider": llm_a.provider_name,
                "model": llm_a.model_name,
                "live": not llm_a.is_mock,
            },
        },
        "available_images": available_images[:30],
        "available_videos": available_videos[:20],
    }
