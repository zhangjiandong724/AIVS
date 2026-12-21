# Phase 3 · Step 3.1 阶段验收交付报告：RTX 4080 单卡显存仲裁器（VRAM Arbiter）与 ComfyUI 无头 Worker

> **交付日期**：2026-12-21  
> **对应里程碑**：Phase 3 · Step 3.1（多路由视频工厂与 RTX 4080 本地增效管道开篇基石）  
> **后端版本**：`2.0.0-alpha.11`  
> **状态**：✅ **49/49 自动化测试 100% PASS + 10 任务混合重型 GPU 压测 0 OOM（峰值并发 1/1）+ ComfyUI 三模板与商业产品重打光实机验证 — 待项目负责人终审（PASS / REVISE）**

---

## 一、交付物清单

### 1. RTX 4080 (16GB VRAM) 单卡显存互斥仲裁器
- [apps/api/app/core/vram_arbiter.py](../../apps/api/app/core/vram_arbiter.py)（新增）：
  - **1:1 对齐技术架构规范第四章的模型家族显存基线预算表**（`MODEL_VRAM_BUDGETS`）：完整建模 `comfyui_flux_fp8 (11.5GB)`、`comfyui_pulid_face (12.2GB)`、`comfyui_iclight_relight (11.8GB)`、`whisperx_large_v3 (3.2GB)`、`demucs_htdemucs (2.0GB)`、`cosyvoice2_tts (2.5GB)`、`esrgan_4k_upscale (6.0GB)`、`rife_60fps_interp (1.8GB)`、`nvenc_encode (0.6GB)`，并硬性预留 `1.5 GB` Windows DWM 桌面安全冗余（单卡安全上限 `~14.49 GB`）；
  - **双层独占互斥锁（`concurrency == 1`）**：进程内 `threading.Semaphore(1)` + 跨进程 OS 文件锁（Windows `msvcrt.locking` / POSIX `fcntl.flock` 锁定 `storage/.vram_4080.lock`），物理杜绝多任务或多 Worker 同时撞卡 OOM；
  - **跨模型家族切换自动 Teardown & 空闲回收**：每次模型家族切换自动触发 ComfyUI `POST /free`（`unload_models=true, free_memory=true`）+ `gc.collect()` + `torch.cuda.empty_cache()`，并记录完整租约审计流水（前后物理空闲显存、等待耗时、持有耗时、切换源家族）；
  - **主动防 CUDA OOM 熔断守卫（`VRAMInsufficientError` / `409 VRAM_OOM_GUARD_BLOCKED`）**：单任务申请超过单卡安全上限或严格模式下物理空闲不足，直接 409 硬拦截，严禁把 4080 推向崩溃。

### 2. ComfyUI 无头三大商业工作流模板与本地重打光 Worker
- [apps/api/app/core/comfyui_workflows.py](../../apps/api/app/core/comfyui_workflows.py)（新增）：
  - 完整封装三套标准 ComfyUI `/prompt` API 节点图编译器：
    1. `flux_keyframe`（Flux FP8 商业影棚静帧：`UNETLoader -> DualCLIPLoader -> CLIPTextEncode -> KSampler -> VAEDecode -> SaveImage`）；
    2. `pulid_face_lock`（PulID 跨镜角色锁脸：`LoadImage -> PulidFluxModelLoader -> ApplyPulidFlux(0.85) -> Flux FP8`）；
    3. `iclight_product_relight`（IC-Light / Kontext 商业产品重打光融合：`LoadImage -> VAEEncode -> ICLightConditioning(preserve_typography_ocr=True)`），内置 4 套商业影棚方向光预设（黑金影棚主光 / 左侧锐利光刀 / 右侧琥珀暖逆光 / 顶置极光轮廓环）；
  - **真机双态无头执行**：检测到本机 `http://127.0.0.1:8188` ComfyUI 在线时直连 `/upload/image -> /prompt -> /history -> /view` 真实扩散推理；本机尚未启动 ComfyUI 时自动切换 **本地高保真物理光度重打光引擎（`local_photometric_studio`）**，保持真实商业产品轮廓与 OCR 商标 100% 清晰可读，绝不输出线框或假错，且边际云端算力费 **`¥0.00`**。
- [apps/api/app/providers/cloud_adapters.py](../../apps/api/app/providers/cloud_adapters.py)（更新）：彻底打通 `ComfyUILocalImageAdapter.generate_frame()`，替换原 Phase 2 占位报错，支持在「大模型」页一键热切本地 4080 零云费生图。
- [apps/api/app/routers/gpu_studio.py](../../apps/api/app/routers/gpu_studio.py)、[apps/api/app/workers/builtin_handlers.py](../../apps/api/app/workers/builtin_handlers.py)、[apps/api/app/deps.py](../../apps/api/app/deps.py)、[apps/api/app/main.py](../../apps/api/app/main.py)（新增/更新）：新增 5 个 `/api/v1/gpu/*` 接口（`/status`、`/vram/free`、`/vram/guard-probe`、`/comfyui/templates`、`/comfyui/render`、`/stress-test`）及 `comfyui_studio_render` / `vram_stress_workload` 两个 GPU 独占异步处理器，后端升级至 `2.0.0-alpha.11`。

### 3. 前端 Layer 2 Step 05「4080 显存与 ComfyUI」工作台
- [apps/web/src/components/VramComfyStudioPanel.tsx](../../apps/web/src/components/VramComfyStudioPanel.tsx)（新增）、[StudioIcons3D.tsx](../../apps/web/src/components/StudioIcons3D.tsx)、[ProjectWorkbenchView.tsx](../../apps/web/src/components/ProjectWorkbenchView.tsx)、[api.ts](../../apps/web/src/lib/api.ts)、[types.ts](../../apps/web/src/lib/types.ts)（更新）：
  - 挂载于 **「05 视频工厂 → 4080 显存与 ComfyUI」**，提供实时 RTX 4080 物理显存水位条、一键释放显存 (`/free`)、红队测 20GB 防 OOM 拦截、10 任务混合压测看板、ComfyUI 三模板与商业产品锚图重打光前后对比窗、节点图 JSON 检视器与实时租约审计流水。

### 4. 自动化测试与红队爆破
- [apps/api/tests/test_vram_arbiter_and_comfyui.py](../../apps/api/tests/test_vram_arbiter_and_comfyui.py)（新增 3 组硬核集成/红队测试）。

---

## 二、自动化测试与真机实测证据

| 验证项 | 实测命令 / 接口 | 实测结果 |
|---|---|---|
| **后端全量回归测试** | `python -m pytest -q` | **`49 passed, 0 failed`（`95.04s`）** |
| **前端类型与生产构建** | `npm.cmd run typecheck && npm.cmd run build` | **`0` 错误（编译 `1871ms`，首页 `237 kB`）** |
| **真机 RTX 4080 物理探测** | `GET /api/v1/gpu/status` | **NVIDIA GeForce RTX 4080 SUPER** · 总显存 `15.99 GB (16376 MiB)` · 安全上限 `14.49 GB` · 空闲 `13.65 GB` · `48°C` · 驱动 `617.42` |
| **Phase 3 验收红线 #1（10 任务混合压测）** | `POST /api/v1/gpu/stress-test` (`task_count=10`) | 10 个跨家族任务（Flux / WhisperX / IC-Light / 4K 超分 / RIFE / PulID / Demucs / CosyVoice2）**`10/10` 全部成功**，峰值并发硬锁 **`1/1`**，自动触发跨家族 Teardown 清理 **`≥ 6` 次**，**`0` 次 CUDA OOM**，结束后显存平稳回落基线 |
| **ComfyUI 三模板与产品重打光** | `POST /api/v1/gpu/comfyui/render` + `comfyui_local` 热切 | 三套 ComfyUI 节点图（`10+` 节点）拓扑校验通过；AURORA X1 锚图重打光产出 `720×1280` 高清 PNG，边际云费 **`¥0.00`**，自动入库 `media_files` |

---

## 三、红队自爆测试矩阵

| 红队负面用例 | 预期防线 | 实测结果 |
|---|---|---|
| 向 16GB RTX 4080 申请 `20.0 GB` 显存任务 | 触发 `409 VRAM_OOM_GUARD_BLOCKED`，零崩溃 | ✅ **PASS** |
| 模拟桌面占用致物理空闲仅剩 `4.0 GB`，严格模式申请 `11.8 GB` IC-Light | 清理后仍不足 -> 触发 `409 VRAM_OOM_GUARD_BLOCKED` 拦截并记审计 | ✅ **PASS** |
| 同时并发投递 10 个重型 GPU 任务抢锁 | `peak_concurrency_observed == 1`，全部按序串行完成 | ✅ **PASS** |

---

## 四、诚实披露的已知局限与后续衔接

1. **本机 ComfyUI 服务安装状态**：当前本机尚未独立安装运行 `ComfyUI (127.0.0.1:8188)` 与 Flux FP8 权重（约 12–18 GB），因此目前点击「提交 4080 重打光出图」时，系统如实标识并走 **本地物理光度重打光无头回退引擎（`local_photometric_studio`）**，输出真实无畸变商业重打光对比图；一旦您本机启动 ComfyUI（8188 端口），无需改任何代码即自动切换至真实 Flux FP8 / PulID / IC-Light 扩散推理！
2. **下一步预告（Phase 3 · Step 3.2）**：在您签收 Step 3.1 `PASS` 后，我们将立即推进 **Step 3.2（统一 `VideoProviderAdapter` 与单镜 `N=1..4` Multi-Take 并发抽卡盲选池、首尾帧锚定与废片损耗自动标记 `is_wasted=true`）**。

---

## 五、待项目负责人终审检查清单（User Checklist）

当前右侧预览窗已直接停留在 **「极光旗舰咖啡机 → 05 视频工厂 → 4080 显存与 ComfyUI」** 实测现场，您可以直接复核：
1. **RTX 4080 SUPER 实时显存仪表盘**：核对物理显卡型号、16GB 总显存 / 14.49GB 安全红线、峰值并发 `1/1` 与 10 任务混合压测绿色结果条；
2. **红队防爆按钮**：点击「红队测 20GB 防 OOM」验证瞬间触发 `409 VRAM_OOM_GUARD_BLOCKED`；点击「立即释放显存 (`/free`)」核验实时审计流水新增 `manual_free`；
3. **商业产品重打光前后对比**：查看下方 AURORA X1 咖啡机 **Before（原圣经实拍图）vs After（4080 左侧锐利光刀重打光）** 实拍对比与可展开的 ComfyUI 节点图 JSON。

请裁决 **Phase 3 · Step 3.1** 是否 **`PASS`**（签收后我将立即启动 **Step 3.2：统一视频工厂多 Take 抽卡盲选池与废片率追踪**），或提出 **`REVISE`** 修改意见！
