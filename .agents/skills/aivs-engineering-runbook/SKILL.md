---
name: aivs-engineering-runbook
description: >-
  AIVS 2.0 项目专属工程实施与避坑手册。当在 AIVS 工作区开发或调试 FastAPI/SQLAlchemy/SQLite WAL 后端、
  编写 ProviderAdapter/聚合网关/Skill 路由与并发预算计费测试、实现 Next.js SSE/Range 206 流媒体联调、
  开发动态金属水银按钮/底部悬浮胶囊/Three.js 3D 导演台、调试 0-B-frame 音画同步/中文 SAPI 三轨混音/LocalAudioDeck 播放控制、
  处理 1:1 主体保全构图与审片 Pin 定向重抽闭环、或实现 Decimal 财务对账与 AIGC 元数据合规核验时激活使用。
---

# AIVS 2.0 工程实施与避坑速查手册

本技能沉淀 AIVS 2.0 迭代中验证过的专属工艺与高发边界陷阱，避免重复踩坑。

## 一、暗底高定 3D 悬浮图标制作与无缝融底流水线

1. **统一材质与构图约束**：
   - 材质锁定：哑光黑曜石钛金属 + 烟熏半透明光学玻璃 + 电影暖金（`#F2C94C`）内光/倒角；
   - 背景锁定：纯 `#000000` 绝对虚空背景，四周保留 `≥ 20%` 黑色留白，严禁任何文字与地面阴影。
2. **FFmpeg 512×512 边距校准与黑底噪点净化**：
   - 将生成图导出至 `apps/web/public/icons-3d/*.png` 时，使用 `scale=<inner>:<inner>:flags=lanczos` + `pad=512:512:<offset>:<offset>:color=black` 统一视觉尺寸；
   - 必加黑阶净化曲线 `curves=all='0/0 0.02/0 0.05/0.04 1/1'`，彻底压平 JPEG 暗部压缩噪点；
   - 若光束逼近画框边缘，在缩放前加 `geq` 幂次衰减滤镜让光束在边界前自然消融为 `#000000`。
3. **CSS 融底避坑铁律**：
   - `<img>` 使用 `mix-blend-mode: lighten` + 宽径向遮罩 `mask-image: radial-gradient(circle at center, #000 72%, transparent 99%)`；
   - **严禁在黑底 `<img>` 元素上直接挂 `filter: drop-shadow(...)`**（Chromium 会按不透明矩形盒投影导致出现明显黑框伪影），悬浮高光须用父容器 `.icon-3d-stage::before` 径向光晕实现，图片本身仅做 `translateY` + 轻微 `brightness/contrast`。

## 二、FastAPI + SQLAlchemy + SQLite WAL 后端避坑清单

1. **Pydantic v2 自定义验证异常 JSON 序列化**：
   - 自定义 `field_validator` 抛出的 `ValueError` 会被 Pydantic 装进 `exc.errors()[i]["ctx"]["error"]`，直接返回 `JSONResponse` 会报 `ValueError is not JSON serializable`；
   - 必须在 `RequestValidationError` 处理器中使用 `fastapi.encoders.jsonable_encoder(exc.errors())`。
2. **SQLite `ON DELETE CASCADE` 与 Identity Map 同步**：
   - `expire_on_commit=False` 模式下，执行级联删除提交后必须在同一 Session 调用 `db.expire_all()`，防止读取到残留旧对象。
3. **Alembic 与 Setuptools 打包配置**：
   - `alembic.ini` 的 `[logger_sqlalchemy]` / `[logger_alembic]` 必须声明 `qualname` 并配置 `path_separator = os`；
   - `apps/api/pyproject.toml` 必须限定 `[tool.setuptools.packages.find] where = ["."] include = ["app*"]`，避免与 `alembic/` 触发 `Multiple top-level packages`。
4. **媒体分页与 `ffprobe` 调用契约**：
   - 按 `media_kind` 过滤必须下推至 SQL `WHERE mime_type LIKE ...` 位于 `LIMIT/OFFSET` 之前；
   - 调用 `app.core.media_probe.probe_media_file(file_path, media_kind, settings)` 必须显式传入 3 个参数（`media_kind` 为 `"video"|"audio"|"image"|"document"`）。
5. **Pytest 测试夹具与隔离**：
   - 所有依赖数据库的测试必须使用 `tests/conftest.py` 提供的 `test_settings`（已跑真实 `alembic upgrade head`）与 `client` fixture；独立数据库会话通过 `client.app.state.db_manager.session_factory()` 打开。

## 三、计费守卫、前后端流式直连与仓库边界

1. **所有模型调用必须走 `BillableProviderGateway`（`@billable_call`）**：
   - 严禁在业务路由中裸调厂商 HTTP 接口；统一经 `BudgetReservationRegistry` 执行并发预占（`spent + reserved + estimated <= budget_cap_cny`），`finally` 无条件释放预占；
   - 任何 `video` 槽位调用必须先过 `animatic_locked=true` 硬守卫（未锁直接 `409 ANIMATIC_NOT_LOCKED`）；
   - LLM Schema 漂移重试与失败损耗均须带 `is_retry=True` 照实落入 `cost_ledger`。
2. **SSE 与 HTTP Range 206 直连原则**：
   - 前端 `EventSource` 与 `<video src>` 必须直连 `http://127.0.0.1:8000`（后端 CORS 放行），切勿经 Next.js 代理转发，防止 SSE 缓冲卡死与 206 流断帧。
3. **存储与密钥防泄露**：
   - `.gitignore` 必须使用 `storage/*` + `!storage/.gitkeep`，确保 `aivs.db`、`cas/` 与 `storage/provider_config.json`（含 API Key）永不入 Git；对外配置接口必须经 `mask_secret()` 脱敏。

## 四、动态金属水银液体按钮与底部悬浮操控坞规范

1. **主 CTA 与激活胶囊唯一视觉令牌（禁大块亮黄）**：
   - 全站主操作按钮、激活态 Tab 胶囊、推荐角标必须直接复用 `apps/web/src/app/globals.css` 中定义的 `.btn-mercury`、`.pill-mercury`、`.badge-mercury`（3 层物理动效：流动铂铬渐变 `mercuryFlow` + `::before` 弧面液膜高光 + `::after` 45° 镜面扫光）；
   - 严禁新增 `bg-[var(--accent)]`、`bg-amber-*`、`bg-yellow-*` 等大块刺眼实心亮黄按钮；电影暖金（`#F2C94C`）仅允许用于微文字、1px 细描边、进度细条与局部氛围辉光。
2. **底部悬浮胶囊操控坞（`.floating-dock`）**：
   - 单模态创作视图与预演视图优先采用纯黑全幅画布 + 底部可折叠 `.floating-dock`（毛玻璃 `blur(22px)` + `1px` 微亮边），把参数配置、渠道路由策略、实时费用预估（`POST /api/v1/providers/estimate`）与 `Animatic-First` 409 门禁收拢在底部胶囊内，避免厚重左右分栏表单压缩视觉空间。

## 五、离线 NVENC Showreel 与 Three.js 3D 导演台规范

1. **零外网依赖本地循环大片（`apps/web/public/showreel/`）**：
   - 首页 Hero 与场景展映严禁硬编码易失效/慢加载的外部视频链接；统一调用本机 RTX 4080 `h264_nvenc`（必带 `-pix_fmt yuv420p -movflags +faststart`）生成轻量循环 MP4，保证本地毫秒起播与无网可用。
2. **Three.js WebGL 客户端隔离与显存释放**：
   - `Director3DView` 必须保持纯浏览器客户端渲染（严禁在 SSR 阶段访问 `window` / 初始化 `THREE.WebGLRenderer`）；
   - `useEffect` 清理函数必须严格执行 `cancelAnimationFrame`、`ResizeObserver.disconnect()`、遍历释放 `geometry.dispose()` / `material.dispose()` 与 `renderer.dispose()`，防止反复切换 Tab 触发 WebGL Context Lost；
   - 零算力白模预演导出优先使用原生 `canvas.captureStream(30)` + `MediaRecorder`（WebM）与 `canvas.toDataURL("image/png")`。

## 六、聚合模型网关与热插拔 Skill 扩展契约

1. **聚合路由（`aggregator_gateway`）与多策略持久化**：
   - 第三方聚合中继（如 Token6688 / OpenRouter 等 OpenAI 兼容网关）统一通过 `ProviderRegistry` 的 `aggregator_gateway` 接入 6 大槽位，不得绕过 `BillableProviderGateway`；
   - 槽位配置支持 5 档 `routing_strategy`（`local_first / stable / price / speed / quality`）实时持久化至 `storage/provider_config.json`，并同步影响 `estimate_modality_cost_cny()` 费用预估系数。
2. **热插拔 Skill 保护与隔离边界**：
   - 内置商业影视 Skill 统一定义于 `apps/api/app/core/skills_store.py` 且标记 `is_builtin=True`，删除接口必须返回 `403 BUILTIN_SKILL_PROTECTED`；
   - 用户自定义 Skill 落盘至 `storage/skills.json`（受 `.gitignore` 的 `storage/*` 规则自动排除，避免污染 Git 仓库）。

## 七、Web 视听编码、抗抖动、三轨混音与播放同步避坑铁律

1. **零漂移 Web 播放编码红线（防进度条跳动与无画面）**：
   - 所有供浏览器播放的 Animatic、镜头预览与商业母带必须输出标准 H.264（`libx264` 或 `h264_nvenc`）+ `yuv420p` + **0 B-frames（`-bf 0`）** + **CFR 恒定帧率（`-vsync cfr`）** + `-movflags +faststart` + `48kHz AAC-LC` 立体声；
   - 严禁省略 `-bf 0`，否则浏览器 `video.currentTime` 在拖动/暂停/同步进度条时极易出现时间戳回弹与音画偏移。
2. **Ken Burns 静态图运镜抗抖动**：
   - 静态参考图转动态镜头时，禁止低倍率直接整数像素截断（肉眼会明显抖动）；必须先超采样放大再执行平滑亚像素插值缩放/平移，最后 `lanczos` 缩回目标分辨率。
3. **真实离线中文人声与 `-14 LUFS` 三轨混音**：
   - 离线无云端 TTS Key 时，**严禁用正弦波/蜂鸣合成音冒充口播**；Windows 环境统一调用本机离线中文 SAPI TTS（`Microsoft Huihui Desktop zh-CN`）生成真实可读中文口播 WAV；
   - 三轨混音（人声 / BGM / SFX）必须保证人声绝对清晰可听（BGM 启用人声优先侧链闪避压低底噪，整体母带归一化至 `-14 LUFS`、真峰值 `≤ -1.0 dBTP`）。
4. **播放器进度条与 `LocalAudioDeck` 双向同步防回归**：
   - 进度条统一采用 60fps `requestAnimationFrame` 读取 `video.currentTime` 渲染翡翠绿渐变（`#10B981 → #34D399`）；
   - 当启用 Windows 本地声卡兜底（`LocalAudioDeck` / `winmm.dll` MCI）时，必须将 `<video>` 的 `play / pause / seeked / ended` 以及 React `useEffect` unmount 清理钩子与本地音频指令严格 1:1 绑定，**严禁出现“暂停后声音继续往下走”或“修改进度条后声音丢失”**。

## 八、1:1 主体保全构图与审片 Pin 定向重抽闭环

1. **方形参考图转 9:16 竖屏主体保全铁律**：
   - 当关键帧或产品参考图接近 1:1 正方形（`0.85 <= w/h <= 1.20`）需要合成 9:16 竖屏镜头时，**严禁盲目使用居中放大裁切（`crop`）**（会导致画面下方或边缘核心商品如咖啡杯被切掉）；
   - 必须改用「高斯模糊铺底 + 主体等比完整 `contain` 居中保全」构图，保证 100% 保留商品轮廓与细节。
2. **审片打点批注修改闭环（从“待处理”到“已解决”）**：
   - 客户打点批注不能只停留在静态列表；后端须支持按 Pin 归一化坐标 `(x, y)` 驱动局部定向修饰/重打光（如 `_apply_pin_targeted_relight`）生成候选重抽帧与 9:16 预览视频；
   - 前端必须在卡片内嵌 **Before/After 滑动对比 + 并排对照 + 重抽视频对比抽屉** 及一键「应用替换并核销批注（`apply-rework`）」，确保每一次修改肉眼可见、可回退、可留痕。

## 九、商业财务 Decimal 零误差对账与 AIGC 合规实体核验

1. **财务聚合严禁裸浮点运算**：
   - 项目花费、废片损耗、毛利与全局经营大盘汇总必须基于 `Decimal("0.0001")` + `ROUND_HALF_UP` 逐笔累加，并显式校验 `reconciliation_diff_cny == 0.0`（与 `cost_ledger` 数据库原表逐笔核对零误差）。
2. **跨核心引擎防循环依赖**：
   - `master_packager`、`commercial_os`、`review_portal` 与 `blueprint_dags` 之间存在交叉查询时，次级依赖必须采用函数内局部延迟导入（Lazy Import），避免应用启动或 pytest 收集阶段触发 `ImportError`。
3. **AIGC 合规与版权门禁二进制实测**：
   - 未通过版权校验的 `unverified` 素材在清洁母版模式下必须硬拦截 `409 UNLICENSED_MEDIA_BLOCKED`，仅允许在 `preview` 模式下自动烧录物理动态水印；
   - MP4 写入显式安全区角标与隐式元数据（`-metadata comment=AIGC_CONTENT_DISCLOSURE:{...}` / `CN-AIGC-2025-LABEL`）后，**必须通过独立 `ffprobe -v error -show_entries format_tags -print_format json` 读取物理容器验证落盘成功**，不得仅凭内存返回值判通过。
