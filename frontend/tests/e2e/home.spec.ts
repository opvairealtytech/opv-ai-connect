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
  await expect(page.getByRole("link", { name: "Login" })).toHaveAttribute(
    "href",
    "/login",
  );
  await expect(page.getByRole("link", { name: "Register" })).toHaveAttribute(
    "href",
    "/register",
  );
});

test("registration completes email and phone verification and opens dashboard", async ({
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
          "access-control-allow-methods": "GET, POST, PUT, OPTIONS",
          "access-control-allow-headers":
            request.headers()["access-control-request-headers"] ??
            "authorization,content-type,x-csrf-token",
        },
      });
      return;
    }

    const path = new URL(request.url()).pathname;
    if (path.endsWith("/auth/csrf") || path.endsWith("/auth/register/resume")) {
      await route.fulfill({
        status: 401,
        headers: corsHeaders,
        json: { detail: "Authentication required." },
      });
      return;
    }
    if (path.endsWith("/auth/register/check-email")) {
      await route.fulfill({
        status: 200,
        headers: corsHeaders,
        json: { eligible: true },
      });
      return;
    }
    if (path.endsWith("/auth/register/start")) {
      await route.fulfill({
        status: 200,
        headers: corsHeaders,
        json: {
          status: "accepted",
          challenge_id: "email-ch-1",
          channel: "email",
          expires_in: 300,
          resend_available_in: 60,
        },
      });
      return;
    }
    if (path.endsWith("/auth/register/verify-email")) {
      await route.fulfill({
        status: 200,
        headers: corsHeaders,
        json: { status: "updated", email_verified: true },
      });
      return;
    }
    if (path.endsWith("/auth/register/phone")) {
      await route.fulfill({
        status: 200,
        headers: corsHeaders,
        json: {
          status: "accepted",
          challenge_id: "phone-ch-1",
          channel: "phone",
          expires_in: 300,
          resend_available_in: 60,
        },
      });
      return;
    }
    if (path.endsWith("/auth/register/verify-phone")) {
      await route.fulfill({
        status: 200,
        headers: corsHeaders,
        json: {
          access_token: "access-token-1",
          token_type: "Bearer",
          expires_in: 600,
          csrf_token: "csrf-token-1",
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
          first_name: "Aditi",
          last_name: "Sharma",
          full_name: "Aditi Sharma",
          phone_number: "+919876543210",
          country_code: "IN",
          company_website: "https://example.com",
          marketing_consent: false,
          email_verified: true,
          phone_verified: true,
          status: "active",
          created_at: "2026-12-31T00:00:00Z",
          recent_auth_valid_until: null,
        },
      });
      return;
    }
    await route.fulfill({ status: 404, headers: corsHeaders });
  });

  await page.goto("/register");
  await page.getByLabel("Company email").fill("aditi@example.com");
  await page.getByLabel("First name").fill("Aditi");
  await page.getByLabel("Last name").fill("Sharma");
  await page.getByLabel("Company website").fill("https://example.com");
  await page.getByLabel(/I agree to the OPV AI Connect Terms/).check();
  await page.getByRole("button", { name: "Sign up" }).click();

  await expect(
    page.getByRole("heading", { name: "Verify your company email" }),
  ).toBeVisible();
  await page.getByLabel("6-digit verification code").fill("123456");
  await page.getByRole("button", { name: "Verify email" }).click();

  await expect(
    page.getByRole("heading", { name: "Enter your mobile number" }),
  ).toBeVisible();
  await page.getByRole("textbox", { name: "Mobile number" }).fill("9876543210");
  await page
    .getByRole("button", { name: "Send phone verification code" })
    .click();

  await expect(
    page.getByRole("heading", { name: "Enter your phone code" }),
  ).toBeVisible();
  await page.getByLabel("6-digit verification code").fill("654321");
  await page.getByRole("button", { name: "Verify phone" }).click();

  await expect(
    page.getByRole("heading", { name: "Account created successfully" }),
  ).toBeVisible();
});
