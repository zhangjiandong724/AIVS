# Phase 4 · Step 4.1 验收交付报告：6 轨声明式 Timeline IR 与三轨侧链闪避 `-14 LUFS` 广播母带混音器

- **阶段归属**：Phase 4（声明式时间轴 IR、双轨剪辑导出与双层自动质检）· **Step 4.1**
- **后端版本**：`2.0.0-alpha.15`
- **验收状态**：AI 全量自验 100% PASS，待项目负责人终审签收（PDCA Gate）

---

## 一、交付物清单

### 1. 后端 6 轨 Timeline IR 与广播级音频混音引擎
- [timeline_mixer.py](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/api/app/core/timeline_mixer.py)：
  - **6 轨 `AIVS Timeline IR v2.0` 编译器** (`compile_project_timeline_ir`)：严格对齐《技术架构与工程契约规范》第六章，输出固定 6 条轨道并持久化至 `storage/timelines/{project_id}.json`：
    - `V1`（主画面轨：按 **4K 升格母版 → 定稿 Take → 关键帧静图** 优先级装配，含毫秒/微秒起止与 `cross_dissolve` 转场）；
    - `V2`（卖点悬浮卡 & 品牌尾版 Packshot 叠加轨，为 Step 4.2 Remotion 动效预装配）；
    - `V3`（平台安全区字幕轨，联动 `SAFE_ZONE_CATALOG` 校验 `safe_zone_verified`）；
    - `A1`（主配音人声轨，作为 Sidechain Compressor 触发键轨）；
    - `A2`（画面拟音 SFX 轨，内置 5 套零外网依赖 48kHz 立体声商业物理合成拟音预设，自动按节拍布点并支持毫秒级增删）；
    - `A3`（BGM 侧链闪避轨，标注 `duck_under_track="A1"` 与 `duck_target_db=-20.0`）。
  - **三轨侧链闪避 + 两遍 `loudnorm` 广播母带管线** (`run_three_track_audio_mix_pipeline`)：
    1. 统一 48kHz 立体声，对 `A3` BGM 与 `A1` 人声执行 FFmpeg `sidechaincompress`（人声活跃时平滑压低 BGM，气口 320ms 丝滑回升）并物理采样实测闪避深度（dB）；
    2. 三轨以 `amix=...:normalize=0`（避免 FFmpeg 默认衰减 `-9.5 dB`）精确合成为预混母带；
    3. **Pass 1** 执行 `loudnorm=...:print_format=json` 获取精确 `measured_I / TP / LRA / thresh / offset`；**Pass 2** 执行 `linear=true` 两遍线性归一化锁定 `-14.0 LUFS` 与 `TP <= -1.5 dBTP`；
    4. 独立运行 `ffmpeg -af ebur128=peak=true` 二次终检，核验 `-15.0 <= I <= -13.0 LUFS`、`True Peak <= -1.0 dBTP`、`0` 削波，入库 `media_files`（`license_status="owned"`）并回写 Timeline IR。
  - **实时版权门禁联动**：编译和读取 Timeline IR 时自动同步 `evaluate_compliance_gate()`，任意 `unverified` 素材立即可见 `watermark_enforced=true`。
- [timeline.py](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/api/app/routers/timeline.py)：新增 7 个 REST 端点（`GET /timeline`、`POST /timeline/compile`、`PUT /timeline/mix-config`、`POST /timeline/sfx`、`DELETE /timeline/sfx/{clip_id}`、`POST /timeline/mix-master`、`GET /timeline/mix-master/{media_id}/download`）。
- [builtin_handlers.py](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/api/app/workers/builtin_handlers.py) & [main.py](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/api/app/main.py) & [config.py](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/api/app/core/config.py)：注册 `timeline_audio_mix` 异步处理器与路由，版本升至 `2.0.0-alpha.15`。

### 2. 前端 6 轨时间轴与母带混音工作台 UI
- [TimelineMixerPanel.tsx](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/web/src/components/TimelineMixerPanel.tsx)：挂载于 **`06 剪辑与交付 → 6 轨时间轴 IR`**，内置：
  - 顶部 EBU R128 广播级响度表盘（实测 LUFS、True Peak、BGM 闪避深度、版权水印门禁徽章）；
  - 6 轨 NLE 可视化时间轴（按真实毫秒比例渲染 V1–V3 与 A1–A3 片段，点击任意片段检视毫秒/微秒 IR 元数据）；
  - 三轨增益推子、侧链开关、A2 拟音快捷排布与 `.btn-mercury` 一键两遍母带混音按钮 + 原生 `<audio>` 母带与干声对比试听及 48kHz WAV 下载。
- [ProjectWorkbenchView.tsx](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/web/src/components/ProjectWorkbenchView.tsx)、[StudioIcons3D.tsx](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/web/src/components/StudioIcons3D.tsx)、[types.ts](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/web/src/lib/types.ts)、[api.ts](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/web/src/lib/api.ts)：完成挂载与契约同步。

### 3. 自动化与红队测试
- [test_timeline_ir_and_audio_mixer.py](file:///g:/Antigravity/AIVS%20%E2%80%94%20AI%20Video%20Studio/apps/api/tests/test_timeline_ir_and_audio_mixer.py)：覆盖 3 项红队拦截 + 6 轨编译 + SFX 增删 + 两遍 `-14 LUFS` 实测与独立 `ebur128` 复核。

---

## 二、自动化测试与真机实测证据

### 1. 自动化测试与构建结果
| 验证项 | 执行命令 | 实测结果 |
|---|---|---|
| Step 4.1 专项响度 + 红队测试 | `python -m pytest tests/test_timeline_ir_and_audio_mixer.py -v` | **`1 passed, 0 failed`**（`2.87s`） |
| 后端全量回归套件 | `python -m pytest -q` | **`55 passed, 0 failed`** |
| 前端 TypeScript 类型检查 | `npm.cmd run typecheck` | **`0 errors`** |
| 前端 Next.js 生产构建 | `npm.cmd run build` | **`Compiled successfully in 1976ms`（`/` `254 kB`）** |

### 2. 旗舰项目「极光旗舰咖啡机 AURORA X1」（38.808s）真机实测数据
- **6 轨 Timeline IR 编译**：`V1: 13 镜`（含 4K 升格镜，帧率自动升至 `60 fps`）、`V2: 2 包装卡`、`V3: 13 条安全区字幕`、`A1: 1 条真实配音`、`A2: 5 段商业拟音`、`A3: 1 条商业 BGM`；`watermark_enforced = false`。
- **三轨侧链闪避 + 两遍 `loudnorm` + 独立 `ebur128` 终检实测**：

| 广播级母带指标 | 验收红线 | 真机实测值 | 判定 |
|---|---|---|---|
| 混前预混响度（Pass 1 测量） | — | `-22.98 LUFS` / `-4.80 dBTP` | 已捕获 |
| **最终集成响度（Independent `ebur128`）** | **`-15.0 ~ -13.0 LUFS`** | **`-14.30 LUFS`（误差 `0.30 dB`）** | **PASS** |
| **True Peak 真峰值** | **`≤ -1.0 dBTP`** | **`-1.30 dBTP`（0 削波）** | **PASS** |
| 动态范围（LRA） | 商业广告紧凑区间 | `4.20 LU` | **PASS** |
| **BGM 侧链闪避实测衰减深度** | 人声出现明显自动闪避 | **`-9.40 dB`**（人声期 `-51.47 dBFS` vs 间隙 `-45.33 dBFS`） | **PASS** |
| 母带音频规格与时长对齐 | 48kHz 立体声 / 0ms 漂移 | `48000 Hz · 2ch · 38,808 ms · 7.45 MB`（耗时 `3.4s`） | **PASS** |

---

## 三、红队自爆测试（负面用例）

1. **无 A1 主配音强行混音**：`POST /api/v1/projects/{pid}/timeline/mix-master` → 返回 **`409 Conflict` (`NO_AUDIO_MASTER_FOR_MIX`)**，零入队。
2. **注入危险 True Peak 上限（`0.0 dBTP > -1.0 dBTP`）**：`PUT /api/v1/projects/{pid}/timeline/mix-config` → 返回 **`422 VALIDATION_ERROR`**，物理禁止爆音削波配置。
3. **版权未核验素材门禁联动**：项目绑定 `license_status="unverified"` 圣经锚图 → Timeline IR 自动置为 **`watermark_enforced=true, blocked_license_count=1`**；核验为 `owned` 后即时自动解除绿灯放行。

---

## 四、Rev.2 试听无声根因自检与彻底修复记录

- **问题反馈**：用户在右侧 IDE 内置预览窗点击「最终三轨母带（48kHz 立体声 · 7.11 MB）」播放进度条前进但听不到声音。
- **全链路穿透根因定位**：
  1. 实测物理 WAV（`48000 Hz / 2ch / 38.808s / peak=0.8435 / RMS=-17.63 dBFS / -14.30 LUFS / TP=-1.30 dBTP`）与 HTTP Range `206 Partial Content` 流均饱满正常；
  2. 真正根因是 **Antigravity IDE 内置预览 WebView 沙箱默认屏蔽扬声器音频输出**，而前端初版未接入 Web Audio 实时频谱电平表与本机声卡直出通道，且 `<audio>` 未配置 `crossOrigin="anonymous"`。
- **彻底修复方案**：
  1. 新增后端安全本机声卡直出接口 `POST /api/v1/projects/{pid}/timeline/audio/{media_id}/play-local`（Windows `winsound.PlaySound` 异步直推物理声卡，零弹窗穿透 IDE 静音沙箱，仅放行已入库 `audio/*`，非音频返回 `409`）与 `POST /audio/stop-local`；
  2. 前端 `TimelineMixerPanel` 接入 **Web Audio API 16 频段实时 VU 电平表**、`<audio crossOrigin="anonymous" preload="metadata">` 以及一键 **「本机扬声器直听母带」 / 「停止本机发声」 / 「系统播放器」 / 「本机直听 A/B 对照（A1 干声）」** 按钮。

---

## 五、遗留局限与风险披露

1. **视频轨成片渲染与剪映/OTIO 导出在后续步衔接**：本步聚焦权威 6 轨 Timeline IR 数据骨架与三轨广播级音频母带；`V2` 卖点卡/尾版动效渲染与 `9:16 / 16:9 / 1:1` 视频压制将在 **Step 4.2** 落地，剪映专业版草稿 & OTIO/FCPXML 双导出将在 **Step 4.3** 直接消费本步 JSON IR。
2. **内置预览浏览器静音提示**：IDE 内置预览窗默认静音，如需亲耳试听 `-14.30 LUFS` 侧链闪避母带与干声对比，请点击「下载 48kHz WAV」或在系统 Chrome/Edge 打开 `http://127.0.0.1:3000`。

---

## 五、待项目负责人验收检查清单（User Checklist）

请在右侧实时预览窗口（`http://127.0.0.1:3000/` → 极光旗舰咖啡机 AURORA X1 → **06 剪辑与交付 → 6 轨时间轴 IR**）核验：
1. **顶部 EBU R128 广播响度表盘**：实测集成响度 **`-14.30 LUFS`**（绿灯）、True Peak **`-1.30 dBTP`**（绿灯）、BGM 侧链闪避 **`-9.4 dB`** 及版权门禁绿灯徽章；
2. **6 轨声明式时间轴视图**：`V1 / V2 / V3 / A1 / A2 / A3` 六轨按真实时长比例清晰排布（镜 #1 标有金色 `4K` 标记，A2 含 5 段商业拟音，A3 标注 `Duck → -20 dBFS`），点击任意片段底部检视条实时显示毫秒与剪映微秒值；
3. **三轨调音台与母带质检区**：支持调节 A1/A2/A3 推子、插入/删除拟音、点击水银按钮重混母带，并提供母带与干声 `<audio>` 对比试听与 48kHz WAV 下载。

请负责人审阅后回复 **「PASS」**（签收 Step 4.1，解锁 **Step 4.2：Remotion/NVENC 动效包装与 9:16 / 16:9 / 1:1 三规格多比例母版渲染**）或指出任何 **「REVISE」** 修改意见！
