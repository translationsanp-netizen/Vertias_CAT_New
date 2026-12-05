import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

const backendOrigin =
  process.env.BACKEND_URL ||
  process.env.TMU_CAT_BACKEND_ORIGIN ||
  "http://127.0.0.1:8000";

const devPort = Number(process.env.PORT) || 5173;

/**
 * Declare the application's lazily-imported chunk in `index.html`, the application's own document.
 *
 * Why this is needed: `main.tsx` imports `./App` dynamically so that a public page never downloads the application
 * (~785 kB). The cost is that a signed-in visitor's browser cannot start fetching that chunk until it has parsed the
 * entry module - a second round trip on every workspace load. A `modulepreload` link gives the fetch back without
 * reintroducing the cost, because it is written into `index.html` only: the prerendered public documents
 * (`home.html`, every route page, `404.html`) derive from that shell but never receive the link.
 *
 * Why it lives here rather than in `scripts/prerender-public.mjs`: this has to hold for *any* production build of the
 * application. The Phase 24 browser suite builds the bundle with a bare `vite build` on purpose, so that it tests the
 * artefact a deployment ships rather than the output of a custom script. A step that only ran after `npm run build`
 * left that build without the link, and the suite's own guard - it fetches `index.html` and mutates the chunk holding
 * the API client - had nothing to mutate. CI caught it; the fix belongs in the build.
 *
 * The chunk is found in the finished bundle rather than guessed from a glob, so the hashed name is always the one
 * just written. If no dynamic entry for the application exists, the plugin says nothing and does nothing: silence is
 * correct there, because it would mean the split itself was undone, and that is what the vitest guard is for.
 */
function preloadApplicationChunk(): Plugin {
  let base = "/";

  return {
    name: "tmu-preload-application-chunk",
    apply: "build",
    // Vite's own HTML plugin emits `index.html` late in the bundle, so this has to run after it to see the document.
    enforce: "post",
    configResolved(config) {
      base = config.base.endsWith("/") ? config.base : `${config.base}/`;
    },
    generateBundle(_options, bundle) {
      const applicationChunk = Object.values(bundle).find(
        (item) =>
          item.type === "chunk" &&
          item.isDynamicEntry === true &&
          (item.facadeModuleId ?? "").replace(/\\/g, "/").endsWith("/src/App.tsx")
      );
      // Rollup keys an HTML entry by its path relative to the project root, not by the bare filename.
      const document = Object.entries(bundle).find(
        ([key, item]) => item.type === "asset" && key.endsWith("index.html")
      )?.[1];
      if (!applicationChunk || !document || document.type !== "asset") return;
      if (typeof document.source !== "string" || document.source.includes(applicationChunk.fileName)) return;

      document.source = document.source.replace(
        "</head>",
        `    <link rel="modulepreload" crossorigin href="${base}${applicationChunk.fileName}" ` +
          `${APPLICATION_PRELOAD_MARKER_ATTRIBUTE}>\n  </head>`
      );
    },
  };
}

/**
 * Marks the `<link rel="modulepreload">` that declares the application chunk.
 *
 * The prerender step strips this exact attribute - not a pattern matched on a filename - so a public document can
 * never accidentally carry a preload for the application. It is removed before the attribute can be sent to a
 * browser, so it is not part of the shipped format.
 */
const APPLICATION_PRELOAD_MARKER_ATTRIBUTE = 'data-application-preload=""';

export default defineConfig({
  plugins: [react(), preloadApplicationChunk()],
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
        /*
         * Fonts are emitted under a stable name instead of a content hash.
         *
         * Hashed names are the right default for JS and CSS, which change every deploy. Webloads do not: these five
         * files change when the type system changes, which is rare. A stable name lets the prerendered documents
         * declare `<link rel="preload">` for the two faces used above the fold, which removes a round trip on the
         * first paint of every marketing page. The documents are prerendered before the font is ever requested, so
         * the head cannot be written from the finished bundle the way the script preload is.
         */
        assetFileNames: (asset) =>
          asset.names?.some((name) => name.endsWith(".woff2"))
            ? "assets/fonts/[name][extname]"
            : "assets/[name]-[hash][extname]",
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
    chunkSizeWarningLimit: 900,
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/test/setup.ts",
  },
});
