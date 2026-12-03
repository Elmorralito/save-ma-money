import { useEffect } from "react";

import { renewAccessSession } from "@/api/http";

const RENEW_INTERVAL_MS = 15 * 60 * 1000;

/** Slide the access token forward while an authenticated shell is open. */
export function SessionRenewal(): null {
  useEffect(() => {
    let stopped = false;

    const renew = (): void => {
      if (stopped || document.visibilityState === "hidden") {
        return;
      }
      void renewAccessSession();
    };

    const onVisible = (): void => {
      if (document.visibilityState === "visible") {
        renew();
      }
    };

    const intervalId = window.setInterval(renew, RENEW_INTERVAL_MS);
    document.addEventListener("visibilitychange", onVisible);
    renew();

    return () => {
      stopped = true;
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);

  return null;
}
