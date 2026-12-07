import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

const root = path.dirname(fileURLToPath(import.meta.url));
const webSrc = path.resolve(root, "../android-web-downloader/src");

export default defineConfig({
  root,
  base: "./",
  resolve: {
    alias: {
      "@iaq": webSrc,
    },
  },
  server: {
    fs: {
      allow: [root, webSrc, path.resolve(root, "../android-web-downloader")],
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    sourcemap: true,
  },
});
