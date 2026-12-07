import { readFileSync } from "node:fs";
import { defineConfig } from "vite";
import type { Plugin } from "vite";
import react from "@vitejs/plugin-react";

// The bundled font subset is OFL-licensed; the licence travels next to the hashed font files.
const fontLicence: Plugin = {
  name: "font-licence",
  generateBundle() {
    this.emitFile({ type: "asset", fileName: "assets/OFL.txt", source: readFileSync("src/fonts/OFL.txt", "utf8") });
  },
};

export default defineConfig({
  plugins: [react(), fontLicence],
  build: {
    rollupOptions: {
      output: {
        /** Two libraries dominate the bundle and change only when they are upgraded, so they ride in their own files:
         * a deploy that touches app code leaves them in the browser cache. Plain chunks, not React.lazy, because a
         * late KaTeX would show `$…$` source for a moment and the teacher reads that as a defect. */
        manualChunks: (id: string) => {
          if (id.includes("/node_modules/katex/")) return "katex";
          if (/\/node_modules\/(react|react-dom|scheduler)\//.test(id)) return "react";
          return undefined;
        },
      },
    },
  },
  server: {
    port: 1420,
    strictPort: true,
    host: "127.0.0.1",
    proxy: {
      "/api": {
        target: process.env.FORTEACHERS_API_URL ?? "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
});
