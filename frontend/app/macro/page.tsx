"use client";

import { Suspense, useEffect, useState } from "react";
import { API_BASE } from "../lib";

interface MacroTickItem {
  symbol: string;
  name: string;
  asset_class: string;
  region: string;
  trade_date: string;
  close: number;
  change_pct: number | null;
  source_name: string;
}

interface RegimeFlag {
  flag: string;
  symbol: string;
  value: number;
  detail: string;
}

interface CommodityImpact {
  symbol: string;
  name: string;
  close: number;
  change_pct: number | null;
  direction: string;
  beneficiary_sectors: string[];
  margin_headwind_sectors: string[];
}

interface MacroPayload {
  as_of: string | null;
  source: string;
  disclaimer: string;
  ticks: MacroTickItem[];
  regime_flags: RegimeFlag[];
  commodity_impacts: CommodityImpact[];
}

function MacroContent() {
  const [data, setData] = useState<MacroPayload | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      try {
        const res = await fetch(`${API_BASE}/api/macro`);
        if (active && res.ok) {
          setData(await res.json());
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    load();
    return () => {
      active = false;
    };
  }, []);

  if (loading) {
    return <p className="py-12 text-center text-sm text-zinc-500">Loading macro regime…</p>;
  }

  return (
    <main className="mx-auto max-w-6xl px-4 py-8">
      <div className="mb-6">
        <h1 className="text-2xl font-semibold text-zinc-900 dark:text-zinc-100">
          Macro, Rates &amp; Commodities
        </h1>
        <p className="text-sm text-zinc-500">
          As of {data?.as_of || "—"} · Source: {data?.source || "FRED"} ·{" "}
          {data?.disclaimer || "Informational only — not investment advice."}
        </p>
      </div>

      <section className="mb-8">
        <h2 className="mb-3 text-lg font-medium text-zinc-800 dark:text-zinc-200">
          Active Regime Flags ({data?.regime_flags.length ?? 0})
        </h2>
        {!data?.regime_flags.length ? (
          <p className="text-sm text-zinc-500">No elevated macro regime flags active.</p>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {data.regime_flags.map((f) => (
              <div
                key={f.flag}
                className="rounded-lg border border-amber-300 bg-amber-50/40 p-4 dark:border-amber-800 dark:bg-amber-950/20"
              >
                <div className="text-sm font-semibold text-amber-900 dark:text-amber-300">
                  {f.flag}
                </div>
                <div className="mt-1 text-xs text-zinc-600 dark:text-zinc-400">{f.detail}</div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="mb-8">
        <h2 className="mb-3 text-lg font-medium text-zinc-800 dark:text-zinc-200">
          Latest Macro Ticks ({data?.ticks.length ?? 0})
        </h2>
        {!data?.ticks.length ? (
          <p className="text-sm text-zinc-500">No macro ticks ingested yet.</p>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {data.ticks.map((t) => (
              <div
                key={t.symbol}
                className="rounded-lg border border-zinc-200 p-4 dark:border-zinc-800"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-medium text-zinc-500">{t.symbol}</span>
                  <span className="text-xs uppercase text-zinc-400">{t.asset_class}</span>
                </div>
                <div className="mt-1 font-medium text-zinc-900 dark:text-zinc-100">{t.name}</div>
                <div className="mt-2 flex items-baseline justify-between">
                  <span className="text-lg font-semibold">{t.close}</span>
                  {t.change_pct !== null && (
                    <span
                      className={`text-xs ${
                        t.change_pct >= 0 ? "text-emerald-600" : "text-rose-600"
                      }`}
                    >
                      {t.change_pct >= 0 ? "+" : ""}
                      {t.change_pct.toFixed(2)}%
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </main>
  );
}

export default function MacroPage() {
  return (
    <Suspense fallback={<p className="py-12 text-center text-sm text-zinc-500">Loading…</p>}>
      <MacroContent />
    </Suspense>
  );
}
