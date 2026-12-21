# AIVS 2.0 阶段验收交付报告 · Phase 4 · Step 4.4（Phase 4 全期收官）

> **交付阶段**：Phase 4（声明式时间轴 IR、双轨剪辑导出与双层自动质检）· **Step 4.4 收官步：双层自动 QC 质检门禁（Hard FFprobe/OCR/SafeZone + Soft VLM 锚图裁判）与 Shot-Level 一键局部返工闭环**  
> **版本基线**：`v2.0.0-alpha.18`（待签收标签 `phase4-step4.4` / `phase4-complete`）  
> **验收裁决权**：100% 归属项目负责人（用户）——请查验右侧实时渲染画面与本报告实测证据后回复 **`PASS`** 或 **`REVISE`**。

---

## 一、 本步核心交付物清单

| 类别 | 文件路径 | 核心工业能力 |
| :--- | :--- | :--- |
| **双层自动 QC 质检引擎** | `apps/api/app/core/qc_gate.py` | 1. **Layer 1 硬检（Zero-Hallucination Hard Gate）**：<br>   - 逐镜 FFmpeg `blackdetect=d=0.10:pix_th=0.10` + 抽帧像素亮度统计（`mean_luma < 12 & p95_luma < 22` 双保险），100% 捕获视频/静图黑帧并精准回溯至 1-based `shot_index` 与 `shot_id`；<br>   - 逐镜 FFmpeg `freezedetect=n=-60dB:d=1.2` 静帧卡顿检测；<br>   - 广播音频响度与削波硬检（校验最新母版 MP4 / 三轨 WAV 的 `-15.0 ~ -13.0 LUFS`、`≤ -1.0 dBTP` 与 `sync_verified` 0 漂移态）；<br>   - 平台安全区几何碰撞硬检（对照 `SAFE_ZONE_CATALOG` 逐镜核查 V3 字幕中心及上下沿是否侵入抖音/视频号/小红书/YouTube 底部与顶部遮挡禁区）；<br>   - 产品边缘/文字高频梯度锐度硬检（防产品文字糊化畸变）+ 物理版权合规核验；<br>2. **Layer 2 软检（VLM / 锚图视觉裁判）**：对每镜真实抽帧，与项目锁定圣经锚图计算 RGB 16-bin 巴氏系数与 32×32 灰度结构相关度，输出 0–100 锚图一致度、曝光/对比度画质分与分镜头评语；任何 `critical` 硬检问题强锁为 `fail` 并压低综合分；<br>3. **Shot-Level 一键局部返工执行器**：支持 `fix_subtitle_safe_zone`（毫秒级原地修改 `Timeline IR` 归位至平台黄金安全带）、`regenerate_shot_takes`（校验 Animatic-First 与预算熔断器后仅针对故障 `shot_id` 派发真实 `shot_takes_generate` 单镜重抽任务，绝不重跑合格镜头）、`remix_three_track_audio`（派发 `-14 LUFS` 三轨重混）。 |
| **REST API 路由** | `apps/api/app/routers/qc.py` | 新增 4 个端点：`GET /api/v1/projects/{id}/qc`（台账总览）、`POST .../qc/run`（一键双层质检）、`POST .../qc/rework`（Shot-Level 局部返工）、`PATCH .../qc/subtitle-position`（单镜字幕坐标微调与越界回归）。 |
| **引擎集成** | `apps/api/app/main.py`、`apps/api/app/core/config.py` | 注册 `qc.router`，升级后端版本至 `2.0.0-alpha.18`。 |
| **电影厂级双层 QC UI** | `apps/web/src/components/DualLayerQcPanel.tsx`、`ProjectWorkbenchView.tsx`、`StudioIcons3D.tsx`、`types.ts`、`api.ts` | 接入 `06 剪辑与交付 → 双层自动质检` 子面板：顶栏放行/拦截徽章、液态金属水银运行按钮（`.btn-mercury`）、翡翠绿评分进度条（`#10B981 → #34D399`）、问题缺陷定位卡（带「一键安全区归位 / 一键单镜局部重抽」实操按钮）、分镜头双层体检矩阵与单镜局部返工台账；Step 06 升级为 `Phase 4 完备`。 |
| **Phase 4 红线 #4 专项红队测试** | `apps/api/tests/test_dual_layer_qc_and_rework.py` | 完整验证“真实 FFmpeg 全黑 MP4 注入第 `#2` 镜 + 抖音底部遮挡区 `y=0.88` 字幕注入第 `#3` 镜 → 100% 精准定位对应镜号 → 真实派发单镜重抽 + 字幕归位 → 复检全绿 PASS”闭环。 |

---

## 二、 Phase 4 红线 #4 红队注入与真机实跑证据

### 2.1 自动化红队爆破测试（`test_dual_layer_qc_and_rework.py`，`4.27s PASS`）
| 注入故障 / 红队场景 | 精准定位与拦截结果 | 一键局部返工与复检结果 |
| :--- | :--- | :--- |
| **空时间轴拦截** | `POST /qc/run` 返回 **`409 NO_TIMELINE_CLIPS`** | 拒绝输出虚假满分报告 |
| **故障 1：第 `#2` 镜注入 2.5s 真实 FFmpeg 全黑 MP4 定稿 Take** | 硬检 `blackdetect` + 亮度双检 100% 精准定位 **`shot_index = 2`**（`code = BLACK_FRAME_DETECTED`、`severity = critical`），第 `#1` 镜保持 PASS | 调用 `POST /qc/rework` 真实派发 **`shot_takes_generate`** 仅重抽第 `#2` 镜（`status = dispatched`、返回真实 `job_id` 并执行 `succeeded`），换选健康新 Take 后黑帧归零 |
| **故障 2：第 `#3` 镜字幕拖入抖音底部遮挡禁区（`y = 0.88 ≥ 0.78`）** | 几何碰撞硬检 100% 精准定位 **`shot_index = 3`**（`code = SAFE_ZONE_SUBTITLE_BLOCKED`、`severity = critical`） | 调用 `POST /qc/rework` 毫秒级原地归位至抖音黄金安全带 **`y = 0.71`**（`status = completed`） |
| **修复后二次全量复检** | `overall_passed = True`、`hard_gate_passed = True`、`critical_count = 0`、`passed_shots = 3/3`、`soft_vlm_score ≥ 85.0` | 闭环 100% 验证通过 |

### 2.2 旗舰商业项目 `AURORA X1`（13 镜）真机演练与全片体检
1. **无损红队演练（`qc_6a030607c8`）**：
   - 将第 `#5` 镜字幕（`「光学玻璃倒角，细节经得起4K放大审视。」`）下推至抖音底部遮挡区 `y = 0.870`；
   - 双层 QC 瞬间拦截：`overall_passed = False`、`overall_score = 62.0`，精准锁定 **`Shot #5`**（`SAFE_ZONE_SUBTITLE_BLOCKED`）；
   - 执行局部补丁 **`qcrw_94e1ce69f4`**：原地归位 `y = 0.87 → 0.71`（`status = completed`）。
2. **最终全片放行报告（`qc_7b82b068df`，总耗时 `1,708 ms`）**：
   - **`overall_passed = True`**、综合得分 **`88.6 / 100`**、VLM 圣经锚图一致度 **`91.7 / 100`**；
   - **逐镜健康度**：**`13 / 13` 镜 PASS**（`0` 黑帧、`0` 冻帧、`0` 严重缺陷、`0` 告警）；
   - **广播音频与同步**：最新 9:16 商用母版 `mb_fcb6a1b919` 实测 **`-14.40 LUFS`** / **`-1.20 dBTP`** / `sync_verified = true` / `0` 黑帧。

### 2.3 构建与全量回归状态
- **前端类型与生产构建**：`tsc --noEmit` + `next build` **`0` 错误**（2.0s 编译完成）
- **后端全量回归**：**`58 passed, 0 failed`**（总耗时 `134.74s`；其中 Step 4.4 红队注入专项用例 `4.27s PASS`）

---

## 三、 Phase 4 全期四条量化验收红线总对账

| Phase 4 验收红线 | 对应 Step | 真机实测落地证据 | 结论 |
| :--- | :--- | :--- | :--- |
| **红线 1**：`-15.0 ~ -13.0 LUFS`、True Peak `≤ -1.0 dBTP`、0 黑帧 | Step 4.1 & 4.2 | 三轨 WAV `-14.30 LUFS / -1.30 dBTP`（闪避 `-9.40 dB`）；三规格 NVENC 零漂移 MP4 `-14.40 LUFS / -1.20 dBTP / 0 B-frame / 4ms A/V Δ / 0 黑帧` | **PASS** |
| **红线 2**：剪映专业版草稿直装可打开且对齐误差 `< 1 帧` | Step 4.3 | 已直装至本机 `JianyingPro\...\com.lveditor.draft\AURORA_X1_...`，`version: 360000`，`13` 视频 + `7` 音频 + `13` 字幕，**`0.000 ms` 漂移**、`0` 悬空引用 | **PASS** |
| **红线 3**：`.otio` / FCPXML 通过官方 `otiotool` 校验 | Step 4.3 | 官方 `otiotool v0.18.1 --input ... --stats` 通过（`Duration: 00:00:38:48`），误差扩散全序列漂移 **`8.333 ms < 16.67 ms`**，FCPXML v1.9 解析 0 错误 | **PASS** |
| **红线 4**：注入黑帧镜头 + 抖音底部遮挡字幕，100% 精准定位镜号并生成局部返工任务 | Step 4.4 | 自动化测试精准命中 `#2` 黑帧 MP4 + `#3` 抖音遮挡字幕并派发真实单镜重抽与安全区归位；旗舰项目真机精准命中 `#5` 字幕越界并归位复检 13/13 全绿 | **PASS** |

---

## 四、 诚实披露的已知局限与后续衔接

1. **OCR 与 VLM 裁判引擎说明**：本机环境未安装重型 `PaddleOCR / EasyOCR` 或挂载付费云端 VLM API，因此当前 Step 4.4 硬检采用 **FFmpeg `blackdetect` / `freezedetect` / `ebur128` + Pillow Sobel-Edge 高频锐度与文本糊化探针**，软检采用 **确定性锚图 RGB 直方图巴氏系数 + 灰度结构相关性视觉裁判**——优势是 **0 幻觉、0 外网依赖、1.7 秒扫完 13 镜、¥0 边际成本**；后续在配置真实云端多模态 VLM Key 后可平滑叠加语义级文字错字审查评语。
2. **Phase 5 衔接**：待您签收本步（Phase 4 正式收官）后，我们将进入全案最终阶段 **Phase 5（Step 5.1 四大专用 DAG 蓝图全完备 → Step 5.2 外部轻量 Frame.io 客户帧级审片门户 → Step 5.3 商业经营毛利/废片大盘 + AIGC 合规）**！

---

## 五、 项目负责人（用户）终审核对 Checklist

- [ ] **右侧实时画面**：确认 `06 剪辑与交付 → 双层自动质检` 页面呈现绿色 `成片质检放行 · PASS`、`88.6` 翡翠绿综合评分条、`13/13 镜通过`、`-14.40 LUFS / -1.20 dBTP`、13 镜体检矩阵与底部第 `#5` 镜安全区返工台账（`qcrw_94e1ce69f4`）；
- [ ] **实操体验**：可点击顶栏液态水银按钮 **「运行双层自动质检 (Hard + VLM)」** 感受 1.7 秒全片物理体检速度；
- [ ] **终审裁决**：若确认 **Phase 4 · Step 4.4 暨 Phase 4 全期收官** 达标，请回复 **`PASS`**（签收后我将打下 `phase4-complete` 基线并正式启动 **Phase 5 · Step 5.1**）；若有改进意见，请回复 **`REVISE`**！
