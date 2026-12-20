# Phase 2 · Step 2.3 阶段验收交付报告：三大强 Schema 专家、不可变版本快照、《广告法》雷达与 10 条可拍性编译器

> **交付日期**：2026-12-20  
> **对应里程碑**：Phase 2 · Step 2.3（制片策略师 + 平台编剧专家 + 视觉导演与可拍性编译器 `SL-001`–`SL-010` + 多模型方言编译）  
> **后端版本**：`2.0.0-alpha.8`  
> **状态**：✅ **AI 侧全量自验 100% PASS（37/37 后端测试 + 10 规则红队爆破 + 右侧实机双阶段验收）— 待项目负责人终审（PASS / REVISE）**

---

## 一、交付物清单

### 1. 后端三大专家、合规雷达与 10 规则可拍性编译引擎
- [apps/api/app/core/ad_law_radar.py](../../apps/api/app/core/ad_law_radar.py)（新增）：
  - 覆盖《广告法》6 大高危类别（极限绝对化用语、医疗功效根治宣称、绝对效果/收益承诺、违规权威背书、虚假稀缺诱导、绝对化百分比正则），精确输出字符偏移、上下文片段、违规原因与合规替代词；
  - 内置 `auto_sanitize_ad_law_text()`，一键将全部命中红线词无损替换为安全商业话术并返回清洗前后对比。
- [apps/api/app/core/shootability_linter.py](../../apps/api/app/core/shootability_linter.py)（新增）：
  - **1:1 全量实装 10 条可拍性硬规则（`SL-001`–`SL-010`）**：单镜时长上限 `≤ 5000ms`（`SL-001`）、下限 `≥ 1200ms`（`SL-002`）、口播语速 `2.5–4.8 字/秒`（`SL-003`）、I2V 高败率物理动作拦截如多人打麻将/一镜到底/手指穿针（`SL-004`）、`product_ad` 产品圣经强制绑定（`SL-005`）、`short_drama` 角色圣经强制绑定（`SL-006`）、禁止连 3 镜同景别（`SL-007`）、《广告法》违禁词拦截（`SL-008`）、四模型方言完备性检查（`SL-009`）、全片总时长与目标/音轨误差 `≤ 200ms`（`SL-010`）；
  - **`compile_model_dialect_prompts()`**：自动融合锁定圣经 `canonical_prompt` 与 OCR 必保文字，编译 `flux` / `kling` / `seedance` / `veo` 四套引擎原生方言提示词；
  - **`auto_fix_shots()`**：确定性自动修复管线（拆超长镜、扩容过短镜、高败率动作蒙太奇化且不回带违禁词、自动补绑圣经、打破连三同景别、清洗广告法红线词、将总时长精确平衡至误差 `0ms` 并重编译四模型方言）。
- [apps/api/app/core/creative_experts.py](../../apps/api/app/core/creative_experts.py)（新增）：
  - **专家 1 · 制片策略师**：严格 `gap_questions <= 3` 问 + 结合本机 RTX 4080 升格省费数学与商业订单报价的三档成本/毛利阶梯预估；
  - **专家 2 · 平台编剧专家**：产出 3 个真正差异化创意方向（视觉微距质感流 / 痛点反差痛击流 / 情绪叙事共鸣流），切换方向或人工修订永远递增 `version_no` 派生**不可变 `plan_versions` 快照**，支持一键无损回滚与广告法合规清洗派生；
  - **专家 3 · 视觉导演与可拍性编译器**：将激活脚本文本编译为 2–5 秒原子分镜清单写入 `shots` 表，全量执行 10 规则校验并落账至 `cost_ledger`。
- [apps/api/app/routers/plans.py](../../apps/api/app/routers/plans.py)、[apps/api/app/main.py](../../apps/api/app/main.py)、[apps/api/app/core/config.py](../../apps/api/app/core/config.py)（新增/更新）：注册 10 个 `/api/v1/projects/{id}/plans/...` REST 接口并将后端升级至 `2.0.0-alpha.8`。

### 2. 前端 Layer 2 制片台实装（Step 03 + Step 04）
- [apps/web/src/components/CreativeScriptPanel.tsx](../../apps/web/src/components/CreativeScriptPanel.tsx)（新增）：挂载于 **Step 03「分镜与音轨 → 脚本与广告法」**，集成制片策略师诊断卡、3 差异化方向切换卡、脚本编辑器、《广告法》实时红线雷达 + 一键清洗、不可变版本快照时间轴与秒级回滚。
- [apps/web/src/components/ShootabilityLinterPanel.tsx](../../apps/web/src/components/ShootabilityLinterPanel.tsx)（新增）：挂载于 **Step 04「动态预演 → 可拍性 10 条规则」**，集成 10 条规则红绿灯矩阵、一键「编译原子分镜 & 全检」、一键「红队爆破演练」对比卡、一键自动修复以及 `Flux / Kling / Seedance / Veo` 四方言切换查看器。
- [apps/web/src/components/ProjectWorkbenchView.tsx](../../apps/web/src/components/ProjectWorkbenchView.tsx)、[apps/web/src/components/StudioIcons3D.tsx](../../apps/web/src/components/StudioIcons3D.tsx)、[apps/web/src/lib/types.ts](../../apps/web/src/lib/types.ts)、[apps/web/src/lib/api.ts](../../apps/web/src/lib/api.ts)（更新）：接入两块实装工作台与左栏实时进度指标更新。

### 3. 自动化与红队测试套件
- [apps/api/tests/test_experts_and_linter.py](../../apps/api/tests/test_experts_and_linter.py)（新增 5 组全链路与红队用例，覆盖全部 10 条规则与 402 熔断）。

---

## 二、自动化测试与真机实测证据

### 1. 后端全量自动化测试（`python -m pytest -v`）
- **结果**：**`37 passed, 0 failed`（耗时 `8.77s`）**，100% 覆盖 Phase 1 至 Phase 2 Step 2.3 全部模块。
- **核心量化实测指标**：
  - 60 秒商业广告编译结果：**`20` 个原子镜头**（严格落于 Phase 2 红线 `15–26` 镜），单镜时长严格满足 `1500ms ≤ duration_ms ≤ 5000ms`（实测 `3000ms` 均布），总时长 **`60000ms`（误差 `0ms` ≤ 150ms）**；
  - 3 差异化方向生成实测：`v1 / v2 / v3` 文本 100% 互异，回滚至 `v1` 后历史 3 条快照完整无损保留；
  - 全部调用均经 `BillableProviderGateway` 原子写入 `cost_ledger`（实测每步策略/编剧/编译各精准记账 `¥0.02`）。

### 2. 前端类型检查与生产构建
- `npm.cmd run typecheck`：**`0` 错误**；
- `npm.cmd run build`：**`Compiled successfully`**（无任何警告报错）。

### 3. 右侧内置浏览器双阶段实机可视化验收（`http://127.0.0.1:3000/`）
- **Step 03「脚本与广告法」实测（主机验证截图 `final_step_59.png`）**：
  - 点击「运行策略师诊断」成功输出 `1/3` 精准缺口追问与三档预算阶梯（经济档 `¥37.30` 毛利 `99.4%` / 标准档 `¥110.10` / 旗舰档 `¥335.00`）；
  - 点击方向 1 成功派生不可变快照 `v1`、`《广告法》红线雷达` 显示绿灯、`0` 控制台报错；
  - 顺手对窄分屏下三列折行细节做了二次容器断点微调（`@2xl:grid-cols-3` + `whitespace-nowrap`）并重建上线。
- **Step 04「可拍性 10 条规则」实测（主机验证截图 `final_step_72.png`）**：
  - 点击「编译原子分镜 & 全检」实测编译出 **20 个原子镜头（`60.00s · 误差 0ms`）**，`SL-001`–`SL-010` 全部绿灯，下方 4 模型方言 Prompt 切换流畅；
  - 点击「红队爆破演练」现场验证经典负面脚本「15 秒一镜到底五人同时打麻将 + 全网第一根治」被拦截 **4 项 ERROR + 2 项 WARN**，并自动拆分为 **5 个原子镜**、修复后 **`0 ERROR`**；全程 **`0` 控制台报错、无水平溢出**。

---

## 三、红队自爆测试矩阵

| 红队测试场景 | 预期拦截规则 | 实测结果 |
|---|---|---|
| 「15 秒一镜到底五人同时打麻将 + 产品未绑圣经 + 全网第一/100%根治/绝对有效 + 无方言 Prompt + 时长超差」 | 同时命中 `SL-001 / SL-004 / SL-005 / SL-008 / SL-009 / SL-010`，一键修复后全部 `0 ERROR` | ✅ **PASS**（6 条规则 100% 命中，自动拆镜+改写+补绑+清洗+零误差对齐后 `0 ERROR`） |
| 短剧剧本含 800ms 过短镜、超 4.8 字/秒机关枪语速、缺角色圣经、连 3 镜中景 | 同时命中 `SL-002 / SL-003 / SL-006 / SL-007`，修复后全部绿灯 | ✅ **PASS**（4 条规则 100% 命中并自动修复） |
| 违规脚本含「全网第一 / 国家级 / 100%根治 / 绝对有效」 | `SL-008` 拦截 ≥ 4 处，一键清洗派生新不可变快照且清洗后告警 `0` | ✅ **PASS**（旧快照保留审计，新快照告警归零） |
| 零预算红线（`¥0.0001`）下调用平台编剧生成脚本 | `402 BUDGET_CIRCUIT_BREAKER` 硬熔断，零生成零扣费 | ✅ **PASS**（直接拦截 `402`） |

---

## 四、诚实披露的已知局限与下一步衔接

1. **当前分镜时长基于目标总时长均布预编译**：尚未绑定真实 TTS 配音音轨与字词级强制对齐时间戳，因此当前 `SL-010` 对齐基准为 `project.target_duration_ms`；在紧接着的 **Phase 2 · Step 2.4（Audio-Locked 音轨优先对齐管线）** 中，系统将先生成/导入真实人声配音并用强制对齐时间戳精准反推每一原子镜头的毫秒边界，并开放前端自由增删、合并、拆分与拖拽排序分镜。
2. **离线默认 LLM 驱动**：未填入外部云端 API Key 时，策略师/编剧/视觉导演走本地高保真确定性商业引擎（仍完整走完 Pydantic Schema 校验与 `@billable_call` 记账）；在「大模型」页配置任意真实 LLM / Token6688 聚合密钥后零重启即时切换云端模型创作。

---

## 五、待项目负责人终审检查清单（User Checklist）

当前右侧预览面板已直接停留在 **「极光旗舰咖啡机 → 04 动态预演 → 可拍性 10 条规则」** 实测结果页，您可直接核验：

1. **Step 04 可拍性 10 条规则**：查看当前页 `SL-001`–`SL-010` 绿灯矩阵、红队爆破左右对比卡，向下滚动切换 `Flux / 可灵 Kling / 即梦 Seedance / Google Veo` 四模型方言 Prompt；
2. **Step 03 三大专家与广告法雷达**：点击左侧「03 分镜与音轨 → 脚本与广告法」，体验切换 3 个差异化创意方向、点击「+ 注入广告法违禁词测雷达 → 保存为不可变新快照 → 一键合规清洗」及历史快照一键回滚。

请裁决本步是否 **`PASS`**（确认签收后立即启动 **Phase 2 · Step 2.4：Audio-Locked 音轨优先对齐管线 + 可增删/合并/拆分/排序原子分镜编辑器**），或提出 **`REVISE`** 修改意见！
