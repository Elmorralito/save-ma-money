import type { Page } from "@playwright/test";

import type { E2ESeed } from "../fixtures";

/** Sign in through the SPA BFF cookie path (PPT-049 / PPT-060 confirmed-user assumption). */
/**
 * Sign the seed user in through the API so the BFF session cookie lands in the browser context.
 *
 * Default SPA login is Google-only. Password UI needs VITE_PASSWORD_AUTH_ENABLED=true matching API PASSWORD_AUTH_ENABLED=true
 * (set by the Web E2E workflow). `page.request` shares cookies with the page, so the app loads authenticated.
 * The error message never includes the password.
 */
export async function loginWithSeed(page: Page, seed: E2ESeed): Promise<void> {
  const response = await page.request.post("/api/v1/auth/login", {
    form: { username: seed.email, password: seed.password },
  });
  if (!response.ok()) {
    throw new Error(`API login for the e2e seed user failed with HTTP ${response.status()}`);
  }
  await page.goto("/");
  // Dashboard h1 is "Welcome back, …" once session user loads; "Dashboard" only while pending.
  await page.getByRole("heading", { name: /^(Dashboard|Welcome back,)/ }).waitFor();
}

/** Assert no JWT-shaped values leaked into WebStorage after auth. */
export async function assertNoJwtInWebStorage(page: Page): Promise<void> {
  const leak = await page.evaluate(() => {
    const blob = `${JSON.stringify(localStorage)}${JSON.stringify(sessionStorage)}`;
    const jwtLike = /eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+/;
    return jwtLike.test(blob) ? blob : null;
  });
  if (leak) {
    throw new Error(`JWT-like value found in WebStorage: ${leak.slice(0, 120)}`);
  }
}
