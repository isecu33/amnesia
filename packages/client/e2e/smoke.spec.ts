import { expect, test } from '@playwright/test';

/**
 * Smoke de WP-16: crear sala, 2 pestañas, jugar turnos scriptados y aserciones
 * sobre la vista. Corre contra staging (E2E_BASE_URL) o contra `pnpm dev`.
 */
test('dos pestañas crean sala, entran por código y llegan a la mesa', async ({ browser }) => {
  const host = await browser.newPage();
  const guest = await browser.newPage();

  await host.goto('/');
  await host.getByRole('button', { name: /^(Jugar|Play)\b/ }).click();
  await host.getByRole('textbox').first().fill('Ana');
  await host.getByRole('button', { name: /Crear sala|Create room/ }).click();

  const code = await host.locator('code.code').innerText();
  expect(code).toHaveLength(5);

  await guest.goto('/');
  await guest.getByRole('button', { name: /^(Unirse|Join)\b/ }).click();
  const guestInputs = guest.getByRole('textbox');
  await guestInputs.nth(0).fill('Bea');
  await guestInputs.nth(1).fill(code);
  await guest.getByRole('button', { name: /^(Unirse|Join)$/ }).click();

  // Los asientos libres también son tarjetas (rejilla fija): se cuentan solo los ocupados.
  await expect(host.locator('.seats li.seat-card:not(.open)')).toHaveCount(2, { timeout: 15_000 });

  // El anfitrión añade un bot, acorta el vislumbre y arranca.
  await host.getByRole('button', { name: /bot listo|smart bot/ }).click();
  await host.getByRole('button', { name: /Empezar partida|Start game/ }).click();

  // Ambos acaban en la mesa 3D con su canvas.
  await expect(host.locator('.table3d canvas[data-engine]')).toBeVisible({ timeout: 20_000 });
  await expect(guest.locator('.table3d canvas[data-engine]')).toBeVisible({ timeout: 20_000 });

  // HUD diegética (#8): el estado vive en la mesa 3D, no hay capa 2D de partida.
  for (const gone of ['.scoreboard', '.status-panel', '.action-list', '.slot-bar', '.turn-timer']) {
    await expect(host.locator(gone)).toHaveCount(0);
  }
  // El registro solo aparece mientras se mantiene L.
  await expect(host.locator('.log-scroll')).toHaveCount(0);
  await host.keyboard.down('l');
  await expect(host.locator('.log-scroll')).toBeVisible();
  await expect(host.locator('.log-scroll .log-scores li')).toHaveCount(3);
  await host.keyboard.up('l');
  await expect(host.locator('.log-scroll')).toHaveCount(0);
});

test('el tutorial se completa sin servidor', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: /Tutorial/ }).click();
  await expect(page.locator('.tutorial .step-chip')).toContainText(/1\/6/);
  await page.locator('.slots.big button').nth(0).click();
  await page.locator('.slots.big button').nth(1).click();
  await page.getByRole('button', { name: /Ver estos|Peek at/ }).click();
  await expect(page.locator('.tutorial .step-chip')).toContainText(/2\/6/);
});

test('la escena de depuración de VFX dispara las secuencias', async ({ page }) => {
  await page.goto('/?scene=vfx');
  await expect(page.locator('.vfx-debug canvas[data-engine]')).toBeVisible();
  const buttons = page.locator('.vfx-debug .row button');
  await expect(buttons).toHaveCount(17);
  await buttons.first().click();
});

/** D-077: los menús valen en vertical y sin desborde horizontal; la decisión siempre a la vista. */
for (const [width, height] of [
  [1440, 900],
  [1024, 768],
  [812, 375],
  [375, 812],
] as const) {
  test(`menús con teclado y sin desbordes a ${width}x${height}`, async ({ page }) => {
    const overflow = (): Promise<number> =>
      page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    await page.setViewportSize({ width, height });
    await page.goto('/');
    await expect(page.getByRole('button', { name: /^(Jugar|Play)$/ })).toBeInViewport({ ratio: 1 });
    await page.keyboard.press('Tab');
    await page.keyboard.press('Enter');
    await page.getByRole('textbox').first().fill('Maximiliana de los Ríos');
    await expect(page.getByRole('button', { name: /Crear sala|Create room/ })).toBeInViewport({
      ratio: 1,
    });
    expect(await overflow()).toBeLessThanOrEqual(0);
    await page.keyboard.press('Enter');
    await expect(page.locator('code.code')).toBeInViewport({ ratio: 1 });
    await expect(page.getByRole('button', { name: /Empezar partida|Start game/ })).toBeInViewport({
      ratio: 1,
    });
    expect(await overflow()).toBeLessThanOrEqual(0);
  });
}
