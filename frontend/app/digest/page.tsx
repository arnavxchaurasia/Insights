"use client";

import { useEffect, useState } from "react";
import { API_BASE } from "../lib";

interface FindingItem {
  id: number;
  theme: string;
  sector: string;
  direction: string;
  title: string;
  summary: string;
  significance_score: number;
  confidence: number;
  contradiction_count: number;
  contradictions?: ContradictionItem[];
  evidence?: Array<{ table: string; id: number; text: string }>;
  affected_tickers: string[];
  created_at: string;
}

function downloadBlob(filename: string, content: string, mime: string) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function exportFindingMarkdown(f: FindingItem) {
  const lines = [
    `# Finding Evidence Brief: ${f.title}`,
    "",
    `- **Theme:** ${f.theme}`,
    `- **Sector:** ${f.sector}`,
    `- **Direction:** ${f.direction}`,
    `- **Significance:** ${(f.significance_score * 100).toFixed(0)}%`,
    `- **Confidence:** ${(f.confidence * 100).toFixed(0)}%`,
    `- **Affected Tickers:** ${f.affected_tickers.join(", ") || "None"}`,
    `- **Created At:** ${f.created_at}`,
    "",
    "## Summary",
    f.summary,
    "",
    "## Supporting Evidence (L1 Signals & Filings)",
    ...(f.evidence?.length
      ? f.evidence.map((e) => `- [${e.table}#${e.id}] ${e.text}`)
      : ["- None recorded"]),
    "",
    "## Devil's Advocate Contradictions",
    ...(f.contradictions?.length
      ? f.contradictions.map(
          (c) => `- **${c.topic}** (${c.severity}): Bullish: ${c.bullish_summary} | Bearish: ${c.bearish_summary}`,
        )
      : ["- None detected"]),
    "",
    "> Informational only — not investment advice.",
  ];
  downloadBlob(`finding-${f.id}-${f.theme.toLowerCase()}.md`, lines.join("\n"), "text/markdown");
}

interface ContradictionItem {
  topic: string;
  kind: string;
  bullish_summary: string;
  bearish_summary: string;
  severity: string;
  confidence_penalty: number;
}

export default function WeeklyDigestPage() {
  const [findings, setFindings] = useState<FindingItem[]>([]);
  const [contradictions, setContradictions] = useState<ContradictionItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [asOf, setAsOf] = useState("");

  useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      try {
        const [fRes, cRes] = await Promise.all([
          fetch(`${API_BASE}/api/findings?limit=20`),
          fetch(`${API_BASE}/api/contradictions?days=7`),
        ]);
        if (active && fRes.ok) {
          const d = await fRes.json();
          setFindings(d.items || []);
        }
        if (active && cRes.ok) {
          const c = await cRes.json();
          setContradictions(c.items || []);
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
  }, []);

  return (
    <main className="mx-auto max-w-5xl px-4 py-8">
      <div className="mb-6">
        <h1 className="text-2xl font-semibold text-zinc-900 dark:text-zinc-100">
          Weekly Cross-Impact Digest
        </h1>
        <p className="text-sm text-zinc-500">
          Synthesized high-significance findings and Devil&apos;s Advocate contradictions · As of{" "}
          {asOf || "—"} (7d window) · Informational only — not investment
          advice
        </p>
      </div>

      {loading ? (
        <p className="text-sm text-zinc-500">Loading weekly digest...</p>
      ) : (
        <div className="space-y-8">
          <section>
            <h2 className="mb-3 text-lg font-medium text-zinc-800 dark:text-zinc-200">
              Top Synthesized Findings ({findings.length})
            </h2>
            {findings.length === 0 ? (
              <p className="text-sm text-zinc-500">No active findings yet.</p>
            ) : (
              <div className="space-y-3">
                {findings.map((f) => (
                  <article
                    key={f.id}
                    className="rounded-lg border border-zinc-200 p-4 dark:border-zinc-800"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="font-medium text-zinc-900 dark:text-zinc-100">{f.title}</h3>
                      <div className="flex gap-2 text-xs">
                        <span className="rounded bg-zinc-100 px-2 py-0.5 dark:bg-zinc-800">
                          sig {(f.significance_score * 100).toFixed(0)}%
                        </span>
                        <span className="rounded bg-zinc-100 px-2 py-0.5 dark:bg-zinc-800">
                          conf {(f.confidence * 100).toFixed(0)}%
                        </span>
                      </div>
                    </div>
                    <p className="mt-2 text-sm text-zinc-600 dark:text-zinc-400">{f.summary}</p>
                    {f.affected_tickers.length > 0 && (
                      <p className="mt-2 text-xs text-zinc-500">
                        Tickers: {f.affected_tickers.join(", ")}
                      </p>
                    )}
                    <div className="mt-3 flex gap-2">
                      <button
                        type="button"
                        onClick={() => exportFindingMarkdown(f)}
                        className="rounded border border-zinc-300 px-2 py-1 text-xs hover:bg-zinc-100 dark:border-zinc-700 dark:hover:bg-zinc-800"
                      >
                        Export .md
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          downloadBlob(
                            `finding-${f.id}-${f.theme.toLowerCase()}.json`,
                            JSON.stringify(f, null, 2),
                            "application/json",
                          )
                        }
                        className="rounded border border-zinc-300 px-2 py-1 text-xs hover:bg-zinc-100 dark:border-zinc-700 dark:hover:bg-zinc-800"
                      >
                        Export .json
                      </button>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>

          <section>
            <h2 className="mb-3 text-lg font-medium text-zinc-800 dark:text-zinc-200">
              Devil&apos;s Advocate Contradictions ({contradictions.length})
            </h2>
            {contradictions.length === 0 ? (
              <p className="text-sm text-zinc-500">No opposing signals detected in the last 7 days.</p>
            ) : (
              <div className="space-y-3">
                {contradictions.map((c, idx) => (
                  <div
                    key={`${c.topic}-${idx}`}
                    className="rounded-lg border border-amber-200 bg-amber-50/40 p-4 dark:border-amber-900/50 dark:bg-amber-950/20"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-medium text-zinc-900 dark:text-zinc-100">
                        {c.topic} ({c.kind})
                      </span>
                      <span className="text-xs uppercase text-amber-700 dark:text-amber-400">
                        {c.severity}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-emerald-700 dark:text-emerald-400">
                      Bullish: {c.bullish_summary}
                    </p>
                    <p className="mt-1 text-xs text-rose-700 dark:text-rose-400">
                      Bearish: {c.bearish_summary}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      )}
    </main>
  );
}
