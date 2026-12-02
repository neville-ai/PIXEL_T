import { expect, test, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

/**
 * Stage 6 — REAL browser E2E (Chromium via Playwright).
 *
 * This is not jsdom and not a Flask test client: a real browser loads the real
 * Vite/React app, performs real file input, real fetch() calls and real DOM
 * updates. Only external systems are mocked:
 *   - Supabase auth/profile HTTP endpoints (page.route)
 *   - Gemini Layer 2 (in-process fixture in tests/e2e/mock_backend.py)
 *   - DB / storage / pipeline (fakes in the same mock backend)
 */
const DATA = 'C:\\Users\\nevil\\OneDrive\\Dokumen';
const FIXTURES = {
  nbi: path.join(DATA, 'positive', 'in_vivo_blur', 'calib', 'images (19).jpg'),
  grayscale: path.join(DATA, 'positive', 'in_vivo_blur', 'calib', 'images (22).jpg'),
  cecum: path.join(DATA, 'negative', 'endoskopi_non_kolon', 'holdout', 'normal_cecum_000001.jpg'),
  ileum: path.join(DATA, 'negative', 'endoskopi_non_kolon', 'calib', 'normal_ileum_000001.jpg'),
  document: path.join(DATA, 'negative', 'dokumen_screenshot', 'calib', 'Screenshot 2026-11-03 072335.png'),
  food: path.join(DATA, 'negative', 'makanan', 'calib', 'images (32).jpg'),
  organicRed: path.join(DATA, 'negative', 'merah_organik', 'calib', 'images (40).jpg'),
};

const user = {
  id: 'e2e-user-a',
  aud: 'authenticated',
  role: 'authenticated',
  email: 'e2e@pixel-t.test',
  app_metadata: { provider: 'email', role: 'doctor' },
  user_metadata: {},
  identities: [],
  created_at: new Date().toISOString(),
};

const session = {
  access_token: 'e2e-token',
  refresh_token: 'e2e-refresh-token',
  token_type: 'bearer',
  expires_in: 3600,
  expires_at: Math.floor(Date.now() / 1000) + 3600,
  user,
};

async function mockSupabase(page: Page) {
  await page.addInitScript(() => {
    sessionStorage.setItem('pixel-t-intro-played-v1', '1');
    sessionStorage.setItem('pixel-t-startup-reset-v1', '1');
  });
  await page.route('https://e2e.supabase.co/**', async (route) => {
    const url = route.request().url();
    if (url.includes('/auth/v1/token')) {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(session) });
      return;
    }
    if (url.includes('/rest/v1/doctor_profiles')) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ role: 'doctor', account_status: 'approved' }),
      });
      return;
    }
    if (url.includes('/auth/v1/user')) {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(user) });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: '{}' });
  });
}

async function openAnalysis(page: Page) {
  await mockSupabase(page);
  await page.goto('/login');
  await page.getByLabel('Email address').fill('e2e@pixel-t.test');
  await page.locator('#password').fill('e2e-password');
  await page.getByRole('button', { name: 'Sign In' }).click();
  // Wait for the authenticated redirect before navigating away. Without this,
  // a slow profile lookup can leave the SPA on /login when the next goto fires.
  await expect(page).toHaveURL(/\/dashboard(?:\?|$)/, { timeout: 20_000 });
  await page.goto('/analysis/new');
  await expect(page.getByTestId('drop-zone')).toBeVisible();
}

async function uploadAndSubmit(
  page: Page,
  fixture: keyof typeof FIXTURES,
  filename: string,
  mimeType = 'image/jpeg',
  scenario = 'ok',
) {
  await openAnalysis(page);
  // E2E-only control endpoint on the mock backend; production has no such route.
  const response = await page.request.post('http://127.0.0.1:5001/api/e2e/scenario', {
    data: { scenario },
  });
  expect(response.ok()).toBeTruthy();
  const buffer = fs.readFileSync(FIXTURES[fixture]);
  await page.getByLabel('Select endoscopy image file').setInputFiles({
    name: filename,
    mimeType,
    buffer,
  });
  await expect(page.getByRole('button', { name: 'Start analysis' })).toBeEnabled();
  await page.getByRole('button', { name: 'Start analysis' }).click();
}

async function expectAccepted(page: Page) {
  await expect(page.getByTestId('analysis-progress')).toBeVisible();
  await expect(page.locator('[role="alert"]')).toHaveCount(0);
}

async function expectRejected(page: Page) {
  const alert = page.locator('[role="alert"]').first();
  await expect(alert).toBeVisible();
  await expect(alert).toContainText('kolonoskopi', { ignoreCase: true });
  await expect(page.getByTestId('analysis-progress')).toHaveCount(0);
  await expect(page.getByText(/validation failed/i)).toBeVisible();
  await expect(page.getByText(/image file ready for inference/i)).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Start analysis' })).toBeDisabled();
}

async function expectUncertain(page: Page) {
  const alert = page.locator('[role="alert"]').first();
  await expect(alert).toBeVisible();
  await expect(alert).toContainText(/belum dapat diselesaikan|verifikasi|pencahayaan/i);
  await expect(page.getByTestId('analysis-progress')).toHaveCount(0);
  await expect(page.getByText(/validation could not be completed/i)).toBeVisible();
  await expect(page.getByText(/image file ready for inference/i)).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Start analysis' })).toBeDisabled();
}

test('01 valid colonoscopy (NBI) accepted through both layers', async ({ page }) => {
  await uploadAndSubmit(page, 'nbi', 's6_ok_nbi.jpg');
  await expectAccepted(page);
});

test('02 structural grayscale colonoscopy accepted', async ({ page }) => {
  await uploadAndSubmit(page, 'grayscale', 's6_grayscale.jpg');
  await expectAccepted(page);
});

test('03 cecum uncertain at Layer 1 is rescued by confident Layer 2 PASS', async ({ page }) => {
  await uploadAndSubmit(page, 'cecum', 's6_cecum.jpg', 'image/jpeg', 'cecum');
  await expectAccepted(page);
});

test('04 terminal ileum rejected by Layer 2 anatomy check', async ({ page }) => {
  await uploadAndSubmit(page, 'ileum', 's6_ileum.jpg', 'image/jpeg', 'ileum');
  await expectRejected(page);
});

test('05 stomach endoscopy rejected by Layer 2 anatomy check', async ({ page }) => {
  await uploadAndSubmit(page, 'cecum', 's6_otherendo.jpg', 'image/jpeg', 'otherendo');
  await expectRejected(page);
});

test('06 document screenshot hard-rejected by new Layer 1 glint rule', async ({ page }) => {
  await uploadAndSubmit(page, 'document', 's6_document.png', 'image/png');
  await expectRejected(page);
});

test('07 food photo hard-rejected by early flat-surface guard', async ({ page }) => {
  await uploadAndSubmit(page, 'food', 's6_food.jpg');
  await expectRejected(page);
});

test('08 organic red surface hard-rejected by early flat-surface guard', async ({ page }) => {
  await uploadAndSubmit(page, 'organicRed', 's6_organic_red.jpg');
  await expectRejected(page);
});

test('09 low-confidence Layer 2 PASS on Layer 1 UNCERTAIN is UNCERTAIN, never REJECT', async ({ page }) => {
  await uploadAndSubmit(page, 'cecum', 's6_lowconf.jpg', 'image/jpeg', 'lowconf');
  await expectUncertain(page);
});

test('10 Layer 1 ACCEPT skips Layer 2 even when Gemini would reject', async ({ page }) => {
  // Scenario `reject` would make Layer 2 return REJECT if it were called.
  // A Layer 1 ACCEPT image must still be accepted without calling Gemini.
  await uploadAndSubmit(page, 'nbi', 's6_gemini_reject.jpg', 'image/jpeg', 'reject');
  await expectAccepted(page);
});

test('11 Layer 2 REJECT on a Layer 1 UNCERTAIN is final REJECT', async ({ page }) => {
  await uploadAndSubmit(page, 'cecum', 's6_gemini_reject.jpg', 'image/jpeg', 'reject');
  await expectRejected(page);
});

test('12 Layer 2 UNCERTAIN fails closed as UNCERTAIN', async ({ page }) => {
  await uploadAndSubmit(page, 'cecum', 's6_gemini_uncertain.jpg', 'image/jpeg', 'uncertain');
  await expectUncertain(page);
});

test('13 Layer 2 timeout fails closed as UNCERTAIN, not image error', async ({ page }) => {
  await uploadAndSubmit(page, 'cecum', 's6_llm_error.jpg', 'image/jpeg', 'llm_error');
  await expectUncertain(page);
});

test('14 malformed Layer 2 JSON fails closed as UNCERTAIN', async ({ page }) => {
  await uploadAndSubmit(page, 'cecum', 's6_invalid_json.jpg', 'image/jpeg', 'invalid_json');
  await expectUncertain(page);
});

test('14b inconsistent Layer 2 response fails closed as UNCERTAIN', async ({ page }) => {
  await uploadAndSubmit(page, 'cecum', 's6_inconsistent.jpg', 'image/jpeg', 'inconsistent');
  await expectUncertain(page);
});

test('15 missing file cannot start analysis', async ({ page }) => {
  await openAnalysis(page);
  await expect(page.getByRole('button', { name: 'Start analysis' })).toBeDisabled();
});

test('15b selected file is not claimed ready before backend ACCEPT', async ({ page }) => {
  await openAnalysis(page);
  const buffer = fs.readFileSync(FIXTURES.nbi);
  await page.getByLabel('Select endoscopy image file').setInputFiles({
    name: 's6_selected_not_ready.jpg',
    mimeType: 'image/jpeg',
    buffer,
  });
  await expect(page.getByText(/validation is required before analysis/i)).toBeVisible();
  await expect(page.getByText(/image file ready for inference/i)).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Start analysis' })).toBeEnabled();
});

test('16 corrupted image is rejected before any backend call', async ({ page }) => {
  await openAnalysis(page);
  await page.getByLabel('Select endoscopy image file').setInputFiles({
    name: 's6_corrupt.png',
    mimeType: 'image/png',
    buffer: Buffer.from('not a real png'),
  });
  await expect(page.locator('[role="alert"]').first()).toContainText(/cannot be read|tidak dapat dibaca/i);
  await expect(page.getByRole('button', { name: 'Start analysis' })).toBeDisabled();
});

test('17 extension/MIME mismatch is rejected client-side', async ({ page }) => {
  await openAnalysis(page);
  const buffer = fs.readFileSync(FIXTURES.nbi);
  await page.getByLabel('Select endoscopy image file').setInputFiles({
    name: 's6_mismatch.png',
    mimeType: 'image/jpeg',
    buffer,
  });
  await expect(page.locator('[role="alert"]').first()).toContainText(/do not match|tidak sesuai/i);
  await expect(page.getByRole('button', { name: 'Start analysis' })).toBeDisabled();
});

test('18 oversized file is rejected before upload', async ({ page }) => {
  await openAnalysis(page);
  await page.getByLabel('Select endoscopy image file').setInputFiles({
    name: 's6_huge.png',
    mimeType: 'image/png',
    buffer: Buffer.alloc(10 * 1024 * 1024 + 1, 7),
  });
  await expect(page.locator('[role="alert"]').first()).toContainText(/10 MB/i);
  await expect(page.getByRole('button', { name: 'Start analysis' })).toBeDisabled();
});
