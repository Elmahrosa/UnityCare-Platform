export type Locale = "en" | "ar" | "id";

export interface Translation {
  nav: {
    home: string;
    features: string;
    compliance: string;
    trust: string;
    contact: string;
    login: string;
    dashboard: string;
  };
  hero: {
    title: string;
    subtitle: string;
    cta: string;
    learnMore: string;
  };
  features: {
    title: string;
    subtitle: string;
    identity: { title: string; desc: string };
    fhir: { title: string; desc: string };
    consent: { title: string; desc: string };
    audit: { title: string; desc: string };
    security: { title: string; desc: string };
    arabic: { title: string; desc: string };
  };
  compliance: {
    title: string;
    subtitle: string;
    hipaa: string;
    gdpr: string;
    ehhds: string;
    nphies: string;
    soc2: string;
    iso: string;
  };
  patient: {
    profile: string;
    consents: string;
    activity: string;
    noConsents: string;
  };
  doctor: {
    dashboard: string;
    specialization: string;
    rating: string;
    todayPatients: string;
    completed: string;
    inProgress: string;
    totalConsultations: string;
    patientQueue: string;
    todayAppointments: string;
    patientId: string;
    generalConsultation: string;
    noAppointments: string;
    quickActions: string;
    viewSchedule: string;
    createPrescription: string;
    medicalRecords: string;
    profileInfo: string;
    license: string;
    experience: string;
    years: string;
    consultationFee: string;
    continue: string;
    start: string;
    status: {
      scheduled: string;
      checked_in: string;
      in_consultation: string;
      completed: string;
      no_show: string;
      cancelled: string;
    };
  };
  admin: {
    users: string;
    patients: string;
    consents: string;
    auditLogs: string;
  };
  trustPage: {
    title: string;
    intro: string;
    auditTrail: string;
    chainVerified: string;
    chainFailed: string;
    consentRegister: string;
    consentSubtitle: string;
    columns: {
      action: string;
      actor: string;
      resource: string;
      time: string;
      hash: string;
      purpose: string;
      status: string;
      jurisdiction: string;
      granted: string;
    };
    disabled: string;
    unavailable: string;
    loadingLedger: string;
    loadingConsents: string;
    emptyLedger: string;
    emptyConsents: string;
    system: string;
    genesis: string;
    purposes: {
      treatment: string;
      research: string;
      data_sharing: string;
      cross_border: string;
      ai_processing: string;
      [token: string]: string;
    };
    statuses: {
      active: string;
      expired: string;
      revoked: string;
      [token: string]: string;
    };
  };
  meta: {
    title: string;
    description: string;
  };
  footer: {
    copyright: string;
    rights: string;
  };
  common: {
    loading: string;
    error: string;
    save: string;
    cancel: string;
    delete: string;
    search: string;
    email: string;
    password: string;
    login: string;
    register: string;
    logout: string;
    english: string;
    arabic: string;
  };
}

const en: Translation = {
  nav: {
    home: "Home",
    features: "Features",
    compliance: "Compliance",
    trust: "Trust ledger",
    contact: "Contact",
    login: "Sign In",
    dashboard: "Dashboard",
  },
  hero: {
    title: "Healthcare Trust Infrastructure\nfor the Connected World",
    subtitle: "Identity, consent, and interoperability platform powering secure healthcare data exchange across Egypt, GCC, EU, and US markets.",
    cta: "Get Started",
    learnMore: "Learn More",
  },
  features: {
    title: "Enterprise Healthcare Platform",
    subtitle: "Built for regulated healthcare markets from day one",
    identity: { title: "Identity & Access", desc: "Patient and provider identity with MFA, SSO, and role-based access control. FHIR-compliant from day one." },
    fhir: { title: "FHIR R4 Gateway", desc: "Full FHIR R4 API for Patient, Practitioner, and clinical resources. Certified interoperability backbone." },
    consent: { title: "Consent Engine", desc: "Granular consent management for treatment, research, AI processing, data sharing, and cross-border transfer." },
    audit: { title: "Immutable Audit", desc: "Hash-chained audit ledger tracking every healthcare action. Tamper-evident, SIEM-ready, regulation-proof." },
    security: { title: "Zero Trust Security", desc: "OAuth2, OIDC, MFA, encryption at rest and in transit. SOC 2 and HIPAA aligned architecture." },
    arabic: { title: "Arabic-First UX", desc: "Full RTL support with Arabic-language clinical terminology, Hijri calendar, and localized regulatory compliance." },
  },
  compliance: {
    title: "Regulatory Compliance",
    subtitle: "Certification-ready architecture for every market",
    hipaa: "US Health Insurance Portability and Accountability Act",
    gdpr: "EU General Data Protection Regulation",
    ehhds: "European Health Data Space / MyHealth@EU",
    nphies: "Saudi National Platform for Health and Insurance Exchange",
    soc2: "Service Organization Control Type II",
    iso: "Information Security Management",
  },
  patient: {
    profile: "Patient Dashboard",
    consents: "My Consents",
    activity: "Activity Log",
    noConsents: "No consents found.",
  },
  doctor: {
    dashboard: "Doctor Dashboard",
    specialization: "Specialist",
    rating: "Rating",
    todayPatients: "Today's Patients",
    completed: "Completed",
    inProgress: "In Progress",
    totalConsultations: "Total Consultations",
    patientQueue: "Patient Queue",
    todayAppointments: "Today's appointments",
    patientId: "Patient ID",
    generalConsultation: "General consultation",
    noAppointments: "No appointments today",
    quickActions: "Quick Actions",
    viewSchedule: "View Schedule",
    createPrescription: "Create Prescription",
    medicalRecords: "Medical Records",
    profileInfo: "Profile Info",
    license: "License",
    experience: "Experience",
    years: "years",
    consultationFee: "Consultation Fee",
    continue: "Continue",
    start: "Start",
    status: {
      scheduled: "Scheduled",
      checked_in: "Checked in",
      in_consultation: "In consultation",
      completed: "Completed",
      no_show: "No show",
      cancelled: "Cancelled",
    },
  },
  admin: {
    users: "Admin Dashboard",
    patients: "Patients",
    consents: "Consents",
    auditLogs: "Audit Log",
  },
  trustPage: {
    title: "Trust ledger",
    intro:
      "Every event in this installation is appended to a hash-chained log. Each entry carries the hash of the entry before it, so the chain can be checked end to end without trusting the vendor. This is the demo installation's log, live.",
    auditTrail: "Audit trail",
    chainVerified: "Chain verified",
    chainFailed: "Chain could not be verified",
    consentRegister: "Consent register",
    consentSubtitle: "Versioned consent directives, with no patient identity attached.",
    columns: {
      action: "Action",
      actor: "Actor",
      resource: "Resource",
      time: "Time",
      hash: "Hash",
      purpose: "Purpose",
      status: "Status",
      jurisdiction: "Jurisdiction",
      granted: "Granted",
    },
    disabled: "The public trust view is not enabled on this installation.",
    unavailable: "The ledger could not be loaded from this installation.",
    loadingLedger: "Loading the ledger…",
    loadingConsents: "Loading consents…",
    emptyLedger: "No ledger entries yet.",
    emptyConsents: "No consent records yet.",
    system: "system",
    genesis: "genesis",
    purposes: {
      treatment: "Treatment",
      research: "Research",
      data_sharing: "Data sharing",
      cross_border: "Cross-border transfer",
      ai_processing: "AI processing",
    },
    statuses: {
      active: "Active",
      expired: "Expired",
      revoked: "Revoked",
    },
  },
  meta: {
    title: "UnityCare — Healthcare Trust Infrastructure",
    description:
      "Healthcare Trust Infrastructure — Identity, consent, and interoperability platform by Elmahrosa International.",
  },
  footer: {
    copyright: "© 2026 Elmahrosa International.",
    rights: "All rights reserved.",
  },
  common: {
    loading: "Loading...",
    error: "An error occurred",
    save: "Save",
    cancel: "Cancel",
    delete: "Delete",
    search: "Search",
    email: "Email",
    password: "Password",
    login: "Sign In",
    register: "Create Account",
    logout: "Sign Out",
    english: "English",
    arabic: "العربية",
  },
};

export default en;
