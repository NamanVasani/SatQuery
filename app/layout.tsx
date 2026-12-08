import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";
import { AuthProvider } from "@/components/auth-provider";
import AppFrame from "@/components/app-frame";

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
    "Ask questions about satellite images of any place and get answers with pictures and graphs.",
  openGraph: {
    title: "SatQuery AI",
    description: "Answers about any place on Earth from satellite images",
    images: ["/og.png"],
  },
  twitter: {
    card: "summary_large_image",
    title: "SatQuery AI",
    description: "Answers about any place on Earth from satellite images",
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
        <AuthProvider>
          <AppFrame>{children}</AppFrame>
        </AuthProvider>
      </body>
    </html>
  );
}
