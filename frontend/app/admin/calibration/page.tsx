"use client";

import { useEffect, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000";

interface HorizonMetric {
  horizon_days: number;
  count: number;
  hits: number;
  hit_rate: number;
  avg_alpha_pct: number;
}

export default function AdminCalibrationPage() {
  const [totalOutcomes, setTotalOutcomes] = useState(0);
  const [horizons, setHorizons] = useState<HorizonMetric[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      try {
        const res = await fetch(`${API_BASE}/api/admin/calibration`);
        if (active && res.ok) {
          const d = await res.json();
          setTotalOutcomes(d.total_outcomes || 0);
          setHorizons(d.horizons || []);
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

  return (
    <main className="mx-auto max-w-4xl px-4 py-8">
      <div className="mb-6">
        <h1 className="text-2xl font-semibold text-zinc-900 dark:text-zinc-100">
          FDE Calibration
        </h1>
        <p className="text-sm text-zinc-500">
          Finding outcome snapshots (T+5 / T+20 / T+60) vs benchmark ({totalOutcomes} total)
        </p>
      </div>

      {loading ? (
        <p className="text-sm text-zinc-500">Loading calibration metrics...</p>
      ) : horizons.length === 0 ? (
        <p className="text-sm text-zinc-500">No outcome snapshots recorded yet.</p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
          <table className="w-full text-left text-sm">
            <thead className="bg-zinc-50 text-xs uppercase text-zinc-500 dark:bg-zinc-900">
              <tr>
                <th className="px-4 py-2">Horizon</th>
                <th className="px-4 py-2">Outcomes</th>
                <th className="px-4 py-2">Hits</th>
                <th className="px-4 py-2">Hit Rate</th>
                <th className="px-4 py-2">Avg Alpha</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
              {horizons.map((h) => (
                <tr key={h.horizon_days}>
                  <td className="px-4 py-2 font-medium">T+{h.horizon_days}</td>
                  <td className="px-4 py-2">{h.count}</td>
                  <td className="px-4 py-2">{h.hits}</td>
                  <td className="px-4 py-2">{(h.hit_rate * 100).toFixed(1)}%</td>
                  <td className="px-4 py-2">{h.avg_alpha_pct.toFixed(2)}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
