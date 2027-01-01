import { useEffect, useState, type ReactNode } from "react";

import { PrivacyConsentScreen } from "../../features/privacy/PrivacyConsentScreen";
import { LoadingScreen } from "../ui/components";
import { acceptPrivacyConsent, hasCurrentPrivacyConsent } from "./consent";

type GateState = "checking" | "needed" | "accepted";

export function PrivacyGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<GateState>("checking");

  useEffect(() => {
    let active = true;
    hasCurrentPrivacyConsent()
      .then((accepted) => {
        if (active) setState(accepted ? "accepted" : "needed");
      })
      .catch(() => {
        if (active) setState("needed");
      });
    return () => {
      active = false;
    };
  }, []);

  if (state === "checking") return <LoadingScreen message="正在读取隐私同意状态…" />;
  if (state === "needed") {
    return (
      <PrivacyConsentScreen
        onAccept={async () => {
          await acceptPrivacyConsent();
          setState("accepted");
        }}
      />
    );
  }
  return <>{children}</>;
}
