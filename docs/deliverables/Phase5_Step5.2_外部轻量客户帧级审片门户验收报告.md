# AIVS 2.0 阶段验收交付报告 · Phase 5 · Step 5.2

> **交付阶段**：Phase 5（四大专用 DAG 蓝图全面完备 + 单人商业接单 OS）· **Step 5.2：外部轻量客户审片门户（Lightweight Frame.io）**  
> **版本基线**：`v2.0.0-alpha.20`（待签收标签 `phase5-step5.2`）  
> **验收裁决权**：100% 归属项目负责人（用户）——请查验右侧实时渲染画面与本报告实测证据后回复 **`PASS`** 或 **`REVISE`**。

---

## 一、 本步核心交付物清单

| 类别 | 文件路径 | 核心工业能力 |
| :--- | :--- | :--- |
| **审片门户核心引擎** | `apps/api/app/core/review_portal.py` | 1. **加密外链与防盗动态水印**：`secrets.token_urlsafe(18)` 签发高熵 Token，自动拼接 `客户名 · YYYY-MM-DD · 审片专用` 动态水印；支持可选 FFmpeg `drawtext` 物理烧录游走防盗水印 MP4，支持设置过期时间与一键吊销（吊销/伪造返回 `403 REVIEW_TOKEN_INVALID`），同步回写 `client_orders.review_token`；<br>2. **帧级打点精准映射本地 Shot**：`resolve_shot_for_timestamp()` 根据毫秒时间码精确匹配数据库 `shots` 时间窗，将外部客户提交的 `(timestamp_ms, coord_x_norm, coord_y_norm, comment_text)` 写入 SQLite `review_comments` 表并实时回流锁定对应 `shot_id` 与 `shot_index`；<br>3. **里程碑不可篡改锁稿凭证**：客户点击「确认锁定」写入 64 位 **`SHA-256`** 数字存证凭证（含项目、Token、里程碑、媒体 ID、签字人、锁定时间与批注数），锁定 `animatic` 时自动联动 `project.animatic_locked = 1`；<br>4. **免费轮次守卫与超次变更增补单**：递增 `project.revision_count`，一旦超过合同约定 `max_free_revisions` 自动触发 `over_limit_alert = True`，并按合同报价 15%（保底 ¥1,500）自动生成结构化 `ChangeOrderRecord` 商业变更增补单。 |
| **内外双端 REST API** | `apps/api/app/routers/reviews.py` | 内部制片端（5 端点）：`GET /projects/{id}/reviews`、`POST .../reviews/sessions`、`POST .../revoke`、`PATCH .../comments/{cid}`、`POST .../change-orders/{co_id}/status`；<br>外部免登录客户门户端（4 端点，严格最小权限隔离内部预算）：`GET /review-portal/{token}`、`POST .../comments`、`POST .../request-revision`、`POST .../approve-lock`。 |
| **独立外部客户审片页** | `apps/web/src/app/review/[token]/page.tsx` | 极简高定暗黑 Frame.io 审片界面（Next.js 动态路由，仅 `7.16 kB`）：缓慢飘移半透明防泄密水印、点击视频任意画面落红点 Pin 并抓取精确毫秒、60fps 翡翠绿进度条 + 金色批注时间钉、本机声卡同步播控、超次修改警报横幅、SHA-256 锁定存证与「确认锁定本阶段」液态水银按钮。 |
| **本地工作台双向管理面板** | `apps/web/src/components/ClientReviewPortalPanel.tsx`、`ProjectWorkbenchView.tsx`、`StudioIcons3D.tsx`、`types.ts`、`api.ts` | 接入 `06 剪辑与交付 → 客户帧级审片`：一键签发/复制/打开/吊销加密外链、每 8 秒自动增量同步外部打点批注墙（展示精确时间码、`Shot #N` 定位、Pin 坐标与一键标记已解决）、SHA-256 里程碑锁稿存证墙及超次变更增补单状态流转。 |
| **Phase 5 红线 #2 专项测试** | `apps/api/tests/test_client_review_portal.py` | 完整验证 `00:12.400` 帧级打点精准定位本地 Shot、第 1/2/3 轮改稿在第 3 轮触发超次增补单、SHA-256 里程碑锁稿凭证，以及伪造 Token / 吊销 Token / 无视频项目的 3 类红队拦截。 |

---

## 二、 Phase 5 红线 #2 真机实跑与红队爆破证据

### 2.1 旗舰项目 `AURORA X1` 真机全链路演练
- **加密审片外链**：`http://127.0.0.1:3000/review/rv_DeWBS6A1EGqCxW1a78sdvqRi`
- **动态水印**：`极光咖啡品牌部 · 王总监 · 2026-12-22 · 审片专用`
- **外部帧级打点回流（`00:12.400`）**：
  - 客户在 `12400 ms`（`00:12.400`）处点击画面坐标 `(42%, 58%)` 提交批注；
  - 后端实时落盘 SQLite `review_comments`（`3f0fc1d4-...`），**100% 精准映射本地 `Shot #5`（`镜 #5 · 音频锁定 · 镜 #5`，`shot_id = cdb62fc5-c8c0-4a90-895a-ac61eb2759d0`）**！
- **第 3 轮超次变更增补单**：
  - 第 1 轮（`1/2`）：`over_limit = False`；第 2 轮（`2/2`）：`over_limit = False`；
  - **第 3 轮（`3/2`）**：瞬间触发 **`over_limit = True`**，自动生成变更增补单 **`co_24fbd827`**（建议增补费 **`¥1,500.00`**）！
- **里程碑不可篡改锁稿凭证**：`cert_5631552552`，`SHA-256: 3980d54288e8e6c2846e8d69...`。

### 2.2 自动化与红队负面用例证据
| 测试场景 | 输入与动作 | 实测防线与结果 |
| :--- | :--- | :--- |
| **红队 A · 伪造 Token 访问** | `GET /api/v1/review-portal/rv_nonexistent_token_999` | 返回 **`403 REVIEW_TOKEN_INVALID`** |
| **红队 B · 无视频签发外链** | 空项目调用 `POST /reviews/sessions` | 返回 **`409 NO_REVIEWABLE_VIDEO`** |
| **红队 C · 吊销后复访拦截** | 制片方点击「吊销」后客户刷新外链 | 返回 **`403 REVIEW_TOKEN_INVALID`（`TOKEN_REVOKED`）** |
| **物理烧录动态水印测试** | `burn_physical_watermark=True` | FFmpeg `drawtext` 成功产出物理水印副本 MP4（`physical_watermark_burned = True`） |
| **红线 #2 双核心校验** | `00:12.400` 落入 `Shot #4` + ¥20,000 合同第 3 轮改稿 | `timecode_str == "00:12.400"`、`shot_index == 4`、第 3 轮生成 `suggested_fee_cny == 3000.0`（15%）增补单 |
| **前端构建 & 后端全量回归** | `tsc --noEmit` + `next build` / `pytest -q` | 前端 `0` 错误（`/review/[token]` `7.16 kB`）；后端 Step 5.2 用例 `1.46s PASS`，全量回归 **`60 passed, 0 failed (162.23s)`** |

---

## 三、 Rev.1 交互闭环升级（批注卡片内一键带客户原话局部重抽单镜）

- **用户需求**：希望在内部工作台处理外部客户发来的「待处理」帧级批注时，无需手动切页面复制客户原话，可直接一键触发对应镜头返工。
- **落地升级**：
  1. 后端新增 `POST /api/v1/projects/{id}/reviews/comments/{comment_id}/rework-shot`（`202 Accepted`），自动读取该批注的 `timecode_str`、画面坐标 `(x%, y%)`、批注人与客户原话，注入对应 `Shot` 提示词并严格校验 `Animatic-First (409)` 与 `预算熔断器 (402)`，仅派发被命中单镜的 `shot_takes_generate` 局部重抽任务，同时回写 `rework_job_id`；
  2. 前端内部工作台 `06 剪辑与交付 → 客户帧级审片` 每条待处理批注右侧新增液态金属水银按钮 **「带此批注一键局部重抽 Shot #N」**，与 **「标记已解决」** 并排成闭环，一键重抽 → 05 选 Take → 一键标记已解决同步外部客户门户转绿「已处理」；
  3. 自动化测试 `test_client_review_portal.py` 已补强 Animatic 409 守卫与 `202` 带原话派发重抽 `succeeded` 全验证（`1.33s PASS`）。

## 四、 Rev.2 深度修正（彻底修复方图切飞杯子 Bug + 内置 Before/After 修改前后对比器）

- **用户指出问题**：点击「带此批注一键局部重抽 Shot #5」后“重抽后杯子没了，改完后我要看对比效果”。
- **双根因精准定位**：
  1. `MockVideoAdapter.submit_and_poll` 原判断 `is_portrait = height > width` 将 `1:1` 方形商品图（`shot_04_golden_crema_extraction.png`）误判为 `16:9` 横屏并用 `ImageOps.fit` 裁掉了上下 44%，直接把画面底部的咖啡杯切飞；
  2. 重抽未对原关键帧执行基于客户 Pin 坐标与指令（如「此处反光增强20%」）的真实局部光影精修，且前端缺少修改前后直观可视化对比与一键采纳。
- **彻底修正方案**：
  1. 修复 [mock_adapters.py](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/api/app/providers/mock_adapters.py)：`1:1` 方图默认输出 `9:16` 竖屏，且凡源图与目标画幅比差异 `> 0.16` 统一采用暗黑模糊影棚延展底 + 原图 100% 完整居中叠加（绝不裁飞底部杯子/主体）；真机重抽 Take #10 实测输出 **`540×960` 竖屏完整主体**；
  2. 新增 Pin 定向局部光影精修引擎 `_apply_pin_targeted_relight()`（[review_portal.py](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/api/app/core/review_portal.py)）：以客户打点 `(40%, 59%)` 为中心生成羽化径向光罩，按指令百分比执行真实 **Specular Bloom 镜面反光增强 +20% / 边缘锐度 +22%**（或局部压暗），100% 完整保留杯子与机身；
  3. 前端 `ClientReviewPortalPanel` 内置 **Before / After 对比抽屉**（支持 **交互式翡翠绿滑杆对比 / 左右并排对比 / 新重抽 9:16 完整视频播放**），并新增 `POST .../apply-rework` 一键 **「采纳此精修定稿并标记已解决」**，同步让外部审片页转绿「已处理」；
  4. 增强版测试 `test_client_review_portal.py`（含 1:1 方图保杯子竖屏断言 + Before/After + `apply-rework`） **`2.94s PASS`**，前端构建 **`0` 报错**。

---

## 五、 诚实披露的已知局限与后续衔接

1. **外网手机访问说明**：当前外链基地址为本机局域网/回环 `http://127.0.0.1:3000/review/{token}`；如发给异地公网甲方手机直接审片，只需配合 Cloudflare Tunnel / 内网穿透把 `3000` 与 `8000` 端口映射到 HTTPS 域名即可零改代码公网使用。
2. **最后一步衔接（全案大结局）**：待您签收 Step 5.2 后，全案仅剩最后一步 **Phase 5 · Step 5.3（商业经营毛利/废片率大盘误差 ¥0.00 对账 + 物理级版权水印门禁总验 + AIGC 显式角标与隐式元数据合规开关）**！

---

## 四、 项目负责人（用户）终审核对 Checklist

- [ ] **右侧独立外部客户审片门户页（`/review/rv_DeWBS6A1EGqCxW1a78sdvqRi`）**：确认顶部可见「合同超次修改提醒（第 3 轮 / 增补单 `co_24fbd827`）」与「SHA-256 锁定存证」、视频画面上可见半透明飘移防泄密水印与 `00:12.400` 红色打点 Pin、进度条为翡翠绿并带金色批注小钉；
- [ ] **实时交互体验**：可在画面上再随便点一个位置打个新点提交，然后打开 `http://127.0.0.1:3000/` → `AURORA X1 → 06 剪辑与交付 → 客户帧级审片`，立刻看到新批注和精准映射的 `Shot #N`；
- [ ] **终审裁决**：确认通过请回复 **`PASS`**（签收后启动全案收官步 **Phase 5 · Step 5.3**）；如需微调请回复 **`REVISE`** 及意见！
