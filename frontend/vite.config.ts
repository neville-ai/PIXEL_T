import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import path from 'path';

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    port: 5173,
    host: true,
  },
  test: {
    environment: 'jsdom',
    // Playwright specs live in Frontend/e2e and are run by `npm run test:e2e`
    // against a real browser, not by Vitest/jsdom.
    include: ['src/**/*.{test,spec}.{ts,tsx}'],
  },
});
