import { render, screen, waitFor } from "@testing-library/react";
import DoctorDashboard from "@/app/[locale]/doctor/page";

const mockPush = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush }),
  usePathname: () => "/en",
}));

jest.mock("@/hooks/useTranslation", () => ({
  useTranslation: () => ({
    t: {
      doctor: {
        specialization: "Cardiology",
        rating: "Rating",
        todayPatients: "Today's Patients",
        completed: "Completed",
        inProgress: "In Progress",
        totalConsultations: "Total Consultations",
        patientQueue: "Patient Queue",
        todayAppointments: "Today's Appointments",
        patientId: "Patient",
        generalConsultation: "General Consultation",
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
      nav: { home: "Home" },
    },
    locale: "en",
    dir: "ltr",
  }),
}));

jest.mock("@/hooks/useAuth", () => ({
  useAuth: () => ({
    user: { id: "doc-1", name: "Dr. Ahmed", email: "doctor@test.com", role: "provider" },
    loading: false,
    error: null,
    isAuthenticated: true,
    logout: jest.fn(),
  }),
}));

jest.mock("@/lib/api", () => ({
  authApi: {
    me: jest.fn().mockResolvedValue({
      specialization: "Cardiology",
      rating: 4.8,
      licenseNumber: "MED-123",
      yearsOfExperience: 14,
      consultationFee: 350,
      totalConsultations: 2841,
    }),
    login: jest.fn(),
    register: jest.fn(),
    logout: jest.fn(),
  },
  appointmentApi: {
    getByDoctor: jest.fn().mockResolvedValue([
      {
        id: "apt-1",
        patientId: "P-001",
        patient: "Nora Al-Saud",
        status: "completed",
        reason: "Annual checkup",
        date: new Date().toISOString(),
        scheduledAt: new Date(new Date().setHours(9, 0, 0, 0)).toISOString(),
      },
      {
        id: "apt-2",
        patientId: "P-002",
        patient: "Layla Hassan",
        status: "in_consultation",
        reason: "Follow-up",
        date: new Date().toISOString(),
        scheduledAt: new Date(new Date().setHours(10, 30, 0, 0)).toISOString(),
      },
    ]),
    create: jest.fn(),
    getByPatient: jest.fn(),
    update: jest.fn(),
    delete: jest.fn(),
  },
  patientApi: {
    list: jest.fn().mockResolvedValue([
      {
        id: "patient-1",
        fhir_id: "demo-patient-alpha",
        user_id: "P-001",
        fhir_resource: {
          resourceType: "Patient",
          name: [{ use: "official", given: ["Nora"], family: "Demo" }],
        },
      },
    ]),
  },
  medicalRecordApi: {
    getByPatient: jest.fn(),
    get: jest.fn(),
  },
}));

describe("DoctorDashboard", () => {
  it("renders doctor name and specialization", async () => {
    render(<DoctorDashboard />);
    await waitFor(() => {
      expect(screen.getByText(/Dr. Ahmed/)).toBeInTheDocument();
    });
    expect(screen.getByText("Cardiology")).toBeInTheDocument();
  });

  it("renders stat cards with correct values", async () => {
    render(<DoctorDashboard />);
    await waitFor(() => {
      expect(screen.getByText("Today's Patients")).toBeInTheDocument();
    });
    // "Completed" is both a stat label and a status chip on the queue rows.
    expect(screen.getAllByText("Completed").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("In Progress")).toBeInTheDocument();
    expect(screen.getByText("Total Consultations")).toBeInTheDocument();
    expect(screen.getByText("2841")).toBeInTheDocument();
  });

  it("renders the queue with patient names, humanized status and no Start on a completed row", async () => {
    render(<DoctorDashboard />);
    await waitFor(() => {
      expect(screen.getByText("Patient Queue")).toBeInTheDocument();
    });
    // P-001 resolves through the batched patient lookup, P-002 falls back to the id.
    await waitFor(() => {
      expect(screen.getByText("Nora Demo")).toBeInTheDocument();
    });
    expect(screen.getByText(/P-002/)).toBeInTheDocument();
    expect(screen.getAllByText("Completed").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("In consultation")).toBeInTheDocument();
    expect(screen.queryByText("Start")).not.toBeInTheDocument();
    expect(screen.getByText("Continue")).toBeInTheDocument();
  });

  it("renders quick actions and profile sidebar", async () => {
    render(<DoctorDashboard />);
    await waitFor(() => {
      expect(screen.getByText("Quick Actions")).toBeInTheDocument();
    });
    expect(screen.getByText("View Schedule")).toBeInTheDocument();
    expect(screen.getByText("Create Prescription")).toBeInTheDocument();
    expect(screen.getByText("Medical Records")).toBeInTheDocument();
    expect(screen.getByText("Profile Info")).toBeInTheDocument();
    expect(screen.getByText("MED-123")).toBeInTheDocument();
  });
});
