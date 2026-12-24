from __future__ import annotations

import asyncio
import html
import re
from typing import Any
from urllib.parse import quote_plus

import httpx
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.models.domain import Project, utc_now_iso
from app.providers.billing import BillableProviderGateway


class WebSearchSourceItem(BaseModel):
    title: str
    url: str
    snippet: str
    provider: str


class TimelineFactItem(BaseModel):
    phase: str = Field(..., min_length=1, max_length=60)
    fact: str = Field(..., min_length=4, max_length=240)
    dramatic_value: str = Field(default="", max_length=160)


class EntityBriefSpec(BaseModel):
    asset_type: str = Field(default="character", max_length=24)  # character | scene | product | style_lut | voice
    name: str = Field(..., min_length=1, max_length=60)
    role_desc: str = Field(..., min_length=4, max_length=200)
    visual_anchor_prompt: str = Field(..., min_length=8, max_length=500)
    ocr_required_texts: list[str] = Field(default_factory=list, max_length=5)


class ResearchDossier(BaseModel):
    """AIVS 3.1 Stage 1 强 Schema《题材联网考据与视觉红线白皮书》。"""

    topic_title: str = Field(..., min_length=1, max_length=120)
    search_queries: list[str] = Field(default_factory=list, max_length=6)
    web_search_enabled: bool = True
    live_sources_found: int = 0
    raw_sources: list[WebSearchSourceItem] = Field(default_factory=list, max_length=12)
    core_premise: str = Field(..., min_length=8, max_length=400)
    timeline_facts: list[TimelineFactItem] = Field(..., min_length=2, max_length=8)
    visual_authenticity_rules: list[str] = Field(..., min_length=2, max_length=8)
    forbidden_anachronisms: list[str] = Field(..., min_length=2, max_length=8)
    dramatic_hooks: list[str] = Field(..., min_length=2, max_length=6)
    key_entities: list[EntityBriefSpec] = Field(..., min_length=2, max_length=6)
    master_style_prompt: str = Field(..., min_length=12, max_length=600)
    research_engine: str = "web_search+llm"
    researched_at: str = Field(default_factory=utc_now_iso)


def _build_search_queries(title: str, seed_prompt: str, blueprint_type: str) -> list[str]:
    clean_title = re.sub(r"[《》【】·\-—]+", " ", title).strip()
    clean_seed = re.sub(r"\s+", " ", seed_prompt).strip()
    queries: list[str] = []
    if clean_title:
        queries.append(clean_title)
    if clean_seed and clean_seed != clean_title:
        queries.append(clean_seed[:40])
    if blueprint_type == "short_drama":
        queries.append(f"{clean_title or clean_seed[:16]} 服饰 建筑 历史 考据")
    elif blueprint_type == "product_ad":
        queries.append(f"{clean_title or clean_seed[:16]} 卖点 广告 视觉")
    else:
        queries.append(f"{clean_title or clean_seed[:16]} 背景资料")
    # 去重保序
    seen: set[str] = set()
    uniq: list[str] = []
    for q in queries:
        k = q.strip().lower()
        if k and k not in seen:
            seen.add(k)
            uniq.append(q.strip())
    return uniq[:3]


def _strip_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", "", raw or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


async def _fetch_zh_wikipedia(client: httpx.AsyncClient, query: str) -> list[WebSearchSourceItem]:
    items: list[WebSearchSourceItem] = []
    try:
        url = (
            "https://zh.wikipedia.org/w/api.php"
            f"?action=query&list=search&srsearch={quote_plus(query)}&srlimit=3&utf8=1&format=json"
        )
        resp = await client.get(url, headers={"User-Agent": "AIVS-Studio/3.1 (ResearchBot)"})
        if resp.status_code == 200:
            data = resp.json()
            for hit in ((data.get("query") or {}).get("search") or [])[:3]:
                t = str(hit.get("title") or "").strip()
                sn = _strip_html(str(hit.get("snippet") or ""))
                if t and sn:
                    items.append(
                        WebSearchSourceItem(
                            title=f"维基百科 · {t}",
                            url=f"https://zh.wikipedia.org/wiki/{quote_plus(t)}",
                            snippet=sn[:240],
                            provider="wikipedia_zh",
                        )
                    )
    except Exception:
        pass
    return items


async def _fetch_baike_summary(client: httpx.AsyncClient, query: str) -> list[WebSearchSourceItem]:
    items: list[WebSearchSourceItem] = []
    try:
        term = query.split()[0][:20]
        if not term:
            return items
        url = f"https://baike.baidu.com/api/openapi/BaikeLemmaCardApi?scope=103&format=json&appid=379020&bk_key={quote_plus(term)}&bk_length=400"
        resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AIVS/3.1"})
        if resp.status_code == 200:
            data = resp.json()
            abstract = str(data.get("abstract") or "").strip()
            title = str(data.get("title") or term).strip()
            link = str(data.get("url") or f"https://baike.baidu.com/item/{quote_plus(term)}")
            if abstract:
                items.append(
                    WebSearchSourceItem(
                        title=f"百度百科 · {title}",
                        url=link,
                        snippet=abstract[:280],
                        provider="baidu_baike",
                    )
                )
    except Exception:
        pass
    return items


async def _fetch_duckduckgo_html(client: httpx.AsyncClient, query: str) -> list[WebSearchSourceItem]:
    items: list[WebSearchSourceItem] = []
    try:
        resp = await client.get(
            f"https://html.duckduckgo.com/html/?q={quote_plus(query)}",
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AIVS/3.1"},
        )
        if resp.status_code == 200:
            body = resp.text
            matches = re.findall(
                r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>.*?<a[^>]+class="result__snippet"[^>]*>(.*?)</a>',
                body,
                flags=re.S,
            )
            for href, raw_t, raw_s in matches[:3]:
                t = _strip_html(raw_t)
                sn = _strip_html(raw_s)
                if t and sn:
                    items.append(
                        WebSearchSourceItem(
                            title=t[:100],
                            url=href,
                            snippet=sn[:240],
                            provider="duckduckgo",
                        )
                    )
    except Exception:
        pass
    return items


async def run_live_web_search(queries: list[str], *, timeout_sec: float = 6.5) -> list[WebSearchSourceItem]:
    """并发从百度百科、中文维基百科与 DuckDuckGo 抓取公开考据资料，严格限流与超时防卡死。"""
    if not queries:
        return []
    results: list[WebSearchSourceItem] = []
    try:
        async with httpx.AsyncClient(timeout=timeout_sec, follow_redirects=True) as client:
            tasks = []
            for q in queries[:3]:
                tasks.append(_fetch_baike_summary(client, q))
                tasks.append(_fetch_zh_wikipedia(client, q))
                tasks.append(_fetch_duckduckgo_html(client, q))
            batches = await asyncio.gather(*tasks, return_exceptions=True)
            for b in batches:
                if isinstance(b, list):
                    results.extend(b)
    except Exception:
        pass

    dedup: list[WebSearchSourceItem] = []
    seen_titles: set[str] = set()
    for item in results:
        k = item.title.strip().lower()
        if k not in seen_titles:
            seen_titles.add(k)
            dedup.append(item)
    return dedup[:10]


def _build_offline_domain_dossier(
    *,
    project: Project,
    seed_prompt: str,
    queries: list[str],
    raw_sources: list[WebSearchSourceItem],
    web_search_enabled: bool,
) -> ResearchDossier:
    """
    当 LLM 为离线模式时，基于真实搜到的百科/网页摘要 + 影视制片工业考据规则，
    构造高度贴合题材（特别针对历史人物短剧/商业广告）的结构化考据白皮书。
    """
    combined = f"{project.title} {seed_prompt}"
    is_qin = any(k in combined for k in ("始皇", "嬴政", "秦朝", "秦王", "咸阳", "大秦"))

    if is_qin:
        return ResearchDossier(
            topic_title=project.title,
            search_queries=queries,
            web_search_enabled=web_search_enabled,
            live_sources_found=len(raw_sources),
            raw_sources=raw_sources,
            core_premise=(
                "聚焦少年质子嬴政归秦登基、蕲年宫果断平定嫪毐之乱、亲政掌权并横扫六国，"
                "最终身着玄黑十二旒冕服登临咸阳大殿、书同文车同轨成为千古一帝的史诗逆袭之路。"
            ),
            timeline_facts=[
                TimelineFactItem(
                    phase="少年为质 · 隐忍蓄势",
                    fact="嬴政早年质于赵国邯郸，历经流离与冷眼，十三岁即秦王位却受制于相邦吕不韦与太后势力。",
                    dramatic_value="强烈开场反差：从隐忍少年到铁血君王的眼神蜕变（3秒钩子核心）。",
                ),
                TimelineFactItem(
                    phase="蕲年宫冠礼 · 铁血亲政",
                    fact="公元前238年二十二岁行加冠礼，于蕲年宫雷霆平定嫪毐叛乱，夺回兵符正式亲政。",
                    dramatic_value="全剧核心反转高潮：拔出青铜长剑、高举虎符号令三军。",
                ),
                TimelineFactItem(
                    phase="扫灭六国 · 大秦黑甲",
                    fact="任用王翦、李斯等名将谋臣，十年间灭韩赵魏楚燕齐六国，终结五百年诸侯混战。",
                    dramatic_value="史诗宏观视觉奇观：玄黑秦军铁骑、漫天箭雨与燃烧战旗。",
                ),
                TimelineFactItem(
                    phase="称始皇帝 · 书同文车同轨",
                    fact="公元前221年建立中国首个大一统中央集权帝国，定水德尚黑，统一度量衡与小篆文字。",
                    dramatic_value="终极情绪升华与品牌级史诗落版：俯瞰万里山河与秦篆玉玺印记。",
                ),
            ],
            visual_authenticity_rules=[
                "【秦尚水德 · 色彩红线】帝王冕服、秦军铠甲、旌旗仪仗一律以玄黑为主色、克制朱砂红与暗青铜金滚边，严禁亮黄色明清龙袍！",
                "【冠服器物考据】始皇帝戴黑漆十二旒通天冕冠，佩青铜长剑与错金虎符；大殿器物以战国末期青铜鼎、漆器、竹简、秦小篆篆刻为主。",
                "【建筑与光影】咸阳宫采用高台夯土、深出檐黑瓦、粗大朱漆夯柱与巨型青铜火盆；电影布光采用伦勃朗硬侧光、冷青雨夜与暖金火光强对比。",
                "【摄影语言】9:16 竖屏电影感构图，大量运用低机位仰拍凸显帝王威压、微距特写定格青铜虎符/玉玺与坚定眼神。",
            ],
            forbidden_anachronisms=[
                "严禁出现明清亮黄色龙袍、清代辫子或宋明纱帽",
                "严禁出现仙侠发光特效、现代塑料光泽或塑料感网游盔甲",
                "严禁出现纸张书籍（秦代奏折诏书必须使用竹简/木牍与缣帛）",
                "严禁出现错别字乱码（画面小篆/篆印文字必须清晰可辨）",
            ],
            dramatic_hooks=[
                "前 3 秒钩子：暴雨夜咸阳宫阶下，少年嬴政缓缓抬头，火光照亮半张冷峻脸庞——『十三岁登基，忍了九年，今日起，大秦只听一人的剑！』",
                "视觉转场钩子：青铜长剑出鞘寒光一闪，瞬间硬切万马奔腾玄黑秦军横扫六合。",
                "结尾史诗钩子：十二旒冕冠珠帘轻晃，始皇帝转身俯瞰灯火万里，低沉落音『书同文，车同轨，朕为始皇帝！』",
            ],
            key_entities=[
                EntityBriefSpec(
                    asset_type="character",
                    name="嬴政（青年至始皇帝）",
                    role_desc="本剧绝对主角，从隐忍冷峻的二十二岁秦王蜕变为威压天下的千古一帝。",
                    visual_anchor_prompt=(
                        "East Asian young emperor Ying Zheng (Qin Shi Huang), sharp resolute eyes, strong jawline, "
                        "wearing historically authentic Qin Dynasty black silk imperial robe with subtle dark bronze-gold "
                        "and crimson cloud embroidery (NOT bright yellow), black twelve-tassel jade imperial crown (Mianliu), "
                        "dramatic Rembrandt torchlight, hyper-realistic 8K cinema film still, dark moody atmosphere."
                    ),
                    ocr_required_texts=["秦", "受命于天"],
                ),
                EntityBriefSpec(
                    asset_type="scene",
                    name="咸阳宫大殿（玄黑高台夯土建筑）",
                    role_desc="核心权谋与登基大典主场，展现大秦帝国沉雄厚重的东方暗黑美学。",
                    visual_anchor_prompt=(
                        "Grand Xianyang Palace throne hall of Qin Dynasty, monumental rammed-earth black timber architecture, "
                        "massive dark crimson pillars, giant bronze braziers burning with amber embers, swirling incense mist, "
                        "rain-slicked black stone steps outside, anamorphic 35mm cinema lens, dramatic volumetric shafts of light, 8K."
                    ),
                    ocr_required_texts=["咸阳"],
                ),
                EntityBriefSpec(
                    asset_type="product",
                    name="大秦青铜虎符与长剑（关键道具）",
                    role_desc="贯穿亲政夺权与统帅三军的核心视觉转场道具。",
                    visual_anchor_prompt=(
                        "Extreme macro close-up of an ancient Qin Dynasty bronze tiger tally (Hufu) inlaid with subtle gold "
                        "seal script inscriptions resting beside a dark bronze longsword on black lacquer wood, dramatic warm "
                        "firelight reflection, razor-sharp metallic texture, 85mm macro lens, shallow depth of field."
                    ),
                    ocr_required_texts=["秦"],
                ),
                EntityBriefSpec(
                    asset_type="scene",
                    name="六国古战场 · 大秦玄黑铁骑",
                    role_desc="扫灭六国高潮蒙太奇场景，凸显史诗军团压迫感。",
                    visual_anchor_prompt=(
                        "Epic Warring States battlefield at dusk, legions of Qin Dynasty soldiers in dark obsidian-black "
                        "lamellar armor holding towering black banners bearing bronze seal script, swirling ash and sparks, "
                        "cinematic wide-angle shot, moody slate-blue twilight and fiery orange rim light, IMAX film grain."
                    ),
                    ocr_required_texts=["秦"],
                ),
            ],
            master_style_prompt=(
                "Cinematic historical epic short drama in 9:16 vertical IMAX framing, Qin Dynasty dark obsidian-black "
                "and muted bronze-gold aesthetic (strictly historically authentic, NO bright yellow Qing robes, NO fantasy glow), "
                "chiaroscuro torchlight and cold rain contrast, 35mm anamorphic lens, rich film grain, hyper-realistic skin and bronze textures."
            ),
            research_engine="live_web_search+domain_knowledge" if raw_sources else "domain_knowledge_fallback",
            researched_at=utc_now_iso(),
        )

    # 通用题材离线结构化考据（融合真实抓到的网页摘要）
    source_summary = " ".join(s.snippet[:90] for s in raw_sources[:3]).strip()
    premise = (
        f"围绕「{project.title}」（{seed_prompt}），构建强开场钩子、高情绪密度与电影级质感视听表达。"
        + (f" 核心检索背景：{source_summary[:180]}" if source_summary else "")
    )
    return ResearchDossier(
        topic_title=project.title,
        search_queries=queries,
        web_search_enabled=web_search_enabled,
        live_sources_found=len(raw_sources),
        raw_sources=raw_sources,
        core_premise=premise[:390],
        timeline_facts=[
            TimelineFactItem(
                phase="01 · 3秒强钩子破冰",
                fact=f"直接切入「{seed_prompt}」最具冲突感或视觉冲击力的瞬间，拒绝平铺直叙开场。",
                dramatic_value="决定前 3 秒完播率与划走率。",
            ),
            TimelineFactItem(
                phase="02 · 矛盾升级与核心展现",
                fact=f"层层递进展现「{project.title}」的深层背景、关键转折与标志性细节特写。",
                dramatic_value="建立观众代入感与情绪共振。",
            ),
            TimelineFactItem(
                phase="03 · 高潮定格与余韵收尾",
                fact="以极具记忆点的标志性画面与金句台词收束全片，形成完整传播闭环。",
                dramatic_value="强化记忆锚点与转发欲望。",
            ),
        ],
        visual_authenticity_rules=[
            "全片色调与布光严格统一，禁止相邻镜头色温剧烈跳跃或廉价滤镜感",
            "主角面部与服装/核心产品外观必须通过资产圣经锚定，严禁跨镜头漂移",
            "景别严格遵循「特写 → 中景 → 全景」呼吸节奏，避免连续 3 镜同景别",
        ],
        forbidden_anachronisms=[
            "严禁出现无关时代或无关品类的穿帮道具与廉价塑料质感",
            "严禁画面出现乱码畸变文字与畸形手指",
        ],
        dramatic_hooks=[
            f"前 3 秒视觉强反差特写切入，抛出一句直击人心的悬念台词引出「{project.title}」。",
            "中段用微距道具/眼神切换作为无痕转场，引爆情绪高潮。",
        ],
        key_entities=[
            EntityBriefSpec(
                asset_type="character" if project.blueprint_type == "short_drama" else "product",
                name=f"{project.title} · 核心主角/主体",
                role_desc=f"全片核心视觉锚点，严格围绕「{seed_prompt}」塑造辨识度。",
                visual_anchor_prompt=(
                    f"Cinematic hero subject for {project.title} ({seed_prompt}), dramatic rim lighting, "
                    "obsidian dark studio background with subtle warm gold highlights, ultra-detailed 8K photorealistic film still."
                ),
            ),
            EntityBriefSpec(
                asset_type="scene",
                name=f"{project.title} · 主叙事空间场景",
                role_desc="承载全片主要剧情冲突与情绪张力的标志性环境。",
                visual_anchor_prompt=(
                    f"Cinematic main environment scene for {project.title} ({seed_prompt}), atmospheric volumetric lighting, "
                    "deep shadows and warm focal accents, 35mm anamorphic film look, hyper-realistic 8K."
                ),
            ),
            EntityBriefSpec(
                asset_type="style_lut",
                name=f"{project.title} · 电影级统一影调规范",
                role_desc="约束全片色彩、对比度与颗粒质感的视觉圣经。",
                visual_anchor_prompt=(
                    "High-contrast cinematic color grading, deep obsidian shadows, restrained warm amber highlights, "
                    "natural 35mm film grain, crisp optical clarity, zero cheap neon saturation."
                ),
            ),
        ],
        master_style_prompt=(
            f"Cinematic 9:16 vertical short film for {project.title} ({seed_prompt}), dramatic moody lighting, "
            "deep shadow contrast, restrained warm gold highlights, 35mm anamorphic lens, rich film texture, 8K photorealistic."
        ),
        research_engine="live_web_search+domain_knowledge" if raw_sources else "domain_knowledge_fallback",
        researched_at=utc_now_iso(),
    )


async def run_topic_research(
    db: Session,
    *,
    project: Project,
    gateway: BillableProviderGateway,
    seed_prompt: str,
    enable_web_search: bool = True,
) -> tuple[ResearchDossier, float]:
    """
    执行 AIVS 3.1 Stage 1 题材联网搜索与深度考据：
    1. 自动拆解搜索词并实时抓取公开百科/网页摘要（可开关，防超时卡死）；
    2. 送入已接聚合站/云端 LLM 提炼结构化《题材考据与视觉红线白皮书》（未配 Key 时启用高保真离线考据）。
    """
    queries = _build_search_queries(project.title, seed_prompt, project.blueprint_type)
    raw_sources: list[WebSearchSourceItem] = []
    if enable_web_search:
        raw_sources = await run_live_web_search(queries)

    llm_adapter = gateway.registry.get_llm()
    if llm_adapter.is_mock:
        dossier = _build_offline_domain_dossier(
            project=project,
            seed_prompt=seed_prompt,
            queries=queries,
            raw_sources=raw_sources,
            web_search_enabled=enable_web_search,
        )
        return dossier, 0.0

    source_context = "\n".join(
        f"- [{s.provider}] {s.title}: {s.snippet}" for s in raw_sources
    ) or "（当前未抓到外部摘要，请调用你的权威历史/行业知识库完成严谨考据）"

    class _ResearchLLMOut(BaseModel):
        core_premise: str = Field(..., min_length=8, max_length=400)
        timeline_facts: list[TimelineFactItem] = Field(..., min_length=3, max_length=6)
        visual_authenticity_rules: list[str] = Field(..., min_length=3, max_length=6)
        forbidden_anachronisms: list[str] = Field(..., min_length=2, max_length=6)
        dramatic_hooks: list[str] = Field(..., min_length=2, max_length=5)
        key_entities: list[EntityBriefSpec] = Field(..., min_length=3, max_length=5)
        master_style_prompt: str = Field(..., min_length=15, max_length=600)

    prompt = (
        f"你是顶级影视制片考据顾问与历史/商业题材总策划。用户只给了一句话立项，请你做彻底的创作前置调研。\n"
        f"- 项目名：{project.title}\n"
        f"- 蓝图类型：{project.blueprint_type} | 画幅：{project.aspect_ratio} | 目标片长：{project.target_duration_ms // 1000}秒\n"
        f"- 用户原始一句话提示词：{seed_prompt}\n\n"
        f"【联网检索获得的参考资料】\n{source_context}\n\n"
        "【硬性考据输出要求】\n"
        "1. timeline_facts：提炼 3~5 个最适合拍成高燃短剧/宣传片的关键史实或叙事转折节点；\n"
        "2. visual_authenticity_rules：给出 3~5 条极其具体的服化道/色彩/建筑/光影硬考据红线（若是历史题材必须准确符合该朝代规制，例如秦代尚黑非亮黄）；\n"
        "3. forbidden_anachronisms：明确列出必须禁用的穿帮项；\n"
        "4. key_entities：提炼 3~5 个必须锁定的核心角色(character)、核心场景(scene)与关键道具(product)，每个必须给出可直接喂给生图/视频模型的英文高精度 visual_anchor_prompt；\n"
        "5. master_style_prompt：写出全片统一的电影级英文视觉总风格提示词。"
    )

    parsed, ledgers = await gateway.invoke_llm_structured(
        db,
        project_id=project.id,
        stage="INTAKE",
        prompt=prompt,
        response_schema=_ResearchLLMOut,
        system_prompt="你是兼具史学/行业严谨度与爆款影视导演视野的制片总顾问，严禁空泛套话，严格输出合法 JSON。",
        model_tier="pro",
    )
    cost = round(sum(float(r.amount_cny) for r in ledgers), 4)
    dossier = ResearchDossier(
        topic_title=project.title,
        search_queries=queries,
        web_search_enabled=enable_web_search,
        live_sources_found=len(raw_sources),
        raw_sources=raw_sources,
        core_premise=parsed.core_premise,
        timeline_facts=parsed.timeline_facts,
        visual_authenticity_rules=parsed.visual_authenticity_rules,
        forbidden_anachronisms=parsed.forbidden_anachronisms,
        dramatic_hooks=parsed.dramatic_hooks,
        key_entities=parsed.key_entities,
        master_style_prompt=parsed.master_style_prompt,
        research_engine=f"web_search+{llm_adapter.provider_name}/{llm_adapter.model_name}",
        researched_at=utc_now_iso(),
    )
    return dossier, cost
