"use client";

import { Suspense, useEffect, useState } from "react";
import { useAuth } from "@clerk/nextjs";
import { API_BASE } from "../lib";

function WatchlistsContent() {
  const { getToken } = useAuth();
  const [sectors, setSectors] = useState("");
  const [tickers, setTickers] = useState("");
  const [themes, setThemes] = useState("");
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      try {
        const token = await getToken();
        const headers: HeadersInit = token ? { Authorization: `Bearer ${token}` } : {};
        const res = await fetch(`${API_BASE}/api/watchlist`, { headers });
        if (active && res.ok) {
          const d = await res.json();
          setSectors((d.sectors || []).join(", "));
          setTickers((d.tickers || []).join(", "));
          setThemes((d.themes || []).join(", "));
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    load();
    return () => {
      active = false;
    };
  }, [getToken]);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setStatus("Saving...");
    const token = await getToken();
    const headers: HeadersInit = {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    };
    const split = (v: string) =>
      v
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
    const res = await fetch(`${API_BASE}/api/watchlist`, {
      method: "PUT",
      headers,
      body: JSON.stringify({
        sectors: split(sectors),
        tickers: split(tickers),
        themes: split(themes),
      }),
    });
    setStatus(res.ok ? "Saved watchlist." : "Failed to save watchlist.");
  }

  return (
    <main className="mx-auto max-w-2xl px-4 py-8">
      <h1 className="text-2xl font-semibold text-zinc-900 dark:text-zinc-100">My Watchlists</h1>
      <p className="mt-1 text-sm text-zinc-500">
        Filter Findings-first bell alerts by your tracked sectors, tickers, and themes.
      </p>

      {loading ? (
        <p className="py-8 text-sm text-zinc-500">Loading watchlist...</p>
      ) : (
        <form onSubmit={handleSave} className="mt-6 space-y-4">
          <div>
            <label className="block text-sm font-medium text-zinc-700 dark:text-zinc-300">
              Sectors (comma-separated)
            </label>
            <input
              type="text"
              value={sectors}
              onChange={(e) => setSectors(e.target.value)}
              placeholder="Defence, Power & Renewables, Banking"
              className="mt-1 w-full rounded-md border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-900"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-zinc-700 dark:text-zinc-300">
              Tickers (comma-separated)
            </label>
            <input
              type="text"
              value={tickers}
              onChange={(e) => setTickers(e.target.value)}
              placeholder="HAL, BEL, NTPC"
              className="mt-1 w-full rounded-md border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-900"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-zinc-700 dark:text-zinc-300">
              Themes (comma-separated)
            </label>
            <input
              type="text"
              value={themes}
              onChange={(e) => setThemes(e.target.value)}
              placeholder="Solar, GridStorage, Railways"
              className="mt-1 w-full rounded-md border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-900"
            />
          </div>
          <div className="flex items-center gap-3">
            <button
              type="submit"
              className="rounded-md bg-zinc-900 px-4 py-2 text-sm font-medium text-white hover:bg-zinc-800 dark:bg-zinc-100 dark:text-zinc-900"
            >
              Save Watchlist
            </button>
            {status && <span className="text-xs text-zinc-500">{status}</span>}
          </div>
        </form>
      )}
    </main>
  );
}

export default function WatchlistsPage() {
  return (
    <Suspense fallback={<p className="py-12 text-center text-sm text-zinc-500">Loading…</p>}>
      <WatchlistsContent />
    </Suspense>
  );
}
