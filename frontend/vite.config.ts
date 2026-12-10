/**
 * Vite configuration.
 *
 * Development: the Vite server (http://localhost:5173) proxies /api to the
 * Django dev server so the browser sees a single origin (session cookie +
 * CSRF work without CORS).
 *
 * Production: assets are emitted with the /static/ base so Django
 * (WhiteNoise) serves them, and Django renders dist/index.html for every
 * client-side route — again a single origin.
 */
import { fileURLToPath, URL } from 'node:url';
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const API_TARGET = process.env.PAPERLINE_API ?? 'http://127.0.0.1:8011';

export default defineConfig(({ command }) => ({
  base: command === 'build' ? process.env.VITE_BASE || '/static/' : '/',
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': { target: API_TARGET, changeOrigin: false },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    chunkSizeWarningLimit: 1500,
  },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.ts', 'src/**/*.test.tsx'],
  },
}));
