"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTranslation } from "@/hooks/useTranslation";
import { localeHref, locales, type Locale } from "@/i18n";

interface HeaderProps {
  locale: Locale;
  user: { id: string; full_name: string; role: string } | null;
  onLogout: () => void;
}

export default function Header({ locale, user, onLogout }: HeaderProps) {
  const { t } = useTranslation();
  const pathname = usePathname();
  const homeHref = locale === "en" ? "/" : `/${locale}`;
  return (
    <header className="sticky top-0 z-50 border-b border-gray-200 bg-white/95 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-7xl items-center justify-between px-4">
        <a href={homeHref} className="flex items-center gap-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-600 text-sm font-bold text-white">U</div>
          <span className="text-lg font-semibold text-gray-900">UnityCare</span>
        </a>
        <nav className="hidden items-center gap-6 md:flex">
          <a href={`${homeHref}#features`} className="text-sm text-gray-600 hover:text-gray-900">{t.nav.features}</a>
          <a href={`${homeHref}#compliance`} className="text-sm text-gray-600 hover:text-gray-900">{t.nav.compliance}</a>
          <Link href={`/${locale}/trust`} className="text-sm text-gray-600 hover:text-gray-900">{t.nav.trust}</Link>
          {user ? (
            <>
              <a href={`/${locale}/${user.role === "admin" ? "admin" : user.role === "doctor" ? "doctor" : "patient"}`} className="text-sm font-medium text-blue-600 hover:text-blue-700">{t.nav.dashboard}</a>
              <button onClick={onLogout} className="rounded-lg border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50">{t.common.logout}</button>
            </>
          ) : (
            <>
              <Link href={`/${locale}/login`} className="text-sm text-gray-600 hover:text-gray-900">{t.nav.login}</Link>
              <Link href={`/${locale}/register`} className="rounded-lg bg-blue-600 px-4 py-1.5 text-sm text-white hover:bg-blue-700">{t.common.register}</Link>
            </>
          )}
          <div className="flex items-center gap-2 border-s border-gray-200 ps-4">
            {locales.map((l) => (
              <a
                key={l.code}
                href={localeHref(l.code, pathname)}
                hrefLang={l.code}
                lang={l.code}
                dir={l.dir}
                aria-current={l.code === locale ? "true" : undefined}
                className={
                  l.code === locale
                    ? "text-sm font-medium text-gray-900"
                    : "text-sm text-gray-500 hover:text-gray-700"
                }
              >
                {l.label}
              </a>
            ))}
          </div>
        </nav>
      </div>
    </header>
  );
}
