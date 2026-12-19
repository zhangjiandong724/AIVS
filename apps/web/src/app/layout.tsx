import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AIVS 2.0 · AI 视频创意与工业制片中心",
  description: "单人超级制片公司操作系统：资产圣经锁定、音画对齐、动态预演与商业交付闭环。",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN" className="dark">
      <body>{children}</body>
    </html>
  );
}
