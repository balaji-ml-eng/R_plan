import { rmSync } from "node:fs";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [
    react(),
    // Old scripts and styles are removed here. The rest of dist is written over, not deleted:
    // the running server holds intro.mp4 while someone watches it, and Windows will not delete it then.
    { name: "clear-assets", apply: "build", buildStart: () => rmSync("dist/assets", { recursive: true, force: true }) },
  ],
  build: { emptyOutDir: false },
  server: { proxy: { "/api": "http://127.0.0.1:8600" } },
});
