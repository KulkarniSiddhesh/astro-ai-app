const { test, expect } = require("@playwright/test");

test("birth chart requires explicit birth details and a selected global city", async ({ page }) => {
  const chartRequests = [];
  page.on("request", (request) => {
    if (request.url().includes("/v1/charts/generate")) chartRequests.push(request);
  });

  await page.route("**/v1/locations/search**", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify([{
      id: "18.52040:73.85670",
      label: "Pune, Maharashtra, India",
      city: "Pune",
      country: "India",
      country_code: "IN",
      latitude: 18.5204,
      longitude: 73.8567,
      timezone: "Asia/Kolkata"
    }])
  }));

  await page.goto("/", { waitUntil: "networkidle" });
  await expect(page.locator("#birth-date")).toHaveValue("");
  await expect(page.locator("#birth-time")).toHaveValue("");
  expect(chartRequests).toHaveLength(0);

  await page.locator("#birth-date").fill("1990-04-12");
  await page.locator("#birth-time").fill("07:35");
  await page.locator("#birth-city").fill("Pune");
  await page.getByRole("option", { name: "Pune, Maharashtra, India" }).click();

  const chartResponse = page.waitForResponse((response) =>
    response.url().includes("/v1/charts/generate") && response.request().method() === "POST"
  );
  const consensusResponse = page.waitForResponse((response) =>
    response.url().includes("/v1/novel/cross-tradition-consensus") && response.request().method() === "POST"
  );
  await page.locator("#btn-compute-both").click();
  const [chart, consensus] = await Promise.all([chartResponse, consensusResponse]);
  expect(chart.status()).toBe(200);
  expect(consensus.status()).toBe(200);
  const payload = chart.request().postDataJSON();
  expect(payload.latitude).toBeCloseTo(18.5204, 4);
  expect(payload.longitude).toBeCloseTo(73.8567, 4);
  expect(payload.timezone).toBe("Asia/Kolkata");
  expect(payload.birth_date).toBe("1990-04-12");
  expect(payload.birth_time).toBe("07:35");
});

test("location lookup failures are visible instead of silently selecting a default city", async ({ page }) => {
  await page.route("**/v1/locations/search**", (route) => route.fulfill({
    status: 503,
    contentType: "application/json",
    body: JSON.stringify({ detail: "Global location search is temporarily unavailable. Please try again." })
  }));
  await page.goto("/", { waitUntil: "domcontentloaded" });
  await page.locator("#birth-city").fill("Somewhere");
  await expect(page.getByText(/temporarily unavailable/i)).toBeVisible();
  await expect(page.locator("#birth-city")).toHaveValue("Somewhere");
});


test("production beta exposes truthful feature availability and keeps marketplace disabled", async ({ page }) => {
  const response = await page.request.get("/v1/config/features");
  expect(response.ok()).toBeTruthy();
  const features = await response.json();
  expect(features.marketplace_booking_enabled).toBe(false);
  expect(features.ai_provider_configured).toBe(false);

  await page.goto("/", { waitUntil: "networkidle" });
  // These elements live inside inactive navigation panels during initial load.
  // Assert their own feature state/content rather than viewport visibility.
  await expect(page.locator("#catalog-pilot-notice")).not.toHaveClass(/\\bhidden\\b/);
  await expect(page.locator("#catalog-pilot-notice")).toContainText(/booking is paused in the public beta/i);
  await expect(page.locator("#ai-mode-status")).toContainText(/basic chart-based fallback/i);
});
