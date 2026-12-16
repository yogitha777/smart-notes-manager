import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { resolveApiBaseUrl } from "./src/api/envConfig.js";

function strictProductionApiUrlPlugin(resolvedUrl) {
  return {
    name: "strict-production-api-url",
    buildStart() {
      resolveApiBaseUrl(resolvedUrl, true);
    },
  };
}

export default defineConfig(({ command, mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  const isProdBuild = command === "build" && mode === "production";
  const effectiveApiBaseUrl =
    process.env.VITE_API_BASE_URL ?? env.VITE_API_BASE_URL;

  return {
    plugins: [
      react(),
      tailwindcss(),
      ...(isProdBuild ? [strictProductionApiUrlPlugin(effectiveApiBaseUrl)] : []),
    ],
    server: {
      port: 5173,
    },
  };
});
