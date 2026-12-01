import { Suspense } from "react";
import Link from "next/link";

import { API_BASE as API_URL } from "../lib";
import NotificationBell from "../NotificationBell";

type EconomicEvent = {
  id: number;
  event_date: string;
  country: string;
  category: string;
  title: string;
  importance: string;
  source_name: string;
  notes: string;
};

type SeasonalityRow = {
  sector: string;
  note: string;
  tendency: string[];
};

type SeasonalityGrid = {
  disclaimer: string;
  source_name: string;
  months: string[];
  rows: SeasonalityRow[];
};

type EconomicEventsResponse = {
  events: EconomicEvent[];
  seasonality: SeasonalityGrid;
};

const dateFormat = new Intl.DateTimeFormat("en-IN", {
  timeZone: "UTC",
  day: "numeric",
  month: "short",
  year: "numeric",
});

function formatEventDate(isoDate: string): string {
  const parsed = new Date(`${isoDate}T00:00:00Z`);
  return Number.isNaN(parsed.getTime()) ? isoDate : dateFormat.format(parsed);
}

function tendencyCellClass(val: string): string {
  if (val === "positive") {
    return "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300";
  }
  if (val === "negative") {
    return "bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300";
  }
  return "bg-zinc-100 text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400";
}

function tendencyLabel(val: string): string {
  if (val === "positive") return "+";
  if (val === "negative") return "−";
  return "·";
}

async function loadCalendar(): Promise<EconomicEventsResponse | null> {
  try {
    const response = await fetch(`${API_URL}/api/economic-events?limit=50`, {
      cache: "no-store",
    });
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

export default function CalendarPage() {
  return (
    <Suspense fallback={<p className="py-12 text-center text-sm text-zinc-500">Loading…</p>}>
      <CalendarContent />
    </Suspense>
  );
}

async function CalendarContent() {
  const data = await loadCalendar();

  return (
    <div className="mx-auto w-full max-w-4xl px-4 py-8">
      <header className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Economic Calendar & Seasonality</h1>
          <p className="mt-1 text-sm text-zinc-500">
            Scheduled macro releases (RBI MPC, CPI, WPI, GDP, IIP) and sector seasonality.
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
          The calendar service is not reachable right now. Please try again shortly.
        </p>
      ) : (
        <div className="space-y-8">
          <section>
            <h2 className="mb-3 text-base font-semibold">Upcoming & Recent Releases</h2>
            {data.events.length === 0 ? (
              <p className="rounded-lg border border-zinc-200 p-4 text-sm text-zinc-500 dark:border-zinc-800">
                No scheduled economic events available.
              </p>
            ) : (
              <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
                <table className="min-w-full divide-y divide-zinc-200 text-left text-xs dark:divide-zinc-800">
                  <thead className="bg-zinc-50 text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400">
                    <tr>
                      <th className="px-3 py-2 font-medium">Date</th>
                      <th className="px-3 py-2 font-medium">Event</th>
                      <th className="px-3 py-2 font-medium">Category</th>
                      <th className="px-3 py-2 font-medium">Importance</th>
                      <th className="px-3 py-2 font-medium">Source</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
                    {data.events.map((ev) => (
                      <tr key={ev.id}>
                        <td className="whitespace-nowrap px-3 py-2.5 font-medium text-zinc-800 dark:text-zinc-200">
                          {formatEventDate(ev.event_date)}
                        </td>
                        <td className="px-3 py-2.5">
                          <div className="font-medium text-zinc-900 dark:text-zinc-100">
                            {ev.title}
                          </div>
                          {ev.notes && <div className="mt-0.5 text-[11px] text-zinc-500">{ev.notes}</div>}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-zinc-600 dark:text-zinc-300">
                          {ev.category.replaceAll("_", " ")}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5">
                          <span className="rounded border border-zinc-200 px-1.5 py-0.5 text-[11px] dark:border-zinc-700">
                            {ev.importance}
                          </span>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2.5 text-zinc-500">
                          {ev.source_name}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-base font-semibold">Sector Seasonality Grid</h2>
              <span className="rounded border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 dark:border-amber-700/60 dark:bg-amber-950/50 dark:text-amber-300">
                {data.seasonality.disclaimer || "Historical tendency only — not a forecast"}
              </span>
            </div>

            <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
              <table className="min-w-full divide-y divide-zinc-200 text-center text-xs dark:divide-zinc-800">
                <thead className="bg-zinc-50 text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400">
                  <tr>
                    <th className="px-3 py-2 text-left font-medium">Sector</th>
                    {data.seasonality.months.map((m) => (
                      <th key={m} className="px-2 py-2 font-medium">
                        {m}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
                  {data.seasonality.rows.map((row) => (
                    <tr key={row.sector}>
                      <td className="whitespace-nowrap px-3 py-2 text-left">
                        <div className="font-medium text-zinc-900 dark:text-zinc-100">
                          {row.sector}
                        </div>
                        <div className="text-[11px] text-zinc-500">{row.note}</div>
                      </td>
                      {row.tendency.map((val, idx) => (
                        <td key={`${row.sector}-${idx}`} className="px-1.5 py-2">
                          <span
                            className={`inline-flex h-6 w-6 items-center justify-center rounded font-semibold ${tendencyCellClass(val)}`}
                            title={`${row.sector} · ${data.seasonality.months[idx] ?? idx + 1}: ${val}`}
                          >
                            {tendencyLabel(val)}
                          </span>
                        </td>
                      ))}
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
