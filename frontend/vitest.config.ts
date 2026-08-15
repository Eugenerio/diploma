import path from "node:path";
import { defineConfig } from "vitest/config";

// Component tests only — no dev server, no network. `@vitejs/plugin-react` is
// deliberately not used: it conflicts with this Next.js version's peer range,
// and esbuild's automatic JSX runtime is all these tests need.
export default defineConfig({
  esbuild: { jsx: "automatic" },
  resolve: {
    alias: { "@": path.resolve(import.meta.dirname, "src") },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./vitest.setup.ts"],
    include: ["src/**/*.test.ts", "src/**/*.test.tsx"],
  },
});
