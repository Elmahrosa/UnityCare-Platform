"use client";

import { useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import Header from "@/components/shared/Header";
import Footer from "@/components/shared/Footer";
import { ErrorBoundary } from "@/components/shared/ErrorBoundary";
import { getDirection, type Locale } from "@/i18n";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";

interface User {
  id: string;
  email: string;
  full_name: string;
  role: string;
  locale: string;
}

export default function LocaleShell({ locale, children }: { locale: Locale; children: React.ReactNode }) {
  const dir = getDirection(locale);
  const [user, setUser] = useState<User | null>(null);
  const pathname = usePathname();

  useEffect(() => {
    document.documentElement.lang = locale;
    document.documentElement.dir = dir;
  }, [locale, dir]);

  // Re-read the session on every navigation: signing in happens client-side, so
  // a header mounted on the login page would otherwise keep saying "Sign in"
  // until the visitor reloads.
  useEffect(() => {
    const stored = localStorage.getItem("unitycare_token");
    if (!stored) {
      setUser(null);
      return;
    }
    fetch(`${API}/admin/users/me`, { headers: { Authorization: `Bearer ${stored}` } })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((u) => setUser(u))
      .catch(() => {
        localStorage.removeItem("unitycare_token");
        setUser(null);
      });
  }, [pathname]);

  return (
    <div dir={dir} lang={locale}>
      <Header locale={locale} user={user} onLogout={() => { localStorage.removeItem("unitycare_token"); setUser(null); }} />
      <main className="min-h-[calc(100vh-4rem)]"><ErrorBoundary>{children}</ErrorBoundary></main>
      <Footer />
    </div>
  );
}
