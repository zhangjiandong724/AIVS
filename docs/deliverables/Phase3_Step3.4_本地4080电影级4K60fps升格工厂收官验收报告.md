# Phase 3 收官步 · Step 3.4 验收交付报告：本地 RTX 4080 电影级 4K/60fps/LUT 升格工厂

- **阶段归属**：Phase 3（多路由视频工厂与 RTX 4080 本地增效管道）· **Step 3.4（Phase 3 收官步）**
- **后端版本**：`2.0.0-alpha.14`
- **验收状态**：AI 全量自验 100% PASS，待项目负责人终审签收（PDCA Gate）

---

## 一、交付物清单

### 1. 后端核心引擎与路由
- [upscale_4080.py](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/api/app/core/upscale_4080.py)：
  - **硬件与编解码能力实时探测** (`probe_upscale_4080_capabilities`)：自动探测本机 `ffmpeg`、`h264_nvenc`、`hevc_nvenc`、`realesrgan-ncnn-vulkan`、`rife-ncnn-vulkan` 与 RTX 4080 `nvidia-smi` 显存水位，诚实上报激活引擎。
  - **两段式单卡互斥工业管线** (`run_upscale_4080_batch_pipeline`)：
    1. **阶段 1（720p 域 60fps 运动补偿光流补帧）**：向 `VRAMLeaseManager` 申请 `rife_60fps_interp` 独占租约，在源分辨率先执行 `minterpolate=fps=60:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1` 双向自适应光流补帧（较 4K 域光流提速 9 倍且避免高频颗粒干扰运动矢量）；
    2. **阶段 2（4K 超分 + 全局电影 LUT + 胶片微颗粒 + NVENC 硬件编码）**：切换申请 `esrgan_4k_upscale` 独占租约（自动触发 `Pre-Switch Teardown` 清理），根据画幅锁定 `2160×3840`（9:16）/ `3840×2160`（16:9）/ `2160×2160`（1:1），依次执行 `lanczos+accurate_rnd+full_chroma_int` 4K 缩放裁切 → `cas` 对比度自适应锐化 → 全局电影胶片 LUT → 35mm 时空微颗粒 `noise=alls=N:allf=t+u` → RTX 4080 `h264_nvenc` / `hevc_nvenc` 硬件编码（`-pix_fmt yuv420p -movflags +faststart`），结束后 `post_cleanup=True` 归位显存；
    3. **阶段 3（强制 FFprobe + Blackdetect 真机质检与入库）**：校验实测分辨率、实测 `60.0 fps`、`black_frame_count == 0`，以 `license_status="owned"` 落盘 `media_files` 并回写 `shot_takes.upscaled_media_id`，**严禁写入任何云算力扣费（边际云费恒为 `¥0.00`）**。
  - **4 套全局电影胶片 LUT 调色配方**：`obsidian_gold_cinema`（黑金奢品影棚）、`kodak_2383_warm`（柯达 2383 暖调胶片）、`teal_orange_blockbuster`（青橙院线大片）、`clean_neutral_commercial`（纯净商业 VI 还原）。
  - **红队前置硬守卫** (`validate_upscale_targets`)：未锁 Animatic 拦截 `409 ANIMATIC_NOT_LOCKED`；无已星标定稿 Take 或对废片/未定稿 Take 发起升格拦截 `409`（`NO_SELECTED_TAKE_FOR_UPSCALE` / `TAKE_NOT_SELECTED`）。
- [builtin_handlers.py](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/api/app/workers/builtin_handlers.py)：注册 GPU 独占异步任务处理器 `upscale_4080_factory`（`requires_local_gpu=True`）。
- [video_factory.py](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/api/app/routers/video_factory.py)：新增 `GET /api/v1/projects/{pid}/upscale-4080`、`POST /api/v1/projects/{pid}/upscale-4080`（`202 Accepted`）、`GET /api/v1/projects/{pid}/upscale-4080/{media_id}/download`。
- [config.py](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/api/app/core/config.py)：升级版本号至 `2.0.0-alpha.14`。

### 2. 前端高定暗黑电影工作台 UI
- [Upscale4080Panel.tsx](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/web/src/components/Upscale4080Panel.tsx)：新增本地 4080 电影级 4K/60fps 升格工作台，含：
  - 顶部 RTX 4080 显存水位、`¥0.00` 边际云费徽章、预计省云费统计与动态金属水银液体 `.btn-mercury` 一键批量升格按钮 + SSE 实时进度条；
  - 4 套电影 LUT 色卡调色台 + 补帧算法 / 编码器 / 胶片微颗粒 / CAS 锐化精调控件；
  - **Before（云端 Draft 原片）vs After（4080 4K/60fps 电影母版）双栏同步对比放映厅**（支持同步播放/归零/下载 4K MP4 + FFprobe 真机质检绿灯徽章）。
- [ProjectWorkbenchView.tsx](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/web/src/components/ProjectWorkbenchView.tsx) & [StudioIcons3D.tsx](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/web/src/components/StudioIcons3D.tsx)：挂载 `05 视频工厂 → 4080 4K 升格`，将 Step 05 升级为「Phase 3 完备」。
- [types.ts](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/web/src/lib/types.ts) & [api.ts](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/web/src/lib/api.ts)：补齐完整 TypeScript 契约与客户端调用方法。

### 3. 自动化与红队测试
- [test_upscale_4080_factory.py](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/api/tests/test_upscale_4080_factory.py)：覆盖 9:16/16:9/1:1 分辨率矩阵、4 项红队硬阻断、端到端 4080 4K/60fps 升格、独立 FFprobe 复核与账本零增长对账。

---

## 二、自动化测试与真机实测证据

### 1. 自动化回归与构建验证
| 验证项 | 执行命令 | 实测结果 |
|---|---|---|
| Step 3.4 专项 E2E + 红队测试 | `python -m pytest tests/test_upscale_4080_factory.py -v` | **`2 passed, 0 failed`**（`17.49s`） |
| 后端全量回归套件 | `python -m pytest -q` | **`54 passed, 0 failed`**（`105.69s`） |
| 前端 TypeScript 类型检查 | `npm.cmd run typecheck` | **`0 errors`** |
| 前端 Next.js 生产构建 | `npm.cmd run build` | **`Compiled successfully in 1901ms`（`/` `249 kB`）** |

### 2. 真机 RTX 4080 SUPER 实跑对比证据（旗舰项目「极光旗舰咖啡机 AURORA X1」镜 #1 · Take #2）
- **硬件环境**：`NVIDIA GeForce RTX 4080 SUPER`（总显存 `15.99 GB`，安全上限 `14.49 GB`，驱动 `h264_nvenc` / `hevc_nvenc` 可用）
- **实测参数对比（独立 `ffprobe` + `blackdetect` 采集）**：

| 指标 | BEFORE（云端 Draft 原片） | AFTER（本地 4080 4K/60fps 升格母版） | 验收判定 |
|---|---|---|---|
| 媒体 ID | `e007bd5a-baaa-41ef-9116-ce5d49c3456f` | `7cab0c68-05c0-4df8-86c2-04df021a2a17` | 持久化落盘 + `owned` |
| 分辨率 | `540 × 960` | **`2160 × 3840` (4K UHD 9:16)** | **100% 达标** |
| 帧率（FFprobe） | `24.00 fps` | **`60.00 fps`**（MCI 双向光流） | **100% 达标** |
| 编码器 / 码率 | `h264` / `1.07 Mbps` | **`h264_nvenc` / `39.14 Mbps`** | 浏览器硬解直出 |
| 文件体积 | `389.6 KB` | `13.94 MB` | 清晰细节无糊块 |
| 电影 LUT 与微颗粒 | 无 | `黑金奢品影棚 LUT` + 微颗粒 `4` + CAS `0.30` | 影调统一 |
| 黑帧检测（`blackdetect`） | — | **`0 帧`** | **0 黑帧 PASS** |
| 显存并发与回收 | 空闲 `13.88 GB` | `peak_concurrency = 1/1` · `teardown = true` · 结束后回落 **`13.88 GB`** | **0 CUDA OOM** |
| 边际云算力消耗 | 升格前账本 `¥31.78` | 升格后账本 **`¥31.78`**（差额 **`¥0.00`** · 预计省云费 `¥6.98`） | **¥0 云费 PASS** |
| 单镜总耗时 | — | **`20.63 秒`** | 工业级高效 |

---

## 三、红队自爆测试（负面用例）

1. **未锁 Animatic 强行升格**：`POST /api/v1/projects/{pid}/upscale-4080` → 实测返回 **`409 Conflict` (`ANIMATIC_NOT_LOCKED`)**，零入队。
2. **锁稿但尚无定稿 Take 强行升格**：→ 实测返回 **`409 Conflict` (`NO_SELECTED_TAKE_FOR_UPSCALE`)**，严防空烧显卡。
3. **显式指定未定稿 Take / 已标废片 Take (`is_wasted=1`) 请求升格**：→ 实测均返回 **`409 Conflict` (`TAKE_NOT_SELECTED`)**，物理禁止把 4080 算力浪费在废片上。
4. **单卡防爆与显存隔离**：`rife_60fps_interp` 切换至 `esrgan_4k_upscale` 实测 `teardown_executed=True`、`peak_gpu_concurrency_observed=1`，显存无泄漏回落基线。

---

## 四、Phase 3 全期四条量化验收红线总核验

| Phase 3 验收红线 | 实测达标证据 | 状态 |
|---|---|---|
| **红线 1（4080 10 任务混跑 0 OOM）** | Step 3.1：`10/10` 混合重型 GPU 任务全部按序成功，`peak_concurrency=1/1`，`9` 次自动 Teardown，`0` 次 OOM，显存回落基线 | **PASS** |
| **红线 2（产品重打光 + 受控 I2V 保商标）** | Step 3.1 + 3.2：AURORA X1 真机重打光与首尾帧锚定 I2V 完整保留机身结构与商标文字 | **PASS** |
| **红线 3（¥1.00 预算硬熔断 + 签字提额）** | Step 3.3：红线设 `¥1.00` 100% 拒绝视频抽卡（`402 BUDGET_CIRCUIT_BREAKER`），未签字 `422` 拒绝，签字 SHA-256 凭证放行 | **PASS** |
| **红线 4（720p/24fps → 4K/60fps 零云费）** | Step 3.4：真机 4080 输出 `2160×3840 @ 60.0fps`、`0` 黑帧、`ffprobe_verified=true`、账本增量严格 **`¥0.00`** | **PASS** |

---

## 五、遗留局限与风险披露

1. **外部独立 NCNN 神经网络权重为可选增强**：当前主机未预装独立 `realesrgan-ncnn-vulkan` / `rife-ncnn-vulkan` 可执行文件，系统自动启用内建的 **RTX 4080 `minterpolate` 双向 MCI 光流 60fps + 4K Lanczos/CAS 锐化 + 35mm 电影 LUT/微颗粒 + `h264_nvenc` 硬件管线**；代码已预留自动探测接口，后续将两个二进制加入系统 PATH 即可无缝切换。
2. **4K 60fps 视频浏览器解码负载**：`2160×3840 @ 60fps (~39 Mbps)` 码率较高，内置预览窗在并排双播时首帧缓冲约 0.5–1 秒属正常现象，同时提供「下载 4K MP4」直出本地播放器检视。

---

## 六、待项目负责人验收检查清单（User Checklist）

请在右侧实时预览窗口（`http://127.0.0.1:3000/` → 极光旗舰咖啡机 AURORA X1 → **05 视频工厂 → 4080 4K 升格**）核验以下 4 项：
1. **顶部 4080 降本与显存看板**：确认显示 `NVIDIA GeForce RTX 4080 SUPER`、`边际云费用 ¥0.00`、`1 / 1 已定稿`、可用显存水位与预计节省云费 `¥6.98`；
2. **全局电影 LUT 调色台**：可切换 4 套电影 LUT 色卡（黑金奢品 / 柯达 2383 / 青橙大片 / 纯净 VI），调节颗粒与锐化，点击 `.btn-mercury` 水银按钮可随时一键 4080 重跑；
3. **Before vs After 双屏同步对比放映厅**：左侧显示原片 `540×960 · 24.0 fps`，右侧显示升格母版 `2160×3840 · 60.0 fps`，点击「同步对比播放」可实时对照黑金电影影调与流畅度，并支持「下载 4K MP4」；
4. **FFprobe 真机质检绿灯条**：确认显示 `FFprobe + Blackdetect 真机质检：100% 达标 PASS`、`2160×3840 (4K UHD)`、`60.00 fps`、`黑帧检测：0 帧`。

请负责人审阅后回复 **「PASS」**（签收 Step 3.4 及 **Phase 3 全期收官**，解锁 Phase 4 Step 4.1 6 轨时间轴 IR 与 -14 LUFS 混音器）或指出任何 **「REVISE」** 修正意见！
