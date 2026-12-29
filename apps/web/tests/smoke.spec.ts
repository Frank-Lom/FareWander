import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

test('demo discovery, detail, budget, empty state and accessibility', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Find your next somewhere.' })).toBeVisible();
  await expect(page.locator('.trip-card').first()).toBeVisible();
  await expect(page.locator('.results-notice')).toContainText('synthetic demo data');
  await expect(page.locator('.price').first()).toHaveText('$59.60');
  await page.locator('.trip-card').first().getByText('View trip & price details').click();
  await expect(page.locator('.trip-card').first()).toContainText('No booking is available');
  const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
  expect(axe.violations).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole('heading', { name: 'Find your next somewhere.' })).toBeVisible();
  await expect(page.locator('.search-panel')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy();
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.getByLabel('Destination airport codes').fill('');
  await page.getByLabel('Destination airport codes').pressSequentially('LAS, DTW');
  await expect(page.getByLabel('Destination airport codes')).toHaveValue('LAS, DTW');
  await page.getByLabel('Party budget (USD)').fill('1');
  await page.getByRole('button', { name: 'Find a little adventure' }).click();
  await expect(page.getByRole('heading', { name: 'No fixture matches this time.' })).toBeVisible();
  await page.getByRole('button', { name: 'Reset to demo search' }).click();
  await expect(page.locator('.trip-card').first()).toBeVisible();
  expect(errors).toEqual([]);
});

test('normal browser search sends the configured same-origin request', async ({ page }) => {
  const searchOrigins: Promise<string>[] = [];
  page.on('request', request => {
    if (request.url().includes('/api/search') && request.method() === 'POST') {
      searchOrigins.push(request.allHeaders().then(headers => headers.origin || ''));
    }
  });
  await page.goto('/discover');
  await expect(page.locator('.trip-card').first()).toBeVisible();
  const origins = await Promise.all(searchOrigins);
  expect(origins.length).toBeGreaterThan(0);
  expect(origins.every(origin => origin === new URL(page.url()).origin)).toBeTruthy();
});

test('protected first-admin setup requires a new password before account login', async ({ page }) => {
  await page.route('**/api/admin/bootstrap/password', async route => {
    const headers = await route.request().allHeaders();
    expect(headers.authorization).toBe('Bearer one-time-owner-token');
    expect(JSON.parse(route.request().postData() || '{}').new_password).toBe('new-owner-password-291');
    await route.fulfill({ status: 200, contentType: 'application/json',
      body: JSON.stringify({ username: 'admin', must_change_password: false }) });
  });
  await page.goto('/admin/setup');
  await page.getByLabel('Protected setup token').fill('one-time-owner-token');
  await page.getByLabel('New password · at least 12 characters').fill('new-owner-password-291');
  await page.getByLabel('Confirm new password').fill('new-owner-password-291');
  await page.getByRole('button', { name: 'Change the initial password' }).click();
  await expect(page.getByRole('heading', { name: 'Password changed' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Go to account sign-in' })).toHaveAttribute('href', '/wishes');
});

test('account, saved dream trips and protected diagnostics', async ({ page }) => {
  await page.goto('/wishes');
  await page.getByRole('button', { name: 'Sign in / create account' }).click();
  await page.getByRole('button', { name: 'Create an account instead' }).click();
  await page.getByLabel('Username', { exact: true }).fill(`test_${Date.now()}`);
  await page.getByLabel('Password · at least 12 characters').fill('long-browser-test-password');
  await page.getByRole('button', { name: 'Create account', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Import a fare observation' })).toBeVisible();
  await page.getByLabel('User-obtained fare quote JSON').fill(JSON.stringify({
    record_kind: 'day_fare', provider: 'Frontier', origin: 'DFW', destination: 'LAS', date: '2027-01-15',
    standard_fare: '120.00', saver_fare: '19.00', party_size: 2, price_basis: 'per_person',
  }));
  await page.getByRole('button', { name: 'Save user-supplied quote' }).click();
  await expect(page.getByText('USER SUPPLIED · UNVERIFIED')).toBeVisible();
  await expect(page.locator('.wish-card').filter({ hasText: 'Claimed source: Frontier' })).toContainText('$19.00 per traveler');
  await page.getByRole('button', { name: 'Delete private observation' }).click();
  await expect(page.getByText('USER SUPPLIED · UNVERIFIED')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'New wish & alert preferences' })).toBeVisible();
  await page.getByLabel('Wish name', { exact: true }).fill('Desert daydream');
  await page.getByRole('button', { name: 'Save wish' }).click();
  await expect(page.getByRole('heading', { name: 'Desert daydream' })).toBeVisible();
  await page.getByRole('button', { name: 'Preview notification' }).click();
  await expect(page.getByRole('heading', { name: 'Notification preview · nothing sent' })).toBeVisible();
  await page.getByRole('link', { name: 'Open and edit search' }).click();
  await expect(page.getByRole('button', { name: 'Update dream trip' })).toBeVisible();
  await page.getByLabel('Dream trip name').fill('Desert weekend');
  await page.getByRole('button', { name: 'Update dream trip' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Dream trip updated.' })).toBeVisible();
  await page.getByRole('link', { name: 'Dream trips', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Desert weekend' })).toBeVisible();
  await page.getByRole('button', { name: 'Remove', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Desert weekend' })).toHaveCount(0);
  await page.getByRole('link', { name: 'Diagnostics', exact: true }).click();
  await page.getByLabel('Administrator token').fill('invalid');
  await page.getByRole('button', { name: 'View protected diagnostics' }).click();
  await expect(page.locator('.message[role=alert]')).toContainText('Administrator account required');
});

test('API failure exposes an actionable error', async ({ page }) => {
  await page.route('**/api/search', route => route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'Fixture provider unavailable; retry later' }) }));
  await page.goto('/discover');
  await expect(page.locator('.message[role=alert]')).toContainText('Fixture provider unavailable');
});

test('reverse search and paid return comparison', async ({ page }) => {
  await page.goto('/discover');
  await expect(page.locator('.trip-card').first()).toBeVisible();
  await page.getByRole('button', { name: 'Compare paid returns for this route' }).first().click();
  await expect(page.locator('.trip-card').first()).toContainText('Demo paid return');
  await page.getByRole('button', { name: 'Find flights arriving here' }).click();
  await expect(page.getByLabel('Destination airport codes')).toHaveValue('DFW');
  await expect(page.locator('.trip-card').first().locator('h3')).toContainText('DFW');
  await expect(page.locator('.trip-card').first()).not.toContainText('RETURN · UNAVAILABLE');
});

test('calendar compares fixture prices and preserves the flexible return horizon', async ({ page }) => {
  await page.goto('/discover');
  const calendar = page.getByRole('region', { name: 'Compare departure dates' });
  await expect(calendar.locator('button').first()).toContainText('demo GoWild');
  await expect(calendar.locator('button').first()).toContainText('Paid');
  const day = calendar.locator('.calendar-day').first();
  await day.click();
  await expect(day).toHaveAttribute('aria-pressed', 'true');
  await expect(page.locator('.trip-card').first()).toBeVisible();
  await calendar.getByRole('button', { name: 'Show all dates' }).click();
  await expect(day).toHaveAttribute('aria-pressed', 'false');
});
