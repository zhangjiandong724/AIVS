# Phase 3 · Step 3.2 阶段验收交付报告：统一视频工厂、Multi-Take 并发盲选池与废片率追踪

> **交付日期**：2026-12-21  
> **对应里程碑**：Phase 3 · Step 3.2（多路由视频工厂与单镜 `N=1..4` 并发抽卡盲选闭环）  
> **后端版本**：`2.0.0-alpha.12`  
> **状态**：✅ **51/51 自动化测试 100% PASS + 首尾帧锚定并发 3 路抽卡 + 星标定稿自动标废片 (`is_wasted=true`) + 409/402 双门禁红队爆破 + 右侧实机盲选池验收 — 待项目负责人终审（PASS / REVISE）**

---

## 一、交付物清单

### 1. 统一多路由视频驱动与零抖动首尾帧 Take 合成
- [apps/api/app/providers/cloud_adapters.py](../../apps/api/app/providers/cloud_adapters.py)（更新）：彻底实装 `HttpVideoRouterAdapter.submit_and_poll()`，支持 Token6688 聚合网关 / Kling / Seedance / Veo / Runway 的标准视频提交-轮询-下载链路，自动编码注入 **首帧（First Frame）+ 尾帧（Last Frame）** Base64 参考图与分辨率档位（`draft_720p / standard_1080p / hero_4k`）。
- [apps/api/app/providers/mock_adapters.py](../../apps/api/app/providers/mock_adapters.py)（更新）：彻底淘汰旧版纯色块占位 MP4，升级 `MockVideoAdapter.submit_and_poll()` 为 **64 位浮点亚像素仿射 BICUBIC + 首尾帧平滑过渡引擎**，按输入锚图纵横比生成 4 种运镜与影调各异的真实高清 MP4（让盲选网格每路 Take 肉眼可辨运动与过渡差异）。

### 2. Multi-Take 并发抽卡引擎与废片损耗自动核算
- [apps/api/app/core/video_factory.py](../../apps/api/app/core/video_factory.py)（新增）：
  - **首尾帧锚定管理**（`update_shot_anchor_frames`）：持久化绑定单镜头 `shots.keyframe_media_id` 与 `shots.endframe_media_id`；
  - **单镜 `N=1..4` 并发抽卡管线**（`run_multi_take_generation_pipeline`）：自动选用匹配供应商的模型方言提示词（Kling/Seedance/Veo），经 `BillableProviderGateway.invoke_video_generate` 并发执行 `N` 路抽卡，逐笔写入 `media_files`、`shot_takes` 与 `cost_ledger`；
  - **星标定稿与废片自动标记**（`select_shot_take` / `mark_shot_take_wasted`）：点击选定胜出 Take 后，自动将同镜头下所有未采纳的其余 Take 置为 `is_selected=0, is_wasted=1`，实时汇总全项目 `total_takes`、`wasted_takes_count`、`wasted_cost_cny` 与 `waste_rate_pct`（与 `cost_ledger` 精确对账误差 **`¥0.00`**）。
- [apps/api/app/routers/video_factory.py](../../apps/api/app/routers/video_factory.py)、[apps/api/app/workers/builtin_handlers.py](../../apps/api/app/workers/builtin_handlers.py)、[apps/api/app/main.py](../../apps/api/app/main.py)、[apps/api/app/core/config.py](../../apps/api/app/core/config.py)（新增/更新）：挂载 5 个视频工厂 REST 接口与 `shot_takes_generate` 异步任务处理器，前置硬锁 `409 ANIMATIC_NOT_LOCKED` 与整批 `N × 单价` 的 `402 BUDGET_CIRCUIT_BREAKER` 预算熔断；后端升级至 `2.0.0-alpha.12`。

### 3. 前端 Layer 2 Step 05「Multi-Take 抽卡池」与「首尾帧锚定」工作台
- [apps/web/src/components/VideoFactoryPanel.tsx](../../apps/web/src/components/VideoFactoryPanel.tsx)（新增）、[StudioIcons3D.tsx](../../apps/web/src/components/StudioIcons3D.tsx)、[ProjectWorkbenchView.tsx](../../apps/web/src/components/ProjectWorkbenchView.tsx)、[api.ts](../../apps/web/src/lib/api.ts)、[types.ts](../../apps/web/src/lib/types.ts)（更新）：
  - 挂载于 **「05 视频工厂 → Multi-Take 抽卡池 / 首尾帧锚定」**，提供顶部废片率复盘条、13 镜带星标/首尾帧标识胶片选择器、首尾双帧锚定面板、`N=1..4` 并发抽卡与档位选择器、**导演盲选隐藏模式开关**、以及 2×2/3 列可独立播放的 Take 视频网格与一键「★ 星标定稿（其余自动记废片）」。

### 4. 端到端自动化与红队测试
- [apps/api/tests/test_video_factory_takes.py](../../apps/api/tests/test_video_factory_takes.py)（新增 2 组全链路与红队熔断测试）。

---

## 二、自动化测试与真机实测证据

| 验证项 | 实测命令 / 接口 | 实测结果 |
|---|---|---|
| **后端全量回归测试** | `python -m pytest -q` | **`51 passed, 0 failed`**（含新增 2 组 Step 3.2 测试 `2 passed in 2.78s`） |
| **前端类型与生产构建** | `npm.cmd run typecheck && npm.cmd run build` | **`0` 错误（编译 `2.1s`，首页 `241 kB`）** |
| **首尾帧并发 3 路抽卡与 HTTP 206** | `PUT /shots/{id}/frames` + `POST /takes/generate (N=3, draft_720p)` | 3 路 MP4 全部成功落盘且均支持 `HTTP 206 Partial Content` 流式播放，`has_first_frame=True` & `has_last_frame=True` |
| **星标定稿 + 废片率对账** | `POST /takes/{winner}/select` | 胜出 Take `is_selected=True`，同镜其余 2 路自动标为 `is_wasted=True`，废片率 **`66.67%`**，与 `cost_ledger` 3 笔视频记账对账误差 **`¥0.00`** |

---

## 三、红队自爆测试矩阵

| 红队负面用例 | 预期防线 | 实测结果 |
|---|---|---|
| 未锁定 Animatic 预演直接调用 `/shots/{id}/takes/generate` | **`409 ANIMATIC_NOT_LOCKED`** 硬拦截，零入队零扣费 | ✅ **PASS** |
| 项目预算红线压低至 `¥1.00`，发起 3 路 `draft_720p` 抽卡（合计 `¥3.60`） | **`402 BUDGET_CIRCUIT_BREAKER`** 整批前置熔断，账本 `¥0.00` | ✅ **PASS** |

---

## 四、诚实披露的已知局限与后续衔接

1. **云端真实视频 API 凭据**：当前 `video` 槽位默认运行高保真首尾帧亚像素仿真驱动（用于零外部费用验收整套并发抽卡、首尾帧过渡、盲选定稿与废片率核算）；随时可在左侧「大模型」页热切 Token6688 聚合网关 / Kling 4.5 / Seedance 2.5 / Veo 3 并填入 API Key 立即切换真实云端视频生成。
2. **下一步预告（Phase 3 · Step 3.3 & Step 3.4）**：在您签收 Step 3.2 `PASS` 后，我们将依次推进 **Step 3.3（全链路预算熔断器 80% 黄牌预警 / 100% 硬熔断与负责人签字提额闭环强化）** 与 **Step 3.4（本地 RTX 4080 4K 超分 + 60fps 补帧 + 电影胶片 LUT 统一升格工厂）**。

---

## 五、待项目负责人终审检查清单（User Checklist）

当前右侧预览窗已停留在 **「极光旗舰咖啡机 AURORA X1 → 05 视频工厂 → Multi-Take 抽卡池」** 实测现场，您可以直接核验：
1. **首尾帧双锚定**：查看镜 #1 已绑定的首帧（光刀开场）与尾帧（黄金油脂萃取 / 4080 重打光成品）；
2. **Multi-Take 盲选网格**：3 路可独立播放的 Take 视频卡并排展示，支持切换「盲选模式」隐藏参数；
3. **废片率实时复盘**：Take #2 已亮绿星标定稿，Take #1 与 #3 自动标为 `已废片`，顶部废片率卡片实时精确显示 **`66.7%`** 与废片损耗金额。

请裁决 **Phase 3 · Step 3.2** 是否 **`PASS`**（签收后我将立刻启动 **Step 3.3：预算熔断器 80% 预警 / 100% 硬熔断与签字提额全链路闭环**），或提出 **`REVISE`** 修改意见！
