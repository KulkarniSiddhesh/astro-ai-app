const { test, expect } = require("@playwright/test");
const AxeBuilder = require("@axe-core/playwright").default;

test.beforeEach(async ({ page }) => {
  await page.route("https://js.stripe.com/**", (route) => route.abort());
  await page.route("https://checkout.razorpay.com/**", (route) => route.abort());
});

test("homepage has no serious or critical WCAG 2.2 AA violations", async ({ page }) => {
  await page.goto("/", { waitUntil: "domcontentloaded" });
  await expect(page).toHaveTitle(/AstroAI Global/i);

  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();

  const blocking = results.violations.filter((item) =>
    item.impact === "critical" || item.impact === "serious"
  );
  expect(blocking, JSON.stringify(blocking, null, 2)).toEqual([]);
});

test("PWA manifest and service worker are available", async ({ page, request }) => {
  await page.goto("/", { waitUntil: "domcontentloaded" });
  const manifestPath = await page.locator('link[rel="manifest"]').getAttribute("href");
  expect(manifestPath).toBe("/manifest.webmanifest");

  const manifestResponse = await request.get("/manifest.webmanifest");
  expect(manifestResponse.ok()).toBeTruthy();
  const manifest = await manifestResponse.json();
  expect(manifest.display).toBe("standalone");
  expect(manifest.icons.length).toBeGreaterThan(0);

  const workerResponse = await request.get("/sw.js");
  expect(workerResponse.ok()).toBeTruthy();
  expect(await workerResponse.text()).toContain("Never cache authenticated");
});

test("layout does not introduce horizontal overflow on common viewports", async ({ page }) => {
  for (const viewport of [{ width: 375, height: 812 }, { width: 768, height: 1024 }, { width: 1440, height: 900 }]) {
    await page.setViewportSize(viewport);
    await page.goto("/", { waitUntil: "domcontentloaded" });
    const dimensions = await page.evaluate(() => ({
      viewport: window.innerWidth,
      document: document.documentElement.scrollWidth,
    }));
    expect(dimensions.document, JSON.stringify({ viewport, dimensions })).toBeLessThanOrEqual(dimensions.viewport);
  }
});


test("service worker serves the cached app shell when offline", async ({ page, context }) => {
  await page.goto("/", { waitUntil: "load" });
  const scope = await page.evaluate(async () => {
    const registration = await navigator.serviceWorker.ready;
    return registration.scope;
  });
  expect(scope).toBe("http://localhost:8080/");
  await context.setOffline(true);
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.locator("h1").first()).toBeVisible();
  await context.setOffline(false);
});


test("authentication dialog is accessible and keyboard dismissible", async ({ page }) => {
  await page.goto("/", { waitUntil: "domcontentloaded" });
  const trigger = page.locator("#btn-open-auth");
  await trigger.click();
  const dialog = page.getByRole("dialog", { name: /Welcome to AstroAI Global/i });
  await expect(dialog).toBeVisible();
  await expect(page.locator("#auth-email")).toBeFocused();

  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  const blocking = results.violations.filter((item) => item.impact === "critical" || item.impact === "serious");
  expect(blocking, JSON.stringify(blocking, null, 2)).toEqual([]);

  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(trigger).toBeFocused();
});
