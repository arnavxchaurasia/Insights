"use client";

import { useEffect, useState } from "react";
import { API_BASE } from "../lib";

interface SectorSummary {
  sector: string;
  up_count: number;
  down_count: number;
  mixed_count: number;
  total_mentions: number;
  avg_confidence: number;
}

interface GraphEdge {
  source: string;
  target: string;
  order: number;
  direction: string;
  why: string;
  confidence: number;
}

export default function ImpactExplorerPage() {
  const [sectors, setSectors] = useState<SectorSummary[]>([]);
  const [edges, setEdges] = useState<GraphEdge[]>([]);
  const [sectorFilter, setSectorFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [asOf, setAsOf] = useState("");

  useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      try {
        const qs = sectorFilter ? `?sector=${encodeURIComponent(sectorFilter)}` : "";
        const [sumRes, graphRes] = await Promise.all([
          fetch(`${API_BASE}/api/impact-summary${qs}`),
          fetch(`${API_BASE}/api/impact-graph`),
        ]);
        if (active && sumRes.ok) {
          const d = await sumRes.json();
          setSectors(d.sectors || []);
        }
        if (active && graphRes.ok) {
          const g = await graphRes.json();
          setEdges(g.edges || []);
        }
      } finally {
        if (active) {
          setAsOf(new Date().toISOString().slice(0, 10));
          setLoading(false);
        }
      }
    }
    load();
    return () => {
      active = false;
    };
  }, [sectorFilter]);

  return (
    <main className="mx-auto max-w-6xl px-4 py-8">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-zinc-900 dark:text-zinc-100">
            Cross-Impact Explorer
          </h1>
          <p className="text-sm text-zinc-500">
            First-order sector impacts and second-order propagation edges · As of{" "}
            {asOf || "—"} (30d window) · Informational only — not
            investment advice
          </p>
        </div>
        <input
          type="text"
          value={sectorFilter}
          onChange={(e) => setSectorFilter(e.target.value)}
          placeholder="Filter by sector..."
          className="rounded-md border border-zinc-300 bg-white px-3 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-900"
        />
      </div>

      {loading ? (
        <p className="text-sm text-zinc-500">Loading impact data...</p>
      ) : (
        <div className="space-y-8">
          <section>
            <h2 className="mb-3 text-lg font-medium text-zinc-800 dark:text-zinc-200">
              Sector Impact Summary ({sectors.length})
            </h2>
            {sectors.length === 0 ? (
              <p className="text-sm text-zinc-500">No sector impacts recorded yet.</p>
            ) : (
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {sectors.map((s) => (
                  <div
                    key={s.sector}
                    className="rounded-lg border border-zinc-200 p-4 dark:border-zinc-800"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-medium text-zinc-900 dark:text-zinc-100">
                        {s.sector}
                      </span>
                      <span className="text-xs text-zinc-500">
                        conf {(s.avg_confidence * 100).toFixed(0)}%
                      </span>
                    </div>
                    <div className="mt-2 flex gap-3 text-xs">
                      <span className="text-emerald-600">+{s.up_count ?? 0} up</span>
                      <span className="text-rose-600">-{s.down_count ?? 0} down</span>
                      <span className="text-zinc-500">{s.mixed_count ?? 0} mixed</span>
                      <span className="text-zinc-500">{s.total_mentions ?? 0} total</span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section>
            <h2 className="mb-3 text-lg font-medium text-zinc-800 dark:text-zinc-200">
              Cross-Impact Graph Edges ({edges.length})
            </h2>
            {edges.length === 0 ? (
              <p className="text-sm text-zinc-500">No cross-impact edges recorded yet.</p>
            ) : (
              <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
                <table className="w-full text-left text-sm">
                  <thead className="bg-zinc-50 text-xs uppercase text-zinc-500 dark:bg-zinc-900">
                    <tr>
                      <th className="px-4 py-2">Source</th>
                      <th className="px-4 py-2">Target</th>
                      <th className="px-4 py-2">Order</th>
                      <th className="px-4 py-2">Direction</th>
                      <th className="px-4 py-2">Why</th>
                      <th className="px-4 py-2">Confidence</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
                    {edges.map((e, idx) => (
                      <tr key={`${e.source}-${e.target}-${idx}`}>
                        <td className="px-4 py-2 font-medium">{e.source}</td>
                        <td className="px-4 py-2">{e.target}</td>
                        <td className="px-4 py-2">{e.order}</td>
                        <td className="px-4 py-2">{e.direction}</td>
                        <td className="px-4 py-2 text-xs text-zinc-500">{e.why}</td>
                        <td className="px-4 py-2">
                          {((Number(e.confidence) || 0) * 100).toFixed(0)}%
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      )}
    </main>
  );
}
