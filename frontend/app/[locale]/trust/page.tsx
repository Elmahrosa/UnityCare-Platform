"use client";

import { useEffect, useState } from "react";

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

const shortHash = (hash: string | null) => (hash ? `${hash.slice(0, 12)}…` : "genesis");

export default function TrustPage() {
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
        <h1 className="text-2xl font-bold text-gray-900">Trust ledger</h1>
        <p className="mt-3 text-sm text-gray-500">
          The public trust view is not enabled on this installation.
        </p>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-6xl px-4 py-10 space-y-8">
      <div>
        <h1 className="text-3xl font-bold text-gray-900">Trust ledger</h1>
        <p className="mt-2 max-w-3xl text-sm text-gray-500">
          Every consent action, record access and administrative event is appended to a hash-chained
          log. Each entry carries the hash of the entry before it, so the chain can be checked end to
          end without trusting the vendor. This is the demo installation&apos;s log, live.
        </p>
      </div>

      {view === "unavailable" ? (
        <p className="rounded-lg border border-gray-200 bg-white px-4 py-3 text-sm text-gray-500">
          The ledger could not be loaded from this installation.
        </p>
      ) : null}

      <section className="rounded-2xl border border-gray-200 bg-white p-6">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-semibold text-gray-900">Audit trail</h2>
          {view === "ready" ? (
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium ${
                chainValid ? "bg-green-100 text-green-700" : "bg-red-100 text-red-700"
              }`}
            >
              <span aria-hidden="true">{chainValid ? "✓" : "✕"}</span>
              {chainValid ? "Chain verified" : "Chain could not be verified"}
            </span>
          ) : null}
        </div>

        {view === "loading" ? (
          <p className="py-6 text-center text-sm text-gray-500">Loading the ledger…</p>
        ) : entries.length === 0 ? (
          <p className="py-6 text-center text-sm text-gray-500">No ledger entries yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-gray-200 text-xs uppercase tracking-wide text-gray-500">
                  <th className="py-2 pe-4 font-medium">Action</th>
                  <th className="py-2 pe-4 font-medium">Actor</th>
                  <th className="py-2 pe-4 font-medium">Resource</th>
                  <th className="py-2 pe-4 font-medium">Time</th>
                  <th className="py-2 font-medium">Hash</th>
                </tr>
              </thead>
              <tbody>
                {entries.map((entry) => (
                  <tr key={entry.event_hash} className="border-b border-gray-50 last:border-0">
                    <td className="py-3 pe-4 font-medium text-gray-900">{entry.action}</td>
                    <td className="py-3 pe-4 text-gray-600">{entry.actor_email || "system"}</td>
                    <td className="py-3 pe-4 text-gray-600">
                      {entry.resource_type}
                      {entry.resource_id ? ` / ${entry.resource_id.slice(0, 8)}` : ""}
                    </td>
                    <td className="py-3 pe-4 whitespace-nowrap text-gray-500">
                      {new Date(entry.timestamp).toLocaleString()}
                    </td>
                    <td className="py-3 font-mono text-xs text-gray-500" title={entry.event_hash}>
                      {shortHash(entry.event_hash)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="rounded-2xl border border-gray-200 bg-white p-6">
        <h2 className="mb-1 text-lg font-semibold text-gray-900">Consent register</h2>
        <p className="mb-4 text-sm text-gray-500">
          Versioned consent directives, with no patient identity attached.
        </p>
        {view === "loading" ? (
          <p className="py-6 text-center text-sm text-gray-500">Loading consents…</p>
        ) : consents.length === 0 ? (
          <p className="py-6 text-center text-sm text-gray-500">No consent records yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-gray-200 text-xs uppercase tracking-wide text-gray-500">
                  <th className="py-2 pe-4 font-medium">Purpose</th>
                  <th className="py-2 pe-4 font-medium">Status</th>
                  <th className="py-2 pe-4 font-medium">Jurisdiction</th>
                  <th className="py-2 font-medium">Granted</th>
                </tr>
              </thead>
              <tbody>
                {consents.map((consent, index) => (
                  <tr
                    key={`${consent.purpose}-${consent.created_at}-${index}`}
                    className="border-b border-gray-50 last:border-0"
                  >
                    <td className="py-3 pe-4">
                      <span className="inline-block rounded-full bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-700">
                        {consent.purpose}
                      </span>
                    </td>
                    <td className="py-3 pe-4">
                      <span
                        className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${
                          consent.status === "active"
                            ? "bg-green-100 text-green-700"
                            : "bg-gray-100 text-gray-600"
                        }`}
                      >
                        {consent.status}
                      </span>
                    </td>
                    <td className="py-3 pe-4 text-gray-600">{consent.jurisdiction}</td>
                    <td className="py-3 whitespace-nowrap text-gray-500">
                      {new Date(consent.created_at).toLocaleDateString()}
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
