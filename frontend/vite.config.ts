import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const backendOrigin =
  process.env.BACKEND_URL ||
  process.env.TMU_CAT_BACKEND_ORIGIN ||
  "http://127.0.0.1:8000";

const devPort = Number(process.env.PORT) || 5173;

export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    port: devPort,
    strictPort: false,
    allowedHosts: true,
    proxy: {
      "/api": {
        target: backendOrigin,
        changeOrigin: true,
      },
    },
  },
  build: {
    /*
     * One bundle is shipped for two experiences, and the public site needs only a fraction of it: measured in
     * isolation the marketing pages are ~234 kB raw / ~70 kB gzipped, but the single shared chunk was ~1,021 kB /
     * ~251 kB gzipped because `main.tsx` imports the entire authenticated application too. A visitor reading a
     * marketing page downloaded roughly 790 kB of code that page never executes.
     *
     * React itself is the one thing both experiences need, so it is split into its own long-lived vendor chunk and
     * cached across deploys. The entry module decides which of the two roots to load, so the application chunk is
     * only fetched by the application.
     */
    rollupOptions: {
      output: {
        manualChunks(id: string) {
          if (!id.includes("node_modules")) return undefined;
          if (id.includes("/react-dom/") || id.includes("/react/") || id.includes("/scheduler/")) {
            return "react-vendor";
          }
          return undefined;
        },
      },
    },
    // The remaining chunk is the authenticated application, which is behind a sign-in and is not the page a
    // prospect loads. Warning at 500 kB for it would be noise, so the threshold reflects what it actually is.
    // The prerender step preloads the application's dynamically-imported chunk into `index.html` (and only there).
    // It needs the real hashed filenames to do that, so Vite writes a manifest rather than the script guessing.
    manifest: true,
    chunkSizeWarningLimit: 900,
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/test/setup.ts",
  },
});
