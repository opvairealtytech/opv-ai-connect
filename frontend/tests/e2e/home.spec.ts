import { expect, test } from "@playwright/test";

test("homepage renders the OPV AI Connect landing page", async ({ page }) => {
  await page.goto("/");

  await expect(page).toHaveTitle("OPV AI Connect");
  await expect(page.locator('meta[name="application-name"]')).toHaveAttribute(
    "content",
    "OPV AI Connect",
  );
  await expect(
    page.getByRole("heading", {
      name: "Connect smarter. Automate everything.",
    }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", {
      name: "Every conversation. One intelligent engine.",
    }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Good to know." }),
  ).toBeVisible();
  await expect(page.getByRole("link", { name: "Login" })).toHaveAttribute(
    "href",
    "/login",
  );
  await expect(page.getByRole("link", { name: "Register" })).toHaveAttribute(
    "href",
    "/register",
  );
  await expect(page.getByText("Explore demo", { exact: true })).toHaveCount(0);
  await expect(page.getByText("Request a demo", { exact: true })).toHaveCount(
    0,
  );
});

test("registration verifies email and phone but keeps pending onboarding gated", async ({
  page,
}) => {
  const frontendOrigin = new URL(
    process.env.PLAYWRIGHT_BASE_URL ??
      `http://localhost:${process.env.PLAYWRIGHT_PORT ?? "3100"}`,
  ).origin;
  const corsHeaders = {
    "access-control-allow-origin": frontendOrigin,
    "access-control-allow-credentials": "true",
  };
  await page.route("**/api/v1/auth/**", async (route) => {
    const request = route.request();
    if (request.method() === "OPTIONS") {
      await route.fulfill({
        status: 200,
        headers: {
          ...corsHeaders,
          "access-control-allow-methods": "GET, POST, OPTIONS",
          "access-control-allow-headers":
            request.headers()["access-control-request-headers"] ??
            "authorization,content-type,x-csrf-token",
        },
      });
      return;
    }

    const path = new URL(request.url()).pathname;
    if (path.endsWith("/auth/csrf")) {
      await route.fulfill({
        status: 401,
        headers: corsHeaders,
        json: { detail: "Authentication required" },
      });
      return;
    }
    if (path.endsWith("/auth/register/request-otp")) {
      const body = request.postDataJSON() as { channel?: string };
      await route.fulfill({
        status: 202,
        headers: corsHeaders,
        json: {
          status: "accepted",
          challenge_id:
            body.channel === "phone" ? "phone-challenge" : "email-challenge",
        },
      });
      return;
    }
    if (path.endsWith("/auth/register/verify-otp")) {
      const body = request.postDataJSON() as { challenge_id: string };
      const phoneVerification = body.challenge_id === "phone-challenge";
      await route.fulfill({
        status: 200,
        headers: corsHeaders,
        json: {
          access_token: phoneVerification
            ? "registration-token-2"
            : "registration-token",
          token_type: "Bearer",
          expires_in: 600,
          onboarding_status: phoneVerification
            ? "pending_onboarding"
            : "pending_phone_verification",
          csrf_token: phoneVerification ? "phone-csrf" : "email-csrf",
        },
      });
      return;
    }
    if (path.endsWith("/auth/me")) {
      await route.fulfill({
        status: 200,
        headers: corsHeaders,
        json: {
          id: "user-1",
          email: "aditi@example.com",
          full_name: "Aditi Sharma",
          phone_number: "+919876543210",
          onboarding_status: "pending_onboarding",
        },
      });
      return;
    }

    await route.fulfill({
      status: 404,
      headers: corsHeaders,
      json: { detail: "Not found" },
    });
  });

  await page.goto("/register");
  await page.getByLabel("Company email").fill("aditi@example.com");
  await page.getByLabel("First name").fill("Aditi");
  await page.getByLabel("Last name").fill("Sharma");
  await page.getByLabel("Company website").fill("https://example.com");
  await page.getByLabel("Mobile number").fill("9876543210");
  await page.getByLabel(/I agree to the OPV AI Connect Terms/).check();
  await page.getByRole("button", { name: "Continue", exact: true }).click();

  await page.getByLabel("6-digit verification code").fill("123456");
  await page.getByRole("button", { name: "Verify email" }).click();
  await page
    .getByRole("button", { name: "Send phone verification code" })
    .click();
  await page.getByLabel("6-digit verification code").fill("654321");
  await page.getByRole("button", { name: "Verify phone" }).click();

  await expect(
    page.getByRole("heading", { name: "Your workspace is being prepared" }),
  ).toBeVisible();
  await expect(page).toHaveURL(/\/register$/);
  await expect(
    page.getByRole("navigation", { name: "Workspace navigation" }),
  ).toHaveCount(0);
});

test("design system preview is unavailable in production", async ({ page }) => {
  const response = await page.goto("/design-system");

  expect(response?.status()).toBe(404);
});

test("system status is not publicly accessible in production", async ({
  page,
}) => {
  const homeResponse = await page.goto("/");
  expect(homeResponse?.status()).toBe(200);
  await expect(page.getByRole("link", { name: "System Status" })).toHaveCount(
    0,
  );

  const statusResponse = await page.goto("/dev/system-status");
  expect(statusResponse?.status()).toBe(404);
});
