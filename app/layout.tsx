import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";
import { SatQueryProvider } from "@/components/satquery-provider";
import ModuleShell from "@/components/module-shell";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  metadataBase: new URL("https://satquery-ai.namanmahaveer5.chatgpt.site"),
  title: "SatQuery AI — Remote Sensing Mission Control",
  description:
    "Ask grounded questions about Sentinel-2 imagery with an agentic geospatial analysis workflow.",
  openGraph: {
    title: "SatQuery AI",
    description: "Evidence-first remote sensing intelligence",
    images: ["/og.png"],
  },
  twitter: {
    card: "summary_large_image",
    title: "SatQuery AI",
    description: "Evidence-first remote sensing intelligence",
    images: ["/og.png"],
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className={`${geistSans.variable} ${geistMono.variable} antialiased`}>
        <SatQueryProvider>
          <ModuleShell>{children}</ModuleShell>
        </SatQueryProvider>
      </body>
    </html>
  );
}
