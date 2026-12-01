import { Suspense } from "react";
import Link from "next/link";

import { API_BASE as API_URL } from "../lib";
import NotificationBell from "../NotificationBell";

type DailyFlowDay = {
  trade_date: string;
  fii_buy_cr: number | null;
  fii_sell_cr: number | null;
  fii_net_cr: number | null;
  dii_buy_cr: number | null;
  dii_sell_cr: number | null;
  dii_net_cr: number | null;
  combined_net_cr: number | null;
  source_name: string;
  source_url: string;
  is_sample: boolean;
};

type FlowSummary = {
  as_of: string | null;
  latest_fii_net_cr: number | null;
  latest_dii_net_cr: number | null;
  latest_combined_net_cr: number | null;
  rolling_5d_fii_cr: number | null;
  rolling_5d_dii_cr: number | null;
  rolling_20d_fii_cr: number | null;
  rolling_20d_dii_cr: number | null;
  fii_streak_days: number;
  dii_streak_days: number;
  regime_label: string;
};

type FlowsResponse = {
  segment: string;
  as_of: string | null;
  is_sample: boolean;
  source_name: string | null;
  source_url: string | null;
  summary: FlowSummary;
  items: DailyFlowDay[];
};

const inrNumber = new Intl.NumberFormat("en-IN", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

const dateFormat = new Intl.DateTimeFormat("en-IN", {
  timeZone: "UTC",
  day: "numeric",
  month: "short",
  year: "numeric",
});

const shortDateFormat = new Intl.DateTimeFormat("en-IN", {
  timeZone: "UTC",
  day: "numeric",
  month: "short",
});

function formatTradeDate(isoDate: string | null, short = false): string {
  if (!isoDate) return "—";
  const parsed = new Date(`${isoDate}T00:00:00Z`);
  if (Number.isNaN(parsed.getTime())) return isoDate;
  return (short ? shortDateFormat : dateFormat).format(parsed);
}

function formatNetCr(val: number | null, withRupee = false): string {
  if (val === null) return "—";
  const sign = val > 0 ? "+" : val < 0 ? "-" : "";
  const formatted = inrNumber.format(Math.abs(val));
  return `${withRupee ? "₹ " : ""}${sign}${formatted} Cr`;
}

function formatGrossCr(val: number | null): string {
  if (val === null) return "—";
  return `${inrNumber.format(val)} Cr`;
}

function netColorClass(val: number | null): string {
  if (val === null) return "text-zinc-500 dark:text-zinc-400";
  if (val >= 0) return "text-emerald-700 dark:text-emerald-300";
  return "text-rose-700 dark:text-rose-300";
}

function streakBadge(streak: number): { label: string; className: string } {
  if (streak > 0) {
    return {
      label: `${streak}d buy streak`,
      className:
        "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-800/60 dark:bg-emerald-950/50 dark:text-emerald-300",
    };
  }
  if (streak < 0) {
    return {
      label: `${Math.abs(streak)}d sell streak`,
      className:
        "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-800/60 dark:bg-rose-950/50 dark:text-rose-300",
    };
  }
  return {
    label: "Flat",
    className:
      "border-zinc-200 bg-zinc-100 text-zinc-600 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-400",
  };
}

async function loadFlows(): Promise<FlowsResponse | null> {
  try {
    const response = await fetch(`${API_URL}/api/flows?days=30&segment=cash`, {
      cache: "no-store",
    });
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

function DivergingBar({
  label,
  value,
  maxAbs,
  dateLabel,
}: {
  label: string;
  value: number | null;
  maxAbs: number;
  dateLabel: string;
}) {
  const numeric = value ?? 0;
  const pct = Math.min(100, Math.round((Math.abs(numeric) / maxAbs) * 100));
  const isPositive = numeric >= 0;

  return (
    <div
      className="flex items-center gap-2 text-xs"
      aria-label={`${dateLabel} ${label}: ${formatNetCr(value)}`}
    >
      <span className="w-7 shrink-0 font-medium text-zinc-500 dark:text-zinc-400">{label}</span>
      <div className="grid flex-1 grid-cols-2 items-center gap-0.5">
        <div className="flex h-2.5 justify-end overflow-hidden rounded-l bg-zinc-100 dark:bg-zinc-900">
          {value !== null && !isPositive && (
            <div className="h-full rounded-l bg-rose-500 dark:bg-rose-400" style={{ width: `${pct}%` }} />
          )}
        </div>
        <div className="flex h-2.5 justify-start overflow-hidden rounded-r bg-zinc-100 dark:bg-zinc-900">
          {value !== null && isPositive && (
            <div
              className="h-full rounded-r bg-emerald-500 dark:bg-emerald-400"
              style={{ width: `${pct}%` }}
            />
          )}
        </div>
      </div>
      <span className={`w-24 shrink-0 text-right tabular-nums font-medium ${netColorClass(value)}`}>
        {formatNetCr(value)}
      </span>
    </div>
  );
}

export default function FlowsPage() {
  return (
    <Suspense fallback={<p className="py-12 text-center text-sm text-zinc-500">Loading…</p>}>
      <FlowsContent />
    </Suspense>
  );
}

async function FlowsContent() {
  const data = await loadFlows();

  const recentDays = data ? data.items.slice(0, 10) : [];
  const maxAbs = Math.max(
    1,
    ...recentDays.flatMap((d) => [Math.abs(d.fii_net_cr ?? 0), Math.abs(d.dii_net_cr ?? 0)]),
  );

  return (
    <div className="mx-auto w-full max-w-4xl px-4 py-8">
      <header className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">FII / DII Flows</h1>
          <p className="mt-1 text-sm text-zinc-500">
            Daily institutional cash-segment flows, streaks, and rolling totals.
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

      {data === null ? (
        <p className="rounded-md border border-red-300 p-4 text-sm text-red-700 dark:border-red-800 dark:text-red-400">
          The flows service is not reachable right now. Please try again shortly.
        </p>
      ) : data.items.length === 0 ? (
        <div className="rounded-lg border border-zinc-200 p-6 text-sm text-zinc-600 dark:border-zinc-800 dark:text-zinc-400">
          <p className="font-medium text-zinc-800 dark:text-zinc-200">
            No institutional flow records found yet.
          </p>
          <p className="mt-2">
            Load the sample seed or import a CSV from <code className="font-mono">backend/</code>{" "}
            using{" "}
            <code className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-xs dark:bg-zinc-900">
              python -m app.flows.sync
            </code>
            .
          </p>
        </div>
      ) : (
        <div className="space-y-6">
          <section className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-zinc-200 bg-zinc-50/80 px-4 py-3 text-xs text-zinc-600 dark:border-zinc-800 dark:bg-zinc-900/60 dark:text-zinc-300">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span>
                <span className="text-zinc-500 dark:text-zinc-400">As of:</span>{" "}
                <strong className="font-medium">{formatTradeDate(data.as_of)}</strong>
              </span>
              {data.source_name && (
                <span>
                  <span className="text-zinc-500 dark:text-zinc-400">Source:</span>{" "}
                  {data.source_url ? (
                    <a
                      href={data.source_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="font-medium underline underline-offset-2"
                    >
                      {data.source_name}
                    </a>
                  ) : (
                    <span className="font-medium">{data.source_name}</span>
                  )}
                </span>
              )}
              {data.is_sample && (
                <span className="inline-flex items-center rounded border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 dark:border-amber-700/60 dark:bg-amber-950/50 dark:text-amber-300">
                  Sample Data
                </span>
              )}
            </div>
            <span className="text-[11px] text-zinc-500 dark:text-zinc-400">
              Informational only — not investment advice.
            </span>
          </section>

          <section aria-label="Flow summary" className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-950">
              <div className="text-xs text-zinc-500 dark:text-zinc-400">Latest FII Net</div>
              <div
                className={`mt-1 text-lg font-semibold tabular-nums ${netColorClass(data.summary.latest_fii_net_cr)}`}
              >
                {formatNetCr(data.summary.latest_fii_net_cr, true)}
              </div>
              <span
                className={`mt-2 inline-block rounded border px-2 py-0.5 text-[11px] font-medium ${streakBadge(data.summary.fii_streak_days).className}`}
              >
                {streakBadge(data.summary.fii_streak_days).label}
              </span>
            </div>

            <div className="rounded-lg border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-950">
              <div className="text-xs text-zinc-500 dark:text-zinc-400">Latest DII Net</div>
              <div
                className={`mt-1 text-lg font-semibold tabular-nums ${netColorClass(data.summary.latest_dii_net_cr)}`}
              >
                {formatNetCr(data.summary.latest_dii_net_cr, true)}
              </div>
              <span
                className={`mt-2 inline-block rounded border px-2 py-0.5 text-[11px] font-medium ${streakBadge(data.summary.dii_streak_days).className}`}
              >
                {streakBadge(data.summary.dii_streak_days).label}
              </span>
            </div>

            <div className="rounded-lg border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-950">
              <div className="text-xs text-zinc-500 dark:text-zinc-400">5D Rolling (FII / DII)</div>
              <div className="mt-1.5 space-y-1 text-sm tabular-nums">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs text-zinc-500">FII</span>
                  <span className={`font-semibold ${netColorClass(data.summary.rolling_5d_fii_cr)}`}>
                    {formatNetCr(data.summary.rolling_5d_fii_cr)}
                  </span>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs text-zinc-500">DII</span>
                  <span className={`font-semibold ${netColorClass(data.summary.rolling_5d_dii_cr)}`}>
                    {formatNetCr(data.summary.rolling_5d_dii_cr)}
                  </span>
                </div>
              </div>
            </div>

            <div className="rounded-lg border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-950">
              <div className="text-xs text-zinc-500 dark:text-zinc-400">20D Rolling (FII / DII)</div>
              <div className="mt-1.5 space-y-1 text-sm tabular-nums">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs text-zinc-500">FII</span>
                  <span className={`font-semibold ${netColorClass(data.summary.rolling_20d_fii_cr)}`}>
                    {formatNetCr(data.summary.rolling_20d_fii_cr)}
                  </span>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs text-zinc-500">DII</span>
                  <span className={`font-semibold ${netColorClass(data.summary.rolling_20d_dii_cr)}`}>
                    {formatNetCr(data.summary.rolling_20d_dii_cr)}
                  </span>
                </div>
              </div>
              <div className="mt-2 inline-block rounded border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[11px] font-medium text-zinc-700 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-300">
                {data.summary.regime_label}
              </div>
            </div>
          </section>

          <section className="rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
            <h2 className="mb-3 text-sm font-semibold">Recent 10 Trading Days (Diverging Net Flows)</h2>
            <div className="space-y-3">
              {recentDays.map((day) => {
                const dLabel = formatTradeDate(day.trade_date, true);
                return (
                  <div
                    key={day.trade_date}
                    className="grid grid-cols-1 gap-1.5 border-b border-zinc-100 pb-2.5 last:border-b-0 last:pb-0 sm:grid-cols-[72px_1fr] sm:items-center sm:gap-3 dark:border-zinc-800/80"
                  >
                    <div className="text-xs font-medium text-zinc-600 dark:text-zinc-300">
                      {dLabel}
                    </div>
                    <div className="space-y-1">
                      <DivergingBar label="FII" value={day.fii_net_cr} maxAbs={maxAbs} dateLabel={dLabel} />
                      <DivergingBar label="DII" value={day.dii_net_cr} maxAbs={maxAbs} dateLabel={dLabel} />
                    </div>
                  </div>
                );
              })}
            </div>
          </section>

          <section>
            <h2 className="mb-3 text-sm font-semibold">Daily Breakdown ({data.segment})</h2>
            <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
              <table className="min-w-full divide-y divide-zinc-200 text-right text-xs dark:divide-zinc-800">
                <thead className="bg-zinc-50 text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400">
                  <tr>
                    <th className="px-3 py-2 text-left font-medium">Date</th>
                    <th className="px-3 py-2 font-medium">FII Buy</th>
                    <th className="px-3 py-2 font-medium">FII Sell</th>
                    <th className="px-3 py-2 font-medium">FII Net</th>
                    <th className="px-3 py-2 font-medium">DII Buy</th>
                    <th className="px-3 py-2 font-medium">DII Sell</th>
                    <th className="px-3 py-2 font-medium">DII Net</th>
                    <th className="px-3 py-2 font-medium">Combined Net</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-200 tabular-nums dark:divide-zinc-800">
                  {data.items.map((day) => (
                    <tr key={day.trade_date}>
                      <td className="whitespace-nowrap px-3 py-2 text-left font-medium text-zinc-800 dark:text-zinc-200">
                        {formatTradeDate(day.trade_date)}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 text-zinc-600 dark:text-zinc-300">
                        {formatGrossCr(day.fii_buy_cr)}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 text-zinc-600 dark:text-zinc-300">
                        {formatGrossCr(day.fii_sell_cr)}
                      </td>
                      <td className={`whitespace-nowrap px-3 py-2 font-medium ${netColorClass(day.fii_net_cr)}`}>
                        {formatNetCr(day.fii_net_cr)}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 text-zinc-600 dark:text-zinc-300">
                        {formatGrossCr(day.dii_buy_cr)}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 text-zinc-600 dark:text-zinc-300">
                        {formatGrossCr(day.dii_sell_cr)}
                      </td>
                      <td className={`whitespace-nowrap px-3 py-2 font-medium ${netColorClass(day.dii_net_cr)}`}>
                        {formatNetCr(day.dii_net_cr)}
                      </td>
                      <td
                        className={`whitespace-nowrap px-3 py-2 font-semibold ${netColorClass(day.combined_net_cr)}`}
                      >
                        {formatNetCr(day.combined_net_cr)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
