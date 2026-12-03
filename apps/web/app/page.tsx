"use client";

import Link from "next/link";
import React, { useState } from "react";

import { GenerativeChatWidget } from "@/components/widgets/GenerativeChatWidget";

interface SpotlightSurfaceProps {
  children: React.ReactNode;
  className?: string;
}

function SpotlightSurface({ children, className = "" }: SpotlightSurfaceProps): React.JSX.Element {
  const [coords, setCoords] = useState<{ x: number; y: number; active: boolean }>({
    x: 0,
    y: 0,
    active: false,
  });

  const handlePointerMove = (event: React.PointerEvent<HTMLDivElement>): void => {
    const rect = event.currentTarget.getBoundingClientRect();
    setCoords({
      x: event.clientX - rect.left,
      y: event.clientY - rect.top,
      active: true,
    });
  };

  return (
    <div
      onPointerMove={handlePointerMove}
      onPointerLeave={() => setCoords((prev) => ({ ...prev, active: false }))}
      className={`group relative overflow-hidden rounded-3xl border border-white/10 bg-slate-950/80 backdrop-blur-2xl transition duration-300 hover:-translate-y-0.5 hover:border-cyan-400/35 ${className}`}
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -inset-px transition-opacity duration-300"
        style={{
          opacity: coords.active ? 1 : 0,
          background: `radial-gradient(340px circle at ${coords.x}px ${coords.y}px, rgba(34, 211, 238, 0.14), rgba(99, 102, 241, 0.06) 45%, transparent 75%)`,
        }}
      />
      <div className="relative z-10">{children}</div>
    </div>
  );
}

function parseUrlToWorkspaceSlug(rawUrl: string): string {
  const withoutProtocol = rawUrl.trim().replace(/^https?:\/\//i, "");
  const hostOnly = withoutProtocol.split("/")[0] ?? "workspace";
  const baseDomain = hostOnly.split(".")[0] ?? "workspace";
  const slug = baseDomain
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return slug || "workspace";
}

export default function AgenticFlowLandingPage(): React.JSX.Element {
  const [targetUrl, setTargetUrl] = useState<string>("https://apex-automation.example");
  const [localeInput, setLocaleInput] = useState<string>("regional-hub");
  const [serviceInput, setServiceInput] = useState<string>("workflow-automation");
  const [activeSlug, setActiveSlug] = useState<string>("apex-automation");

  const cleanLocale =
    localeInput
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "") || "regional-hub";
  const cleanService =
    serviceInput
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "") || "workflow-automation";

  const generatedSeoPath = `/seo/${activeSlug}/${cleanLocale}/${cleanService}`;

  const handleSandboxProvision = (event: React.FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    setActiveSlug(parseUrlToWorkspaceSlug(targetUrl));
  };

  return (
    <main className="ambient-mesh-bg min-h-screen bg-[#04060b] px-6 py-12 text-slate-100 md:px-10 md:py-16">
      <div className="mx-auto max-w-6xl space-y-12">
        <SpotlightSurface className="rounded-2xl px-5 py-3.5">
          <nav className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-2.5">
              <span className="h-2.5 w-2.5 rounded-full bg-cyan-400 shadow-sm shadow-cyan-300" />
              <span className="text-sm font-semibold tracking-wider text-white uppercase">
                AgenticFlow
              </span>
            </div>
            <div className="flex items-center gap-3 text-xs">
              <Link
                href={generatedSeoPath}
                className="rounded-xl border border-white/10 bg-white/5 px-3.5 py-2 text-slate-200 transition hover:border-cyan-400/40"
              >
                Preview SEO Page
              </Link>
              <Link
                href="/dashboard"
                className="rounded-xl bg-cyan-400 px-4 py-2 font-semibold text-slate-950 transition hover:bg-cyan-300"
              >
                Open Dashboard
              </Link>
            </div>
          </nav>
        </SpotlightSurface>

        <SpotlightSurface className="obsidian-hairline-glow p-8 md:p-12">
          <div className="inline-flex items-center gap-2 rounded-full border border-cyan-400/30 bg-cyan-500/10 px-3.5 py-1 text-xs font-medium text-cyan-300">
            <span>Autonomous Revenue &amp; Local Search</span>
            <span aria-hidden="true">•</span>
            <span className="font-mono">$0 Fixed Infra Launch</span>
          </div>

          <h1 className="mt-6 max-w-4xl text-4xl font-semibold tracking-tight text-white md:text-6xl">
            Turn every local service page and chat turn into qualified pipeline.
          </h1>

          <p className="mt-5 max-w-2xl text-base leading-relaxed text-slate-300">
            Built with fail-closed multi-tenant PostgreSQL isolation, pgvector semantic caching,
            interactive chat micro-widgets, and deterministic lead follow-up state locks.
          </p>

          <form
            onSubmit={handleSandboxProvision}
            className="mt-8 grid gap-3 rounded-2xl border border-white/10 bg-black/45 p-4 md:grid-cols-12"
          >
            <input
              type="url"
              required
              value={targetUrl}
              onChange={(e) => setTargetUrl(e.target.value)}
              placeholder="https://your-company.example"
              aria-label="Business website URL"
              className="rounded-xl border border-white/15 bg-white/5 px-3.5 py-2.5 text-xs text-white placeholder-slate-400 focus:border-cyan-400 focus:outline-none md:col-span-5"
            />
            <input
              type="text"
              value={localeInput}
              onChange={(e) => setLocaleInput(e.target.value)}
              placeholder="Target region / market"
              aria-label="Target region or market"
              className="rounded-xl border border-white/15 bg-white/5 px-3.5 py-2.5 text-xs text-white placeholder-slate-400 focus:border-cyan-400 focus:outline-none md:col-span-3"
            />
            <input
              type="text"
              value={serviceInput}
              onChange={(e) => setServiceInput(e.target.value)}
              placeholder="Core service"
              aria-label="Core service"
              className="rounded-xl border border-white/15 bg-white/5 px-3.5 py-2.5 text-xs text-white placeholder-slate-400 focus:border-cyan-400 focus:outline-none md:col-span-2"
            />
            <button
              type="submit"
              className="rounded-xl bg-cyan-400 px-4 py-2.5 text-xs font-semibold text-slate-950 transition hover:bg-cyan-300 md:col-span-2"
            >
              30s Sandbox
            </button>
          </form>

          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-400">
            <span>
              Generated Sandbox Route:{" "}
              <Link
                href={generatedSeoPath}
                className="font-mono text-cyan-300 underline decoration-cyan-400/40 underline-offset-4 hover:text-cyan-200"
              >
                {generatedSeoPath}
              </Link>
            </span>
            <span className="font-mono text-emerald-300">Semantic Cache + Atomic Quota Active</span>
          </div>
        </SpotlightSurface>

        <section className="grid gap-5 md:grid-cols-3">
          <SpotlightSurface className="p-6">
            <h2 className="text-sm font-semibold text-cyan-300">pgvector Semantic Cache</h2>
            <p className="mt-2 text-xs leading-relaxed text-slate-300">
              High-similarity repeat questions resolve directly from tenant-scoped PostgreSQL cache
              entries with zero extra LLM token cost.
            </p>
          </SpotlightSurface>
          <SpotlightSurface className="p-6">
            <h2 className="text-sm font-semibold text-indigo-300">Generative Micro-Widgets</h2>
            <p className="mt-2 text-xs leading-relaxed text-slate-300">
              Interactive booking cards, real-time quote estimators, and lead forms render directly
              inside the dark glassmorphism widget.
            </p>
          </SpotlightSurface>
          <SpotlightSurface className="p-6">
            <h2 className="text-sm font-semibold text-emerald-300">Pre-Send Suppression Lock</h2>
            <p className="mt-2 text-xs leading-relaxed text-slate-300">
              Scheduled follow-up workers re-verify lead suppression state inside a transaction
              immediately prior to external dispatch.
            </p>
          </SpotlightSurface>
        </section>
      </div>

      <GenerativeChatWidget
        tenantSlug={activeSlug}
        apiEndpoint="/api/chat"
        sandboxUrl="/dashboard"
        brandName={activeSlug.replace(/-/g, " ").toUpperCase()}
      />
    </main>
  );
}