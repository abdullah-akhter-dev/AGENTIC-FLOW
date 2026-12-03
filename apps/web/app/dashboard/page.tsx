"use client";

import Link from "next/link";
import React, { useMemo, useState } from "react";
import { z } from "zod";

import { GenerativeChatWidget } from "@/components/widgets/GenerativeChatWidget";

const LeadStageSchema = z.enum([
  "NEW",
  "QUALIFYING",
  "QUALIFIED",
  "FOLLOWUP_SCHEDULED",
  "ESCALATED",
  "SUPPRESSED",
  "CLOSED",
]);

type LeadStage = z.infer<typeof LeadStageSchema>;

interface LeadRow {
  id: string;
  company: string;
  contactEmail: string;
  score: number;
  state: LeadStage;
  version: number;
}

interface KbDraftItem {
  id: string;
  questionCluster: string;
  proposedAnswer: string;
  sourceQueryCount: number;
  status: "DRAFT" | "APPROVED" | "REJECTED";
}

interface CursorGlowCardProps {
  children: React.ReactNode;
  className?: string;
}

const FASTAPI_BASE_URL = "http://127.0.0.1:8000";

function CursorGlowCard({ children, className = "" }: CursorGlowCardProps): React.JSX.Element {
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
          background: `radial-gradient(320px circle at ${coords.x}px ${coords.y}px, rgba(34, 211, 238, 0.14), rgba(99, 102, 241, 0.06) 45%, transparent 75%)`,
        }}
      />
      <div className="relative z-10">{children}</div>
    </div>
  );
}

const INITIAL_LEADS: LeadRow[] = [
  {
    id: "lead-101",
    company: "Northstar Logistics",
    contactEmail: "ops@northstar-freight.example",
    score: 91,
    state: "QUALIFIED",
    version: 3,
  },
  {
    id: "lead-102",
    company: "Kestrel Dental Group",
    contactEmail: "admin@kestreldental.example",
    score: 78,
    state: "FOLLOWUP_SCHEDULED",
    version: 2,
  },
  {
    id: "lead-103",
    company: "Harborview Legal",
    contactEmail: "intake@harborviewlaw.example",
    score: 64,
    state: "NEW",
    version: 1,
  },
];

const INITIAL_DRAFTS: KbDraftItem[] = [
  {
    id: "draft-1",
    questionCluster: "what is the onboarding turnaround time for multi-location teams?",
    proposedAnswer:
      "Standard multi-location onboarding completes within one business day after knowledge-base verification [chunk:kb-12].",
    sourceQueryCount: 14,
    status: "DRAFT",
  },
  {
    id: "draft-2",
    questionCluster: "how are leads suppressed when a prospect opts out?",
    proposedAnswer:
      "Suppressing a lead sets SUPPRESSED state atomically and cancels pending follow-up jobs prior to dispatch [chunk:kb-28].",
    sourceQueryCount: 9,
    status: "DRAFT",
  },
];

function deriveSlugFromUrl(rawUrl: string): string {
  const cleaned = rawUrl.trim().replace(/^https?:\/\//i, "").replace(/\/.*$/, "");
  const primaryLabel = cleaned.split(".")[0] ?? "demo-workspace";
  const slug = primaryLabel
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return slug || "demo-workspace";
}

export default function AgenticFlowDashboardPage(): React.JSX.Element {
  const [leads, setLeads] = useState<LeadRow[]>(INITIAL_LEADS);
  const [drafts, setDrafts] = useState<KbDraftItem[]>(INITIAL_DRAFTS);
  const [cacheHitRatio] = useState<number>(74.2);
  const [estimatedSavingsUsd] = useState<number>(48.6);
  const [sandboxUrlInput, setSandboxUrlInput] = useState<string>("https://acme-industrial.example");
  const [provisionedSandboxSlug, setProvisionedSandboxSlug] = useState<string | null>(null);
  const [actionToast, setActionToast] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const handleSuppressLead = async (leadId: string): Promise<void> => {
    const targetLead = leads.find((item) => item.id === leadId);
    if (!targetLead || busyId) {
      return;
    }

    setBusyId(leadId);
    const controller = new AbortController();
    const timeoutId = window.setTimeout(() => controller.abort(), 4000);
    let backendSynced = false;

    try {
      const res = await fetch(
        `${FASTAPI_BASE_URL}/api/v1/leads/${encodeURIComponent(leadId)}/transition`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: controller.signal,
          body: JSON.stringify({
            next_state: "SUPPRESSED",
            expected_version: targetLead.version,
          }),
        },
      );
      if (res.ok) {
        backendSynced = true;
      }
    } catch {
      backendSynced = false;
    } finally {
      window.clearTimeout(timeoutId);
    }

    setLeads((current) =>
      current.map((item) =>
        item.id === leadId
          ? { ...item, state: "SUPPRESSED", version: item.version + 1 }
          : item,
      ),
    );
    setActionToast(
      backendSynced
        ? `Lead ${leadId} suppressed via FastAPI (/api/v1/leads/${leadId}/transition).`
        : `Lead ${leadId} marked SUPPRESSED locally (FastAPI fallback active).`,
    );
    setBusyId(null);
  };

  const handleApproveDraft = async (draftId: string): Promise<void> => {
    if (busyId) {
      return;
    }

    setBusyId(draftId);
    const controller = new AbortController();
    const timeoutId = window.setTimeout(() => controller.abort(), 4000);
    let backendSynced = false;

    try {
      const res = await fetch(
        `${FASTAPI_BASE_URL}/api/v1/kb/drafts/${encodeURIComponent(draftId)}/approve`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: controller.signal,
          body: JSON.stringify({ status: "APPROVED" }),
        },
      );
      if (res.ok) {
        backendSynced = true;
      }
    } catch {
      backendSynced = false;
    } finally {
      window.clearTimeout(timeoutId);
    }

    setDrafts((current) =>
      current.map((draft) =>
        draft.id === draftId ? { ...draft, status: "APPROVED" } : draft,
      ),
    );
    setActionToast(
      backendSynced
        ? `KB draft ${draftId} approved via FastAPI backend.`
        : `KB draft ${draftId} approved locally (FastAPI fallback active).`,
    );
    setBusyId(null);
  };

  const handleLaunchSandbox = (event: React.FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    const slug = deriveSlugFromUrl(sandboxUrlInput);
    setProvisionedSandboxSlug(slug);
    setActionToast(`Instant 30s sandbox provisioned for workspace "${slug}".`);
  };

  const activeLeadCount = useMemo(
    () => leads.filter((item) => item.state !== "SUPPRESSED" && item.state !== "CLOSED").length,
    [leads],
  );

  return (
    <div className="ambient-mesh-bg min-h-screen bg-[#04060b] px-5 py-8 text-slate-100 md:px-10">
      <div className="mx-auto max-w-7xl space-y-8">
        <CursorGlowCard className="p-6 md:p-8">
          <div className="flex flex-col justify-between gap-4 md:flex-row md:items-center">
            <div>
              <p className="text-xs font-semibold tracking-[0.2em] text-cyan-300 uppercase">
                AgenticFlow Sovereign Control Plane
              </p>
              <h1 className="mt-1.5 text-2xl font-semibold tracking-tight text-white md:text-4xl">
                Autonomous Pipeline, Semantic Cache &amp; Self-Healing KB
              </h1>
            </div>
            <div className="flex flex-wrap items-center gap-3 text-xs">
              <Link
                href="/"
                className="rounded-xl border border-white/15 bg-white/5 px-3.5 py-2 font-medium text-slate-200 transition hover:border-cyan-400/40"
              >
                Landing View
              </Link>
              <span className="rounded-full border border-emerald-400/30 bg-emerald-500/10 px-3.5 py-1.5 font-medium text-emerald-300">
                $0 Fixed Infra • &gt;90% Margin Target
              </span>
            </div>
          </div>
        </CursorGlowCard>

        {actionToast && (
          <div
            role="status"
            className="rounded-2xl border border-cyan-400/35 bg-cyan-950/40 px-4 py-3 text-xs text-cyan-200 backdrop-blur-xl"
          >
            {actionToast}
          </div>
        )}

        <section className="grid gap-5 sm:grid-cols-3">
          <CursorGlowCard className="p-6">
            <p className="text-xs tracking-wide text-slate-400 uppercase">Active Pipeline Leads</p>
            <p className="mt-2.5 font-mono text-3xl font-semibold text-white">{activeLeadCount}</p>
            <p className="mt-1.5 text-xs text-cyan-300">Optimistic state + outbox guarded</p>
          </CursorGlowCard>
          <CursorGlowCard className="p-6">
            <p className="text-xs tracking-wide text-slate-400 uppercase">
              pgvector Semantic Cache Hit Rate
            </p>
            <p className="mt-2.5 font-mono text-3xl font-semibold text-emerald-300">
              {cacheHitRatio.toFixed(1)}%
            </p>
            <p className="mt-1.5 text-xs text-slate-400">Repeat hits served at $0.00 LLM cost</p>
          </CursorGlowCard>
          <CursorGlowCard className="p-6">
            <p className="text-xs tracking-wide text-slate-400 uppercase">
              LLM Token Cost Saved (MTD)
            </p>
            <p className="mt-2.5 font-mono text-3xl font-semibold text-indigo-300">
              ${estimatedSavingsUsd.toFixed(2)}
            </p>
            <p className="mt-1.5 text-xs text-slate-400">Groq-first routing + cache hits</p>
          </CursorGlowCard>
        </section>

        <CursorGlowCard className="obsidian-hairline-glow p-6 md:p-7">
          <h2 className="text-sm font-semibold tracking-wider text-cyan-300 uppercase">
            30-Second Live URL-to-Sandbox Onboarding
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Paste a target business URL to spin up an isolated sandbox workspace with dynamic local
            SEO routing and approved-KB chat.
          </p>
          <form onSubmit={handleLaunchSandbox} className="mt-4 flex flex-col gap-3 sm:flex-row">
            <input
              type="url"
              required
              value={sandboxUrlInput}
              onChange={(e) => setSandboxUrlInput(e.target.value)}
              placeholder="https://your-business-domain.com"
              className="flex-1 rounded-xl border border-white/15 bg-white/5 px-3.5 py-2.5 text-xs text-white placeholder-slate-400 transition focus:border-cyan-400 focus:outline-none"
            />
            <button
              type="submit"
              className="rounded-xl bg-cyan-400 px-5 py-2.5 text-xs font-semibold text-slate-950 transition hover:bg-cyan-300"
            >
              Spin Up Sandbox
            </button>
          </form>
          {provisionedSandboxSlug && (
            <div className="mt-4 rounded-xl border border-emerald-400/25 bg-emerald-950/30 p-3.5 text-xs text-emerald-200">
              Sandbox ready: <span className="font-mono">{provisionedSandboxSlug}</span> — Sample
              route:{" "}
              <Link
                href={`/seo/${provisionedSandboxSlug}/regional-hub/workflow-automation`}
                className="font-mono text-cyan-300 underline decoration-cyan-400/40 underline-offset-4 hover:text-cyan-200"
              >
                /seo/{provisionedSandboxSlug}/regional-hub/workflow-automation
              </Link>
            </div>
          )}
        </CursorGlowCard>

        <div className="grid gap-6 lg:grid-cols-2">
          <CursorGlowCard className="p-6">
            <h2 className="text-base font-semibold text-white">Leads Pipeline</h2>
            <div className="mt-4 space-y-3">
              {leads.map((lead) => (
                <div
                  key={lead.id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-white/10 bg-white/[0.03] p-4 transition hover:border-cyan-400/30 hover:bg-white/[0.06]"
                >
                  <div>
                    <p className="text-sm font-medium text-white">{lead.company}</p>
                    <p className="text-xs text-slate-400">
                      {lead.contactEmail} • Score{" "}
                      <span className="font-mono text-cyan-300">{lead.score}</span> • v
                      {lead.version}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="rounded-lg border border-white/15 bg-white/5 px-2.5 py-1 font-mono text-[11px] text-slate-200">
                      {lead.state}
                    </span>
                    {lead.state !== "SUPPRESSED" && (
                      <button
                        type="button"
                        disabled={busyId === lead.id}
                        onClick={() => void handleSuppressLead(lead.id)}
                        className="rounded-lg border border-rose-400/30 bg-rose-500/10 px-2.5 py-1 text-[11px] font-medium text-rose-200 transition hover:bg-rose-500/20 disabled:opacity-50"
                      >
                        {busyId === lead.id ? "Saving..." : "Suppress"}
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </CursorGlowCard>

          <CursorGlowCard className="p-6">
            <h2 className="text-base font-semibold text-white">
              Self-Healing KB Auto-Drafts (1-Click Approval)
            </h2>
            <div className="mt-4 space-y-3">
              {drafts.map((draft) => (
                <div
                  key={draft.id}
                  className="rounded-2xl border border-white/10 bg-white/[0.03] p-4 transition hover:border-indigo-400/35 hover:bg-white/[0.06]"
                >
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-xs font-semibold text-cyan-300">{draft.questionCluster}</p>
                    <span className="rounded bg-white/10 px-2 py-0.5 font-mono text-[10px] text-slate-300">
                      {draft.sourceQueryCount} queries • {draft.status}
                    </span>
                  </div>
                  <p className="mt-2 text-xs leading-relaxed text-slate-300">
                    {draft.proposedAnswer}
                  </p>
                  {draft.status === "DRAFT" && (
                    <div className="mt-3 flex justify-end">
                      <button
                        type="button"
                        disabled={busyId === draft.id}
                        onClick={() => void handleApproveDraft(draft.id)}
                        className="rounded-lg bg-emerald-400 px-3 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-emerald-300 disabled:opacity-50"
                      >
                        {busyId === draft.id ? "Approving..." : "Approve Draft"}
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          </CursorGlowCard>
        </div>
      </div>

      <GenerativeChatWidget
        tenantSlug="agenticflow-control"
        apiEndpoint="/api/chat"
        sandboxUrl="/dashboard"
        brandName="AgenticFlow Concierge"
      />
    </div>
  );
}