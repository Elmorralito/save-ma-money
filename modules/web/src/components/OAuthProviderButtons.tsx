import { useState } from "react";

import { bffOAuthStartUrl, type BffOAuthProvider } from "@/api/auth";
import { Button } from "@/components/ui/button";

type OAuthProviderButtonsProps = {
  /** Relative SPA path after successful OAuth (default `/dashboard`). */
  returnTo?: string;
  /** Called just before navigation (e.g. strip oauth_error from the URL). */
  onBeforeStart?: () => void;
};

const PROVIDERS: {
  id: BffOAuthProvider;
  label: string;
  favicon: string;
}[] = [
  {
    id: "google",
    label: "Continue with Google",
    favicon: "/brand/google.ico",
  },
];

/**
 * Primary Google OAuth button that navigates to same-origin OAuth start (no JWT in JS).
 */
export function OAuthProviderButtons({
  returnTo = "/dashboard",
  onBeforeStart,
}: OAuthProviderButtonsProps) {
  const [redirectingProvider, setRedirectingProvider] = useState<BffOAuthProvider | null>(null);

  function start(provider: BffOAuthProvider) {
    if (redirectingProvider !== null) {
      return;
    }
    onBeforeStart?.();
    setRedirectingProvider(provider);
    window.location.assign(bffOAuthStartUrl(provider, returnTo));
  }

  return (
    <div className="space-y-3">
      {PROVIDERS.map((provider) => {
        const isRedirecting = redirectingProvider === provider.id;
        return (
          <Button
            key={provider.id}
            type="button"
            size="lg"
            className="h-11 w-full gap-2.5 shadow-sm"
            disabled={redirectingProvider !== null}
            aria-busy={isRedirecting}
            onClick={() => {
              start(provider.id);
            }}
          >
            <span className="flex size-5 items-center justify-center rounded-full bg-white p-0.5">
              <img
                src={provider.favicon}
                alt=""
                width={16}
                height={16}
                className="size-3.5 shrink-0"
                decoding="async"
              />
            </span>
            <span>{isRedirecting ? "Redirecting to Google…" : provider.label}</span>
          </Button>
        );
      })}
    </div>
  );
}
