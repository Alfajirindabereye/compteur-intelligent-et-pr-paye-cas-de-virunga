import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import { readFileSync } from "node:fs";
import path from "path";

const templateRoot = path.resolve(import.meta.dirname);

export default defineConfig({
  root: templateRoot,
  // Même transformation JSX que la construction de production (runtime
  // automatique) : sans ce greffon, un composant sans « import React »
  // échoue sous Vitest alors qu'il se construit correctement.
  plugins: [react()],
  define: { __APP_VERSION__: JSON.stringify(JSON.parse(readFileSync(path.resolve(templateRoot, "package.json"), "utf8")).version) },
  resolve: {
    alias: {
      "@": path.resolve(templateRoot, "client", "src"),
      "@shared": path.resolve(templateRoot, "shared"),
      "@assets": path.resolve(templateRoot, "attached_assets"),
    },
  },
  test: {
    environment: "node",
    // Le premier rendu jsdom de la page d'accueil dépasse 5 s sur une machine modeste.
    testTimeout: 20000,
    include: ["server/**/*.test.ts", "server/**/*.spec.ts", "client/**/*.test.ts", "client/**/*.spec.ts", "client/**/*.test.tsx", "client/**/*.spec.tsx"],
    environmentMatchGlobs: [["client/**/*.test.{ts,tsx}", "jsdom"]],
    server: {
      deps: {
        inline: ["streamdown"],
      },
    },
  },
});
