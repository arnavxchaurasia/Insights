"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useState } from "react";

import { API_BASE } from "../lib";

type SubscriptionKind = "rss" | "bse_filings" | "nse_filings" | "x_account" | "market_tick";
type RoleTag = "news" | "regulator" | "exchange" | "company_ir" | "analyst" | "macro";
type HealthStatus = "healthy" | "degraded" | "blocked_403" | "disabled";

type Subscription = {
  id: number;
  kind: SubscriptionKind | string;
  name: string;
  identifier: string;
  category: string;
  role_tag: RoleTag | string;
  poll_interval_sec: number;
  enabled: boolean;
  added_by: string;
  etag: string | null;
  last_modified: string | null;
  last_fetched_at: string | null;
  last_status: string | null;
  last_latency_ms: number | null;
  consecutive_failures: number;
  items_24h: number;
  created_at: string;
};

type ValidateResult = {
  ok: boolean;
  status_code: number | null;
  sample_titles: string[];
  error: string | null;
};

type AgentRun = {
  id: number;
  agent_name: string;
  latency_ms: number;
  status: string;
  tokens_used: number;
  created_at: string;
};

type DeadLetter = {
  id: number;
  agent_name: string;
  ref_type: string;
  ref_id: number | null;
  prompt_summary: string;
  raw_output: string;
  error_message: string;
  replayed: boolean;
  created_at: string;
};

type GraphEdge = {
  id: number;
  theme_id: number;
  role_id: number;
  instrument_id: number | null;
  exposure_type: string;
  evidence_url: string;
  evidence_quote: string;
  verification_status: string;
  created_at: string;
};

const TOKEN_STORAGE_KEY = "mi:adminToken";

const timeFormat = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});

function readSessionToken(): string {
  try {
    return sessionStorage.getItem(TOKEN_STORAGE_KEY) ?? "";
  } catch {
    return "";
  }
}

function writeSessionToken(token: string): void {
  try {
    if (token) {
      sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // Private browsing or blocked sessionStorage — keep token in memory only.
  }
}

function classifyHealth(sub: Subscription): HealthStatus {
  if (!sub.enabled) return "disabled";
  const status = (sub.last_status ?? "").toLowerCase();
  if (status.includes("403")) return "blocked_403";
  if (sub.consecutive_failures > 0 || status.startsWith("error:")) return "degraded";
  return "healthy";
}

function healthBadge(health: HealthStatus): { label: string; className: string } {
  switch (health) {
    case "healthy":
      return {
        label: "Healthy",
        className:
          "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-800/60 dark:bg-emerald-950/50 dark:text-emerald-300",
      };
    case "degraded":
      return {
        label: "Degraded",
        className:
          "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-800/60 dark:bg-amber-950/50 dark:text-amber-300",
      };
    case "blocked_403":
      return {
        label: "403 Blocked",
        className:
          "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-800/60 dark:bg-rose-950/50 dark:text-rose-300",
      };
    case "disabled":
      return {
        label: "Disabled",
        className:
          "border-zinc-200 bg-zinc-100 text-zinc-600 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-400",
      };
  }
}

function formatFetchedAt(value: string | null): string {
  if (!value) return "Never";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : timeFormat.format(parsed);
}

async function extractErrorDetail(response: Response, fallback: string): Promise<string> {
  try {
    const data: { detail?: unknown } = await response.json();
    if (typeof data.detail === "string" && data.detail.trim()) {
      return data.detail;
    }
  } catch {
    // Non-JSON response body.
  }
  return fallback;
}

export default function AdminPage() {
  const [tokenInput, setTokenInput] = useState("");
  const [activeToken, setActiveToken] = useState("");
  const [subscriptions, setSubscriptions] = useState<Subscription[]>([]);
  const [unlocked, setUnlocked] = useState(false);
  const [loading, setLoading] = useState(true);
  const [authError, setAuthError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const [kindFilter, setKindFilter] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [busyId, setBusyId] = useState<number | null>(null);

  const [tab, setTab] = useState<"subscriptions" | "telemetry" | "curation">("subscriptions");
  const [agentRuns, setAgentRuns] = useState<AgentRun[]>([]);
  const [deadLetters, setDeadLetters] = useState<DeadLetter[]>([]);
  const [replayingId, setReplayingId] = useState<number | null>(null);
  const [pendingEdges, setPendingEdges] = useState<GraphEdge[]>([]);
  const [curatingId, setCuratingId] = useState<number | null>(null);
  const [rowCounts, setRowCounts] = useState<Record<string, number> | null>(null);
  const [compacting, setCompacting] = useState(false);

  const [formKind, setFormKind] = useState<SubscriptionKind>("rss");
  const [formName, setFormName] = useState("");
  const [formIdentifier, setFormIdentifier] = useState("");
  const [formCategory, setFormCategory] = useState("news");
  const [formRoleTag, setFormRoleTag] = useState<RoleTag>("news");
  const [validating, setValidating] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [validationResult, setValidationResult] = useState<ValidateResult | null>(null);
  const [formMessage, setFormMessage] = useState<{ kind: "ok" | "err"; text: string } | null>(
    null,
  );

  const loadSubscriptions = useCallback(async (token: string): Promise<boolean> => {
    setLoading(true);
    setAuthError(null);
    try {
      const headers: HeadersInit = token ? { "X-Admin-Token": token } : {};
      const response = await fetch(`${API_BASE}/api/admin/subscriptions`, {
        headers,
        cache: "no-store",
      });
      if (!response.ok) {
        const detail = await extractErrorDetail(
          response,
          `Request failed (HTTP ${response.status})`,
        );
        setUnlocked(false);
        setSubscriptions([]);
        setAuthError(detail);
        return false;
      }
      const data: Subscription[] = await response.json();
      setSubscriptions(data);
      setUnlocked(true);
      setAuthError(null);
      return true;
    } catch {
      setUnlocked(false);
      setSubscriptions([]);
      setAuthError("Admin service is unreachable right now.");
      return false;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function init() {
      const saved = readSessionToken();
      if (cancelled) return;
      setTokenInput(saved);
      setActiveToken(saved);
      await loadSubscriptions(saved);
    }
    init();
    return () => {
      cancelled = true;
    };
  }, [loadSubscriptions]);

  async function handleUnlock(event: FormEvent) {
    event.preventDefault();
    const clean = tokenInput.trim();
    writeSessionToken(clean);
    setActiveToken(clean);
    await loadSubscriptions(clean);
  }

  function handleLock() {
    writeSessionToken("");
    setTokenInput("");
    setActiveToken("");
    setUnlocked(false);
    setSubscriptions([]);
    setAuthError("Session locked. Enter admin token to unlock.");
  }

  async function handleToggle(sub: Subscription) {
    setBusyId(sub.id);
    setActionError(null);
    try {
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (activeToken) headers["X-Admin-Token"] = activeToken;
      const response = await fetch(`${API_BASE}/api/admin/subscriptions/${sub.id}`, {
        method: "PATCH",
        headers,
        body: JSON.stringify({ enabled: !sub.enabled }),
      });
      if (!response.ok) {
        setActionError(await extractErrorDetail(response, `HTTP ${response.status}`));
        return;
      }
      const updated: Subscription = await response.json();
      setSubscriptions((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
    } catch {
      setActionError("Failed to update subscription: backend unreachable.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleDelete(sub: Subscription) {
    setBusyId(sub.id);
    setActionError(null);
    try {
      const headers: HeadersInit = activeToken ? { "X-Admin-Token": activeToken } : {};
      const response = await fetch(`${API_BASE}/api/admin/subscriptions/${sub.id}`, {
        method: "DELETE",
        headers,
      });
      if (!response.ok) {
        setActionError(await extractErrorDetail(response, `HTTP ${response.status}`));
        return;
      }
      setSubscriptions((prev) => prev.filter((item) => item.id !== sub.id));
    } catch {
      setActionError("Failed to delete subscription: backend unreachable.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleTestFetch() {
    if (!formIdentifier.trim()) {
      setFormMessage({ kind: "err", text: "Enter an identifier/URL before testing." });
      return;
    }
    setValidating(true);
    setValidationResult(null);
    setFormMessage(null);
    try {
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (activeToken) headers["X-Admin-Token"] = activeToken;
      const response = await fetch(`${API_BASE}/api/admin/subscriptions/validate`, {
        method: "POST",
        headers,
        body: JSON.stringify({ kind: formKind, identifier: formIdentifier.trim() }),
      });
      if (!response.ok) {
        setFormMessage({
          kind: "err",
          text: await extractErrorDetail(response, `Validation failed (HTTP ${response.status})`),
        });
        return;
      }
      const result: ValidateResult = await response.json();
      setValidationResult(result);
    } catch {
      setFormMessage({ kind: "err", text: "Validation failed: backend unreachable." });
    } finally {
      setValidating(false);
    }
  }

  async function handleSubscribe(event: FormEvent) {
    event.preventDefault();
    setSubmitting(true);
    setFormMessage(null);
    try {
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (activeToken) headers["X-Admin-Token"] = activeToken;
      const response = await fetch(`${API_BASE}/api/admin/subscriptions`, {
        method: "POST",
        headers,
        body: JSON.stringify({
          kind: formKind,
          name: formName.trim(),
          identifier: formIdentifier.trim(),
          category: formCategory.trim(),
          role_tag: formRoleTag,
        }),
      });
      if (!response.ok) {
        setFormMessage({
          kind: "err",
          text: await extractErrorDetail(response, `Subscribe failed (HTTP ${response.status})`),
        });
        return;
      }
      const created: Subscription = await response.json();
      setSubscriptions((prev) => [...prev, created]);
      setFormName("");
      setFormIdentifier("");
      setValidationResult(null);
      setFormMessage({ kind: "ok", text: `Subscribed to "${created.name}".` });
    } catch {
      setFormMessage({ kind: "err", text: "Subscribe failed: backend unreachable." });
    } finally {
      setSubmitting(false);
    }
  }

  async function loadTelemetry(token: string) {
    try {
      const headers: HeadersInit = token ? { "X-Admin-Token": token } : {};
      const [runsRes, dlRes, statsRes] = await Promise.all([
        fetch(`${API_BASE}/api/admin/agent-runs?limit=50`, { headers, cache: "no-store" }),
        fetch(`${API_BASE}/api/admin/dead-letters?limit=50`, { headers, cache: "no-store" }),
        fetch(`${API_BASE}/api/admin/retention/stats`, { headers, cache: "no-store" }),
      ]);
      if (runsRes.ok) setAgentRuns(await runsRes.json());
      if (dlRes.ok) setDeadLetters(await dlRes.json());
      if (statsRes.ok) {
        const statsData: { counts: Record<string, number> } = await statsRes.json();
        setRowCounts(statsData.counts);
      }
    } catch {
      // Backend unreachable.
    }
  }

  async function handleReplayDeadLetter(id: number) {
    setReplayingId(id);
    try {
      const headers: HeadersInit = activeToken ? { "X-Admin-Token": activeToken } : {};
      const res = await fetch(`${API_BASE}/api/admin/dead-letters/${id}/replay`, {
        method: "POST",
        headers,
      });
      if (res.ok) {
        const updated: DeadLetter = await res.json();
        setDeadLetters((prev) => prev.map((d) => (d.id === updated.id ? updated : d)));
      }
    } catch {
      // Ignore network errors.
    } finally {
      setReplayingId(null);
    }
  }

  async function handleRunCompaction() {
    setCompacting(true);
    try {
      const headers: HeadersInit = activeToken ? { "X-Admin-Token": activeToken } : {};
      const res = await fetch(`${API_BASE}/api/admin/retention/compact`, {
        method: "POST",
        headers,
      });
      if (res.ok) {
        const data: { counts: Record<string, number> } = await res.json();
        setRowCounts(data.counts);
      }
    } catch {
      // Ignore network errors.
    } finally {
      setCompacting(false);
    }
  }

  async function loadCuration(token: string) {
    try {
      const headers: HeadersInit = token ? { "X-Admin-Token": token } : {};
      const res = await fetch(
        `${API_BASE}/api/admin/graph/edges?verification_status=pending_review&limit=50`,
        { headers, cache: "no-store" },
      );
      if (res.ok) setPendingEdges(await res.json());
    } catch {
      // Backend unreachable.
    }
  }

  async function handleCurateEdge(id: number, status: "verified" | "rejected") {
    setCuratingId(id);
    try {
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (activeToken) headers["X-Admin-Token"] = activeToken;
      const res = await fetch(`${API_BASE}/api/admin/graph/edges/${id}`, {
        method: "PATCH",
        headers,
        body: JSON.stringify({ verification_status: status }),
      });
      if (res.ok) {
        setPendingEdges((prev) => prev.filter((e) => e.id !== id));
      }
    } catch {
      // Ignore network errors.
    } finally {
      setCuratingId(null);
    }
  }

  const counts: Record<HealthStatus, number> = {
    healthy: 0,
    degraded: 0,
    blocked_403: 0,
    disabled: 0,
  };
  for (const sub of subscriptions) {
    counts[classifyHealth(sub)] += 1;
  }

  const kinds = Array.from(new Set(subscriptions.map((s) => s.kind))).sort();
  const filtered = subscriptions.filter((sub) => {
    if (kindFilter && sub.kind !== kindFilter) return false;
    if (statusFilter && classifyHealth(sub) !== statusFilter) return false;
    return true;
  });

  return (
    <div className="mx-auto w-full max-w-5xl px-4 py-8">
      <header className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Admin · Subscriptions</h1>
          <p className="mt-1 text-sm text-zinc-500">
            Source health telemetry, dry-run validation, and live feed control.
          </p>
        </div>
        <Link
          href="/"
          className="rounded-md border border-zinc-300 px-3 py-1.5 text-sm hover:border-zinc-500 dark:border-zinc-700"
        >
          ← Feed
        </Link>
      </header>

      <section className="mb-6 rounded-lg border border-zinc-200 bg-zinc-50/70 p-4 dark:border-zinc-800 dark:bg-zinc-900/50">
        <form onSubmit={handleUnlock} className="flex flex-col gap-2 sm:flex-row sm:items-center">
          <label htmlFor="admin-token" className="text-sm font-medium text-zinc-700 dark:text-zinc-300">
            Admin Token
          </label>
          <input
            id="admin-token"
            type="password"
            value={tokenInput}
            onChange={(e) => setTokenInput(e.target.value)}
            placeholder="X-Admin-Token (stored in sessionStorage)"
            className="w-full flex-1 rounded-md border border-zinc-300 bg-white px-3 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
          />
          <div className="flex gap-2">
            <button
              type="submit"
              className="rounded-md border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-zinc-700 dark:border-zinc-200 dark:bg-zinc-100 dark:text-zinc-900 dark:hover:bg-zinc-300"
            >
              {unlocked ? "Refresh" : "Unlock"}
            </button>
            {(activeToken || unlocked) && (
              <button
                type="button"
                onClick={handleLock}
                className="rounded-md border border-zinc-300 px-3 py-1.5 text-sm hover:border-zinc-500 dark:border-zinc-700"
              >
                Lock
              </button>
            )}
          </div>
        </form>
        {authError && (
          <p className="mt-2 text-sm text-rose-600 dark:text-rose-400">{authError}</p>
        )}
      </section>

      {loading && !unlocked ? (
        <p className="py-12 text-center text-sm text-zinc-500">Checking admin access…</p>
      ) : unlocked ? (
        <div className="space-y-8">
          <div className="flex flex-wrap gap-2 border-b border-zinc-200 pb-3 dark:border-zinc-800">
            <button
              type="button"
              onClick={() => setTab("subscriptions")}
              className={`rounded-md px-3 py-1.5 text-xs font-medium ${
                tab === "subscriptions"
                  ? "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900"
                  : "border border-zinc-300 text-zinc-600 dark:border-zinc-700 dark:text-zinc-300"
              }`}
            >
              Subscriptions
            </button>
            <button
              type="button"
              onClick={() => {
                setTab("telemetry");
                void loadTelemetry(activeToken);
              }}
              className={`rounded-md px-3 py-1.5 text-xs font-medium ${
                tab === "telemetry"
                  ? "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900"
                  : "border border-zinc-300 text-zinc-600 dark:border-zinc-700 dark:text-zinc-300"
              }`}
            >
              Agent Runs & Dead Letters
            </button>
            <button
              type="button"
              onClick={() => {
                setTab("curation");
                void loadCuration(activeToken);
              }}
              className={`rounded-md px-3 py-1.5 text-xs font-medium ${
                tab === "curation"
                  ? "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900"
                  : "border border-zinc-300 text-zinc-600 dark:border-zinc-700 dark:text-zinc-300"
              }`}
            >
              Graph Curation
            </button>
          </div>

          {tab === "curation" ? (
            <section>
              <h2 className="mb-3 text-base font-semibold">
                Pending Dependency Edges ({pendingEdges.length})
              </h2>
              <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
                <table className="min-w-full divide-y divide-zinc-200 text-left text-xs dark:divide-zinc-800">
                  <thead className="bg-zinc-50 text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400">
                    <tr>
                      <th className="px-3 py-2 font-medium">Theme / Role</th>
                      <th className="px-3 py-2 font-medium">Exposure</th>
                      <th className="px-3 py-2 font-medium">Evidence</th>
                      <th className="px-3 py-2 font-medium">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
                    {pendingEdges.length === 0 ? (
                      <tr>
                        <td colSpan={4} className="px-3 py-6 text-center text-zinc-500">
                          No pending dependency edges to review.
                        </td>
                      </tr>
                    ) : (
                      pendingEdges.map((edge) => (
                        <tr key={edge.id}>
                          <td className="whitespace-nowrap px-3 py-2 font-medium">
                            Theme #{edge.theme_id} · Role #{edge.role_id}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2">{edge.exposure_type}</td>
                          <td className="max-w-md px-3 py-2">
                            <div className="truncate">{edge.evidence_quote}</div>
                          </td>
                          <td className="whitespace-nowrap px-3 py-2">
                            <div className="flex gap-1.5">
                              <button
                                type="button"
                                disabled={curatingId === edge.id}
                                onClick={() => handleCurateEdge(edge.id, "verified")}
                                className="rounded border border-emerald-300 px-2 py-1 text-[11px] text-emerald-700 disabled:opacity-50 dark:border-emerald-800 dark:text-emerald-300"
                              >
                                Approve
                              </button>
                              <button
                                type="button"
                                disabled={curatingId === edge.id}
                                onClick={() => handleCurateEdge(edge.id, "rejected")}
                                className="rounded border border-rose-300 px-2 py-1 text-[11px] text-rose-700 disabled:opacity-50 dark:border-rose-800 dark:text-rose-300"
                              >
                                Reject
                              </button>
                            </div>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          ) : tab === "telemetry" ? (
            <div className="space-y-8">
              <section>
                <h2 className="mb-3 text-base font-semibold">
                  LLM Dead-Letter Queue ({deadLetters.length})
                </h2>
                <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
                  <table className="min-w-full divide-y divide-zinc-200 text-left text-xs dark:divide-zinc-800">
                    <thead className="bg-zinc-50 text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400">
                      <tr>
                        <th className="px-3 py-2 font-medium">Agent</th>
                        <th className="px-3 py-2 font-medium">Ref</th>
                        <th className="px-3 py-2 font-medium">Prompt / Error</th>
                        <th className="px-3 py-2 font-medium">Status</th>
                        <th className="px-3 py-2 font-medium">Action</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
                      {deadLetters.length === 0 ? (
                        <tr>
                          <td colSpan={5} className="px-3 py-6 text-center text-zinc-500">
                            No dead-letter records.
                          </td>
                        </tr>
                      ) : (
                        deadLetters.map((dl) => (
                          <tr key={dl.id}>
                            <td className="whitespace-nowrap px-3 py-2 font-medium">
                              {dl.agent_name}
                            </td>
                            <td className="whitespace-nowrap px-3 py-2">
                              {dl.ref_type} #{dl.ref_id ?? "—"}
                            </td>
                            <td className="max-w-md px-3 py-2">
                              <div className="truncate font-medium">{dl.prompt_summary}</div>
                              <div className="truncate text-[11px] text-rose-600 dark:text-rose-400">
                                {dl.error_message}
                              </div>
                            </td>
                            <td className="whitespace-nowrap px-3 py-2">
                              {dl.replayed ? "Replayed" : "Pending"}
                            </td>
                            <td className="whitespace-nowrap px-3 py-2">
                              <button
                                type="button"
                                disabled={dl.replayed || replayingId === dl.id}
                                onClick={() => handleReplayDeadLetter(dl.id)}
                                className="rounded border border-zinc-300 px-2 py-1 text-[11px] disabled:opacity-50 dark:border-zinc-700"
                              >
                                {dl.replayed ? "Done" : "Replay"}
                              </button>
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </section>

              <section>
                <h2 className="mb-3 text-base font-semibold">
                  Recent Agent Runs ({agentRuns.length})
                </h2>
                <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
                  <table className="min-w-full divide-y divide-zinc-200 text-left text-xs dark:divide-zinc-800">
                    <thead className="bg-zinc-50 text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400">
                      <tr>
                        <th className="px-3 py-2 font-medium">Agent</th>
                        <th className="px-3 py-2 font-medium">Status</th>
                        <th className="px-3 py-2 font-medium">Latency</th>
                        <th className="px-3 py-2 font-medium">Tokens</th>
                        <th className="px-3 py-2 font-medium">Time</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
                      {agentRuns.length === 0 ? (
                        <tr>
                          <td colSpan={5} className="px-3 py-6 text-center text-zinc-500">
                            No agent runs recorded yet.
                          </td>
                        </tr>
                      ) : (
                        agentRuns.map((run) => (
                          <tr key={run.id}>
                            <td className="whitespace-nowrap px-3 py-2 font-medium">
                              {run.agent_name}
                            </td>
                            <td className="whitespace-nowrap px-3 py-2">{run.status}</td>
                            <td className="whitespace-nowrap px-3 py-2 tabular-nums">
                              {run.latency_ms} ms
                            </td>
                            <td className="whitespace-nowrap px-3 py-2 tabular-nums">
                              {run.tokens_used}
                            </td>
                            <td className="whitespace-nowrap px-3 py-2">
                              {formatFetchedAt(run.created_at)}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </section>

              <section className="rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-base font-semibold">DB Footprint & TTL Compaction</h2>
                  <button
                    type="button"
                    disabled={compacting}
                    onClick={handleRunCompaction}
                    className="rounded-md border border-zinc-300 px-3 py-1 text-xs font-medium hover:border-zinc-500 disabled:opacity-50 dark:border-zinc-700"
                  >
                    {compacting ? "Compacting…" : "Run Compaction"}
                  </button>
                </div>
                {rowCounts ? (
                  <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-5">
                    {Object.entries(rowCounts).map(([table, count]) => (
                      <div
                        key={table}
                        className="rounded border border-zinc-200 p-2 dark:border-zinc-800"
                      >
                        <div className="truncate text-[11px] text-zinc-500">{table}</div>
                        <div className="mt-0.5 text-base font-semibold tabular-nums">{count}</div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-zinc-500">Loading table counts…</p>
                )}
              </section>
            </div>
          ) : (
            <>
          <section aria-label="Health summary">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {(
                [
                  {
                    key: "healthy",
                    label: "Healthy",
                    accent: "text-emerald-700 dark:text-emerald-300",
                  },
                  {
                    key: "degraded",
                    label: "Degraded",
                    accent: "text-amber-700 dark:text-amber-300",
                  },
                  {
                    key: "blocked_403",
                    label: "403-Blocked",
                    accent: "text-rose-700 dark:text-rose-300",
                  },
                  {
                    key: "disabled",
                    label: "Disabled",
                    accent: "text-zinc-600 dark:text-zinc-400",
                  },
                ] as const
              ).map((card) => {
                const active = statusFilter === card.key;
                return (
                  <button
                    key={card.key}
                    type="button"
                    onClick={() => setStatusFilter(active ? "" : card.key)}
                    className={`rounded-lg border p-3 text-left transition-colors ${
                      active
                        ? "border-zinc-900 bg-zinc-100 dark:border-zinc-200 dark:bg-zinc-900"
                        : "border-zinc-200 bg-white hover:border-zinc-400 dark:border-zinc-800 dark:bg-zinc-950"
                    }`}
                  >
                    <div className="text-xs text-zinc-500 dark:text-zinc-400">{card.label}</div>
                    <div className={`mt-1 text-2xl font-semibold tabular-nums ${card.accent}`}>
                      {counts[card.key]}
                    </div>
                  </button>
                );
              })}
            </div>
          </section>

          <section className="rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
            <h2 className="mb-3 text-base font-semibold">+ Subscribe</h2>
            <form onSubmit={handleSubscribe} className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="sub-kind" className="mb-1 block text-xs text-zinc-500">
                  Kind
                </label>
                <select
                  id="sub-kind"
                  value={formKind}
                  onChange={(e) => {
                    setFormKind(e.target.value as SubscriptionKind);
                    setValidationResult(null);
                  }}
                  className="w-full rounded-md border border-zinc-300 bg-white px-3 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                >
                  <option value="rss">rss</option>
                  <option value="bse_filings">bse_filings</option>
                  <option value="nse_filings">nse_filings</option>
                  <option value="x_account">x_account</option>
                  <option value="market_tick">market_tick</option>
                </select>
              </div>
              <div>
                <label htmlFor="sub-name" className="mb-1 block text-xs text-zinc-500">
                  Name
                </label>
                <input
                  id="sub-name"
                  required
                  value={formName}
                  onChange={(e) => setFormName(e.target.value)}
                  placeholder="e.g. RBI Press Releases"
                  className="w-full rounded-md border border-zinc-300 bg-white px-3 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                />
              </div>
              <div className="sm:col-span-2">
                <label htmlFor="sub-identifier" className="mb-1 block text-xs text-zinc-500">
                  Identifier (URL / handle / feed key)
                </label>
                <input
                  id="sub-identifier"
                  required
                  value={formIdentifier}
                  onChange={(e) => {
                    setFormIdentifier(e.target.value);
                    setValidationResult(null);
                  }}
                  placeholder="https://example.com/rss.xml"
                  className="w-full rounded-md border border-zinc-300 bg-white px-3 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                />
              </div>
              <div>
                <label htmlFor="sub-category" className="mb-1 block text-xs text-zinc-500">
                  Category
                </label>
                <input
                  id="sub-category"
                  required
                  value={formCategory}
                  onChange={(e) => setFormCategory(e.target.value)}
                  placeholder="news | regulator | government"
                  className="w-full rounded-md border border-zinc-300 bg-white px-3 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                />
              </div>
              <div>
                <label htmlFor="sub-role" className="mb-1 block text-xs text-zinc-500">
                  Role Tag
                </label>
                <select
                  id="sub-role"
                  value={formRoleTag}
                  onChange={(e) => setFormRoleTag(e.target.value as RoleTag)}
                  className="w-full rounded-md border border-zinc-300 bg-white px-3 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                >
                  <option value="news">news</option>
                  <option value="regulator">regulator</option>
                  <option value="exchange">exchange</option>
                  <option value="company_ir">company_ir</option>
                  <option value="analyst">analyst</option>
                  <option value="macro">macro</option>
                </select>
              </div>
              <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
                <button
                  type="button"
                  onClick={handleTestFetch}
                  disabled={validating}
                  className="rounded-md border border-zinc-300 px-3 py-1.5 text-sm hover:border-zinc-500 disabled:opacity-50 dark:border-zinc-700"
                >
                  {validating ? "Testing…" : "Test Fetch"}
                </button>
                <button
                  type="submit"
                  disabled={submitting}
                  className="rounded-md border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-zinc-700 disabled:opacity-50 dark:border-zinc-200 dark:bg-zinc-100 dark:text-zinc-900 dark:hover:bg-zinc-300"
                >
                  {submitting ? "Subscribing…" : "Subscribe"}
                </button>
              </div>
            </form>

            {validationResult && (
              <div
                className={`mt-3 rounded-md border p-3 text-xs ${
                  validationResult.ok
                    ? "border-emerald-200 bg-emerald-50/70 text-emerald-800 dark:border-emerald-800/60 dark:bg-emerald-950/40 dark:text-emerald-200"
                    : "border-rose-200 bg-rose-50/70 text-rose-800 dark:border-rose-800/60 dark:bg-rose-950/40 dark:text-rose-200"
                }`}
              >
                <div className="font-medium">
                  {validationResult.ok
                    ? `Dry-run OK (HTTP ${validationResult.status_code ?? "—"})`
                    : `Dry-run failed${validationResult.status_code ? ` (HTTP ${validationResult.status_code})` : ""}: ${validationResult.error ?? "Unknown error"}`}
                </div>
                {validationResult.sample_titles.length > 0 && (
                  <ul className="mt-1.5 list-disc space-y-0.5 pl-4">
                    {validationResult.sample_titles.map((title, idx) => (
                      <li key={`${title}-${idx}`}>{title}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            {formMessage && (
              <p
                className={`mt-2 text-xs ${
                  formMessage.kind === "ok"
                    ? "text-emerald-700 dark:text-emerald-300"
                    : "text-rose-600 dark:text-rose-400"
                }`}
              >
                {formMessage.text}
              </p>
            )}
          </section>

          <section>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-base font-semibold">
                Subscribed Sources ({filtered.length})
              </h2>
              <div className="flex flex-wrap gap-2">
                <select
                  aria-label="Filter by kind"
                  value={kindFilter}
                  onChange={(e) => setKindFilter(e.target.value)}
                  className="rounded-md border border-zinc-300 bg-white px-2.5 py-1 text-xs dark:border-zinc-700 dark:bg-zinc-950"
                >
                  <option value="">All kinds</option>
                  {kinds.map((k) => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Filter by status"
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                  className="rounded-md border border-zinc-300 bg-white px-2.5 py-1 text-xs dark:border-zinc-700 dark:bg-zinc-950"
                >
                  <option value="">All statuses</option>
                  <option value="healthy">Healthy</option>
                  <option value="degraded">Degraded</option>
                  <option value="blocked_403">403-Blocked</option>
                  <option value="disabled">Disabled</option>
                </select>
              </div>
            </div>

            {actionError && (
              <p className="mb-3 text-xs text-rose-600 dark:text-rose-400">{actionError}</p>
            )}

            <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
              <table className="min-w-full divide-y divide-zinc-200 text-left text-xs dark:divide-zinc-800">
                <thead className="bg-zinc-50 text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400">
                  <tr>
                    <th className="px-3 py-2 font-medium">Source</th>
                    <th className="px-3 py-2 font-medium">Health</th>
                    <th className="px-3 py-2 font-medium">Last Fetched</th>
                    <th className="px-3 py-2 font-medium">Latency</th>
                    <th className="px-3 py-2 font-medium">Failures</th>
                    <th className="px-3 py-2 font-medium">24h Items</th>
                    <th className="px-3 py-2 font-medium">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
                  {filtered.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="px-3 py-6 text-center text-zinc-500">
                        No subscriptions match the current filters.
                      </td>
                    </tr>
                  ) : (
                    filtered.map((sub) => {
                      const health = classifyHealth(sub);
                      const badge = healthBadge(health);
                      return (
                        <tr key={sub.id} className="align-top">
                          <td className="max-w-xs px-3 py-2.5">
                            <div className="font-medium text-zinc-900 dark:text-zinc-100">
                              {sub.name}
                            </div>
                            <div className="truncate text-[11px] text-zinc-500" title={sub.identifier}>
                              {sub.identifier}
                            </div>
                            <div className="mt-1 flex flex-wrap gap-1 text-[10px] text-zinc-500">
                              <span className="rounded bg-zinc-100 px-1.5 py-0.5 dark:bg-zinc-800">
                                {sub.kind}
                              </span>
                              <span className="rounded bg-zinc-100 px-1.5 py-0.5 dark:bg-zinc-800">
                                {sub.category}
                              </span>
                              <span className="rounded bg-zinc-100 px-1.5 py-0.5 dark:bg-zinc-800">
                                {sub.role_tag}
                              </span>
                              <span className="rounded bg-zinc-100 px-1.5 py-0.5 dark:bg-zinc-800">
                                {sub.added_by}
                              </span>
                            </div>
                          </td>
                          <td className="px-3 py-2.5">
                            <span
                              className={`inline-block rounded border px-1.5 py-0.5 font-medium ${badge.className}`}
                            >
                              {badge.label}
                            </span>
                            {sub.last_status && (
                              <div className="mt-1 max-w-[180px] break-words text-[11px] text-zinc-500">
                                {sub.last_status}
                              </div>
                            )}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5 text-zinc-600 dark:text-zinc-300">
                            {formatFetchedAt(sub.last_fetched_at)}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5 tabular-nums text-zinc-600 dark:text-zinc-300">
                            {sub.last_latency_ms !== null ? `${sub.last_latency_ms} ms` : "—"}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5 tabular-nums text-zinc-600 dark:text-zinc-300">
                            {sub.consecutive_failures}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5 tabular-nums text-zinc-600 dark:text-zinc-300">
                            {sub.items_24h}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5">
                            <div className="flex items-center gap-1.5">
                              <button
                                type="button"
                                disabled={busyId === sub.id}
                                onClick={() => handleToggle(sub)}
                                className="rounded border border-zinc-300 px-2 py-1 text-[11px] hover:border-zinc-500 disabled:opacity-50 dark:border-zinc-700"
                              >
                                {sub.enabled ? "Pause" : "Enable"}
                              </button>
                              {sub.added_by === "admin" && (
                                <button
                                  type="button"
                                  disabled={busyId === sub.id}
                                  onClick={() => handleDelete(sub)}
                                  className="rounded border border-rose-300 px-2 py-1 text-[11px] text-rose-700 hover:border-rose-500 disabled:opacity-50 dark:border-rose-800 dark:text-rose-300"
                                >
                                  Delete
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </section>
            </>
          )}
        </div>
      ) : null}
    </div>
  );
}
