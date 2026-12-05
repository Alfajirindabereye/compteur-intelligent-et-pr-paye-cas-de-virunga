import { jsxLocPlugin } from "@builder.io/vite-plugin-jsx-loc";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import path from "node:path";
import { readFileSync } from "node:fs";
import { defineConfig } from "vite";

export default defineConfig(({ command }) => ({
  // jsxLoc (attributs data-loc = chemin des fichiers source) : développement seulement,
  // pour ne pas exposer l'arborescence du code dans le HTML de production.
  // Numéro de version affiché dans l'interface : celui de package.json (source unique).
  define: { __APP_VERSION__: JSON.stringify(process.env.npm_package_version ?? JSON.parse(readFileSync(path.resolve(import.meta.dirname, "package.json"), "utf8")).version) },
  plugins: [react(), tailwindcss(), ...(command === "serve" ? [jsxLocPlugin()] : [])],
  resolve: {
    alias: {
      "@": path.resolve(import.meta.dirname, "client", "src"),
      "@shared": path.resolve(import.meta.dirname, "shared"),
      "@assets": path.resolve(import.meta.dirname, "attached_assets"),
    },
  },
  envDir: path.resolve(import.meta.dirname),
  root: path.resolve(import.meta.dirname, "client"),
  publicDir: path.resolve(import.meta.dirname, "client", "public"),
  build: {
    outDir: path.resolve(import.meta.dirname, "dist/public"),
    emptyOutDir: true,
  },
  server: {
    host: true,
    // En mode « npm run dev », l'interface est servie par Vite (port 3000) :
    // les appels /api et le WebSocket temps réel sont relayés vers Django,
    // qui reste la seule source de données (aucune duplication côté Node).
    proxy: {
      "/api": {
        target: process.env.VIRUNGA_API_TARGET || "http://127.0.0.1:8000",
        changeOrigin: true,
      },
      "/ws": {
        target: process.env.VIRUNGA_API_TARGET || "http://127.0.0.1:8000",
        ws: true,
        changeOrigin: true,
      },
    },
    allowedHosts: ["localhost", "127.0.0.1"],
    fs: {
      strict: true,
      deny: ["**/.*"],
    },
  },
}));
