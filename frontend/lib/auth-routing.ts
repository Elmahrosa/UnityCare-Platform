export interface PostLoginUser {
  role?: string;
  mfa_enabled?: boolean;
}

/**
 * Where a signed-in account lands.
 *
 * Staff roles that own an admin console keep the MFA steps. A clinician goes to
 * the clinician dashboard: every role that is not admin or provider used to be
 * sent to the patient portal, which left a doctor looking at a patient's view of
 * the product.
 */
export function postLoginDestination(user: PostLoginUser, locale: string): string {
  if (user.role === "admin" || user.role === "provider") {
    return user.mfa_enabled ? `/${locale}/mfa-verify` : `/${locale}/mfa-setup`;
  }
  if (user.role === "doctor") {
    return `/${locale}/doctor`;
  }
  return `/${locale}/patient`;
}
