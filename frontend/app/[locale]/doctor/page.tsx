"use client";

import { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/hooks/useAuth";
import { useTranslation } from "@/hooks/useTranslation";
import { appointmentApi, authApi, patientApi } from "@/lib/api";
import { DashboardSkeleton } from "@/components/shared/Skeleton";

interface DoctorProfile {
  specialization: string;
  rating: number;
  licenseNumber: string;
  yearsOfExperience: number;
  consultationFee: number;
  totalConsultations: number;
  user?: Record<string, unknown>;
}

interface Appointment {
  id: string;
  _id?: string;
  patientId?: string;
  patient: string;
  doctorId: string;
  status: string;
  reason?: string;
  date: string;
  scheduledAt: string;
  notes?: string;
}

/** The appointments API speaks snake_case; the view below speaks camelCase. */
function normalizeAppointment(row: Record<string, unknown>): Appointment {
  const text = (value: unknown) => (typeof value === "string" ? value : "");
  return {
    id: text(row.id),
    _id: text(row._id),
    patientId: text(row.patientId) || text(row.patient_id),
    patient: text(row.patient),
    doctorId: text(row.doctorId) || text(row.doctor_id),
    status: text(row.status),
    reason: text(row.reason),
    notes: text(row.notes),
    date: text(row.date) || text(row.scheduled_at),
    scheduledAt: text(row.scheduledAt) || text(row.scheduled_at),
  };
}

/** FHIR name for a patient resource, empty when the record carries none. */
function fhirDisplayName(resource: unknown): string {
  if (!resource || typeof resource !== "object") return "";
  const names = (resource as Record<string, unknown>).name;
  const first = Array.isArray(names) ? (names[0] as Record<string, unknown> | undefined) : undefined;
  if (!first) return "";
  if (typeof first.text === "string" && first.text.trim()) return first.text.trim();
  const given = Array.isArray(first.given) ? first.given.filter((part) => typeof part === "string").join(" ") : "";
  const family = typeof first.family === "string" ? first.family : "";
  return [given, family].filter(Boolean).join(" ").trim();
}

export default function DoctorDashboard() {
  const { t, locale } = useTranslation();
  const { user } = useAuth();
  const router = useRouter();
  const [profile, setProfile] = useState<DoctorProfile | null>(null);
  const [queue, setQueue] = useState<Appointment[]>([]);
  const [patientNames, setPatientNames] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function load() {
      try {
        const [meRes, queueRes, patientsRes] = await Promise.allSettled([
          authApi.me(),
          user?.id ? appointmentApi.getByDoctor(user.id) : Promise.resolve([]),
          patientApi.list(100),
        ]);

        if (meRes.status === "fulfilled" && meRes.value) {
          const val = meRes.value as Record<string, unknown>;
          setProfile((val.user as DoctorProfile) || (val as unknown as DoctorProfile));
        }
        if (queueRes.status === "fulfilled" && queueRes.value) {
          const val = queueRes.value as Record<string, unknown> | Appointment[];
          const rows = Array.isArray(val) ? val : ((val.appointments as Appointment[]) || []);
          setQueue(rows.map((row) => normalizeAppointment(row as unknown as Record<string, unknown>)));
        }
        if (patientsRes.status === "fulfilled" && Array.isArray(patientsRes.value)) {
          // One lookup for the whole queue: appointment rows carry patient_id only.
          const byUserId: Record<string, string> = {};
          for (const patient of patientsRes.value as Array<Record<string, unknown>>) {
            const name = fhirDisplayName(patient.fhir_resource);
            const userId = typeof patient.user_id === "string" ? patient.user_id : "";
            if (userId && name) byUserId[userId] = name;
          }
          setPatientNames(byUserId);
        }
      } catch (err) {
        console.error("Failed to load dashboard data", err);
      } finally {
        setLoading(false);
      }
    }
    load();
  }, [user?.id]);

  const todayAppointments = queue.filter(
    (apt) => new Date(apt.date || apt.scheduledAt).toDateString() === new Date().toDateString()
  ) || [];

  const completedToday = todayAppointments.filter((apt) => apt.status === "completed").length;
  const statusLabels: Record<string, string> = t.doctor.status;
  const statusLabel = (status: string) => statusLabels[status] || status.replace(/_/g, " ");
  // Only show profile rows that carry a real value.
  const profileRows = [
    { label: t.doctor.license, value: profile?.licenseNumber },
    {
      label: t.doctor.experience,
      value: profile?.yearsOfExperience ? `${profile.yearsOfExperience} ${t.doctor.years}` : "",
    },
    { label: t.doctor.consultationFee, value: profile?.consultationFee ? `$${profile.consultationFee}` : "" },
  ].filter((row) => {
    const text = String(row.value ?? "").trim();
    return text !== "" && text !== "N/A" && text !== "0" && text !== "$0";
  });
  // The account record carries the display name as full_name.
  const clinicianName = user?.full_name || (user?.name ? `Dr. ${user.name}` : t.doctor.dashboard);

  if (loading) return <DashboardSkeleton />;

  return (
    <div className="mx-auto max-w-6xl px-4 py-8 space-y-6">
      <div className="flex justify-between items-center">
        <div>
          <h1 className="text-3xl font-bold text-gray-900">{clinicianName}</h1>
          <p className="text-gray-500 mt-1">{profile?.specialization || t.doctor.specialization}</p>
        </div>
        {profile?.rating ? (
          <div className="text-right">
            <p className="text-sm text-gray-500">{t.doctor.rating}</p>
            <p className="text-2xl font-bold text-yellow-500">★ {profile.rating}</p>
          </div>
        ) : null}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <div className="rounded-2xl border border-gray-200 bg-white p-6">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm text-gray-500">{t.doctor.todayPatients}</p>
              <p className="text-2xl font-bold text-gray-900">{todayAppointments.length}</p>
            </div>
            <svg className="w-8 h-8 text-blue-500" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M17 20h5v-2a3 3 0 00-5.356-1.857M17 20H7m10 0v-2c0-.656-.126-1.283-.356-1.857M7 20H2v-2a3 3 0 015.356-1.857M7 20v-2c0-.656.126-1.283.356-1.857m0 0a5.002 5.002 0 019.288 0M15 7a3 3 0 11-6 0 3 3 0 016 0z" />
            </svg>
          </div>
        </div>

        <div className="rounded-2xl border border-gray-200 bg-white p-6">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm text-gray-500">{t.doctor.completed}</p>
              <p className="text-2xl font-bold text-gray-900">{completedToday}</p>
            </div>
            <svg className="w-8 h-8 text-green-500" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
          </div>
        </div>

        <div className="rounded-2xl border border-gray-200 bg-white p-6">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm text-gray-500">{t.doctor.inProgress}</p>
              <p className="text-2xl font-bold text-gray-900">
                {todayAppointments.filter((apt) => apt.status === "in_progress").length}
              </p>
            </div>
            <svg className="w-8 h-8 text-orange-500" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
          </div>
        </div>

        <div className="rounded-2xl border border-gray-200 bg-white p-6">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm text-gray-500">{t.doctor.totalConsultations}</p>
              <p className="text-2xl font-bold text-gray-900">{profile?.totalConsultations || 0}</p>
            </div>
            <svg className="w-8 h-8 text-purple-500" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2">
          <div className="rounded-2xl border border-gray-200 bg-white p-6">
            <h2 className="text-lg font-semibold text-gray-900 mb-1">{t.doctor.patientQueue}</h2>
            <p className="text-sm text-gray-500 mb-4">{t.doctor.todayAppointments}</p>
            {todayAppointments.length > 0 ? (
              <div className="space-y-3">
                {todayAppointments.map((apt) => (
                  <div key={apt.id || apt._id} className="flex items-center justify-between p-4 border border-gray-200 rounded-lg hover:bg-gray-50 transition">
                    <div className="flex-1">
                      <p className="font-medium text-gray-900">
                        {patientNames[apt.patientId || ""] || `${t.doctor.patientId}: ${apt.patientId || apt.patient}`}
                      </p>
                      <p className="text-sm text-gray-500">{new Date(apt.date || apt.scheduledAt).toLocaleTimeString()}</p>
                      <p className="text-xs text-gray-400 mt-1">{apt.reason || apt.notes || t.doctor.generalConsultation}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${
                        apt.status === "completed" ? "bg-green-100 text-green-700" :
                        apt.status === "in_progress" ? "bg-blue-100 text-blue-700" :
                        "bg-gray-100 text-gray-600"
                      }`}>{statusLabel(apt.status)}</span>
                      {apt.status !== "completed" && (
                        <button className="rounded-lg bg-blue-600 px-3 py-1.5 text-xs text-white hover:bg-blue-700">
                          {apt.status === "in_consultation" ? t.doctor.continue : t.doctor.start}
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-gray-500 text-center py-8">{t.doctor.noAppointments}</p>
            )}
          </div>
        </div>

        <div className="space-y-4">
          <div className="rounded-2xl border border-gray-200 bg-white p-6">
            <h2 className="text-lg font-semibold text-gray-900 mb-4">{t.doctor.quickActions}</h2>
            <div className="space-y-3">
              <button onClick={() => router.push(`/${locale}/doctor`)} className="w-full text-left rounded-lg bg-blue-50 px-4 py-2 text-sm font-medium text-blue-600 hover:bg-blue-100">{t.doctor.viewSchedule}</button>
              <button onClick={() => router.push(`/${locale}/doctor`)} className="w-full text-left rounded-lg bg-green-50 px-4 py-2 text-sm font-medium text-green-600 hover:bg-green-100">{t.doctor.createPrescription}</button>
              <button onClick={() => router.push(`/${locale}/doctor`)} className="w-full text-left rounded-lg bg-purple-50 px-4 py-2 text-sm font-medium text-purple-600 hover:bg-purple-100">{t.doctor.medicalRecords}</button>
            </div>
          </div>

          {profileRows.length > 0 && (
            <div className="rounded-2xl border border-gray-200 bg-white p-6">
              <h2 className="text-lg font-semibold text-gray-900 mb-4">{t.doctor.profileInfo}</h2>
              <div className="space-y-3 text-sm">
                {profileRows.map((row) => (
                  <div key={row.label}>
                    <p className="text-gray-500">{row.label}</p>
                    <p className="font-medium text-gray-900">{row.value}</p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
