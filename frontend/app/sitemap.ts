import type { MetadataRoute } from "next";

export default function sitemap(): MetadataRoute.Sitemap {
  const base = process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000";
  const now = new Date();
  return [
    { url: `${base}/`, lastModified: now },
    { url: `${base}/impact`, lastModified: now },
    { url: `${base}/digest`, lastModified: now },
    { url: `${base}/flows`, lastModified: now },
    { url: `${base}/about`, lastModified: now },
  ];
}
