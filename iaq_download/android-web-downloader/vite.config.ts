import { defineConfig } from "vitest/config";

export default defineConfig({
  root: ".",
  publicDir: "public",
  server: {
    host: "127.0.0.1",
    port: 5173,
  },
  preview: {
    host: true,
    port: 4173,
    // Tailscale Serve forwards Host: hp-laptop.tail623b89.ts.net
    allowedHosts: [".ts.net", "localhost", "127.0.0.1"],
  },
  build: {
    outDir: "dist",
    sourcemap: true,
  },
  test: {
    environment: "node",
    include: ["tests/**/*.test.ts"],
  },
});
