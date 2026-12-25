import type { Metadata, Viewport } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";
import "./wireframe-theme.css";
import "./phone.css";
import "./image-look.css";
import "./image-match.css";
import "./nav-center.css";
import "./search-card.css";
import "./map-row-stacked.css";
import "./polish.css";
import { THEME_BOOT_SCRIPT } from "@/components/theme-switch";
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

// Phones: real device width, notch-safe (viewport-fit=cover pairs with the safe-area padding in phone.css).
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" data-theme="terra" suppressHydrationWarning>
      <body className={`${geistSans.variable} ${geistMono.variable} antialiased`}>
        {/* First thing in <body>, so it still runs before anything paints. Inside <head> it broke
            hydration in the production build (the server adds its own head tags next to it). */}
        <script dangerouslySetInnerHTML={{ __html: THEME_BOOT_SCRIPT }} />
        <AuthProvider>
          <AppFrame>{children}</AppFrame>
        </AuthProvider>
      </body>
    </html>
  );
}
