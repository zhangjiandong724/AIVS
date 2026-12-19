"use client";

import { useState } from "react";
import {
  Download,
  FileText,
  Film,
  FolderInput,
  HardDrive,
  Image as ImageIcon,
  Music,
  Play,
  Search,
  ShieldCheck,
  Trash2,
  Upload,
} from "lucide-react";
import { api, mediaAbsoluteUrl } from "@/lib/api";
import { LICENSE_LABELS, formatBytes, formatDurationMs } from "@/lib/labels";
import type { LicenseStatus, MediaFileItem, MediaKind } from "@/lib/types";

interface MediaCenterViewProps {
  media: MediaFileItem[];
  onRefreshAll: () => Promise<void>;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
  onNavigateJobs: () => void;
}

export function MediaCenterView({ media, onRefreshAll, onNotify, onNavigateJobs }: MediaCenterViewProps) {
  const [ingestMode, setIngestMode] = useState<"mount" | "dir" | "upload">("mount");
  const [localPath, setLocalPath] = useState("");
  const [dirPath, setDirPath] = useState("");
  const [dirRecursive, setDirRecursive] = useState(false);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [licenseStatus, setLicenseStatus] = useState<LicenseStatus>("client_authorized");
  const [licenseHolder, setLicenseHolder] = useState("");
  const [submitting, setSubmitting] = useState(false);

  // 搜索与过滤（IME 安全）
  const [searchText, setSearchText] = useState("");
  const [kindFilter, setKindFilter] = useState<MediaKind | "">("");
  const [licenseFilter, setLicenseFilter] = useState<string>("");

  // 右侧 Range 206 播放器与版权编辑抽屉
  const [activeId, setActiveId] = useState<string | null>(media[0]?.id || null);
  const activeMedia = media.find((m) => m.id === activeId) || media[0] || null;
  const [editLicense, setEditLicense] = useState<LicenseStatus>(activeMedia?.license_status || "unverified");
  const [editHolder, setEditHolder] = useState<string>(activeMedia?.license_holder || "");
  const [editExpires, setEditExpires] = useState<string>(activeMedia?.license_expires_at || "");

  const selectMedia = (item: MediaFileItem) => {
    setActiveId(item.id);
    setEditLicense(item.license_status);
    setEditHolder(item.license_holder || "");
    setEditExpires(item.license_expires_at || "");
  };

  const handleMountFile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!localPath.trim()) return;
    setSubmitting(true);
    try {
      const res = await api.mountLocalFile({
        path: localPath.trim(),
        license_status: licenseStatus,
        license_holder: licenseHolder.trim() || null,
      });
      await onRefreshAll();
      selectMedia(res.media);
      setLocalPath("");
      onNotify(
        res.deduplicated
          ? `SHA-256 命中去重，已复用现有素材「${res.media.original_name}」`
          : `零拷贝挂载成功「${res.media.original_name}」`,
        "ok"
      );
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "挂载失败", "error");
    } finally {
      setSubmitting(false);
    }
  };

  const handleAsyncMountDir = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!dirPath.trim()) return;
    setSubmitting(true);
    try {
      await api.submitJob({
        job_type: "media_mount_directory",
        payload: {
          directory: dirPath.trim(),
          recursive: dirRecursive,
          license_status: licenseStatus,
          license_holder: licenseHolder.trim() || null,
        },
      });
      setDirPath("");
      onNotify("大目录异步零拷贝扫描任务已入队，正在推送实时进度", "ok");
      onNavigateJobs();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "提交目录任务失败", "error");
    } finally {
      setSubmitting(false);
    }
  };

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!uploadFile) {
      onNotify("请先选择要上传的素材文件", "error");
      return;
    }
    setSubmitting(true);
    try {
      const res = await api.uploadMediaFile(uploadFile, licenseStatus, licenseHolder);
      await onRefreshAll();
      selectMedia(res.media);
      setUploadFile(null);
      onNotify(
        res.deduplicated
          ? `CAS 内容寻址命中去重（0 字节冗余）「${res.media.original_name}」`
          : `流式上传入库成功「${res.media.original_name}」`,
        "ok"
      );
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "上传失败", "error");
    } finally {
      setSubmitting(false);
    }
  };

  const handleSaveLicense = async () => {
    if (!activeMedia) return;
    setSubmitting(true);
    try {
      const updated = await api.updateMediaLicense(activeMedia.id, {
        license_status: editLicense,
        license_holder: editHolder.trim() || null,
        license_expires_at: editExpires.trim() || null,
      });
      await onRefreshAll();
      selectMedia(updated);
      onNotify("版权授权台账已更新，关联项目水印门禁已实时联动", "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "更新授权失败", "error");
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (item: MediaFileItem) => {
    setSubmitting(true);
    try {
      const res = await api.deleteMedia(item.id);
      await onRefreshAll();
      if (activeId === item.id) setActiveId(null);
      onNotify(
        res.physical_file_deleted
          ? `已删除记录并回收 CAS 物理块「${item.original_name}」`
          : `已移除索引记录（原盘物理文件完好保留）「${item.original_name}」`,
        "info"
      );
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "删除失败", "error");
    } finally {
      setSubmitting(false);
    }
  };

  const filtered = media.filter((m) => {
    const kind = String(m.metadata?.media_kind || "");
    if (kindFilter && kind !== kindFilter) return false;
    if (licenseFilter && m.license_status !== licenseFilter) return false;
    if (searchText.trim() && !m.original_name.toLowerCase().includes(searchText.trim().toLowerCase())) {
      return false;
    }
    return true;
  });

  const activeKind = String(activeMedia?.metadata?.media_kind || "");

  return (
    <div className="space-y-6">
      <div className="border-b border-[var(--border-subtle)] pb-5">
        <h1 className="text-[26px] font-semibold tracking-[-0.02em] text-[var(--text-primary)]">
          资产中心与 Range 流式监看
        </h1>
        <p className="mt-1 text-[14px] text-[var(--text-secondary)]">
          零拷贝挂载本机 4K 大视频（SHA-256 自动去重）、10GB 流式 CAS 上传、FFprobe 探测与 RFC 9110 HTTP 206 流畅拖动预览。
        </p>
      </div>

      {/* 三模式摄取区（无按钮墙，干净分段切换） */}
      <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border-subtle)] pb-3.5">
          <div className="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-1">
            {[
              { id: "mount" as const, label: "零拷贝挂载大文件", icon: HardDrive },
              { id: "dir" as const, label: "异步扫描素材目录", icon: FolderInput },
              { id: "upload" as const, label: "流式上传至 CAS", icon: Upload },
            ].map((tab) => {
              const Icon = tab.icon;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setIngestMode(tab.id)}
                  className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-[13px] font-medium transition-colors ${
                    ingestMode === tab.id
                      ? "bg-[var(--bg-elevated)] text-[var(--accent-bright)]"
                      : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {tab.label}
                </button>
              );
            })}
          </div>

          <div className="flex flex-wrap items-center gap-2.5 text-[13px]">
            <select
              aria-label="默认授权状态"
              value={licenseStatus}
              onChange={(e) => setLicenseStatus(e.target.value as LicenseStatus)}
              className="px-2.5 py-1.5 text-[13px]"
            >
              {(Object.keys(LICENSE_LABELS) as LicenseStatus[]).map((k) => (
                <option key={k} value={k}>
                  {LICENSE_LABELS[k]}
                </option>
              ))}
            </select>
            <input
              type="text"
              value={licenseHolder}
              onChange={(e) => setLicenseHolder(e.target.value)}
              placeholder="授权主体（如 品牌方名称）"
              className="w-60 px-2.5 py-1.5 text-[13px]"
            />
          </div>
        </div>

        {ingestMode === "mount" && (
          <form onSubmit={handleMountFile} className="mt-4 flex flex-wrap gap-3">
            <input
              type="text"
              value={localPath}
              onChange={(e) => setLocalPath(e.target.value)}
              placeholder="输入本机素材绝对路径，例如 D:\Footage\product_4k_raw.mp4（零拷贝不占额外磁盘）"
              className="min-w-[260px] flex-1 px-3 py-2"
            />
            <button
              type="submit"
              disabled={submitting || !localPath.trim()}
              className="rounded-lg bg-[var(--accent)] px-4 py-2 text-[14px] font-semibold text-[var(--accent-ink)] transition-colors hover:bg-[var(--accent-bright)]"
            >
              {submitting ? "探测入库中..." : "零拷贝入库"}
            </button>
          </form>
        )}

        {ingestMode === "dir" && (
          <form onSubmit={handleAsyncMountDir} className="mt-4 flex flex-wrap items-center gap-3">
            <input
              type="text"
              value={dirPath}
              onChange={(e) => setDirPath(e.target.value)}
              placeholder="输入本机客户素材文件夹路径，异步后台逐文件扫描并实时推送 SSE 进度"
              className="min-w-[260px] flex-1 px-3 py-2"
            />
            <label className="inline-flex cursor-pointer items-center gap-2 text-[13px] text-[var(--text-secondary)]">
              <input
                type="checkbox"
                checked={dirRecursive}
                onChange={(e) => setDirRecursive(e.target.checked)}
                className="h-4 w-4 accent-[var(--accent)]"
              />
              递归子目录
            </label>
            <button
              type="submit"
              disabled={submitting || !dirPath.trim()}
              className="rounded-lg bg-[var(--accent)] px-4 py-2 text-[14px] font-semibold text-[var(--accent-ink)] transition-colors hover:bg-[var(--accent-bright)]"
            >
              启动异步目录挂载
            </button>
          </form>
        )}

        {ingestMode === "upload" && (
          <form onSubmit={handleUpload} className="mt-4 flex flex-wrap items-center gap-3">
            <input
              type="file"
              onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
              accept=".mp4,.mov,.mkv,.webm,.png,.jpg,.jpeg,.webp,.mp3,.wav,.flac,.pdf,.txt,.srt"
              className="min-w-[240px] flex-1 px-3 py-1.5 text-[13px]"
            />
            <button
              type="submit"
              disabled={submitting || !uploadFile}
              className="rounded-lg bg-[var(--accent)] px-4 py-2 text-[14px] font-semibold text-[var(--accent-ink)] transition-colors hover:bg-[var(--accent-bright)]"
            >
              {submitting ? "流式写入 CAS..." : "流式上传"}
            </button>
          </form>
        )}
      </section>

      {/* 主内容双栏：左素材网格 + 右侧 Range 206 监看器与授权台账 */}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        <div className="space-y-4 xl:col-span-7">
          <div className="flex flex-wrap items-center gap-3">
            <div className="relative min-w-[200px] flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--text-muted)]" />
              <input
                type="text"
                aria-label="搜索素材文件名"
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                placeholder="搜索素材文件名..."
                className="w-full py-2 pl-9 pr-3"
              />
            </div>
            <select
              aria-label="按媒体类型筛选"
              value={kindFilter}
              onChange={(e) => setKindFilter(e.target.value as MediaKind | "")}
              className="px-3 py-2"
            >
              <option value="">全部类型</option>
              <option value="video">视频</option>
              <option value="image">图片</option>
              <option value="audio">音频</option>
              <option value="document">文档</option>
            </select>
            <select
              aria-label="按授权状态筛选"
              value={licenseFilter}
              onChange={(e) => setLicenseFilter(e.target.value)}
              className="px-3 py-2"
            >
              <option value="">全部授权态</option>
              {(Object.keys(LICENSE_LABELS) as LicenseStatus[]).map((k) => (
                <option key={k} value={k}>
                  {LICENSE_LABELS[k]}
                </option>
              ))}
            </select>
          </div>

          {filtered.length === 0 ? (
            <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] px-6 py-12 text-center text-[14px] text-[var(--text-muted)]">
              当前筛选条件下暂无素材。可通过上方零拷贝挂载本地 4K 视频或流式上传产品图。
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {filtered.map((item) => {
                const kind = String(item.metadata?.media_kind || "");
                const thumb = mediaAbsoluteUrl(item.thumbnail_url);
                const selected = activeMedia?.id === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => selectMedia(item)}
                    className={`overflow-hidden rounded-xl border text-left transition-colors ${
                      selected
                        ? "border-[var(--accent)] bg-[var(--bg-elevated)]"
                        : "border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)]"
                    }`}
                  >
                    <div className="relative flex aspect-video items-center justify-center bg-[#090a0e]">
                      {thumb ? (
                        <img
                          src={thumb}
                          alt={item.original_name}
                          className="h-full w-full object-cover"
                        />
                      ) : kind === "audio" ? (
                        <Music className="h-8 w-8 text-[var(--accent)]" />
                      ) : (
                        <FileText className="h-8 w-8 text-[var(--text-muted)]" />
                      )}
                      {kind === "video" && (
                        <span className="absolute bottom-2 right-2 inline-flex items-center gap-1 rounded bg-black/75 px-2 py-0.5 text-[12px] font-medium text-white tabular">
                          <Play className="h-3 w-3 fill-current" />
                          {formatDurationMs(item.duration_ms)}
                        </span>
                      )}
                    </div>
                    <div className="p-3.5">
                      <div className="truncate text-[14px] font-semibold text-[var(--text-primary)]">
                        {item.original_name}
                      </div>
                      <div className="tabular mt-1 flex items-center justify-between text-[13px] text-[var(--text-muted)]">
                        <span>
                          {item.width && item.height ? `${item.width}×${item.height}` : kind.toUpperCase()} ·{" "}
                          {formatBytes(item.size_bytes)}
                        </span>
                        <span
                          className={
                            item.license_status === "unverified"
                              ? "font-medium text-[var(--warn)]"
                              : "text-[var(--ok)]"
                          }
                        >
                          {item.license_status === "unverified" ? "未核验" : "已授权"}
                        </span>
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {/* 右侧专业 Range 206 监看面板 */}
        <aside className="xl:col-span-5">
          {activeMedia ? (
            <div className="sticky top-20 space-y-5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <h2 className="truncate text-[17px] font-semibold text-[var(--text-primary)]">
                    {activeMedia.original_name}
                  </h2>
                  <div className="mt-0.5 text-[13px] text-[var(--text-muted)]">
                    {activeMedia.storage_mode === "local_mount" ? "零拷贝本地挂载" : "CAS 内容寻址存储"} · SHA-256{" "}
                    {activeMedia.sha256.slice(0, 12)}
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <a
                    href={mediaAbsoluteUrl(activeMedia.download_url) || "#"}
                    className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-elevated)] px-2.5 py-1.5 text-[13px] text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
                  >
                    <Download className="h-3.5 w-3.5" />
                    下载
                  </a>
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => void handleDelete(activeMedia)}
                    className="inline-flex items-center gap-1 rounded-lg border border-[rgba(248,113,113,0.35)] bg-[var(--danger-surface)] px-2.5 py-1.5 text-[13px] text-[var(--danger)] hover:bg-[rgba(248,113,113,0.2)]"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    删除
                  </button>
                </div>
              </div>

              {/* 真实 RFC 9110 HTTP 206 Range 播放器 */}
              <div className="overflow-hidden rounded-lg border border-[var(--border-subtle)] bg-black">
                {activeKind === "video" ? (
                  <video
                    key={activeMedia.id}
                    controls
                    preload="metadata"
                    poster={mediaAbsoluteUrl(activeMedia.thumbnail_url) || undefined}
                    src={mediaAbsoluteUrl(activeMedia.stream_url) || undefined}
                    className="aspect-video w-full bg-black"
                  />
                ) : activeKind === "image" ? (
                  <img
                    src={mediaAbsoluteUrl(activeMedia.stream_url) || ""}
                    alt={activeMedia.original_name}
                    className="max-h-[300px] w-full object-contain bg-[#090a0e]"
                  />
                ) : activeKind === "audio" ? (
                  <div className="p-6">
                    <audio
                      key={activeMedia.id}
                      controls
                      src={mediaAbsoluteUrl(activeMedia.stream_url) || undefined}
                      className="w-full"
                    />
                  </div>
                ) : (
                  <div className="flex items-center justify-center gap-2 py-12 text-[13px] text-[var(--text-muted)]">
                    <FileText className="h-5 w-5" />
                    文档素材请点击右上角下载查阅
                  </div>
                )}
              </div>

              {/* FFprobe 实测元数据 */}
              <dl className="tabular grid grid-cols-2 gap-3 border-t border-[var(--border-subtle)] pt-4 text-[13px]">
                <div>
                  <dt className="text-[var(--text-muted)]">分辨率与帧率</dt>
                  <dd className="mt-0.5 font-medium text-[var(--text-primary)]">
                    {activeMedia.width && activeMedia.height
                      ? `${activeMedia.width}×${activeMedia.height}${activeMedia.fps ? ` @ ${activeMedia.fps} fps` : ""}`
                      : "--"}
                  </dd>
                </div>
                <div>
                  <dt className="text-[var(--text-muted)]">时长与体积</dt>
                  <dd className="mt-0.5 font-medium text-[var(--text-primary)]">
                    {formatDurationMs(activeMedia.duration_ms)} · {formatBytes(activeMedia.size_bytes)}
                  </dd>
                </div>
                <div className="col-span-2">
                  <dt className="text-[var(--text-muted)]">物理路径（零拷贝原盘不移动）</dt>
                  <dd className="mt-0.5 break-all text-[var(--text-secondary)]">{activeMedia.abs_path}</dd>
                </div>
              </dl>

              {/* 在线更新版权授权台账 */}
              <div className="space-y-3 border-t border-[var(--border-subtle)] pt-4">
                <div className="flex items-center gap-2 text-[14px] font-semibold text-[var(--text-primary)]">
                  <ShieldCheck className="h-4 w-4 text-[var(--accent)]" />
                  版权授权台账（实时联动母版水印门禁）
                </div>
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                  <select
                    aria-label="修改素材授权状态"
                    value={editLicense}
                    onChange={(e) => setEditLicense(e.target.value as LicenseStatus)}
                    className="px-3 py-2"
                  >
                    {(Object.keys(LICENSE_LABELS) as LicenseStatus[]).map((k) => (
                      <option key={k} value={k}>
                        {LICENSE_LABELS[k]}
                      </option>
                    ))}
                  </select>
                  <input
                    type="text"
                    value={editHolder}
                    onChange={(e) => setEditHolder(e.target.value)}
                    placeholder="授权主体 / 合同编号"
                    className="px-3 py-2"
                  />
                </div>
                <div className="flex items-center gap-2.5">
                  <input
                    type="text"
                    value={editExpires}
                    onChange={(e) => setEditExpires(e.target.value)}
                    placeholder="授权到期 UTC ISO（可留空，如 2028-12-31T00:00:00Z）"
                    className="flex-1 px-3 py-2 text-[13px]"
                  />
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => void handleSaveLicense()}
                    className="shrink-0 rounded-lg bg-[var(--accent)] px-3.5 py-2 text-[13px] font-semibold text-[var(--accent-ink)] transition-colors hover:bg-[var(--accent-bright)]"
                  >
                    保存授权
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] px-6 py-16 text-center text-[14px] text-[var(--text-muted)]">
              <div className="flex gap-2 text-[var(--text-muted)]">
                <Film className="h-5 w-5" />
                <ImageIcon className="h-5 w-5" />
              </div>
              <p className="mt-3">点击左侧任意素材，实时开启 Range 206 流式播放与授权核验。</p>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
