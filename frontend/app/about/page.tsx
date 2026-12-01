import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "About & Methodology | Market Intel",
  description:
    "How Market Intel synthesizes Indian macro, policy, credit, and supply-chain signals.",
};

export default function AboutPage() {
  return (
    <main className="mx-auto max-w-3xl px-4 py-10">
      <h1 className="text-2xl font-semibold text-zinc-900 dark:text-zinc-100">
        About Market Intel
      </h1>
      <p className="mt-2 text-sm text-zinc-600 dark:text-zinc-400">
        Market Intel is an automated research intelligence platform for Indian equities and macro
        flows.
      </p>

      <section className="mt-8 space-y-3">
        <h2 className="text-lg font-medium text-zinc-900 dark:text-zinc-100">Methodology</h2>
        <ul className="list-disc space-y-2 pl-5 text-sm text-zinc-600 dark:text-zinc-400">
          <li>
            <strong>Layer 1 (Signal Extraction):</strong> Specialized extractors parse news,
            exchange filings, policy circulars, and credit/trade events into structured signals.
          </li>
          <li>
            <strong>Layer 2 (Supply-Chain Graph):</strong> Grounded dependency edges connect
            themes, value-chain roles, and listed instruments.
          </li>
          <li>
            <strong>Layer 3 (Synthesis &amp; Devil&apos;s Advocate):</strong> Multi-signal
            corroboration and contradiction checks surface high-significance findings.
          </li>
          <li>
            <strong>Layer 4 (FDE Calibration):</strong> Outcome snapshots (T+5 / T+20 / T+60)
            benchmark signal accuracy over time.
          </li>
        </ul>
      </section>

      <section
        aria-label="SEBI Regulatory Disclaimer"
        className="mt-8 rounded-lg border border-amber-300 bg-amber-50/50 p-4 dark:border-amber-800 dark:bg-amber-950/20"
      >
        <h2 className="text-sm font-semibold text-amber-900 dark:text-amber-300">
          Regulatory Disclaimer
        </h2>
        <p className="mt-1 text-xs leading-relaxed text-amber-800 dark:text-amber-400">
          Informational only — not investment advice. Market Intel is not a SEBI-registered
          investment adviser or research analyst. Nothing on this platform constitutes a
          recommendation to buy, sell, or hold any security.
        </p>
      </section>
    </main>
  );
}
