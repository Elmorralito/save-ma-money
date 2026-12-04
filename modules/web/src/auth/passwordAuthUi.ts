/**
 * Whether the SPA should show email/password register + login.
 *
 * Must match API ``PASSWORD_AUTH_ENABLED`` (default false — Google is the household path;
 * password is for smoke/e2e and explicit local ops).
 */
export function isPasswordAuthUiEnabled(): boolean {
  return import.meta.env.VITE_PASSWORD_AUTH_ENABLED === "true";
}
