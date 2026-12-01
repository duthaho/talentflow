import type { MetadataRoute } from "next";

import { messages as m } from "@/messages";

export const dynamic = "force-static";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: m.meta.title,
    short_name: m.meta.manifestName,
    description: m.meta.description,
    start_url: "/",
    display: "browser",
    background_color: "#f3eee4",
    theme_color: "#a3290f",
    icons: [
      { src: "/favicon.svg", type: "image/svg+xml", sizes: "any" },
      { src: "/icon-192.png", type: "image/png", sizes: "192x192" },
      { src: "/icon-512.png", type: "image/png", sizes: "512x512" },
    ],
  };
}
