import { defineConfig } from 'vite';

// GitHub Pages serves the site at /room-planner/
export default defineConfig({
  base: process.env.GITHUB_ACTIONS ? '/room-planner/' : '/',
  define: {
    // shown in header so a deploy can be verified on the tablet
    __APP_VERSION__: JSON.stringify(
      (process.env.GITHUB_SHA ?? 'local').slice(0, 7),
    ),
  },
  server: { fs: { allow: ['..'] } }, // data/derived/*.json lives outside web/
  build: { target: 'es2020', chunkSizeWarningLimit: 1000 },
});
