# AIVS 2.0 阶段验收交付报告 · Phase 4 · Step 4.3

> **交付阶段**：Phase 4（后期母版与剪辑逃生舱）· **Step 4.3：双轨逃生舱 — 剪映专业版草稿（`draft_content.json` + `draft_meta_info.json`）与 OpenTimelineIO（`.otio`）+ Apple FCPXML v1.9（`.fcpxml`）双轨工程导出器**  
> **版本基线**：`v2.0.0-alpha.17`（待签收标签 `phase4-step4.3`）  
> **验收裁决权**：100% 归属项目负责人（用户）——请查验右侧实时渲染画面与本报告实测证据后回复 **`PASS`** 或 **`REVISE`**。

---

## 一、 本步核心交付物清单

| 类别 | 文件路径 | 核心工业能力 |
| :--- | :--- | :--- |
| **双轨导出引擎** | `apps/api/app/core/dual_exporter.py` | 1. 自动探测本机剪映专业版草稿目录（Windows `LOCALAPPDATA\JianyingPro\...\com.lveditor.draft`）与官方 `otiotool.exe`；<br>2. **轨道一（剪映专业版 `version: 360000`）**：将 6 轨 `AIVS Timeline IR` 精确映射为 `draft_content.json` + `draft_meta_info.json` + `.srt` + `.zip`，采用微秒基准（`1 ms = 1000 μs`）、dB→线性音量换算、平台安全区归一化 Y→剪映坐标（`-1..+1`），内置 0 悬空材质引用校验，支持零拷贝引用 / 独立 `Resources/` 打包 / **一键直装本机剪映草稿目录**；<br>3. **轨道二（专业 NLE：`.otio` + FCPXML v1.9 + `.srt` + `manifest.json`）**：集成官方 `opentimelineio==0.18.1`，采用**起止帧差分误差扩散量化**（杜绝长序列多镜累积漂移），完整输出 `V1_Main_Video`、`V3` 字幕 `Marker`、`A1/A2/A3` 独立音轨（含 `A2` 拟音精确 `Gap` 补白）、带完整 `<text-style-def>` 的 Apple FCPXML v1.9，强制执行 `otio.adapters.read_from_file()` + 真实 `otiotool --input <file> --stats` + XML 解析三道硬核自检；<br>4. **物理版权门禁联动**：存在未核验/过期素材时，`require_clean_export=true` 返回 `409 UNLICENSED_MEDIA_BLOCKED` 硬阻断；非干净预览模式导出时，强制在剪映顶层注入全时长 `PREVIEW - UNLICENSED · 版权未核验` 文本水印轨，并在 `.otio` metadata / `manifest.json` 写入 `UNLICENSED_PREVIEW_ONLY` 及 FCPXML `lane="3"` 警示标题轨。 |
| **REST API 路由** | `apps/api/app/routers/exports.py` | 新增 5 个端点：`GET /api/v1/projects/{id}/exports`（环境探测 + 版权状态 + 历史台账）、`POST .../exports/jianying`、`POST .../exports/otio`、`GET .../exports/{eid}/download`（ZIP 下载）、`POST .../exports/{eid}/open-folder`（Windows 资源管理器直开导出/剪映目录）。 |
| **依赖与配置** | `apps/api/pyproject.toml`、`apps/api/app/main.py`、`apps/api/app/core/config.py` | 锁定 `opentimelineio>=0.17.0,<1.0.0`（本机 `.venv` 已安装 `0.18.1` + `otiotool.exe`），注册 `exports.router`，升级引擎版本至 `2.0.0-alpha.17`。 |
| **电影厂级双轨导出 UI** | `apps/web/src/components/DualExportPanel.tsx`、`ProjectWorkbenchView.tsx`、`StudioIcons3D.tsx`、`types.ts`、`api.ts` | 接入 `06 剪辑与交付 → 剪映 / OTIO 导出` 子面板：展示本机剪映与 `otiotool` 就绪绿标、版权门禁开关、两张动态液态水银（`.btn-mercury`）一键导出主卡、对齐漂移与悬空引用校验台账、一键下载 ZIP 与一键打开本地文件夹。 |
| **自动化与红队测试** | `apps/api/tests/test_dual_export_jianying_otio.py` | 覆盖空轴拦截、版权门禁 409 拦截、未核验预览水印轨强制注入、干净商用剪映草稿深度解析、ZIP 下载校验、OTIO 官方回读 + `otiotool` + FCPXML v1.9 解析全链路。 |

---

## 二、 真机实跑与量化验收证据（旗舰项目 AURORA X1）

在真实旗舰项目 **`极光旗舰咖啡机 AURORA X1 · 60 秒主推广告`**（`f8516d39-ea54-46ca-a702-0f4477955927`，`13` 镜、`60 fps`、总长 `38,808 ms`、`V1` 含 4K/60fps 超分镜头、`A1` 主配音 + `5` 条 `A2` 商业拟音 + `A3` BGM、全部版权已核验 `owned`）上执行真实导出并采集数据：

### 2.1 本机环境实测探测
- **剪映专业版草稿目录**：`已自动探测` → `C:\Users\Administrator\AppData\Local\JianyingPro\User Data\Projects\com.lveditor.draft`
- **OpenTimelineIO 工具链**：`opentimelineio 0.18.1` + `G:\Antigravity\AIVS — AI Video Studio\apps\api\.venv\Scripts\otiotool.exe`（可用）

### 2.2 轨道一：剪映专业版草稿真机导出（`jy_6341b31326`）
- **本机剪映直装目录**：`C:\Users\Administrator\AppData\Local\JianyingPro\User Data\Projects\com.lveditor.draft\AURORA_X1_旗舰商业广告_20261221_091505`
- **落盘文件**：`draft_content.json`、`draft_meta_info.json`、`AURORA_X1_旗舰商业广告_20261221_091505.srt`（同步打包 `8,462 bytes` ZIP，`GET /download` 返回 `HTTP 200 application/zip`）
- **校验结果**：
  - `verified`: **`true`**（`jianying_schema_v360000`）
  - **最大音画/字幕轨道漂移**：**`0.000 ms`**（单帧阈值 `16.67 ms`，`within_one_frame = true`）
  - **轨道完整度**：`13` 视频镜（V1）+ `7` 音频片段（A1×1 + A2×5 + A3×1）+ `13` 字幕段（V3）
  - **引用完整性**：`dangling_material_refs = 0`、`missing_media_files = 0`
  - **版权合规标签**：`COMMERCIAL_CLEAN`（无水印）

### 2.3 轨道二：OpenTimelineIO + Apple FCPXML v1.9 真机导出（`otio_fa1e0f42a3`）
- **落盘文件**：`AURORA_X1_Resolve_FCPXML_20261221_091505.otio`、`AURORA_X1_Resolve_FCPXML_20261221_091505.fcpxml`、`AURORA_X1_Resolve_FCPXML_20261221_091505.srt`、`manifest.json`（ZIP `8,575 bytes`，`HTTP 200 application/zip`）
- **官方 `otiotool.exe --input <file> --stats` 真实输出**：
  ```text
  Name: 极光旗舰咖啡机 AURORA X1 · 60 秒主推广告 (AIVS 2.0)
  Start:    00:00:00:00
  End:      00:00:38:48
  Duration: 00:00:38:48
  ```
- **校验结果**：
  - `verified`: **`true`**（`otiotool_v0.18.1 + fcpxml_v1.9_parser`）
  - **误差扩散后全序列累积漂移**：**`8.333 ms`**（60fps 下的半帧理论极值，远小于 `16.67 ms` 单帧红线，`within_one_frame = true`）
  - **轨道完整度**：`13` 视频镜 + `7` 音频片段（含 A2 精确 `Gap` 补白）+ `13` 字幕 Marker、`0` 悬空引用、`0` 缺失素材
  - **FCPXML v1.9 合规性**：XML 解析 0 错误，每条 `<title>` 均配套完整 `<text-style-def>` 定义。

---

## 三、 红队负面用例与构建回归证据

| 测试项 | 故意异常/红队输入 | 实测防线结果 |
| :--- | :--- | :--- |
| **红队 A · 空时间轴拦截** | 新建空项目无任何 V1 分镜片段直接调用 `/exports/jianying` 与 `/exports/otio` | 双接口均返回 **`409 Conflict`（`NO_TIMELINE_CLIPS`）**，拒绝产出空壳残缺工程 |
| **红队 B · 版权门禁硬阻断** | 锚定 `unverified` 未核验素材并开启 `require_clean_export=true` | 双接口均返回 **`409 Conflict`（`UNLICENSED_MEDIA_BLOCKED`）**，严禁产出无水印商用工程 |
| **红队 C · 预览态水印轨防逃逸** | 含 `unverified` 素材且关闭干净开关（预览模式）导出 | 剪映顶层强制注入全时长 `PREVIEW - UNLICENSED · 版权未核验` 文本轨（`watermark_track_injected=true`）；OTIO/manifest 写入 `UNLICENSED_PREVIEW_ONLY` 且 FCPXML 写入 `lane="3"` 警示轨与 `ts_wm` 样式定义 |
| **自省排雷记录（2 项）** | 1. `otiotool v0.18.1` CLI 参数校验首次实跑发现必须传 `--input <path>` 而非位置参数；<br>2. 长序列多镜非整帧时长直接逐镜取整存在累积漂移风险 | 1. 立即修正为 `--input <otio_path> --stats`，真机回显完整时间码 `00:00:38:48`；<br>2. 升级为**起止帧差分误差扩散量化**，13 镜 60fps 累积漂移稳定收敛在 `8.333 ms`（≤ 0.5 帧） |
| **前端类型与生产构建** | `npm.cmd run typecheck` + `npm.cmd run build` | **`0` TypeScript 错误，`next build` 2.3s 成功** |
| **后端全量回归** | `pytest tests/test_dual_export_jianying_otio.py -v` + `pytest -q` | 新增双轨红队/E2E 用例 `1 passed (1.23s)`；全量回归 **`57 passed, 0 failed (126.21s)`** |

---

## 四、 诚实披露的已知局限与后续衔接

1. **剪映高阶特效/动态花字**：当前导出器完整覆盖剪映专业版的核心工业剪辑骨架（`V1` 主画面 + 叠化转场 + `A1/A2/A3` 独立音量轨 + `V3` 安全区中文字幕轨 + 版权水印轨 + `.srt`）；剪映私有加密特效包（`effects`）留白由剪辑师在剪映内按需叠加。
2. **第三方商业 NLE GUI 手动打开**：本机实跑已将草稿文件夹直接落盘至 `JianyingPro\...\com.lveditor.draft\`，重启或刷新本机剪映专业版草稿列表即可直接看到 `AURORA_X1_旗舰商业广告_...` 并继续精修；DaVinci Resolve / Premiere Pro 可直接导入导出的 `.otio` 或 `.fcpxml` + `.srt`。

---

## 五、 项目负责人（用户）验收核对 Checklist

- [ ] **右侧可视化页面**：确认 `06 剪辑与交付 → 剪映 / OTIO 导出` 页面排版克制简洁、绿标环境探测清晰、主按钮采用动态金属水银风格、底部台账展示两条绿色「校验通过」导出记录；
- [ ] **本机剪映草稿落盘**：可点击界面「打开目录」或直接在剪映专业版中打开 `AURORA_X1_旗舰商业广告_20261221_091505` 草稿，核验 13 镜视频、三路音轨与 13 条字幕轨对齐无误；
- [ ] **OTIO / FCPXML 逃生舱**：核验官方 `otiotool` 校验输出与 `8.333 ms`（< 1 帧）精度是否达标；
- [ ] **终审裁决**：若一切满意，请回复 **`PASS`**（签收后我将进入 Phase 4 收官步 **Step 4.4：双层自动 QC 质检门禁 + 镜头级一键返工**）；若有任何细节需要打磨，请直接回复 **`REVISE`** 及修改意见！
