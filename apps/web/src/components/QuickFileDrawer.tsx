"use client";

import { useState } from "react";
import { ArrowUpRight, Copy, FileText, HardDrive, Music, Search, Upload, X } from "lucide-react";
import { api, mediaAbsoluteUrl } from "@/lib/api";
import { formatBytes } from "@/lib/labels";
import type { LicenseStatus, MediaFileItem } from "@/lib/types";

interface QuickFileDrawerProps {
  open: boolean;
  media: MediaFileItem[];
  onClose: () => void;
  onRefreshAll: () => Promise<void>;
  onOpenFullMediaCenter: () => void;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

export function QuickFileDrawer({
  open,
  media,
  onClose,
  onRefreshAll,
  onOpenFullMediaCenter,
  onNotify,
}: QuickFileDrawerProps) {
  const [mode, setMode] = useState<"upload" | "mount">("upload");
  const [mountPath, setMountPath] = useState("");
  const [licenseStatus, setLicenseStatus] = useState<LicenseStatus>("client_authorized");
  const [search, setSearch] = useState("");
  const [busy, setBusy] = useState(false);

  if (!open) return null;

  const filtered = media.filter((m) =>
    search.trim() ? m.original_name.toLowerCase().includes(search.trim().toLowerCase()) : true
  );

  const handleQuickUpload = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true);
    try {
      const res = await api.uploadMediaFile(file, licenseStatus, "");
      await onRefreshAll();
      onNotify(
        res.deduplicated
          ? `已命中内容去重，可直接调用「${res.media.original_name}」`
          : `文件已存入本地 CAS 库「${res.media.original_name}」`,
        "ok"
      );
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "存入失败", "error");
    } finally {
      setBusy(false);
    }
  };

  const handleQuickMount = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!mountPath.trim()) return;
    setBusy(true);
    try {
      const res = await api.mountLocalFile({ path: mountPath.trim(), license_status: licenseStatus });
      await onRefreshAll();
      setMountPath("");
      onNotify(`大文件已零拷贝挂载入库「${res.media.original_name}」`, "ok");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "挂载失败", "error");
    } finally {
      setBusy(false);
    }
  };

  const copyText = (text: string, label: string) => {
    navigator.clipboard?.writeText(text).catch(() => {});
    onNotify(`已复制${label}，可直接粘贴调用`, "info");
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/65 backdrop-blur-[2px]">
      <div
        role="dialog"
        aria-modal="true"
        aria-label="文件存储与快捷调用"
        className="flex h-full w-full max-w-[460px] flex-col border-l border-[var(--border-strong)] bg-[#0f1014] shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-5 py-4">
          <div>
            <h2 className="text-[17px] font-semibold text-[var(--text-primary)]">文件存储与快捷调用</h2>
            <p className="mt-0.5 text-[13px] text-[var(--text-muted)]">
              随时存入素材或调取已有 4K / 产品锚定图，不中断当前工作台进度
            </p>
          </div>
          <button
            type="button"
            aria-label="关闭文件抽屉"
            onClick={onClose}
            className="rounded-lg p-1.5 text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* 快速存入区 */}
        <div className="space-y-3 border-b border-[var(--border-subtle)] p-5">
          <div className="flex items-center justify-between gap-2">
            <div className="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[#0f1017] p-1">
              <button
                type="button"
                onClick={() => setMode("upload")}
                className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[13px] font-medium transition-colors ${
                  mode === "upload" ? "bg-[var(--accent-surface)] text-[var(--accent-bright)]" : "text-[var(--text-muted)]"
                }`}
              >
                <Upload className="h-3.5 w-3.5" />
                存入新文件
              </button>
              <button
                type="button"
                onClick={() => setMode("mount")}
                className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[13px] font-medium transition-colors ${
                  mode === "mount" ? "bg-[var(--accent-surface)] text-[var(--accent-bright)]" : "text-[var(--text-muted)]"
                }`}
              >
                <HardDrive className="h-3.5 w-3.5" />
                零拷贝挂大文件
              </button>
            </div>

            <select
              aria-label="快捷存入默认授权态"
              value={licenseStatus}
              onChange={(e) => setLicenseStatus(e.target.value as LicenseStatus)}
              className="px-2.5 py-1 text-[13px]"
            >
              <option value="client_authorized">客户授权</option>
              <option value="owned">工作室自有</option>
              <option value="commercial_purchased">商用采购</option>
              <option value="unverified">暂未核验</option>
            </select>
          </div>

          {mode === "upload" ? (
            <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed border-[var(--border-strong)] bg-[#101119] px-4 py-5 text-center transition-colors hover:border-[var(--accent)]">
              <Upload className="h-5 w-5 text-[var(--accent)]" />
              <span className="mt-2 text-[13px] font-medium text-[var(--text-primary)]">
                {busy ? "正在流式存入 CAS..." : "点击选择图片、4K 视频、配音或脚本文档"}
              </span>
              <span className="mt-0.5 text-[12px] text-[var(--text-muted)]">
                流式写入免内存膨胀，相同文件自动 SHA-256 去重
              </span>
              <input
                type="file"
                disabled={busy}
                className="hidden"
                onChange={(e) => {
                  void handleQuickUpload(e.target.files?.[0]);
                  e.target.value = "";
                }}
              />
            </label>
          ) : (
            <form onSubmit={handleQuickMount} className="flex gap-2">
              <input
                value={mountPath}
                onChange={(e) => setMountPath(e.target.value)}
                placeholder="粘贴本机大文件绝对路径..."
                className="flex-1 px-3 py-2 text-[13px]"
              />
              <button
                type="submit"
                disabled={busy || !mountPath.trim()}
                className="shrink-0 rounded-lg bg-[var(--accent)] px-3.5 py-2 text-[13px] font-semibold text-[var(--accent-ink)]"
              >
                挂载
              </button>
            </form>
          )}
        </div>

        {/* 快速调用检索区 */}
        <div className="flex min-h-0 flex-1 flex-col p-5">
          <div className="relative mb-3">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--text-muted)]" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="快速检索已存文件..."
              className="w-full py-2 pl-9 pr-3 text-[13px]"
            />
          </div>

          <div className="flex-1 space-y-2 overflow-y-auto pr-1">
            {filtered.length === 0 ? (
              <div className="py-10 text-center text-[13px] text-[var(--text-muted)]">暂无可调用文件</div>
            ) : (
              filtered.map((item) => {
                const thumb = mediaAbsoluteUrl(item.thumbnail_url);
                const kind = String(item.metadata?.media_kind || "");
                return (
                  <div
                    key={item.id}
                    className="flex items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5"
                  >
                    <div className="flex min-w-0 items-center gap-3">
                      <div className="flex h-11 w-16 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-[#0a0b10]">
                        {thumb ? (
                          <img src={thumb} alt={item.original_name} className="h-full w-full object-cover" />
                        ) : kind === "audio" ? (
                          <Music className="h-4 w-4 text-[var(--accent)]" />
                        ) : (
                          <FileText className="h-4 w-4 text-[var(--text-muted)]" />
                        )}
                      </div>
                      <div className="min-w-0">
                        <div className="truncate text-[13px] font-medium text-[var(--text-primary)]">
                          {item.original_name}
                        </div>
                        <div className="tabular mt-0.5 text-[12px] text-[var(--text-muted)]">
                          {formatBytes(item.size_bytes)} ·{" "}
                          {item.storage_mode === "local_mount" ? "零拷贝" : "CAS"}
                        </div>
                      </div>
                    </div>

                    <button
                      type="button"
                      onClick={() => copyText(item.id, "素材 ID")}
                      className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-[var(--border-strong)] px-2.5 py-1.5 text-[12px] text-[var(--text-secondary)] hover:border-[var(--accent)] hover:text-[var(--accent-bright)]"
                    >
                      <Copy className="h-3 w-3" />
                      调用 ID
                    </button>
                  </div>
                );
              })
            )}
          </div>

          <button
            type="button"
            onClick={() => {
              onClose();
              onOpenFullMediaCenter();
            }}
            className="mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-xl border border-[var(--accent-border)] bg-[var(--accent-surface)] py-2.5 text-[13px] font-semibold text-[var(--accent-bright)] transition-colors hover:bg-[rgba(166,146,255,0.2)]"
          >
            进入完整资产中心（Range 206 视频监看与版权管理）
            <ArrowUpRight className="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>
  );
}
