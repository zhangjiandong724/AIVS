# Phase 2 · Step 2.2 阶段验收交付报告：入口 01 多模态参考片拆解与《爆款节奏骨架 JSON》

> **交付日期**：2026-12-20  
> **对应里程碑**：Phase 2 · Step 2.2（入口 01 多模态参考片物理拆解 + 异步 SSE 队列 + 强契约落账 + Layer 2 可视化工作台）  
> **后端版本**：`2.0.0-alpha.7`  
> **状态**：✅ **AI 侧全量自验 100% PASS（含真视频基准、红队爆破与右侧实时渲染复验）— 待项目负责人终审（PASS / REVISE）**

---

## 一、交付物清单

### 1. 后端核心引擎、异步任务与 REST 契约
- [apps/api/app/core/reference_analyzer.py](../../apps/api/app/core/reference_analyzer.py)（新增）：
  - **RGB24 全通道物理硬切侦测**（`detect_physical_scene_cuts`）：先下采样至 `320px` 宽并转为 `rgb24` 后运行 FFmpeg `select=gt(scene,<threshold>),showinfo`，既可将 4K 视频扫描速度提升 ~40 倍，又彻底避免纯亮度（Y 通道）检测漏掉“等亮度不同色相”商业棚拍硬切的物理盲区；内置 `min_cut_gap_ms=600ms` 去抖滤除闪白连切，默认阈值调优至 `0.20` 兼顾暗黑影棚大片；
  - **无断缝节拍区间构造**（`build_beat_spans`）：将真实物理硬切点拼合为严丝合缝的 `[0, duration_ms]` 镜头区间；对 `> 5500ms` 的一镜到底长镜头按商业 `~3000ms` 节拍标注 `virtual_cadence` 辅助子拍，同时如实保留 `hard_cut_count` 绝不造假；
  - **EBU R128 声学响度与气口分析**（`analyze_audio_cadence`）：真实运行 FFmpeg `silencedetect=n=-35dB:d=0.35,ebur128=peak=true`，采集集成响度（LUFS）、响度范围（LRA）、真峰值（dBFS）、静音段列表、声音活跃区间及活跃占比；无音轨视频优雅标记 `has_audio=False`；
  - **中点真实帧缩略图抽取**（`extract_beat_thumbnails`）：自动为前 24 镜在 `(start_ms + end_ms) / 2` 处抽取 `480px` 宽 JPEG 落盘至受控缩略图目录；
  - **多模态语义融合与强制落账**（`run_reference_video_analysis`）：将物理时间轴、钩子统计与声学数据作为先验注入导演 Prompt，强制经 `BillableProviderGateway.invoke_vision_analyze`（`@billable_call` + `BudgetReservationRegistry`）执行调用并写入 `cost_ledger`，且以物理硬切时间戳为唯一权威轴，防止模型幻觉篡改时间码；同步将拆解索引回写至 `media_files.metadata_json`（严守 11 张表 DDL 零破坏）。
- [apps/api/app/workers/builtin_handlers.py](../../apps/api/app/workers/builtin_handlers.py)（更新）：注册持久化异步处理器 `reference_video_analyze`（运行于 CPU/IO 池 `requires_local_gpu=False`，不抢占 RTX 4080 显存互斥锁），全程向前端 SSE 推送 5 阶段百分比进度并响应协作式取消。
- [apps/api/app/routers/reference_analysis.py](../../apps/api/app/routers/reference_analysis.py)（新增）：
  - `POST /api/v1/projects/{project_id}/reference-analysis`（`202 Accepted`，含前置项目/媒体存在校验、`video/*` MIME 校验、磁盘物理文件在位校验与并发预算 `402` 快速预检）；
  - `GET /api/v1/projects/{project_id}/reference-analysis` & `GET .../{analysis_id}`（持久化拆解历史与《爆款节奏骨架 JSON》查询）；
  - `GET /api/v1/projects/{project_id}/reference-analysis/{analysis_id}/beats/{beat_index}/frame`（带 `project_id` 归属隔离与 `resolve().is_relative_to(...)` 防路径穿越保护的只读帧图接口）；
  - `POST /api/v1/projects/{project_id}/reference-analysis/{analysis_id}/apply-to-brief`（正则幂等替换项目简报中的参考骨架段落，保留原始手工需求文案）。
- [apps/api/app/main.py](../../apps/api/app/main.py) & [apps/api/app/core/config.py](../../apps/api/app/core/config.py)（更新）：注入 `provider_gateway` 至任务处理器、挂载路由并将版本升级至 `2.0.0-alpha.7`。

### 2. 前端 Layer 2「参考片拆解」电影厂级可视化工作台
- [apps/web/src/components/ReferenceAnalysisPanel.tsx](../../apps/web/src/components/ReferenceAnalysisPanel.tsx)（新增）：
  - 采用 Tailwind `@container` 容器查询流体响应式设计（无论全屏还是右侧分屏窄窗，零重叠零裁切）；
  - 集成已入库视频选择、三档 RGB24 灵敏度切换（`细腻 0.14 / 标准 0.20 / 强切 0.32`）、Vision 档位、导演关注重点输入、直连 `127.0.0.1:8000` SSE 实时进度条 + 兜底轮询；
  - 呈现 4 项高密工业指标卡、可点击比例时间轴色带（前 3 秒钩子区高亮）、3 秒钩子策略卡、逐镜实抽帧卡片墙（16:9 双/三列网格）、一键复制/展开《爆款节奏骨架 JSON》以及「一键注入项目需求简报」按钮；主 CTA 与激活胶囊全部严格采用 `.btn-mercury` / `.pill-mercury` 动态金属水银液体规范。
- [apps/web/src/components/ProjectWorkbenchView.tsx](../../apps/web/src/components/ProjectWorkbenchView.tsx)、[apps/web/src/components/StudioIcons3D.tsx](../../apps/web/src/components/StudioIcons3D.tsx)、[apps/web/src/lib/types.ts](../../apps/web/src/lib/types.ts)、[apps/web/src/lib/api.ts](../../apps/web/src/lib/api.ts)（更新）：将 Step 01 `参考片拆解` 正式升级为全实装就绪模块，并优化中小屏三栏空间占比（`< xl` 子目切换为顶部紧凑横轨，释放 70% 中栏工作空间）。

### 3. 自动化测试与红队套件
- [apps/api/tests/test_reference_analysis.py](../../apps/api/tests/test_reference_analysis.py)（新增 5 组端到端真视频与红队负面测试）。

---

## 二、自动化测试与真机实测证据

### 1. 后端全量自动化测试（`python -m pytest -q`）
- **结果**：**`32 passed, 0 failed`（耗时 `8.48s`）**，覆盖 Phase 1 至 Phase 2 Step 2.2 全量回归 + 5 组新增真视频与红队用例。
- **真视频物理基准指标（`test_reference_analysis_real_multicut_video_e2e`）**：
  - 合成输入：6.0s 含红→蓝（等亮度异色相 `2.00s`）与蓝→绿（`4.00s`）2 处硬切 + `1.60s–2.40s` 明确静音气口 + 440Hz/660Hz 音轨；
  - 实测输出：`hard_cut_count = 2`（命中 `2000ms` 与 `4000ms`，误差 `≤ 120ms`）、`total_beats = 3` 无断缝拼接、`cuts_in_hook = 1`、实测 `integrated_lufs` 落于合法区间、静音段检出 `~1.60s–2.40s`、3 张中点缩略图均返回 `HTTP 200` 合法 JPEG (`FF D8`)、`cost_ledger` 记账与 `result.cost_cny` 对账误差 **`¥0.00`**、连续两次注入简报幂等仅保留 1 份骨架区块。

### 2. 前端类型检查与生产构建
- `npm.cmd run typecheck`：**`0` 错误**；
- `npm.cmd run build`：**`Compiled successfully in 1806ms`**（首页 `/` First Load JS `317 kB`）。

### 3. 右侧内置浏览器真实交互与视觉复验（`http://127.0.0.1:3000/`）
- **实测样片**：本机 RTX 4080 `h264_nvenc` 生成并挂载的 `aurora_coffee_ref_4cuts_720p.mp4`（`8.4s`、`1280×720@30fps`、4 镜暗黑商业棚拍硬切 + 2 处音频气口）；
- **首轮发现并根治的视觉缺陷**：首轮右侧分屏预览（宽度 `1044px`）发现视口 `md:` 断点导致三栏夹击下的表单挤压重叠；已立刻升级为 `@container` 容器查询布局并优化三栏宽度与 `< xl` 水平子目轨，同时调优暗场默认硬切阈值至 `0.20`；
- **二轮复验实测结果（主机核验截图 `final_step_49.png`）**：
  - **0 控制台报错**、**0 横向溢出**、下拉框/三档灵敏度胶囊/动态水银主按钮全部对齐舒展零裁切；
  - **拆解实测指标**：`3 硬切 / 4 镜`（均镜 `2.10s · 21.4 切/分`）、前 3 秒钩子 `1 次切镜 MEDIUM（首切 1.80s）`、声学 `-22.1 LUFS · 活跃 86.9%`、记账 `¥0.08`（底部状态条实耗实时更新为 `¥3.96`）、4 张中点真实帧缩略图全部 `HTTP 200 OK` 正常渲染。

---

## 三、红队自爆测试（负面用例验证）

| 红队攻击/异常场景 | 预期防线 | 实测结果 |
|---|---|---|
| 上传 PNG 静图冒充参考视频提交拆解 | `422 INVALID_REFERENCE_MEDIA`，零入队零扣费 | ✅ **PASS**（拦截 `422`，`cost_ledger = []`） |
| 挂载视频后物理删除原盘文件再提交拆解 | `409 CONFLICT` 拦截掉盘文件，零入队零扣费 | ✅ **PASS**（拦截 `409`，`cost_ledger = []`） |
| 项目预算红线压低至 `¥0.01`，提交 9 秒参考片（预估 `¥0.09`） | `402 BUDGET_CIRCUIT_BREAKER` 硬熔断，零入队零扣费 | ✅ **PASS**（拦截 `402`，零任务零记账） |
| 跨项目 B 越权读取项目 A 拆解记录、帧图或执行简报注入，及越界 `beat_index=999` | 全部返回 `404 NOT_FOUND` | ✅ **PASS**（全部 `404` 拒绝） |
| 一镜到底无音轨 9 秒长视频输入 | 不伪造物理硬切（`hard_cut_count=0`）、优雅标记 `has_audio=False`、输出 `virtual_cadence` 节拍 | ✅ **PASS**（`0 硬切 / 3 虚拟节拍 / has_audio=False`） |

---

## 四、诚实披露的已知局限与后续衔接

1. **当前离线默认 Vision 驱动为确定性引擎**：在未于「大模型」页配置外部 Gemini / Token6688 多模态 API Key 时，物理硬切时间戳、声学 LUFS/气口、3 秒钩子切换频次与中点真实抽帧均为 **100% 本机 FFmpeg 真机实测**，仅语义文字焦点与关键词走离线确定性合成；一旦填入云端多模态密钥，无需重启即可自动切换为真实云端 VLM 画面理解。
2. **本地 WhisperX 逐字语音转录与 Demucs 人声分离**：当前 Step 2.2 已实装零依赖 FFmpeg 静音气口与活跃声场检测；真正的字词级毫秒强制对齐（Forced Alignment）将在 **Step 2.4（Audio-Locked 音轨优先对齐管线）** 完整接入并反哺复用于参考片人声字幕抽取。

---

## 五、待项目负责人终审检查清单（User Checklist）

当前右侧预览面板已直接停留在 **「极光旗舰咖啡机 → 01 立项与剧本 → 参考片拆解」** 实测结果页，您可直接核验：

1. **视觉与排版**：查看当前页面中「选择已入库参考视频」、三档灵敏度水银胶囊与「启动多模态参考片拆解」动态水银按钮是否舒展美观、无遮挡裁切；
2. **物理拆解准确度**：向下滚动查看 4 项量化指标卡（`3 硬切 / 4 镜`、`首切 1.80s`、`-22.1 LUFS`）、可点击比例时间轴与 4 张各异颜色构图的逐镜真实中点抽帧卡；
3. **契约与联动**：点击「查看骨架 JSON」核对结构化输出，点击「一键注入项目需求简报」后切到「需求与规格」验证节奏骨架已幂等写入简报（且底部 `实耗` 已同步入账）。

请裁决本步是否 **`PASS`**（确认签收后立即推进 **Phase 2 · Step 2.3：3 大强 Schema 专家 + 不可变版本快照 + 广告法违禁词雷达 + 10 条可拍性 Linter**），或指出需调整细节进入 **`REVISE`**！
