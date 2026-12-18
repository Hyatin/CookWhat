import type { MetadataRoute } from "next";

const BASE = "https://hyatin.com";

export default function sitemap(): MetadataRoute.Sitemap {
  const lastModified = new Date();
  const paths = [
    "/",
    "/about",
    "/cv",
    "/projects",
    "/projects/cookwhat",
    "/cookwhat",
    "/demos",
    "/downloads",
    "/journal",
    "/contact",
  ];
  return paths.map((path) => ({ url: BASE + path, lastModified }));
}
