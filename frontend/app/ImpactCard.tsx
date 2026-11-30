"use client";

import { useState } from "react";

import { API_BASE } from "./lib";

type Direction = "up" | "down" | "mixed" | string;

type SectorImpact = {
  sector: string;
  direction: Direction;
  why: string;
};

type ImpactRecord = {
  id: number;
  article_id: number;
  first_order: SectorImpact[];
  second_order: SectorImpact[];
  horizon: string;
  confidence: number;
  evidence: string;
  created_at: string;
};

type ImpactCardProps = {
  articleId: number;
  sourceUrl: string;
  sourceName: string;
  eventType?: string | null;
  sectors?: string[];
};

const dateTimeFormat = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

function formatAsOf(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return dateTimeFormat.format(parsed);
}

function directionMeta(direction: Direction): {
  symbol: string;
  label: string;
  badgeClass: string;
} {
  const d = direction.toLowerCase();
  if (d === "up") {
    return {
      symbol: "↑",
      label: "Positive",
      badgeClass:
        "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800/60",
    };
  }
  if (d === "down") {
    return {
      symbol: "↓",
      label: "Negative",
      badgeClass:
        "bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/50 dark:text-rose-300 dark:border-rose-800/60",
    };
  }
  return {
    symbol: "↕",
    label: "Mixed",
    badgeClass:
      "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800/60",
  };
}

function formatHorizon(horizon: string): string {
  if (horizon === "1-4q") return "1–4 quarters";
  if (horizon === "multi-year") return "Multi-year";
  if (horizon === "immediate") return "Immediate";
  return horizon;
}

function SectorList({ title, items }: { title: string; items: SectorImpact[] }) {
  if (items.length === 0) return null;
  return (
    <div className="space-y-1.5">
      <div className="text-[11px] font-semibold uppercase tracking-wide text-zinc-500 dark:text-zinc-400">
        {title}
      </div>
      <ul className="space-y-1.5">
        {items.map((item, idx) => {
          const meta = directionMeta(item.direction);
          return (
            <li
              key={`${item.sector}-${idx}`}
              className="flex flex-col gap-1 rounded-md border border-zinc-200/80 bg-white px-2.5 py-2 text-xs sm:flex-row sm:items-start sm:gap-2 dark:border-zinc-800 dark:bg-zinc-950/60"
            >
              <span
                className={`inline-flex w-fit shrink-0 items-center gap-1 rounded border px-1.5 py-0.5 font-medium ${meta.badgeClass}`}
                title={meta.label}
              >
                <span aria-hidden="true">{meta.symbol}</span>
                <span>{item.sector}</span>
              </span>
              <span className="min-w-0 break-words leading-relaxed text-zinc-700 dark:text-zinc-300">
                {item.why}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export default function ImpactCard({
  articleId,
  sourceUrl,
  sourceName,
  eventType,
  sectors,
}: ImpactCardProps) {
  const [expanded, setExpanded] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const [impact, setImpact] = useState<ImpactRecord | null>(null);

  async function toggle() {
    const next = !expanded;
    setExpanded(next);
    if (!next || impact !== null || loading) return;

    setLoading(true);
    setError(false);
    try {
      const response = await fetch(`${API_BASE}/api/impacts?article_id=${articleId}`, {
        cache: "no-store",
      });
      if (!response.ok) {
        setError(true);
        return;
      }
      const data: ImpactRecord = await response.json();
      setImpact(data);
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }

  const confidencePct = impact
    ? Math.round(Math.max(0, Math.min(1, impact.confidence)) * 100)
    : 0;

  return (
    <div className="mt-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={toggle}
          aria-expanded={expanded}
          className="inline-flex items-center gap-1.5 rounded-md border border-zinc-300 bg-zinc-50 px-2.5 py-1 text-xs font-medium text-zinc-700 transition-colors hover:border-zinc-400 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:border-zinc-500 dark:hover:bg-zinc-800"
        >
          <span aria-hidden="true" className="text-[10px]">
            {expanded ? "▾" : "▸"}
          </span>
          <span>Impact</span>
          {eventType && (
            <span className="rounded bg-zinc-200/80 px-1.5 py-0.5 text-[10px] font-normal text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
              {eventType.replaceAll("_", " ")}
            </span>
          )}
        </button>
        {sectors && sectors.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {sectors.slice(0, 3).map((sector) => (
              <span
                key={sector}
                className="rounded-full border border-zinc-200 px-2 py-0.5 text-[11px] text-zinc-600 dark:border-zinc-800 dark:text-zinc-400"
              >
                {sector}
              </span>
            ))}
          </div>
        )}
      </div>

      {expanded && (
        <div className="mt-2 rounded-lg border border-zinc-200 bg-zinc-50/80 p-3 text-xs dark:border-zinc-800 dark:bg-zinc-900/60">
          {loading ? (
            <p className="text-zinc-500 dark:text-zinc-400">Loading impact analysis…</p>
          ) : error ? (
            <p className="text-zinc-500 dark:text-zinc-400">
              Impact details are unavailable right now.
            </p>
          ) : impact ? (
            <div className="space-y-3">
              <div className="flex flex-col gap-2 border-b border-zinc-200 pb-2.5 sm:flex-row sm:items-center sm:justify-between dark:border-zinc-800">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-zinc-600 dark:text-zinc-300">
                  <span>
                    <span className="text-zinc-500 dark:text-zinc-400">Horizon:</span>{" "}
                    <span className="font-medium">{formatHorizon(impact.horizon)}</span>
                  </span>
                  <span>
                    <span className="text-zinc-500 dark:text-zinc-400">As of:</span>{" "}
                    <time dateTime={impact.created_at}>{formatAsOf(impact.created_at)}</time>
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-zinc-500 dark:text-zinc-400">Confidence</span>
                  <div
                    className="h-1.5 w-20 overflow-hidden rounded-full bg-zinc-200 dark:bg-zinc-800"
                    role="progressbar"
                    aria-valuenow={confidencePct}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-label="Impact confidence"
                  >
                    <div
                      className="h-full rounded-full bg-zinc-700 dark:bg-zinc-300"
                      style={{ width: `${confidencePct}%` }}
                    />
                  </div>
                  <span className="font-medium tabular-nums text-zinc-700 dark:text-zinc-200">
                    {confidencePct}%
                  </span>
                </div>
              </div>

              <SectorList title="First-order impact" items={impact.first_order} />
              <SectorList title="Second-order impact" items={impact.second_order} />

              {impact.evidence && (
                <div className="rounded-md border border-zinc-200/80 bg-white px-2.5 py-2 dark:border-zinc-800 dark:bg-zinc-950/60">
                  <span className="font-semibold text-zinc-600 dark:text-zinc-400">
                    Evidence:{" "}
                  </span>
                  <span className="break-words text-zinc-700 dark:text-zinc-300">
                    {impact.evidence}
                  </span>
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5 text-[11px] text-zinc-500 dark:text-zinc-400">
                <span>Model-generated · Informational only</span>
                <a
                  href={sourceUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-medium text-zinc-700 underline-offset-2 hover:underline dark:text-zinc-300"
                >
                  Source: {sourceName} ↗
                </a>
              </div>
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}
