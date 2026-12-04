import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";

import { bffRegister } from "@/api/auth";
import { isPasswordAuthUiEnabled } from "@/auth/passwordAuthUi";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { PasswordInput } from "@/components/ui/password-input";
import { FormField, FormRootError } from "@/forms/FormField";
import { formatApiError } from "@/lib/formatApiError";

/** Password registration when ``VITE_PASSWORD_AUTH_ENABLED=true``; otherwise Google-only via login. */
export function RegisterPage() {
  const navigate = useNavigate();
  const passwordAuthEnabled = isPasswordAuthUiEnabled();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const registerMutation = useMutation({
    mutationFn: () =>
      bffRegister({
        email,
        password,
        ...(displayName.trim() ? { display_name: displayName.trim() } : {}),
      }),
    onSuccess: async () => {
      await navigate("/login", { replace: true, state: { registered: true } });
    },
    onError: (err: unknown) => {
      setFormError(formatApiError(err, "Couldn’t create that account."));
    },
  });

  if (!passwordAuthEnabled) {
    return <Navigate to="/login" replace />;
  }

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">Create account</h1>
        <p className="text-sm text-muted-foreground">
          Register with email and password. You can also continue with Google from the sign-in page.
        </p>
      </div>

      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          setFormError(null);
          registerMutation.mutate();
        }}
      >
        <FormField label="Email" htmlFor="register-email">
          <Input
            id="register-email"
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(event) => {
              setEmail(event.target.value);
            }}
          />
        </FormField>
        <FormField label="Display name (optional)" htmlFor="register-display-name">
          <Input
            id="register-display-name"
            type="text"
            autoComplete="name"
            maxLength={120}
            value={displayName}
            onChange={(event) => {
              setDisplayName(event.target.value);
            }}
          />
        </FormField>
        <FormField label="Password" htmlFor="register-password">
          <PasswordInput
            id="register-password"
            autoComplete="new-password"
            required
            minLength={8}
            value={password}
            onChange={(event) => {
              setPassword(event.target.value);
            }}
          />
        </FormField>
        <FormRootError message={formError ?? undefined} />
        <Button type="submit" className="h-11 w-full" disabled={registerMutation.isPending}>
          {registerMutation.isPending ? "Creating…" : "Create account"}
        </Button>
      </form>

      <p className="text-center text-xs text-muted-foreground">
        Already have an account?{" "}
        <Link to="/login" className="font-medium text-primary underline-offset-4 hover:underline">
          Sign in
        </Link>
      </p>
    </div>
  );
}
