/// <reference types="vitest/config" />
import { colors } from "./src/tokens.ts";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { VitePWA } from "vite-plugin-pwa";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { graphqlMockServer } from "./src/mock-server/graphqlMockPlugin.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    graphqlMockServer(),
    VitePWA({
      registerType: "prompt",
      manifest: {
        name: "Executive Dashboard",
        short_name: "Dashboard",
        description: "Executive supply chain dashboard",
        start_url: "/",
        id: "/",
        display: "standalone",
        background_color: colors.bg,
        theme_color: colors.primary,
        icons: [
          {
            src: "/pwa-192x192.png",
            sizes: "192x192",
            type: "image/png",
          },
          {
            src: "/pwa-512x512.png",
            sizes: "512x512",
            type: "image/png",
          },
          {
            src: "/maskable-icon-512x512.png",
            sizes: "512x512",
            type: "image/png",
            purpose: "maskable",
          },
        ],

        screenshots: [
          {
            src: "/pwa-screenshot-wide.png",
            sizes: "702x427",
            type: "image/png",
            form_factor: "wide",
            label: "Executive Dashboard desktop view",
          },
          {
            src: "/pwa-screenshot-mobile.png",
            sizes: "405x801",
            type: "image/png",
            label: "Executive Dashboard mobile view",
          },
        ],
      },
      workbox: {
        globPatterns: ["**/*.{js,css,html,ico,png,svg,woff2,tff}"],
        runtimeCaching: [
          {
            urlPattern: ({ url }) =>
              url.pathname.startsWith("/api/v1/analytics") ||
              url.pathname.startsWith("/api/v1/inventory") ||
              url.pathname.startsWith("/api/v1/suppliers"),
            handler: "NetworkFirst",
            options: {
              cacheName: "dashboard-api-cache",
              expiration: {
                maxEntries: 100,
                maxAgeSeconds: 60 * 60 * 24,
              },
              cacheableResponse: {
                statuses: [200],
              },
              plugins: [
                {
                  cacheKeyWillBeUsed: async ({ request }) => request.url,
                },
              ],
            },
          },
        ],
      },
    }),
  ],

  test: {
    globals: true,
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
    testTimeout: 15000,
    exclude: ["**/e2e/**", "**/node_modules/**"],
    env: {
      VITE_USE_MOCK_AUTH: "true",
    },
  },

  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
    dedupe: ["react", "react-dom"],
  },

  optimizeDeps: {
    include: [
      "react",
      "react-dom",
      "react-router-dom",
      "@apollo/client",
      "graphql",
      "lucide-react",
      "recharts",
      "date-fns",
      "@mui/material",
      "@emotion/react",
      "@emotion/styled",
      "react-window",
      "react-day-picker",
    ],
  },

  server: {
    proxy: {
      "/api/v1/auth": {
        target: "http://localhost:8005",
        changeOrigin: true,
      },
      "/api/v1/analytics": {
      target: "http://localhost:8000",
      changeOrigin: true,
      },
      "/api/v1/inventory": {
      target: "http://localhost:8000",
      changeOrigin: true,
      },
      "/api/v1/suppliers": {
      target: "http://localhost:8000",
      changeOrigin: true,
      },
    },
  },
});