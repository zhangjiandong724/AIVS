# AIVS 2.0 — AI Video Studio

<p align="center">
  <strong>本地部署生成式 AI 图像 / 视频自动制片工作流 · 单人超级制片公司操作系统（One-Person AI Film Studio OS）</strong><br/>
  支持多模态 API Key 接入云端付费生成、第三方聚合中继网关与本地 RTX 显卡混合算力协作
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Version-v2.1.0-10B981?style=flat-square" alt="Version"/>
  <img src="https://img.shields.io/badge/Backend-FastAPI%20%2B%20SQLite%20WAL-0EA5E9?style=flat-square" alt="Backend"/>
  <img src="https://img.shields.io/badge/Frontend-Next.js%2015%20%2B%20Three.js-18181B?style=flat-square" alt="Frontend"/>
  <img src="https://img.shields.io/badge/GPU-RTX%204080%20NVENC%20%2B%20ComfyUI-76B900?style=flat-square" alt="GPU"/>
  <img src="https://img.shields.io/badge/Tests-62%20Passed%20(100%25)-10B981?style=flat-square" alt="Tests"/>
</p>

---

## 一、项目简介与核心定位

**AIVS 2.0（AI Video Studio）** 是一套面向商业视频接单、个人导演与小型创意团队的 **本地化全链路 AI 影视制片与商业交付操作系统**。

与传统“盲目输入提示词随机抽卡、反复烧钱废片、无法成片交付”的散装工具不同，AIVS 2.0 将商业影视工业流程固化为 **三大核心铁律**：

1. **Asset-First（资产圣经先锁死）**：先统一沉淀角色、产品外观、场景与声纹参考资产并锁定，拒绝无锚点随机抽卡导致的人物/商品崩坏。
2. **Audio-Locked（先配音、后定镜头）**：先生成真实配音并做毫秒级时间轴对齐，再由音轨反推 2–5 秒原子分镜时长，彻底解决 AI 视频“嘴不对词、节奏拖沓”的顽疾。
3. **Animatic-First（动态故事板锁稿门禁）**：在动态预演片（Animatic）完成画幅安全区审核并点击锁稿之前，系统在网关底层**硬阻断（HTTP `409 ANIMATIC_NOT_LOCKED`）一切付费视频生成 API 调用**，先把节奏定死再花真钱抽视频。

---

## 二、项目用途与四大商业业务蓝图（DAG）

AIVS 2.0 内置 4 套可直接用于商业接单与内容量产的专用制片流水线：

| 业务蓝图 | 类型标识 | 典型商业用途 | 核心流水线特性 |
| :--- | :--- | :--- | :--- |
| **商业产品广告 / 宣传片** | `product_ad` | 高客单价品牌片、电商主图/详情页 TCV、新品发布片 | 产品圣经锚定、广告法违禁词雷达、16:9 / 9:16 / 1:1 多比例 NVENC 母带、包尾 Packshot 与版权合规打包 |
| **专业专家口播 / 知识片** | `talking_head` | IP 个人打造、口播带货、教程/干货短视频 | 口播逐字稿强对齐、离线中文 SAPI / 云端高保真 TTS、B-Roll 镜头自动插播、侧链闪避人声清晰增强 |
| **连续漫剧 / 微短剧** | `short_drama` | 多集连载 AI 短剧、动态漫、IP 故事片 | 跨集角色/场景圣经继承、剧集连续性追踪、支持「精品 6 步逐步确认」与「批量圣经直出」双轨开关 |
| **爆款信息流 A/B 裂变** | `viral_ab` | 抖音/视频号/小红书付费投流测试 | **1 套中后段正片 × 3 套黄金前 3 秒钩子** 共享算力裂变合成，大幅降低信息流测款成本 |

---

## 三、核心功能矩阵

### 1. 电影厂级暗黑工作台 & 零算力 3D 导演台
- **双层极简空间**：`72px` 超窄暗黑左侧图标轨（`首页 / 项目库 / 工坊 / 导演台 / 大模型 / Skill / 资产库 / 商业`）+ 动态液态金属水银交互按钮 + 翡翠绿 60fps 声画同步播放器。
- **单模态工坊（视频 / 图像 / 音频）**：纯黑全幅画布 + 底部可折叠悬浮胶囊操控坞，内嵌单次实时预估价、5 档路由策略、25 种运镜预设。
- **3D 导演台（WebGL 零算力白模预演）**：纯浏览器 Three.js 搭景、摆多机位、调 24 小时自然光照，免费导出 1080p 白模预演视频喂给图生视频/控镜模型。

### 2. 多模态模型路由器 & 并发预算熔断账本
- **6 大标准化 ProviderAdapter**：覆盖 `LLM` / `Vision` / `Image` / `TTS` / `Video` / `BGM` 全模态。
- **灵活接入模式**：支持 **离线免费本地模式（Mock + Windows 中文 SAPI + 本机 FFmpeg/NVENC）**、**主流云端厂商直连 API Key**、**OpenAI 兼容第三方聚合中继网关**，以及 **本地 ComfyUI 无头 Worker**。
- **5 档智能路由策略**：`local_first（本地优先）` / `stable（高稳优先）` / `price（低价优先）` / `speed（极速优先）` / `quality（画质优先）`。
- **自动算力账本与 25% 预算硬熔断**：所有 API 调用强制经由 `BillableProviderGateway` 并发预占并逐笔落入 `cost_ledger`；默认当算力消耗触及商业订单报价的 **25%**（80% 黄牌预警）时自动熔断拦截，需项目负责人签字提额方可放行。

### 3. 前期编译、音画锁长与 RTX 4080 混合算力制片
- **多模态参考片拆解**：自动分析竞品/参考样片节拍、镜头切换点与爆款节奏骨架。
- **三大专家评审 + 10 条可拍性 Linter + 广告法雷达**：自动拦截绝对化违禁词、超长不可拍镜头与主体失锚风险。
- **0-B-frame CFR 无抖动编码 & `-14 LUFS` 三轨混音**：全链路强制 H.264 `yuv420p` + `-bf 0` + CFR + `+faststart` + `48kHz AAC-LC`，配合人声优先侧链闪避（Sidechain Ducking）达到广电级 `-14 LUFS` 响度。
- **RTX 4080 (16GB VRAM) 显存互斥仲裁**：GPU 任务严格单并发队列（`job_gpu_concurrency=1`）+ CPU 任务 4 并发，杜绝本地生图/超分/NVENC 渲染 OOM；支持 Multi-Take 盲选版本树与废片率自动追踪。

### 4. 后期交付、客户帧级审片门户 & 商业合规 OS
- **双轨专业剪辑工程导出**：一键导出 **剪映专业版草稿（Jianying Draft JSON）** 与 **OpenTimelineIO（OTIO / FCPXML）**，支持无缝接入 Premiere / DaVinci Resolve / 剪映精剪。
- **Frame.io 级免登录外部客户审片门户（`/review/[token]`）**：
  - 客户打开专属链接即可审片，内置漂移防盗水印（支持 FFmpeg 物理烧录）；
  - 画面任意位置点击打点批注（精确到毫秒与对应镜头 `Shot #N`）；
  - **Pin 定向局部重抽闭环**：基于打点坐标执行局部重打光/重绘，1:1 方形素材转 9:16 竖屏自动启用**模糊铺底 + 主体完整保全构图**（杜绝商品裁切），卡片内置 **Before/After 拖动滑块 + 并排对照 + 重抽视频对比抽屉** 及一键替换核销；
  - 支持超合同免费修改轮次自动生成增项变更单，最终签发 **SHA-256 里程碑锁稿证书**。
- **商业 OS 精密经营大盘 & AIGC 合规**：
  - 全链路采用 `Decimal("0.0001")` 精确对账，保证经营大盘花费与 `cost_ledger` 原始明细**逐笔核对误差严格 `¥0.00`**；
  - **物理级版权水印门禁**：未授权（`unverified`）素材在清洁母版模式下触发 `409 UNLICENSED_MEDIA_BLOCKED` 硬阻断，仅允许带水印预览导出；
  - **AIGC 显隐式双合规**：支持安全区显式角标（`AI 辅助生成 · AIGC`）、片尾声明及 MP4 容器隐式元数据（`CN-AIGC-2025-LABEL`），并经独立 `ffprobe` 二进制核验。

---

## 四、系统架构与目录说明

```mermaid
flowchart LR
    U["导演 / 制片人<br/>Next.js 15 暗黑工作台 (:3000)"] --> API["FastAPI 制片引擎 (:8000)"]
    C["外部甲方客户<br/>/review/[token] 审片门户"] --> API
    API --> DB[("SQLite WAL 11 核心表<br/>+ CAS 零拷贝媒体库")]
    API --> GW["BillableProviderGateway<br/>并发预算预占 + Animatic 409 门禁"]
    GW --> CLOUD["云端多模态 API / 聚合网关<br/>(LLM/Vision/Image/Video/TTS/BGM)"]
    GW --> LOCAL["本地混合算力调度器<br/>RTX 4080 VRAM 仲裁 / ComfyUI / SAPI TTS"]
    API --> PACK["后期交付引擎<br/>NVENC 多比例母带 / -14 LUFS 混音<br/>剪映草稿 & OTIO / AIGC 合规核验"]
```

```text
AIVS — AI Video Studio/
├── apps/
│   ├── api/                        # FastAPI + SQLAlchemy + Alembic 后端制片引擎
│   │   ├── app/
│   │   │   ├── core/               # 计费网关、显存仲裁、音画混音、母带打包、审片、商业 OS 等核心引擎
│   │   │   ├── providers/          # 6 大模态 ProviderAdapter（离线/云端/聚合网关/ComfyUI）
│   │   │   ├── routers/            # RESTful API 与 SSE / Range 206 流媒体路由
│   │   │   └── models/             # 11 张核心表 SQLAlchemy ORM 模型
│   │   ├── alembic/                # 数据库版本迁移脚本
│   │   ├── tests/                  # 24 个测试模块、61 项全链路自动化与红队负面测试
│   │   ├── .env.example            # 后端环境变量配置模板
│   │   └── pyproject.toml          # Python 依赖声明
│   └── web/                        # Next.js 15 + React 19 + Tailwind v4 + Three.js 前端工作台
│       ├── src/app/                # 主工作台 (/) 与外部客户免登录审片页 (/review/[token])
│       ├── src/components/         # 电影厂导航、工坊悬浮坞、3D 导演台、商业 OS 大盘等组件
│       └── public/                 # 暗底 3D 悬浮图标与本地展映资源
├── scripts/
│   └── start-studio.ps1            # Windows 本地工作室一键启动脚本
├── docs/
│   ├── 01_全周期分期研发路线与验收总纲.md
│   ├── 02_技术架构与工程契约规范.md
│   └── deliverables/               # Phase 0 ~ Phase 5 全 23 份阶段实测验收交付报告
├── storage/                        # 运行期本地数据库、CAS 媒体与私钥配置（已被 .gitignore 隔离）
├── AIVS_2.0_工业级全案定稿方案.md    # 顶层架构与商业方案总纲
└── AGENTS.md                       # 项目级工程治理与交付铁律
```

---

## 五、环境要求与本地部署安装

### 1. 基础运行环境
- **操作系统**：Windows 10 / 11（推荐，内置中文 SAPI TTS 与 NVENC 完整支持；Linux/macOS 亦支持核心引擎）
- **Python**：`3.11+`
- **Node.js**：`20.x+`（含 `npm`）
- **FFmpeg & ffprobe**：需加入系统 `PATH`（Windows 可用 `winget install Gyan.FFmpeg` 一键安装）
- **硬件建议（可选增强）**：NVIDIA RTX 独立显卡（支持 `h264_nvenc` 硬件加速与本地 ComfyUI `http://127.0.0.1:8188`；无独立显卡时自动无缝回退 CPU `libx264`）

### 2. 克隆与安装依赖

```powershell
# 1. 克隆仓库
git clone https://github.com/zhangjiandong724/AIVS.git
cd AIVS

# 2. 初始化后端虚拟环境并安装依赖
cd apps\api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# 可选：复制环境变量模板（默认开箱即用，无需手动填即可离线体验）
Copy-Item .env.example .env

# 执行数据库迁移（自动创建 storage/aivs.db 及 11 张核心表）
alembic upgrade head

# 3. 安装前端依赖并构建生产包
cd ..\web
npm.cmd install
npm.cmd run build
cd ..\..
```

---

## 六、目前如何使用（快速上手与商业实操）

### 1. 启动本地工作室

**方式 A：一键启动脚本（推荐）**
```powershell
.\scripts\start-studio.ps1
```
脚本会自动检查 Alembic 数据库迁移，并同时拉起后端与前端服务。

**方式 B：分窗口手动启动（开发调试推荐）**
```powershell
# 终端 1：启动 FastAPI 后端 (:8000)
cd apps\api
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 终端 2：启动 Next.js 工作台 (:3000)
cd apps\web
npm.cmd run start
# 如需热更新开发模式，可改为：npm.cmd run dev
```

启动完成后在浏览器访问：
- **AIVS 制片工作台**：`http://127.0.0.1:3000`
- **FastAPI 接口交互文档（Swagger）**：`http://127.0.0.1:8000/docs`
- **系统健康检查**：`http://127.0.0.1:8000/api/v1/health`

---

### 2. 如何接入多模态 API Key（付费生成 vs 免费本地体验）

AIVS 2.0 默认以 **`mock_offline`（零成本全离线模式）** 启动，开箱即可跑通从新建项目、中文口播、动态预演、多比例母带到客户审片的完整闭环。

当需要投入真实商业付费生成时，推荐通过 **Web 界面热配置**（无需重启服务）：
1. 打开工作台 `http://127.0.0.1:3000`，点击左侧图标轨 **「大模型」（Model Router）**；
2. 分别配置 `LLM`、`Vision`、`Image`、`Video`、`TTS`、`BGM` 6 个槽位：
   - **第三方聚合网关**：选择 `aggregator_gateway`，填写 OpenAI 兼容 `Base URL`、`API Key` 与目标模型名（支持主流图像/视频/大语言模型统一转发）；
   - **独立厂商直连**：填入对应厂商 Endpoint 与 API Key；
   - **本地混合算力**：勾选 `local_first` 并将本地 ComfyUI 保持运行在 `http://127.0.0.1:8188`；
3. 为每个模态选择路由策略（`本地优先 / 稳定 / 价格 / 速度 / 质量`）并保存；
4. 所有密钥仅保存在本地 `storage/provider_config.json`（已被 `.gitignore` 严格忽略，界面回显自动脱敏，**绝不会上传或提交至 Git 仓库**）。

> 💡 也可通过 `apps/api/.env` 覆盖运行期端口、预算熔断比例（默认 `AIVS_DEFAULT_ORDER_BUDGET_RATIO=0.25`）、并发数与 FFmpeg 路径，详见 [apps/api/.env.example](apps/api/.env.example)。

---

### 3. 一单商业视频的 6 步标准生产流

1. **建项与录单（项目库 / 商业）**：选择业务蓝图（如 `商业产品广告`），填入甲方报价与算力预算红线（系统自动按 25% 设硬上限）。
2. **锁定资产圣经（资产库 / 项目 Step 1）**：上传商品实拍图、品牌 Logo、角色参考图或声纹，标注版权授权状态（未授权素材将自动受版权水印门禁管控）。
3. **拆解、编剧与音画锁长（项目 Step 2–3）**：导入参考片拆解节奏，生成分镜脚本并过 **广告法违禁词雷达 + 10 条可拍性 Linter**，生成中文口播配音并自动对齐每个原子镜头时长。
4. **动态故事板预演与锁稿（项目 Step 4）**：合成 0-B-frame 动态预演片（Animatic），叠加平台安全区线审阅节奏；确认无误后点击 **「锁定 Animatic 门禁」**（解锁后续付费视频生成权限）。
5. **批量生成、3D 导演台与母带封装（工坊 / 导演台 / 项目 Step 5–6）**：
   - 可先在 **3D 导演台** 零算力摆机位导出白模参考；
   - 在 Multi-Take 镜次池择优定稿，自动追踪废片成本；
   - 执行 `-14 LUFS` 三轨混音、按需勾选 AIGC 显隐式合规标识，一键导出 **16:9 / 9:16 / 1:1 母带 MP4** 及 **剪映草稿 / OTIO 工程**。
6. **发甲方审片与财务对账结单（审片门户 / 商业 OS）**：
   - 生成免登录审片链接 `/review/[token]` 发给甲方；
   - 甲方点击画面帧级打点批注 → 导演在卡片内一键触发 **Pin 定向重抽** → Before/After 滑块与视频对比确认 → 一键核销替换；
   - 甲方终审签发 **SHA-256 锁稿证书**，回到左侧 **「商业」** 大盘查看毛利率、废片率及 `cost_ledger` 逐笔 `¥0.00` 零误差财务对账单。

---

## 七、自动化测试与工程验证

项目已沉淀 25 组自动化测试与红队负面测试（**62 Passed, 0 Failed**，覆盖预算并发熔断、Animatic 409 门禁、显存仲裁、版权水印拦截、`Decimal` 零误差对账、`ffprobe` AIGC 容器二进制核验，以及 AIVS 2.1 全量实战升级验收）：

```powershell
# 运行全套 62 项后端自动化与红队测试
cd apps\api
.\.venv\Scripts\pytest.exe -q

# 运行前端 TypeScript 类型检查与生产构建验证
cd ..\web
npm.cmd run typecheck
npm.cmd run build
```

---

## 八、版本演进与核心文档导航

- **🆕 `v2.1.0`（真实商单全链路压测大升级）**：基于真实 60 秒门店商业宣传片实战，一次性完成 **23 项核心体验与引擎升级**——新增公共 64 位浮点电影虚拟摄影机（Animatic 与视频工厂双共享：平推左→右/右→左、弧线环绕、拉远揭示、宽屏保全、0-B-frame NVENC）、单镜实拍直绑、自然排序去重与虚焦入库体检、语义不劈词切镜、本地生活广告法词库、包尾长地址自动双行排版不截断、斯诺克垂直物理拟音库、工作台 URL 状态持久化与项目级文件隔离（详见 [AIVS 2.1 升级验收报告](docs/deliverables/AIVS_2.1_实测问题全量升级与验收报告.md)）。
- **`v2.0.0-final`（Phase 0 ~ Phase 5 全 6 期收官基线）**：完整保留全部 Git 阶段标签（`phase0-baseline` → `v2.0.0-final` → `v2.1.0`）。

- **[AIVS 2.0 工业级全案定稿方案](AIVS_2.0_工业级全案定稿方案.md)** — 产品定位、单元经济模型、四大 DAG 蓝图与商业运营体系
- **[全周期分期研发路线与验收总纲](docs/01_全周期分期研发路线与验收总纲.md)** — Phase 0 ~ Phase 5 全 24 步详细规格与验收红线
- **[技术架构与工程契约规范](docs/02_技术架构与工程契约规范.md)** — 11 张核心表 Schema、10 条可拍性规则、RTX 4080 显存仲裁与双轨导出规范
- **[项目级工程治理铁律（AGENTS.md）](AGENTS.md)** — 工程自验、防反工与视觉交互统一规范
- **[全阶段实测验收交付报告库（23 份）](docs/deliverables/)** — 完整记录每一步的实测数据、红队测试与交付证据（收官报告：[Phase 5 · Step 5.3 商业经营大盘、版权门禁与 AIGC 合规终审验收报告](docs/deliverables/Phase5_Step5.3_商业经营大盘版权门禁与AIGC合规终审验收报告.md)）

---

## 九、安全与隐私说明

- **严禁提交密钥与运行期数据**：`.gitignore` 已强制忽略 `.env`、`.env.local`、`*.key`、`*.pem`、`storage/*`（含 `aivs.db`、`cas/` 与保存 API Key 的 `provider_config.json`）。
- **本地优先数据主权**：所有客户素材、脚本、账本明细与生成成片均存储于本机 `storage/` 目录，不向任何第三方回传隐私数据。
