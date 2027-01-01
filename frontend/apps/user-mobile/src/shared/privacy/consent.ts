import { readSecureValue, removeSecureValue, writeSecureValue } from "../storage/secureValue";

const PRIVACY_CONSENT_KEY = "salebot.mobile.privacy_consent";
export const PRIVACY_CONSENT_VERSION = "2027-01-01-v2";

export type PrivacyConsent = {
  version: string;
  acceptedAt: string;
};

export async function getPrivacyConsent(): Promise<PrivacyConsent | null> {
  const raw = await readSecureValue(PRIVACY_CONSENT_KEY);
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Partial<PrivacyConsent>;
    if (typeof parsed.version !== "string" || typeof parsed.acceptedAt !== "string") {
      await removeSecureValue(PRIVACY_CONSENT_KEY);
      return null;
    }
    return { version: parsed.version, acceptedAt: parsed.acceptedAt };
  } catch {
    await removeSecureValue(PRIVACY_CONSENT_KEY);
    return null;
  }
}

export async function hasCurrentPrivacyConsent(): Promise<boolean> {
  const consent = await getPrivacyConsent();
  return consent?.version === PRIVACY_CONSENT_VERSION;
}

export async function acceptPrivacyConsent(): Promise<PrivacyConsent> {
  const consent: PrivacyConsent = {
    version: PRIVACY_CONSENT_VERSION,
    acceptedAt: new Date().toISOString(),
  };
  await writeSecureValue(PRIVACY_CONSENT_KEY, JSON.stringify(consent));
  return consent;
}
