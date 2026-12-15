import path from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "vite";
import react from "@vitejs/plugin-react";

const webuiRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const outDir = path.resolve(webuiRoot, "../src/getinfo/workbench/demo_webui");

await build({
  configFile: false,
  root: webuiRoot,
  plugins: [react()],
  build: {
    outDir,
    emptyOutDir: true,
    rollupOptions: {
      input: path.resolve(webuiRoot, "reading-stream.html"),
    },
  },
});
