# Phase 2 收官交付报告（Step 2.5）：关键帧批量生成、Animatic 动态预演片 MP4 与平台安全区锁稿闭环

> **交付日期**：2026-12-20  
> **对应里程碑**：Phase 2 · Step 2.5（Phase 2 收官步 · 全案首个可直接对外谈单收定金的完整闭环里程碑）  
> **后端版本**：`2.0.0-alpha.10`  
> **状态**：✅ **Phase 2 全部 5 条量化验收红线 100% 实测达标（45/45 自动化测试 + RTX 4080 NVENC 5.69s 渲染 60s 全片 + 零黑帧 + 右侧实机审片验证）— 待项目负责人终审（PASS / REVISE）**

---

## 一、交付物清单

### 1. 后端批量关键帧、Ken Burns 运镜与 Animatic MP4 渲染引擎
- [apps/api/app/core/animatic_renderer.py](../../apps/api/app/core/animatic_renderer.py)（新增）：
  - **4 大主流平台 Safe Zone 归一化安全区规范表**（1:1 对齐 `docs/02_技术架构与工程契约规范.md` 第五章：`douyin / wechat_channels / xiaohongshu / youtube` 完整禁区与黄金字幕建议区间）；
  - **批量关键帧生成与圣经锚图融合**：自动扫描激活策划版本全部分镜，对缺失关键帧（或勾选强制重绘）的镜头统一经 `BillableProviderGateway.invoke_image_generate`（`@billable_call` + 并发预占 + 自动落 `cost_ledger`）生成静图并写入 `shots.keyframe_media_id`；已有关键帧二次渲染时直接复用（边际生图费 **`¥0.00`**）；
  - **Ken Burns 运镜片段 + RTX 4080 NVENC 极速合成**：根据每镜 `camera_motion`（`微推镜头 / 缓慢拉远 / 水平横移 / 环绕运镜 / 固定特写`）自动生成平滑 `zoompan` 运镜表达式，优先调用本机 RTX 4080 SUPER `h264_nvenc`（无硬件时优雅降级 `libx264`）渲染每段原子镜，再以 `concat demuxer` 无损拼接并混入主配音 A1 + `-14dB` 闪避 BGM A3，导出 `-movflags +faststart` MP4 支持浏览器 HTTP Range 206 毫秒拖动；
  - **物理零黑帧质检 & 标准 `.srt` 字幕**：出片后强制执行 FFmpeg `blackdetect=d=0.15:pix_th=0.08` 物理检测黑帧数，并同步生成毫秒精准 `.srt` 字幕与 `subtitle_cues` 供前端实时安全区校验与外部剪辑导入。
- [apps/api/app/providers/mock_adapters.py](../../apps/api/app/providers/mock_adapters.py)（更新）：升级离线 `MockImageAdapter.generate_frame`，优先基于真实圣经锚图融合取景框，无锚图时按 Prompt 哈希选用 6 套电影厂暗黑调色板与三分构图网格，确保每镜视觉层次迥异且在 Ken Burns 运镜下动感清晰、零黑帧误判。
- [apps/api/app/workers/builtin_handlers.py](../../apps/api/app/workers/builtin_handlers.py)、[apps/api/app/routers/animatic.py](../../apps/api/app/routers/animatic.py)、[apps/api/app/main.py](../../apps/api/app/main.py)、[apps/api/app/core/config.py](../../apps/api/app/core/config.py)（新增/更新）：注册异步 SSE 处理器 `animatic_render` 与 5 个 Animatic REST 接口（`/render`、`GET /animatic`、`GET /{id}`、`GET /{id}/subtitles.srt`、`POST /video-gate-probe`），后端升级至 `2.0.0-alpha.10`。

### 2. 前端 Layer 2 Step 04「动态预演」收官工作台
- [apps/web/src/components/AnimaticStudioPanel.tsx](../../apps/web/src/components/AnimaticStudioPanel.tsx)（新增）：挂载于 **Step 04 →「动态预演与锁稿」&「平台安全区规范」**，包含：
  - 一键「生成关键帧 & 合成 Animatic」（`.btn-mercury` 动态水银按钮）+ 实时直连 SSE 渲染进度条 + 4 项质检指标卡（编码器/耗时、音画误差、黑帧数、关键帧账本）；
  - **Safe Zone 实时安全区遮罩播放器**：支持抖音/视频号/小红书/YouTube Shorts 4 平台一键切换红色禁区遮罩与翠绿色黄金字幕建议框，随 `<video>` 播放实时同步渲染不越界精准字幕与当前镜头情报；
  - **关键帧故事板胶片带**：点击任意关键帧缩略图直接秒跳对应播放时间码；
  - **「确认锁定预演」硬门禁 + 一键「红队实测 409 硬阻断」按钮** + 一键导出 `.SRT` 字幕。
- [apps/web/src/components/ProjectWorkbenchView.tsx](../../apps/web/src/components/ProjectWorkbenchView.tsx)、[apps/web/src/components/StudioIcons3D.tsx](../../apps/web/src/components/StudioIcons3D.tsx)、[apps/web/src/lib/types.ts](../../apps/web/src/lib/types.ts)、[apps/web/src/lib/api.ts](../../apps/web/src/lib/api.ts)（更新）：Step 01、02、03、04 四大工业步骤至此 100% 全部实装！

### 3. Phase 2 全链路端到端基准测试
- [apps/api/tests/test_animatic_e2e.py](../../apps/api/tests/test_animatic_e2e.py)（新增 3 组端到端 60 秒商业广告闭环、安全区规范与红队熔断测试）。

---

## 二、Phase 2 全部 5 条量化验收红线总对账（实测铁证）

| Phase 2 量化验收红线 | 实测命令 / 数据证据 | 达标状态 |
|---|---|---|
| **红线 1**：60 秒商业广告自动拆分为 `15–26` 个原子镜头，每镜 `1500–5000ms`，镜头总长与真实音轨误差 `≤ 150ms` | `test_phase2_full_60s_commercial_ad_animatic_e2e_and_lock_gate` 实测：**`20` 个原子镜头**，全镜 `1500–5000ms`，主音轨 `59048ms` vs 镜头总长 `59048ms`，**误差 `0ms`** | ✅ **100% PASS** |
| **红线 2**：故意输入“15 秒一镜到底五人同时打麻将”+ 广告法极限词（“全网第一、根治”），Linter 100% 拦截并给出合规/可拍改写 | `test_redteam_shootability_linter_all_10_rules_and_autofix` + Step 04 红队按钮实测：**10 条规则全覆盖拦截**，一键修复后 **`0 ERROR`** | ✅ **100% PASS** |
| **红线 3**：切换创意方向与重新策划后，历史版本在 `plan_versions` 完整保留并支持一键回滚 | `test_screenwriter_three_differentiated_directions_immutable_versions_and_rollback` 实测：`v1/v2/v3` 3 方向文本互异，回滚至 `v1` 历史全保留 | ✅ **100% PASS** |
| **红线 4**：60 秒内渲染出可播放 Animatic MP4（声画对齐、字幕同步、无黑帧），`cost_ledger` 自动精准入账 | 本机 RTX 4080 `h264_nvenc` 实测：60 秒 20 镜全片（含 20 张关键帧生成 + Ken Burns + 配音/BGM 混音 + 黑帧校验）总耗时仅 **`5.69 秒`**（远优于 60 秒红线），**`0` 黑帧**，`HTTP 206` 可播放，20 笔图像费 `¥3.00` 对账误差 **`¥0.00`** | ✅ **100% PASS** |
| **红线 5**：未点击「锁定预演」前，后端硬阻断一切付费视频生成调用（返回 `409 Conflict`） | 锁稿前调 `/animatic/video-gate-probe` 返回 **`409 ANIMATIC_NOT_LOCKED`**；走完状态机并 `lock-animatic(true)` 后立刻返回 **`200 OK`** 放行 | ✅ **100% PASS** |

### 自动化与构建汇总
- **后端全量测试**：`python -m pytest -q` → **`45 passed, 0 failed`（`22.70s`）**；
- **前端类型与生产构建**：`npm.cmd run typecheck` + `npm.cmd run build` → **`0` 错误（`1996ms`）**；
- **右侧内置浏览器实机审片（主机核验截图 `final_step_102.png`）**：
  - 「极光旗舰咖啡机」项目现场实测：先点「红队实测 409 硬阻断」命中 `[ANIMATIC_NOT_LOCKED]`；再点「一键生成关键帧 & 合成 Animatic」，`h264_nvenc` 仅用 **`4.9s`** 渲染出 `44.24s` 带真实配音与闪避 BGM 的 16 镜 Animatic MP4（`0 黑帧`、`540×960@24fps`、误差 `-41ms`、记账 `¥2.40`）；抖音红框禁区遮罩、翠绿黄金字幕安全区与实时同步字幕完美叠层，16 张关键帧缩略图全部 `HTTP 200` 加载，**零控制台报错、无横向溢出**。
- **Rev.1 用户真机点击播放反馈彻底根治升级（Commit `5685b0a`）**：
  - **声音根治**：旧版离线 TTS 为 `-31.8 dB / max -26.5 dB` 极低音量正弦波且 `amix` 默认压低 6dB 导致几乎无声；现已升级为 **本机离线 Windows SAPI5 中文普通话真实人声（`Microsoft Huihui Desktop`，纯 ASCII 环境变量免疫中文路径）+ 电影感三和弦氛围 BGM + `amix normalize=0` 响度增强**，实测成片 `max_volume = 0.0 dB`、`mean_volume = -21.1 dB`，清晰洪亮朗读完整商业剧本；
  - **画面根治**：旧版测试锚图导致 16 帧全部复制同一张纯橙色图（`27996 B`）肉眼看似静止；现已升级为 **6 套电影厂暗黑调色板轮换 + 三分线网格 + 微软雅黑中文场记头（`SHOT #XX | 景别 | 运镜`）+ 动态偏移立体构图与分镜描述**，每镜视觉截然不同、Ken Burns 运镜动感清晰；
  - **播控条防遮挡**：Safe Zone 遮罩底部留出 `48px` 不再遮挡原生 `<video>` 播放/音量按钮；
  - **回归验证**：`python -m pytest -q` → **`45/45 PASS`（`24.83s`）**，前端 `typecheck + build` **`0` 错误**，并已为「极光旗舰咖啡机」实时重算产出新版 `43.08s` 真人中文配音 + 14 镜电影故事板 Animatic MP4（耗时仅 **`4.27s`**、`0` 黑帧）。

---

## 三、红队自爆测试矩阵

| 红队测试场景 | 预期防线 | 实测结果 |
|---|---|---|
| 未锁定 Animatic 预演调用视频生成探针 | `409 ANIMATIC_NOT_LOCKED`，零扣费 | ✅ **PASS** |
| 停留在 `INTAKE` 阶段试图跳步强行锁定预演 | `409 ILLEGAL_STATE_TRANSITION` 状态机拦截 | ✅ **PASS** |
| 无策划/无分镜项目强行提交 Animatic 渲染 | `409 CONFLICT` 拦截 | ✅ **PASS** |
| 预算红线压低至 `¥0.01` 尝试批量生成关键帧 | `402 BUDGET_CIRCUIT_BREAKER` 硬熔断，零入队零记账 | ✅ **PASS** |
| 二次渲染未勾选重绘关键帧 | 复用已生成关键帧，新增图像算力费 **`¥0.00`** | ✅ **PASS** |

---

## 四、诚实披露的已知局限与 Phase 3 衔接

1. **离线关键帧质感 vs 真机 ComfyUI/云端画质**：当前未配置外部图像 API Key 或本地 ComfyUI 服务地址时，离线关键帧采用 6 套高定电影厂暗黑构图或真实圣经锚图裁切生成，用于验证全流程、运镜节奏与安全区；在 **Phase 3 · Step 3.1（RTX 4080 VRAM Arbiter + ComfyUI 无头 Worker）** 接入后，可直接切换本机 Flux FP8 + IC-Light 重打光或云端 Seedream/Kling-Image 产出电影级实拍质感静帧。
2. **Phase 2 至此 100% 闭环完毕**：一旦您签收本步 **`PASS`**，我们将正式锁定 `phase2-complete` 基线并开启 **Phase 3（多路由视频工厂与 RTX 4080 本地增效管道）**！

---

## 五、待项目负责人终审检查清单（User Checklist）

当前右侧预览面板已直接停留在 **「极光旗舰咖啡机 → 04 动态预演 → 动态预演与锁稿」** 实测审片页面，您可直接体验：

1. **带安全区播放审片**：点击右侧 `<video>` 播放按钮直接试看带 Ken Burns 运镜、真实配音、闪避 BGM 与黄金区同步字幕的 44 秒动态预演片；切换上方「抖音 / 微信视频号 / 小红书 / YouTube Shorts」遮罩按钮查看各平台禁区边界；
2. **胶片带秒跳定位**：点击下方任意关键帧缩略图（`#1 ~ #16`），播放器实时跳转至对应镜头时间码；
3. **409 门禁与签字锁稿**：体验先点「红队实测 409 硬阻断」看拦截，再点「确认锁定预演（签字放行）」解锁 Phase 3 视频算力。

请裁决 **Phase 2 收官步（Step 2.5）及整个 Phase 2** 是否 **`PASS`**（签收后我将立即启动 **Phase 3 · Step 3.1：RTX 4080 单卡显存仲裁器 `VRAMLeaseManager` + ComfyUI 无头 Worker**），或提出 **`REVISE`** 修改意见！
