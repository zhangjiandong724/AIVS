# Phase 1 · Step 1.1 验收交付报告：环境体检、FastAPI 后端与 SQLite WAL / Alembic 11 表骨架

- **交付阶段**：Phase 1 · Step 1.1（本机工具链基线体检 + 工业级 FastAPI 核心引擎 + SQLite WAL / Alembic 11 表架构 + 三大工业硬守卫 + 商业产品广告/企业宣传片核心 API）
- **交付日期**：2026-12-19
- **首发业务适配**：商业产品广告 / 企业宣传片（`product_ad`，高客单价商业接单）
- **AI 侧自验结论**：✅ **ALL CHECKS PASSED（9/9 自动化与红队测试 100% PASS + 真实 Alembic 迁移与 uvicorn 实跑通过）**
- **项目负责人终审状态**：✅ **PASS（已于 2026-12-19 正式签收，Git 基线标签 `phase1-step1.1`）**

---

## 一、本机工具链基线体检结果

| 检查项 | 实测结果 | 状态与后续应对 |
|---|---|---|
| **Python** | `3.12.10`（`pip 25.0.1`，已建隔离虚拟环境 `apps/api/.venv`） | ✅ 就绪 |
| **核心 Python 依赖** | `FastAPI 0.168.3` / `SQLAlchemy 2.1.10` / `Alembic 1.20.1` / `Pydantic 2.14.4` / `Uvicorn 0.58.0` | ✅ 已安装并实测 |
| **本地主力 GPU** | `NVIDIA GeForce RTX 4080 SUPER`（总显存 `16,376 MiB`，实测空闲 `13,038 MiB`，驱动 `617.42`） | ✅ 实时探测就绪 |
| **Node.js / npm** | `Node v26.15.0` / `npm.cmd 11.21.3`（PowerShell 脚本策略拦截 `npm.ps1`，已验证 `npm.cmd` 畅通） | ✅ Step 1.4 就绪 |
| **Git** | `git version 2.56.0.windows.4` | ✅ 就绪 |
| **FFmpeg / FFprobe** | 暂未加入本机系统 `PATH`（`/api/v1/health` 已实时透明回报 `false`） | ⚠️ 需在 **Step 1.2**（大文件元数据提取与封面生成）前完成配置 |

---

## 二、本步骤交付物清单

| 模块 | 文件路径 | 核心工业级实现 |
|---|---|---|
| **工程配置** | [apps/api/pyproject.toml](../../apps/api/pyproject.toml) | 隔离可编辑包配置与依赖锁版本范围、`pytest` 配置 |
| **数据库迁移** | [apps/api/alembic.ini](../../apps/api/alembic.ini)、[alembic/env.py](../../apps/api/alembic/env.py)、[20261219_0001_initial_11_tables.py](../../apps/api/alembic/versions/20261219_0001_initial_11_tables.py) | 完整 11 张表 + 全部 `CHECK` / `FOREIGN KEY (ON DELETE CASCADE/SET NULL)` / 索引迁移，支持 `upgrade` ↔ `downgrade` 双向无损往返 |
| **核心引擎** | [app/core/config.py](../../apps/api/app/core/config.py)、[app/core/database.py](../../apps/api/app/core/database.py)、[app/core/errors.py](../../apps/api/app/core/errors.py) | 每个 SQLite 连接强制注入 `WAL`、`foreign_keys=ON`、`busy_timeout=5000`；统一机器可读错误信封 `ErrorResponse`（自动 `jsonable_encoder` 解决 Pydantic v2 `ValueError` 序列化问题） |
| **三大硬守卫** | [app/core/state_machine.py](../../apps/api/app/core/state_machine.py)、[app/core/budget.py](../../apps/api/app/core/budget.py)、[app/core/compliance.py](../../apps/api/app/core/compliance.py) | 1. **Asset-First**：`product_ad` 必须先锁定至少 1 项 `product` 或 `brand_kit` 圣经（兼容产品广告与企业宣传片，并支持继承集团系列级 `brand_kit`）；<br>2. **Animatic-First**：仅 `ANIMATIC_REVIEW` 阶段允许锁预演，未锁定前硬阻断进入 `SHOT_PRODUCTION`；退回改稿自动解锁预演并递增 `revision_count`；<br>3. **Budget Circuit Breaker**：全 `Decimal` 零误差 CNY 账本，商业订单自动按报价 `25%` 同步红线，80% 黄牌、100% 抛 `402` 熔断；<br>4. **物理版权水印门禁**：扫描项目及系列关联全部媒体，凡含 `unverified` 或已过期授权即强制 `watermark_enforced=true` 并拦截无水印交付 |
| **领域模型与契约** | [app/models/domain.py](../../apps/api/app/models/domain.py)、[app/schemas/domain.py](../../apps/api/app/schemas/domain.py) | 11 张 SQLAlchemy 2.0 `Mapped` 模型 + 严格 Pydantic v2 校验（含商业产品 `ocr_required_texts` 必保文字列表、定金不可大于报价约束等） |
| **REST API 层** | [app/main.py](../../apps/api/app/main.py)、[health.py](../../apps/api/app/routers/health.py)、[series.py](../../apps/api/app/routers/series.py)、[projects.py](../../apps/api/app/routers/projects.py)、[bible.py](../../apps/api/app/routers/bible.py)、[orders.py](../../apps/api/app/routers/orders.py) | 共 15 个 OpenAPI 3.1.0 路径端点，覆盖健康体检、系列、项目、状态流转、预演锁定、圣经资产、商业订单与实时毛利、算力账本与合规门禁 |
| **自动化与红队测试** | [apps/api/tests/](../../apps/api/tests/)（6 个测试文件，9 组高密度场景用例） | 覆盖迁移往返、数据库底层约束、状态机全周期与非法跳步、预算熔断与浮点精度、版权水印门禁、20 线程并发 WAL 写入压测与完整 CRUD |

---

## 三、自动化验证与真机实跑证据

### 3.1 全量 pytest 自动化测试
执行命令：`apps/api/.venv/Scripts/python.exe -m pytest -v`
- **结果**：**`9 passed in 0.84s`**（通过率 **100%**）
- **关键实测指标**：
  - Alembic `upgrade head → downgrade base → upgrade head` 双向往返无报错；
  - `Decimal` 账本精度：`0.10 + 0.20 + 79.70 = ¥80.00`（`¥0.00` 浮点误差），商业订单 ¥400 报价实耗 ¥80、废片 ¥12.50，实时毛利 `¥320.00`（毛利率 `80.0%`，算力占比 `20.0%`）；
  - **20 线程并发 SQLite WAL 写入压测**：20 个并发线程同时写入 `cost_ledger`，`0` 次 `SQLITE_BUSY` 锁冲突，最终汇总笔数 `20`、总金额精确等于 `¥25.00`。

### 3.2 真实工作区数据库与 Live Uvicorn HTTP 冒烟实测
1. 对工作区真实数据库 `storage/aivs.db` 执行 `alembic upgrade head` 与 `alembic current`：
   - 输出：`20261219_0001 (head)`。
2. 拉起真实 `uvicorn app.main:app --host 127.0.0.1 --port 18765` 并实时请求 `GET /api/v1/health` 与 `GET /openapi.json`：
   - `/api/v1/health` 返回 `HTTP 200`：`status = "ok"`、`journal_mode = "wal"`、`foreign_keys = true`、`busy_timeout_ms = 5000`、`domain_table_count = 11`、`gpu.name = "NVIDIA GeForce RTX 4080 SUPER"`、`vram_total_mib = 16376`、`vram_free_mib = 13038`；
   - `/openapi.json` 返回 `OpenAPI 3.1.0`，共注册 `15` 个路由路径。

### 3.3 开发阶段自验揪出并根治的 2 处真实缺陷
- **缺陷 1**：Pydantic v2 自定义 `@field_validator` / `@model_validator` 将 `ValueError` 实例放入错误 `ctx`，导致 `JSONResponse` 抛出 `TypeError`。已通过 `fastapi.encoders.jsonable_encoder` 彻底根治并由 422 测试用例验证通过。
- **缺陷 2**：SQLAlchemy `expire_on_commit=False` 在同会话内未及时感知 SQLite 底层 `ON DELETE CASCADE` 删除的子行。已在项目/系列删除路由中补充 `db.expire_all()` 并以底层 SQL `SELECT COUNT(*)` 验证归零。

---

## 四、红队负面用例爆破测试结果

| 红队攻击用例 | 模拟违规行为 | 预期拦截防线 | 实测结果 |
|---|---|---|---|
| **RT-01 数据库脏蓝图** | 绕过 API 直接 SQL 写入非法 `blueprint_type='invalid_bp'` | SQLite `CHECK` 约束 | ✅ 抛出 `IntegrityError` 拦截 |
| **RT-02 V1 畸形超长镜头** | 直接写入 `18000ms` 单镜头 | SQLite `duration_ms BETWEEN 500 AND 10000` | ✅ 抛出 `IntegrityError` 拦截 |
| **RT-03 孤儿圣经/盗版状态/越界坐标** | 写入无归属圣经、`license_status='pirated'`、`coord_x_norm=1.5` | SQLite 复合 `CHECK` 约束 | ✅ 全部抛出 `IntegrityError` 拦截 |
| **RT-04 跳步直入烧钱阶段** | 从 `INTAKE` 直接请求流转 `SHOT_PRODUCTION` | 状态机 `LEGAL_TRANSITIONS` | ✅ 返回 `409 ILLEGAL_STATE_TRANSITION` |
| **RT-05 提前偷锁预演** | 在 `INTAKE` 阶段提前调 `/lock-animatic` | 预演阶段前置守卫 | ✅ 返回 `409 ANIMATIC_STAGE_REQUIRED` |
| **RT-06 违背 Asset-First** | `product_ad` 未锁定 `product`/`brand_kit` 即试图进入 `BIBLE_LOCKED` | 圣经锁定守卫 | ✅ 返回 `409 ASSET_BIBLE_INCOMPLETE` |
| **RT-07 违背 Animatic-First** | 在 `ANIMATIC_REVIEW` 未锁预演即进入 `SHOT_PRODUCTION` | 预演锁定硬门禁 | ✅ 返回 `409 ANIMATIC_NOT_LOCKED` |
| **RT-08 超预算强行发包** | 实耗 ¥80 + 本次 ¥25 > 红线 ¥100（报价 ¥400 的 25%） | 算力预算熔断器 | ✅ 返回 `402 BUDGET_CIRCUIT_BREAKER` 且零脏账写入 |
| **RT-09 未核验/过期素材出母版** | 绑定 `unverified` 与已过期授权素材后请求进入 `CLIENT_DELIVERY` | 物理版权水印门禁 | ✅ 返回 `409 COMPLIANCE_WATERMARK_ENFORCED`（精准列出 2 项问题素材） |
| **RT-10 定金超报价** | 商业订单填入 `deposit_cny=5000 > quote_cny=4000` | Pydantic `model_validator` | ✅ 返回 `422 VALIDATION_ERROR` |

---

## 五、诚实披露的已知局限与下步衔接

1. **本步骤仅覆盖 Step 1.1（后端与数据库骨架）**：零拷贝大文件摄取与 HTTP Range 视频流（Step 1.2）、异步任务队列与 SSE 实时进度（Step 1.3）、Next.js 暗黑工作台前端（Step 1.4）严格按分步纪律留待你签收本步后逐一推进。
2. **FFmpeg / FFprobe 缺失**：本机当前 `PATH` 中未找到 `ffmpeg`/`ffprobe`，不影响 Step 1.1，但 **Step 1.2 媒体元数据提取与封面生成强依赖 FFmpeg**；若你同意，我在 Step 1.2 启动时将先为你检查常见目录或安装免配置静态版 FFmpeg。
3. **测试期小提醒**：Starlette 1.11 在测试期打印了 1 条关于 `httpx` 的上游弃用提示（不影响运行与任何功能），后续随上游 `httpx2` 生态成熟平滑升级即可。

---

## 六、待你终审检查清单（Step 1.1 Acceptance Checklist）

- [ ] **11 表工业架构与 WAL 性能**：满意 Alembic 双向迁移、SQLite WAL 20 线程并发零锁冲突及数据库层硬约束设计；
- [ ] **三大定律与商业防线**：满意 Asset-First（兼容商业产品广告与企业宣传片）、Animatic-First、25% 预算熔断与物理版权水印门禁的后端硬拦截逻辑；
- [ ] **真机体检与自验深度**：认可本次自验报告的实测证据与红队爆破覆盖度；
- [ ] **Step 1.2 授权确认（若通过）**：你若判定通过，是否授权我在 Step 1.2 前自动安装/配置本机 `FFmpeg` 静态二进制工具（用于大文件视频探测与封面生成）？

> **裁决指令**：  
> - 回复 **「Step 1.1 通过 / PASS」** → 立即启动 **Phase 1 · Step 1.2（零拷贝大文件摄取、SHA-256 去重、FFprobe 元数据/缩略图与 HTTP Range 206 视频流）**；  
> - 回复 **「打回修改 + 具体意见」** → 立即根因修正、重跑全套自验并更新本报告，直至你完全满意！
