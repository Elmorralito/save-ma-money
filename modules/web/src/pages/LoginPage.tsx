import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import { useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";

import { bffLogin } from "@/api/auth";
import { queryKeys } from "@/api/queryKeys";
import { isPasswordAuthUiEnabled } from "@/auth/passwordAuthUi";
import { bffSessionQueryOptions } from "@/auth/sessionQueries";
import { OAuthProviderButtons } from "@/components/OAuthProviderButtons";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { PasswordInput } from "@/components/ui/password-input";
import { FormField, FormRootError } from "@/forms/FormField";
import { formatApiError } from "@/lib/formatApiError";

const OAUTH_ERROR_MESSAGES = new Map<string, string>([
  [
    "account_exists",
    "This email already has a password account, so Google can’t open it. Sign in with email and password below.",
  ],
  ["1", "Google sign-in didn’t finish. Check that your Google email is verified, then try again."],
]);

const OAUTH_ERROR_FALLBACK =
  "Google sign-in didn’t finish. Check that your Google email is verified, then try again.";

const OAUTH_ERROR_ACCOUNT_EXISTS_NO_PASSWORD =
  "This email already has a password account, so Google can’t open it. Password sign-in isn’t available on this server — ask whoever runs the ledger to enable it, or use a different Google account.";

function safePostLoginPath(from: unknown): string {
  if (typeof from !== "string") {
    return "/dashboard";
  }
  if (!from.startsWith("/") || from.startsWith("//") || from === "/") {
    return "/dashboard";
  }
  return from;
}

export function LoginPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const sessionQuery = useQuery(bffSessionQueryOptions());
  const passwordAuthEnabled = isPasswordAuthUiEnabled();

  const postLoginPath = safePostLoginPath(
    typeof location.state === "object" && location.state !== null && "from" in location.state
      ? (location.state as { from?: unknown }).from
      : undefined,
  );
  const oauthReturnTo = postLoginPath;

  const oauthError = new URLSearchParams(location.search).get("oauth_error");
  const registeredBanner =
    typeof location.state === "object" &&
    location.state !== null &&
    "registered" in location.state &&
    (location.state as { registered?: unknown }).registered === true;

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const loginMutation = useMutation({
    mutationFn: () => bffLogin({ email, password }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.auth.session() });
      await navigate(postLoginPath, { replace: true });
    },
    onError: (err: unknown) => {
      setFormError(formatApiError(err, "Couldn’t sign in with that email and password."));
    },
  });

  if (sessionQuery.isPending) {
    return (
      <div className="flex min-h-[12rem] items-center justify-center">
        <p className="text-sm text-muted-foreground">Checking session…</p>
      </div>
    );
  }

  if (sessionQuery.data?.authenticated) {
    return <Navigate to={postLoginPath} replace />;
  }

  const accountExistsCopy = passwordAuthEnabled
    ? (OAUTH_ERROR_MESSAGES.get("account_exists") ?? OAUTH_ERROR_FALLBACK)
    : OAUTH_ERROR_ACCOUNT_EXISTS_NO_PASSWORD;

  const oauthAlert =
    oauthError === null
      ? null
      : oauthError === "account_exists"
        ? accountExistsCopy
        : (OAUTH_ERROR_MESSAGES.get(oauthError) ?? OAUTH_ERROR_FALLBACK);

  function clearOauthErrorFromUrl() {
    if (!oauthError) {
      return;
    }
    void navigate(
      { pathname: location.pathname, search: "", hash: location.hash },
      { replace: true },
    );
  }

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">Sign in</h1>
        <p className="text-sm text-muted-foreground">
          {passwordAuthEnabled
            ? "Use your email and password, or continue with Google. New here? Create an account first, or continue with Google to create one."
            : "A Google account is required. New here? Your ledger account is created the first time you continue with Google."}
        </p>
      </div>

      {registeredBanner ? (
        <p
          role="status"
          className="rounded-lg border border-success/30 bg-success-soft px-3.5 py-2.5 text-sm text-success"
        >
          Account created. Sign in with your email and password.
        </p>
      ) : null}

      {oauthAlert ? (
        <div
          role="alert"
          className="space-y-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3.5 py-2.5 text-sm text-destructive"
        >
          <p>{oauthAlert}</p>
          {oauthError === "account_exists" && passwordAuthEnabled ? (
            <p className="text-xs text-destructive/90">Use the email and password fields below.</p>
          ) : null}
        </div>
      ) : null}

      {passwordAuthEnabled ? (
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            setFormError(null);
            clearOauthErrorFromUrl();
            loginMutation.mutate();
          }}
        >
          <FormField label="Email" htmlFor="login-email">
            <Input
              id="login-email"
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => {
                setEmail(event.target.value);
              }}
            />
          </FormField>
          <FormField label="Password" htmlFor="login-password">
            <PasswordInput
              id="login-password"
              autoComplete="current-password"
              required
              minLength={8}
              value={password}
              onChange={(event) => {
                setPassword(event.target.value);
              }}
            />
          </FormField>
          <FormRootError message={formError ?? undefined} />
          <Button type="submit" className="h-11 w-full" disabled={loginMutation.isPending}>
            {loginMutation.isPending ? "Signing in…" : "Sign in"}
          </Button>
          <p className="text-center text-xs text-muted-foreground">
            No account yet?{" "}
            <Link
              to="/register"
              className="font-medium text-primary underline-offset-4 hover:underline"
            >
              Create one
            </Link>
          </p>
          <div className="relative py-1">
            <div aria-hidden="true" className="absolute inset-0 flex items-center">
              <span className="w-full border-t border-border" />
            </div>
            <p className="relative mx-auto w-fit bg-card px-2 text-xs text-muted-foreground">or</p>
          </div>
        </form>
      ) : null}

      <OAuthProviderButtons returnTo={oauthReturnTo} onBeforeStart={clearOauthErrorFromUrl} />

      <div className="flex items-start gap-2.5 border-t border-border/70 pt-4 text-xs text-muted-foreground">
        <ShieldCheck aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-primary" />
        <p className="leading-relaxed">
          We never see your Google password. Your session stays in a secure browser cookie
          {passwordAuthEnabled ? "; email sign-in uses the same protected session." : "."}
        </p>
      </div>
    </div>
  );
}
