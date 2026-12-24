# AIVS 2.1 真实商单全流程压测与 23 项问题全量升级验收报告

- **版本基线**：`v2.1.0`（引擎 `AIVS 2.1 Studio Engine v2.1.0`）
- **压测实战商单**：《南运春天台球俱乐部 · 60 秒斯诺克宣传片〈毫米之境 · 一杆破春〉》（17 份真实门店实拍文件、含世界冠军马克·塞尔比剪彩及表演赛实拍、9:16 抖音竖屏 + 16:9 门店大屏双母带）
- **自动化验证**：后端全量回归 **`62 passed, 0 failed`（152.69s）**，含新增 AIVS 2.1 全案专项测试 `tests/test_v21_upgrades.py`；前端 `tsc --noEmit` + `next build` **0 errors**。

---

## 一、23 条实战发现问题全量清零清单（P0 + P1 100% 修复）

| 批次 | 编号 | 问题摘要 | AIVS 2.1 根治方案与落盘文件 |
| :--- | :--- | :--- | :--- |
| **第一批 (10 项)** | `BUG-06/07/10/11/13/15/16/17/18/19` | 顶栏窄屏竖排折行、资产圣经缺场景提示、广告法漏“全城第一”、音轨切镜拦腰劈断中文词、音轨锁定未顺推状态、单镜不能直绑实拍图、横图暴力居中裁废、Animatic 漏 `-bf 0`/`48kHz`、复用实拍虚扣费、抖音安全区字幕压红线 | 全面落盘于 `plans.py`、`audio_shots.py`、`audio_aligner.py`、`animatic_renderer.py`、`ad_law_radar.py`、`AnimaticStudioPanel.tsx`、`ProjectWorkbenchView.tsx`、`StudioIcons3D.tsx`。 |
| **P0 第二批 (5 项)** | `BUG-20 / 21` | Step 4 `MockVideoAdapter` 未继承 6 大电影运镜且用 CPU `libx264` 漏 `-bf 0` | 抽离公共模块 `app/core/cinema_camera.py`，让 `animatic_renderer` 与 `MockVideoAdapter` 100% 共享 6 大电影运镜（平推左→右/右→左、弧线环绕微旋、拉远揭示、宽屏保全、纵深推进）+ 强制 `-bf 0` + RTX 4080 `h264_nvenc`。 |
| **P0 第二批** | `BUG-22` | 包尾 Packshot 副标题超过 28 字被硬截断（截断门店营业时间） | 升级 `app/core/master_packager.py` 尾版渲染器：支持最长 80 字智能去重、按 `·` 语义双行居中排版与动态字号自适应，彻底零截断。 |
| **P0 第二批** | `BUG-08` | 未建分镜前 `04 动态预演` 卡片假阳亮绿；右侧文件抽屉混杂全库 50 个文件 | 升级 `ProjectWorkbenchView.tsx`：严格按激活脚本/锁稿状态显示 6 步进度；右侧文件抽屉新增「本项目 / 全库」智能过滤开关（默认仅看本项目）。 |
| **P0 第二批** | `BUG-14` | F5 刷新被踢回首页；`A1` 配音试听条为浏览器原生灰色控件 | 升级 `StudioShell.tsx` 写入 `?project=<id>&step=<step>` 实现 URL 状态持久化；升级 `AudioLockPanel.tsx` 接入全站统一暗黑翡翠绿 60fps 自定义声画进度条。 |
| **P1 进阶 (8 项)** | `BUG-01 / 02 / 04` | 去重误留 `(1)` 副本名、新增与重复数混算、无虚焦/低清自动体检、媒体无项目标签过滤 | 升级 `app/core/media_ingest.py`、`app/routers/media.py`、`app/schemas/domain.py`：自然排序优先保留原文件名、新增 `newly_mounted_count`、内置边缘拉普拉斯清晰度与分辨率入库体检（`quality_audit`）、支持 `?project_id=` 与 `?tag=` 过滤。 |
| **P1 进阶** | `BUG-05` | 建项传 `duration_sec: 30` 被静默回落为 60 秒 | 在 `ProjectCreate` 新增 `duration_sec` 别名字段并经 `model_validator` 自动折算 `target_duration_ms`。 |
| **P1 进阶** | `BUG-09` | 离线编剧把台球俱乐部生套消费电子“机身棱线/光学玻璃” | 升级 `app/core/creative_experts.py` 增加垂直行业语境识别（体育俱乐部 / 实体门店空间 / 消费硬件）。 |
| **P1 进阶** | `BUG-12` | 音轨超标（39.8s vs 立项 30s）未触发 `SL-010` 预警 | 升级 `app/core/shootability_linter.py` 与 `audio_aligner.py`：实现 `SL-010` 双基准核验，音轨偏离立项目标超 ±15% 自动发 `WARN` 并计算推荐语速。 |
| **P1 进阶** | `BUG-23` | 垂直行业缺少真实物理拟音（斯诺克开球/撞击/落袋） | 扩展 `app/core/timeline_mixer.py` 新增 4 种 48kHz 立体声斯诺克物理合成拟音（巧克擦拭、清脆开球、红球连环散落、黑球落袋闷响），并按项目语境自动铺轨。 |

---

## 二、真机实跑验收证据（《南运春天台球俱乐部》60 秒终极交付）

- **17 镜 6 大电影运镜重渲**：`16.9s` 完成（RTX 4080 `h264_nvenc` + `0 B-frame`）；
- **斯诺克 6 段物理拟音自动铺轨 + `-14 LUFS` 三轨混音**：`5.0s` 成片，实测响度 **`-14.3 LUFS`**，真峰值 **`-1.8 dBTP`**；
- **9:16 抖音竖屏母带（1080×1920）**：`62.26s`，`76.46 MB`，`0 B-frame`，`48kHz`，`0 黑帧`，`av_delta = 23ms`，`CN-AIGC-2025-LABEL` 容器元数据 + 右上角角标 + 完整包尾 `格林大厦米市河105 · 营业时间 10:00-24:00` 全部实锤 PASS；
- **16:9 门店大屏母带（1920×1080）**：`62.26s`，`110.41 MB`，全屏高清无双层黑框，双合规 PASS；
- **商业 OS 精密财务对账**：实耗 `¥94.65` == `cost_ledger` 逐笔汇总 `¥94.65`（**误差 `¥0.00` · `reconciled_zero_error = true`**）；
- **外部免登录客户审片门户**：`http://127.0.0.1:3000/review/rv_OmFt3AHyAsQeQqsTLQUul29p`。
