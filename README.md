# AIVS 2.0 — AI Video Studio

> **单人超级制片公司操作系统（One-Person AI Film Studio OS）**  
> 基于 **Asset-First（资产圣经）+ Audio-Locked（音画锁长）+ Animatic-First（动态预演网关）+ RTX 4080 混合算力超分 + 剪映/OTIO 双轨交付** 构建的工业级 AI 视频创意与制片引擎。

## 核心文档导航

0. **[项目级最高行为与交付铁律（AGENTS.md）](AGENTS.md)** — 自动常驻生效的项目级规则：分步精磨、强制自验先行、用户一票终审修正闭环、“吊打 ChatGPT”级第一性原理推理与工业标准。
1. **[AIVS 2.0 工业级全案定稿方案](AIVS_2.0_工业级全案定稿方案.md)** — 战略定位、单元经济账、四大专用 DAG 蓝图、混合算力与商业运营全案定稿。
2. **[全周期分期研发路线与验收总纲](docs/01_全周期分期研发路线与验收总纲.md)** — 共 6 期（Phase 0 ~ Phase 5）24 个精磨步骤、工期预估、量化验收红线与 PDCA 打回返工闭环。
3. **[技术架构与工程契约规范](docs/02_技术架构与工程契约规范.md)** — 数据库 Schema、可拍性 Linter 规则集、RTX 4080 16GB 显存仲裁器、平台安全区坐标与剪映/OTIO 双轨映射。
4. **[阶段验收交付报告库](docs/deliverables/)** — 每一期/每一步的自验报告与用户终审记录（当前最新：[Phase 1 · Step 1.4 暨 Phase 1 收官验收报告](docs/deliverables/Phase1_Step1.4_暗黑工作台与Phase1收官验收报告.md)｜已签收：[Step 1.3](docs/deliverables/Phase1_Step1.3_异步任务队列与SSE验收报告.md) / [Step 1.2](docs/deliverables/Phase1_Step1.2_零拷贝媒体与流式播放验收报告.md) / [Step 1.1](docs/deliverables/Phase1_Step1.1_后端与数据库骨架验收报告.md) / [Phase 0](docs/deliverables/Phase0_归档与定稿验收报告.md)）。
5. **[V1 旧版归档目录](archive/v1-legacy/ARCHIVE_MANIFEST.md)** — V1 旧方案与旧原型无损封存（含 SHA-256 校验记录，仅保留深色 UI 视觉基因作为参考）。

## 一键启动本地工作室

```powershell
.\scripts\start-studio.ps1
```

启动后访问工作台 `http://127.0.0.1:3000`（后端接口文档 `http://127.0.0.1:8000/docs`）。

## 当前进度

- **Phase 0（旧版归档 + 正式定稿 + 路线与契约确立）**：✅ 已签收（Git 标签 `phase0-baseline`）。
- **Phase 1（工业底座、资产圣经库与暗黑工作台骨架）**：✅ 全 4 步已完成自验并提交终审（Git 标签 `phase1-step1.4` / `phase1-complete`）。
- **Phase 2（多模态拆解、音画锁定、可拍性编译与 Animatic 动态预演闭环）**：⏳ 待 Phase 1 终审通过后启动。
