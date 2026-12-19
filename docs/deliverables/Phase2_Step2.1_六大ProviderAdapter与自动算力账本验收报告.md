# Phase 2 · Step 2.1 验收交付报告：六大 ProviderAdapter 骨架、并发预占与 `@billable_call` 自动算力账本

- **交付阶段**：Phase 2 · Step 2.1（六大可热插拔模型适配器抽象与实现 + 并发预占防穿透账本 + `@billable_call` 强制计费与 `Animatic-First` 守卫 + 运行时热切换配置路由 + 前端「模型路由与硬件体检」实时联动）
- **交付日期**：2026-12-19
- **实时预览地址**：工作台 `http://127.0.0.1:3000`（`商业与算力 → 模型路由与硬件体检`）｜后端 OpenAPI `http://127.0.0.1:8000/docs`
- **AI 侧自验结论**：✅ **ALL CHECKS PASSED（后端 24/24 pytest 100% PASS + 4 项红队攻防爆破全部命中防线 + TypeScript 0 错误 + Next.js 生产构建通过 + 右侧实时页面 6 槽位联调与门禁实测 PASS）**
- **项目负责人终审状态**：⏳ **待裁决（请复核后回复 PASS 或 REVISE 意见）**

---

## 一、Step 2.1 交付物清单

| 模块 | 文件路径 | 核心工业级实现 |
|---|---|---|
| **并发预占账本与错误契约** | [apps/api/app/core/budget.py](../../apps/api/app/core/budget.py)、[apps/api/app/core/errors.py](../../apps/api/app/core/errors.py)、[apps/api/app/schemas/domain.py](../../apps/api/app/schemas/domain.py) | 引入线程/协程安全的 `BudgetReservationRegistry`：每次调用前在锁内原子校验 `spent + reserved + estimated <= budget_cap_cny` 并登记在途预占（彻底消灭并发抢额穿透 25% 红线漏洞），无论成功/失败/超时均在 `finally` 中零泄漏释放；新增 `PROVIDER_CONFIG_ERROR (400)`、`PROVIDER_INVOCATION_ERROR (502)`、`STRUCTURED_OUTPUT_INVALID (502)` 错误契约 |
| **六大 `ProviderAdapter` 抽象契约** | [apps/api/app/providers/base.py](../../apps/api/app/providers/base.py)、[apps/api/app/providers/pricing.py](../../apps/api/app/providers/pricing.py) | 严格对齐《工程契约规范》第七章落地 `LLMAdapter` / `VisionUnderstandAdapter` / `ImageAdapter` / `VideoAdapter` / `AudioTTSAdapter` / `MusicSFXAdapter` 六大基类、`VideoStructureDNA` 结构化视频骨架、稳健 JSON 提取器，以及基于 `Decimal` 的主流商用/本地 4080 人民币单价目录（DeepSeek / Gemini / Qwen / 豆包方舟 / OpenAI / Claude / ComfyUI 本地 ¥0 / 可灵 / 即梦 / Veo 等） |
| **高保真离线驱动 + 真云端/本地驱动** | [apps/api/app/providers/mock_adapters.py](../../apps/api/app/providers/mock_adapters.py)、[apps/api/app/providers/cloud_adapters.py](../../apps/api/app/providers/cloud_adapters.py) | **离线驱动**：零外网/零 Key 即可通过本机 FFmpeg/FFprobe 生成真实 PNG 关键帧、24kHz 精准时长 WAV 音频、MP4 视频与强 Schema 结构化对象；<br>**真云端/本地驱动**：纯 `httpx.AsyncClient` 直连 OpenAI 兼容端点、Google Gemini 原生 REST（含原生视频理解）、Anthropic Claude、本地 4080 ComfyUI `/system_stats` 与云端图像/TTS/视频/音效路由，**零厂商 SDK 绑定** |
| **强制计费与热切换注册中心** | [apps/api/app/providers/billing.py](../../apps/api/app/providers/billing.py)、[apps/api/app/providers/registry.py](../../apps/api/app/providers/registry.py) | 实现 `@billable_call` 装饰器与 `BillableProviderGateway`：发包前强制校验 `Animatic-First`（`video` 未锁稿直拒 `409`）+ 并发预占（超限直拒 `402`）；支持 Schema 漂移自动自愈重试并将每次重试损耗以 `is_retry=True` 照实落入 `cost_ledger`（即使重试耗尽失败也零遗漏入账）；配置原子持久化于 `storage/provider_config.json`（Git 强忽略，API 响应全程脱敏 `sk-••••xxxx`） |
| **REST 接口与前端真实联动** | [apps/api/app/routers/providers.py](../../apps/api/app/routers/providers.py)、[apps/web/src/components/PipelineSlotView.tsx](../../apps/web/src/components/PipelineSlotView.tsx)、[apps/web/src/components/StudioShell.tsx](../../apps/web/src/components/StudioShell.tsx)、[apps/web/src/lib/api.ts](../../apps/web/src/lib/api.ts) | 开放 `GET /api/v1/providers`、`PATCH /api/v1/providers/{slot}`、`POST /api/v1/providers/{slot}/ping` 与 `POST /api/v1/providers/sandbox/billable-probe`；前端「商业与算力 → 模型路由与硬件体检」升级为真实 6 槽位热切换/密钥脱敏配置/连通性 Ping/沙盒计费面板，底部 30px 全局状态条实时联动真实 `预占 ¥x.xx` |

---

## 二、自动化测试与红队爆破实测证据

### 2.1 全量测试与编译校验
- **后端 `pytest -v`**：**`24/24 passed (100%)`**（Phase 1 原有 20 项零退化 + Step 2.1 新增 4 大端到端与红队套件全部通过，耗时 `5.89s`）；
- **前端 `tsc --noEmit` & `next build`**：**`0` 类型错误**，生产构建一次通过。

### 2.2 四项红队负面用例爆破记录（[test_providers_and_billing.py](../../apps/api/tests/test_providers_and_billing.py)）

| 红队攻击场景 | 预期工业防线 | 实测结果 | 判定 |
|---|---|---|---|
| **攻防 1：未锁 Animatic 直接调用 `VideoAdapter`** | 在任何网络发包与计费之前物理拦截，返回 `HTTP 409 [ANIMATIC_NOT_LOCKED]`，账本写入 0 笔 | 实测在单测与 `/sandbox/billable-probe` 均精准抛出 `409 ANIMATIC_NOT_LOCKED`，`cost_ledger` 0 增量；锁稿后放行生成真实 MP4 并落账 | ✅ PASS |
| **攻防 2：3 路并发 LLM 抢占 `¥0.03` 紧预算（单次预计 `¥0.02`）** | 并发预占锁必须仅放行 1 路，另外 2 路看到 `reserved_cny > 0` 并被 `HTTP 402 [BUDGET_CIRCUIT_BREAKER]` 拦截，结束后预占归零 | 实测放行 `1` 路、熔断 `2` 路，在途期间观测到 `reserved_cny = ¥0.02`，拦截详情带回 `reserved_cny`，结束后 `reserved_cny == 0.0` 且 `spent_cny <= budget_cap_cny` | ✅ PASS |
| **攻防 3：LLM 输出格式漂移（非 JSON / Markdown 包裹 / 连续 3 次畸形）** | 畸形输出自动重试自愈；无论最终成功还是重试耗尽抛出 `502 STRUCTURED_OUTPUT_INVALID`，全部已消耗尝试均按 `is_retry=True` 照实入账 | 场景 A 经 1 次重试自愈并落账 2 笔（`is_retry=0` + `is_retry=1`，`retry_cost_cny > 0`）；场景 B 抛出 `502 STRUCTURED_OUTPUT_INVALID` 且 3 笔损耗全部入账、预占 0 泄漏 | ✅ PASS |
| **攻防 4：密钥脱敏、断 Key 体检与无重启热切换** | 写入 `sk-super-secret-99887766` 后 API 严禁回传明文；清 Key 后 ping 云端返回 `400 PROVIDER_CONFIG_ERROR`；热切回离线引擎无需重启立刻恢复 | 实测返回 `sk-••••7766`、重启后重新读取 `provider_config.json` 配置完整保留、清 Key 返回 `400 PROVIDER_CONFIG_ERROR`、切回离线模式立即 `ok=true` | ✅ PASS |

---

## 三、诚实披露的已知局限与 Step 2.2 衔接

1. **云端实跑待填入真实 API Key**：默认 6 个槽位出厂配置为 `mock_offline`（保证无 Key 也能 100% 跑通全链路与计费账本）；若你在 Phase 2.2–2.3 想直接跑真实大模型（如 DeepSeek / Gemini / 通义千问 / 火山方舟 / OpenAI 兼容中转），现在即可直接在右侧「商业与算力 → 模型路由与硬件体检」中点击「配置 / 热切换」填入 Key 并点「连通性体检」，无需改任何代码或重启服务。
2. **ComfyUI / 可灵 / 即梦 / ElevenLabs 具体异步任务编排**：当前已完成接口契约、计费单价与连通性体检占位，真实工作流模板与多 Take 轮询按总纲分别在 **Step 2.5**（关键帧）、**Phase 3**（4080 ComfyUI + 视频抽卡工厂）与 **Phase 4**（SFX/BGM 三轨混音）接入。

---

## 四、待你终审检查清单（Step 2.1 Acceptance Checklist）

- [ ] **打开右侧 `商业与算力 → 模型路由与硬件体检`**：确认 6 大 ProviderAdapter 路由卡、计费单价、4080 硬件状态与顶部「全局并发在途预占」清晰直观；
- [ ] **亲手点测一次沙盒计费与红队门禁**：在「`@billable_call` 自动计费与硬门禁实测沙盒」点一次「计费测 LLM」观察底部 30px 状态栏实耗实时增长，再点一次红色「红队测 Video 门禁」确认现场弹出 `409 [ANIMATIC_NOT_LOCKED]` 红框拦截；
- [ ] **尝试热切换配置（可选）**：点任意槽位的「配置 / 热切换」查看内置供应商预设（DeepSeek / Gemini / Qwen / 火山方舟 / ComfyUI 本地等）与密钥脱敏机制。

> **裁决指令**：  
> - 回复 **「Step 2.1 通过 / PASS」** → 立即锁定 `phase2-step2.1` 基线并启动 **Step 2.2（入口 01 多模态参考片拆解：PySceneDetect 镜头切点 + FFprobe/音频分析 + 结构化爆款节奏骨架 JSON）**；  
> - 回复 **「打回修改 + 具体意见」** → 立即精修修正并重新自验交付。
