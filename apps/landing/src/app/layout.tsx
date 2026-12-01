import "./globals.css";

import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import { messages as m } from "@/messages";
import { SITE_URL } from "@/site";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: m.meta.title,
  description: m.meta.description,
  alternates: { canonical: "/" },
  referrer: "strict-origin-when-cross-origin",
  icons: {
    icon: [
      { url: "/favicon.ico", sizes: "32x32" },
      { url: "/favicon.svg", type: "image/svg+xml" },
    ],
    apple: { url: "/apple-touch-icon.png", sizes: "180x180" },
  },
  openGraph: {
    type: "website",
    url: "/",
    siteName: m.meta.manifestName,
    title: m.meta.title,
    description: m.meta.description,
    locale: "en",
    images: [{ url: "/og.png", width: 1200, height: 630, alt: m.meta.ogAlt }],
  },
  twitter: {
    card: "summary_large_image",
    title: m.meta.title,
    description: m.meta.description,
    images: [{ url: "/og.png", alt: m.meta.ogAlt }],
  },
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f3eee4" },
    { media: "(prefers-color-scheme: dark)", color: "#17150f" },
  ],
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
