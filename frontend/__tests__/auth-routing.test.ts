import { postLoginDestination } from "@/lib/auth-routing";

describe("postLoginDestination", () => {
  it("sends a clinician to the clinician dashboard, keeping the locale", () => {
    expect(postLoginDestination({ role: "doctor" }, "en")).toBe("/en/doctor");
    expect(postLoginDestination({ role: "doctor" }, "id")).toBe("/id/doctor");
  });

  it("sends a patient to the patient portal, keeping the locale", () => {
    expect(postLoginDestination({ role: "patient" }, "en")).toBe("/en/patient");
    expect(postLoginDestination({ role: "patient" }, "id")).toBe("/id/patient");
  });

  it("keeps the MFA steps for admin and provider", () => {
    expect(postLoginDestination({ role: "admin", mfa_enabled: true }, "en")).toBe("/en/mfa-verify");
    expect(postLoginDestination({ role: "admin", mfa_enabled: false }, "en")).toBe("/en/mfa-setup");
    expect(postLoginDestination({ role: "provider", mfa_enabled: true }, "id")).toBe("/id/mfa-verify");
    expect(postLoginDestination({ role: "provider", mfa_enabled: false }, "id")).toBe("/id/mfa-setup");
  });

  it("falls back to the patient portal for roles with no dashboard of their own", () => {
    expect(postLoginDestination({ role: "nurse" }, "en")).toBe("/en/patient");
    expect(postLoginDestination({}, "en")).toBe("/en/patient");
  });
});
