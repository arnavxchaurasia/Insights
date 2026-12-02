import { Suspense } from "react";
import Link from "next/link";

import { API_BASE as API_URL } from "../lib";
import NotificationBell from "../NotificationBell";

type InstrumentRef = {
  nse_symbol: string | null;
  bse_code: string | null;
  company_name: string;
  mcap_tier: string;
};

type CorporateAction = {
  id: number;
  action_type: string;
  amount_or_ratio: string;
  ex_date: string | null;
  record_date: string | null;
  headline: string;
  source_url: string;
  created_at: string;
  instrument: InstrumentRef | null;
};

type OrderCapexEvent = {
  id: number;
  event_kind: string;
  value_cr: number | null;
  materiality_pct: number | null;
  material_order: boolean;
  headline: string;
  source_url: string;
  created_at: string;
  instrument: InstrumentRef | null;
};

type InsiderActivity = {
  id: number;
  activity_type: string;
  party_name: string;
  value_cr: number | null;
  disclosed_at: string;
  headline: string;
  source_url: string;
  instrument: InstrumentRef | null;
};

const ACTION_TYPES = [
  { key: "", label: "All Actions" },
  { key: "dividend", label: "Dividend" },
  { key: "buyback", label: "Buyback" },
  { key: "bonus", label: "Bonus" },
  { key: "split", label: "Split" },
  { key: "demerger", label: "Demerger" },
  { key: "rights", label: "Rights" },
  { key: "ipo", label: "IPO" },
  { key: "qip", label: "QIP" },
  { key: "fpo", label: "FPO" },
  { key: "ofs", label: "OFS" },
  { key: "preferential", label: "Preferential" },
];

function first(value: string | string[] | undefined): string {
  return (Array.isArray(value) ? value[0] : value) ?? "";
}

async function fetchJson<T>(url: string): Promise<T | null> {
  try {
    const response = await fetch(url, { cache: "no-store" });
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

function actionsHref(actionType: string, materialOnly: boolean): string {
  const params = new URLSearchParams();
  if (actionType) params.set("action_type", actionType);
  if (materialOnly) params.set("material_only", "true");
  const q = params.toString();
  return q ? `/actions?${q}` : "/actions";
}

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default function ActionsPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <Suspense fallback={<p className="py-12 text-center text-sm text-zinc-500">Loading…</p>}>
      <ActionsContent searchParams={searchParams} />
    </Suspense>
  );
}

async function ActionsContent({ searchParams }: { searchParams: SearchParams }) {
  const sp = await searchParams;
  const actionType = first(sp.action_type);
  const materialOnly = first(sp.material_only) === "true";

  const actionParams = new URLSearchParams({ limit: "30" });
  if (actionType) actionParams.set("action_type", actionType);

  const capexParams = new URLSearchParams({ limit: "30" });
  if (materialOnly) capexParams.set("material_only", "true");

  const [actions, orderCapex, insider] = await Promise.all([
    fetchJson<CorporateAction[]>(`${API_URL}/api/actions?${actionParams}`),
    fetchJson<OrderCapexEvent[]>(`${API_URL}/api/order-capex?${capexParams}`),
    fetchJson<InsiderActivity[]>(`${API_URL}/api/insider-activity?limit=30`),
  ]);

  const unreachable = actions === null && orderCapex === null && insider === null;

  return (
    <div className="mx-auto w-full max-w-4xl px-4 py-8">
      <header className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">
            Corporate Actions, Orders & Insider Footprint
          </h1>
          <p className="mt-1 text-sm text-zinc-500">
            Exchange-disclosed corporate actions, material order/capex wins, and promoter/bulk deals.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link
            href="/"
            className="rounded-md border border-zinc-300 px-3 py-1.5 text-sm hover:border-zinc-500 dark:border-zinc-700"
          >
            ← Feed
          </Link>
          <NotificationBell />
        </div>
      </header>

      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <nav className="flex flex-wrap gap-1.5">
          {ACTION_TYPES.map((t) => (
            <Link
              key={t.key}
              href={actionsHref(t.key, materialOnly)}
              className={`rounded-full border px-3 py-1 text-xs ${
                t.key === actionType
                  ? "border-foreground bg-foreground text-background"
                  : "border-zinc-300 hover:border-zinc-500 dark:border-zinc-700"
              }`}
            >
              {t.label}
            </Link>
          ))}
        </nav>
        <Link
          href={actionsHref(actionType, !materialOnly)}
          className={`rounded-full border px-3 py-1 text-xs transition-colors ${
            materialOnly
              ? "border-emerald-600 bg-emerald-50 text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-950/40 dark:text-emerald-300"
              : "border-zinc-300 text-zinc-600 hover:border-zinc-500 dark:border-zinc-700 dark:text-zinc-400"
          }`}
        >
          {materialOnly ? "✓ Material Orders (>=10%)" : "Material Orders (>=10%)"}
        </Link>
      </div>

      {unreachable ? (
        <p className="rounded-md border border-red-300 p-4 text-sm text-red-700 dark:border-red-800 dark:text-red-400">
          The corporate actions service is not reachable right now. Please try again shortly.
        </p>
      ) : (
        <div className="space-y-8">
          <section>
            <h2 className="mb-3 text-base font-semibold">Corporate Actions</h2>
            {!actions || actions.length === 0 ? (
              <p className="rounded-lg border border-zinc-200 p-4 text-xs text-zinc-500 dark:border-zinc-800">
                No corporate actions match the current filter.
              </p>
            ) : (
              <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
                <table className="min-w-full divide-y divide-zinc-200 text-left text-xs dark:divide-zinc-800">
                  <thead className="bg-zinc-50 text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400">
                    <tr>
                      <th className="px-3 py-2 font-medium">Company</th>
                      <th className="px-3 py-2 font-medium">Type</th>
                      <th className="px-3 py-2 font-medium">Amount / Ratio</th>
                      <th className="px-3 py-2 font-medium">Disclosure</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
                    {actions.map((item) => (
                      <tr key={item.id}>
                        <td className="whitespace-nowrap px-3 py-2.5 font-medium">
                          {item.instrument?.nse_symbol ?? item.instrument?.company_name ?? "—"}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 capitalize">
                          {item.action_type}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5">
                          {item.amount_or_ratio || "—"}
                        </td>
                        <td className="px-3 py-2.5">
                          {item.source_url ? (
                            <a
                              href={item.source_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="hover:underline"
                            >
                              {item.headline}
                            </a>
                          ) : (
                            item.headline
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section>
            <h2 className="mb-3 text-base font-semibold">Order-Book & Capex Materiality</h2>
            {!orderCapex || orderCapex.length === 0 ? (
              <p className="rounded-lg border border-zinc-200 p-4 text-xs text-zinc-500 dark:border-zinc-800">
                No order-win or capex disclosures match the current filter.
              </p>
            ) : (
              <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
                <table className="min-w-full divide-y divide-zinc-200 text-left text-xs dark:divide-zinc-800">
                  <thead className="bg-zinc-50 text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400">
                    <tr>
                      <th className="px-3 py-2 font-medium">Company</th>
                      <th className="px-3 py-2 font-medium">Kind</th>
                      <th className="px-3 py-2 font-medium">Value (Cr)</th>
                      <th className="px-3 py-2 font-medium">Materiality</th>
                      <th className="px-3 py-2 font-medium">Headline</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
                    {orderCapex.map((ev) => (
                      <tr key={ev.id}>
                        <td className="whitespace-nowrap px-3 py-2.5 font-medium">
                          {ev.instrument?.nse_symbol ?? ev.instrument?.company_name ?? "—"}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5">
                          {ev.event_kind.replaceAll("_", " ")}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 tabular-nums">
                          {ev.value_cr !== null ? `₹ ${ev.value_cr.toLocaleString("en-IN")} Cr` : "—"}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5">
                          {ev.materiality_pct !== null ? `${ev.materiality_pct}%` : "—"}
                          {ev.material_order && (
                            <span className="ml-1.5 rounded border border-emerald-300 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300">
                              Material
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2.5">{ev.headline}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section>
            <h2 className="mb-3 text-base font-semibold">Insider, Promoter & Bulk Deals</h2>
            {!insider || insider.length === 0 ? (
              <p className="rounded-lg border border-zinc-200 p-4 text-xs text-zinc-500 dark:border-zinc-800">
                No insider or bulk/block deal disclosures recorded yet.
              </p>
            ) : (
              <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
                <table className="min-w-full divide-y divide-zinc-200 text-left text-xs dark:divide-zinc-800">
                  <thead className="bg-zinc-50 text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400">
                    <tr>
                      <th className="px-3 py-2 font-medium">Company</th>
                      <th className="px-3 py-2 font-medium">Activity</th>
                      <th className="px-3 py-2 font-medium">Value (Cr)</th>
                      <th className="px-3 py-2 font-medium">Headline</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
                    {insider.map((row) => (
                      <tr key={row.id}>
                        <td className="whitespace-nowrap px-3 py-2.5 font-medium">
                          {row.instrument?.nse_symbol ?? row.party_name ?? "—"}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5">
                          {row.activity_type.replaceAll("_", " ")}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 tabular-nums">
                          {row.value_cr !== null ? `₹ ${row.value_cr.toLocaleString("en-IN")} Cr` : "—"}
                        </td>
                        <td className="px-3 py-2.5">{row.headline}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <p className="text-[11px] text-zinc-500">Informational only — not investment advice.</p>
        </div>
      )}
    </div>
  );
}
