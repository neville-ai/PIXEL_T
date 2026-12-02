import { defineConfig, devices } from '@playwright/test';

/**
 * Stage 6 real-browser E2E.
 *
 * Both servers are local and all external services are mocked:
 *   - Flask backend: real routes + real Layer 1 validator, fake DB/storage,
 *     deterministic in-process Layer 2 fixture (tests/e2e/mock_backend.py)
 *   - Vite frontend: real React app with a fake Supabase origin intercepted
 *     by Playwright page.route in the spec
 */
export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  timeout: 90_000,
  expect: { timeout: 20_000 },
  reporter: [['list']],
  use: {
    baseURL: 'http://127.0.0.1:5183',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
  ],
  webServer: [
    {
      command: 'python tests/e2e/mock_backend.py',
      cwd: '..',
      url: 'http://127.0.0.1:5001/api/health',
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        PYTHONIOENCODING: 'utf-8',
        PYTHONPATH: 'Backend;.',
        CORS_ALLOWED_ORIGINS: 'http://127.0.0.1:5183,http://localhost:5183',
      },
    },
    {
      command: 'npm run dev -- --host 127.0.0.1 --port 5183 --strictPort',
      cwd: '.',
      url: 'http://127.0.0.1:5183',
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        VITE_API_BASE_URL: 'http://127.0.0.1:5001/api',
        VITE_SUPABASE_URL: 'https://e2e.supabase.co',
        VITE_SUPABASE_ANON_KEY: 'e2e-anon-key-not-a-secret',
      },
    },
  ],
});
