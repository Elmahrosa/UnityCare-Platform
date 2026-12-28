"use client";

import { useEffect, useState } from "react";
import { useTranslation } from "@/hooks/useTranslation";
import type { Locale } from "@/i18n";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";

interface LedgerEntry {
  action: string;
  resource_type: string;
  resource_id: string | null;
  actor_email: string | null;
  timestamp: string;
  event_hash: string;
  previous_hash: string | null;
}

interface ConsentRow {
  purpose: string;
  status: string;
  jurisdiction: string;
  version: number;
  created_at: string;
  expires_at: string | null;
}

type View = "loading" | "disabled" | "ready" | "unavailable";

const shortHash = (hash: string | null, fallback: string) =>
  hash ? `${hash.slice(0, 12)}…` : fallback;

/**
 * Dates follow the page locale rather than the visitor's browser, and Arabic
 * keeps Latin digits so a timestamp reads the same as the hashes beside it.
 */
const dateLocales: Record<Locale, string | undefined> = {
  en: undefined,
  ar: "ar-EG-u-nu-latn",
  id: "id-ID",
};

/** Arabic reads the clock as 24 hours, so there is no AM/PM marker to place. */
const dateTimeOptions: Record<Locale, Intl.DateTimeFormatOptions | undefined> = {
  en: undefined,
  ar: { hour12: false },
  id: undefined,
};

export default function TrustPage() {
  const { t, locale } = useTranslation();
  const dateLocale = dateLocales[locale];
  // The Arabic pattern carries right-to-left marks around its separators; they
  // are invisible on their own but fight the LTR isolation the cells use.
  const stripBidiMarks = (value: string) => value.replace(/[\u200e\u200f\u061c]/g, "");
  const formatDateTime = (value: string) =>
    stripBidiMarks(new Date(value).toLocaleString(dateLocale, dateTimeOptions[locale]));
  const formatDate = (value: string) =>
    stripBidiMarks(new Date(value).toLocaleDateString(dateLocale));
  // Ledger and consent values arrive as tokens; show the reader a label and
  // keep the token itself on hover.
  const purposeLabel = (token: string) => t.trustPage.purposes[token] ?? token;
  const statusLabel = (token: string) => t.trustPage.statuses[token] ?? token;
  const [view, setView] = useState<View>("loading");
  const [chainValid, setChainValid] = useState(false);
  const [entries, setEntries] = useState<LedgerEntry[]>([]);
  const [consents, setConsents] = useState<ConsentRow[]>([]);

  useEffect(() => {
    let cancelled = false;

    async function load() {
      const [ledgerRes, consentsRes] = await Promise.all([
        fetch(`${API}/demo/ledger`),
        fetch(`${API}/demo/consents`),
      ]);
      if (cancelled) return;
      // A closed installation has no such route: say so, do not shout error.
      if (ledgerRes.status === 404 || consentsRes.status === 404) {
        setView("disabled");
        return;
      }
      if (!ledgerRes.ok || !consentsRes.ok) {
        setView("unavailable");
        return;
      }
      const ledger = await ledgerRes.json();
      const consentRows = await consentsRes.json();
      if (cancelled) return;
      setChainValid(Boolean(ledger.chain_valid));
      setEntries(Array.isArray(ledger.events) ? ledger.events : []);
      setConsents(Array.isArray(consentRows) ? consentRows : []);
      setView("ready");
    }

    load().catch(() => {
      if (!cancelled) setView("unavailable");
    });
    return () => {
      cancelled = true;
    };
  }, []);

  if (view === "disabled") {
    return (
      <div className="mx-auto max-w-3xl px-4 py-16">
        <h1 className="text-2xl font-bold text-gray-900">{t.trustPage.title}</h1>
        <p className="mt-3 text-sm text-gray-500">{t.trustPage.disabled}</p>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-6xl px-4 py-10 space-y-8">
      <div>
        <h1 className="text-3xl font-bold text-gray-900">{t.trustPage.title}</h1>
        <p className="mt-2 max-w-3xl text-sm text-gray-500">{t.trustPage.intro}</p>
      </div>

      {view === "unavailable" ? (
        <p className="rounded-lg border border-gray-200 bg-white px-4 py-3 text-sm text-gray-500">
          {t.trustPage.unavailable}
        </p>
      ) : null}

      <section className="rounded-2xl border border-gray-200 bg-white p-6">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-semibold text-gray-900">{t.trustPage.auditTrail}</h2>
          {view === "ready" ? (
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium ${
                chainValid ? "bg-green-100 text-green-700" : "bg-red-100 text-red-700"
              }`}
            >
              <span aria-hidden="true">{chainValid ? "✓" : "✕"}</span>
              {chainValid ? t.trustPage.chainVerified : t.trustPage.chainFailed}
            </span>
          ) : null}
        </div>

        {view === "loading" ? (
          <p className="py-6 text-center text-sm text-gray-500">{t.trustPage.loadingLedger}</p>
        ) : entries.length === 0 ? (
          <p className="py-6 text-center text-sm text-gray-500">{t.trustPage.emptyLedger}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-gray-200 text-xs uppercase tracking-wide text-gray-500">
                  <th className="py-2 pe-4 font-medium">{t.trustPage.columns.action}</th>
                  <th className="py-2 pe-4 font-medium">{t.trustPage.columns.actor}</th>
                  <th className="py-2 pe-4 font-medium">{t.trustPage.columns.resource}</th>
                  <th className="py-2 pe-4 font-medium">{t.trustPage.columns.time}</th>
                  <th className="py-2 font-medium">{t.trustPage.columns.hash}</th>
                </tr>
              </thead>
              <tbody>
                {entries.map((entry) => (
                  <tr key={entry.event_hash} className="border-b border-gray-50 last:border-0">
                    <td className="py-3 pe-4 font-medium text-gray-900">{entry.action}</td>
                    <td className="py-3 pe-4 text-gray-600">{entry.actor_email || t.trustPage.system}</td>
                    <td className="py-3 pe-4 text-gray-600">
                      {entry.resource_type}
                      {entry.resource_id ? ` / ${entry.resource_id}` : ""}
                    </td>
                    <td className="py-3 pe-4 whitespace-nowrap text-gray-500">
                      <span dir="ltr" style={{ unicodeBidi: "isolate" }}>
                        {formatDateTime(entry.timestamp)}
                      </span>
                    </td>
                    <td className="py-3 font-mono text-xs text-gray-500" title={entry.event_hash}>
                      {entry.event_hash ? (
                        <span dir="ltr" style={{ unicodeBidi: "isolate" }}>
                          {shortHash(entry.event_hash, t.trustPage.genesis)}
                        </span>
                      ) : (
                        t.trustPage.genesis
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="rounded-2xl border border-gray-200 bg-white p-6">
        <h2 className="mb-1 text-lg font-semibold text-gray-900">{t.trustPage.consentRegister}</h2>
        <p className="mb-4 text-sm text-gray-500">{t.trustPage.consentSubtitle}</p>
        {view === "loading" ? (
          <p className="py-6 text-center text-sm text-gray-500">{t.trustPage.loadingConsents}</p>
        ) : consents.length === 0 ? (
          <p className="py-6 text-center text-sm text-gray-500">{t.trustPage.emptyConsents}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-gray-200 text-xs uppercase tracking-wide text-gray-500">
                  <th className="py-2 pe-4 font-medium">{t.trustPage.columns.purpose}</th>
                  <th className="py-2 pe-4 font-medium">{t.trustPage.columns.status}</th>
                  <th className="py-2 pe-4 font-medium">{t.trustPage.columns.jurisdiction}</th>
                  <th className="py-2 font-medium">{t.trustPage.columns.granted}</th>
                </tr>
              </thead>
              <tbody>
                {consents.map((consent, index) => (
                  <tr
                    key={`${consent.purpose}-${consent.created_at}-${index}`}
                    className="border-b border-gray-50 last:border-0"
                  >
                    <td className="py-3 pe-4">
                      <span
                        className="inline-block rounded-full bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-700"
                        title={consent.purpose}
                      >
                        {purposeLabel(consent.purpose)}
                      </span>
                    </td>
                    <td className="py-3 pe-4">
                      <span
                        className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${
                          consent.status === "active"
                            ? "bg-green-100 text-green-700"
                            : "bg-gray-100 text-gray-600"
                        }`}
                        title={consent.status}
                      >
                        {statusLabel(consent.status)}
                      </span>
                    </td>
                    <td className="py-3 pe-4 text-gray-600">{consent.jurisdiction}</td>
                    <td className="py-3 whitespace-nowrap text-gray-500">
                      <span dir="ltr" style={{ unicodeBidi: "isolate" }}>
                        {formatDate(consent.created_at)}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
