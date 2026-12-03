"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import React, { useEffect, useState } from "react";
import { z } from "zod";

import { GenerativeChatWidget } from "@/components/widgets/GenerativeChatWidget";

const SeoDocumentResponseSchema = z.object({
  tenant_slug: z.string().min(1),
  locale_slug: z.string().min(1),
  service_slug: z.string().min(1),
  headline: z.string().min(1),
  summary: z.string().min(1),
  deliverables: z.array(z.string().min(1)).min(1),
  source: z.enum(["fastapi_backend", "local_fallback"]),
});

type SeoDocumentPayload = z.infer<typeof SeoDocumentResponseSchema>;

function humanizeSlug(raw: string): string {
  return raw
    .split(/[-_]+/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function buildFallbackSeoDocument(
  tenantSlug: string,
  localeSlug: string,
  serviceSlug: string,
): SeoDocumentPayload {
  const brand = humanizeSlug(tenantSlug) || "AgenticFlow Workspace";
  const locale = humanizeSlug(localeSlug) || "Regional Hub";
  const service = humanizeSlug(serviceSlug) || "Workflow Automation";

  return {
    tenant_slug: tenantSlug,
    locale_slug: localeSlug,
    service_slug: serviceSlug,
    headline: `${service} in ${locale} — Powered by ${brand}`,
    summary: `Localized programmatic landing architecture for ${brand} targeting ${locale} buyers searching for ${service}, paired with grounded knowledge-base chat and deterministic lead capture.`,
    deliverables: [
      `Localized search landing matrix for ${service} across ${locale}`,
      "Approved knowledge-base Q&A with instant pricing and slot micro-widgets",
      "Optimistic lead state transitions with pre-dispatch suppression protection",
    ],
    source: "local_fallback",
  };
}

export default function DynamicSeoSandboxPage(): React.JSX.Element {
  const params = useParams<{
    tenantSlug?: string | string[];
    localeSlug?: string | string[];
    serviceSlug?: string | string[];
  }>();

  const tenantSlug = Array.isArray(params?.tenantSlug)
    ? params.tenantSlug[0] ?? "apex-automation"
    : params?.tenantSlug ?? "apex-automation";
  const localeSlug = Array.isArray(params?.localeSlug)
    ? params.localeSlug[0] ?? "regional-hub"
    : params?.localeSlug ?? "regional-hub";
  const serviceSlug = Array.isArray(params?.serviceSlug)
    ? params.serviceSlug[0] ?? "workflow-automation"
    : params?.serviceSlug ?? "workflow-automation";

  const [doc, setDoc] = useState<SeoDocumentPayload>(() =>
    buildFallbackSeoDocument(tenantSlug, localeSlug, serviceSlug),
  );
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [spotlight, setSpotlight] = useState<{ x: number; y: number; active: boolean }>({
    x: 0,
    y: 0,
    active: false,
  });

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    const timeoutId = window.setTimeout(() => controller.abort(), 5000);

    async function loadSeoDocument(): Promise<void> {
      setIsLoading(true);
      const fallback = buildFallbackSeoDocument(tenantSlug, localeSlug, serviceSlug);

      try {
        const res = await fetch("/api/seo/document", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: controller.signal,
          body: JSON.stringify({
            tenant_slug: tenantSlug,
            locale_slug: localeSlug,
            service_slug: serviceSlug,
          }),
        });

        if (!res.ok) {
          throw new Error(`HTTP_${res.status}`);
        }

        const rawJson: unknown = await res.json();
        const parsed = SeoDocumentResponseSchema.safeParse(rawJson);
        if (!parsed.success) {
          throw new Error("INVALID_SEO_PAYLOAD");
        }

        if (!cancelled) {
          setDoc(parsed.data);
        }
      } catch {
        if (!cancelled) {
          setDoc(fallback);
        }
      } finally {
        window.clearTimeout(timeoutId);
        if (!cancelled) {
          setIsLoading(false);
        }
      }
    }

    void loadSeoDocument();

    return () => {
      cancelled = true;
      window.clearTimeout(timeoutId);
      controller.abort();
    };
  }, [localeSlug, serviceSlug, tenantSlug]);

  const handlePointerMove = (event: React.PointerEvent<HTMLElement>): void => {
    const rect = event.currentTarget.getBoundingClientRect();
    setSpotlight({
      x: event.clientX - rect.left,
      y: event.clientY - rect.top,
      active: true,
    });
  };

  return (
    <main className="ambient-mesh-bg min-h-screen bg-[#04060b] px-6 py-12 text-slate-100 md:px-10">
      <div className="mx-auto max-w-5xl space-y-8">
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-white/10 bg-slate-950/80 px-5 py-3.5 backdrop-blur-xl">
          <div className="flex items-center gap-2.5 text-xs">
            <span className="h-2.5 w-2.5 rounded-full bg-cyan-400" />
            <span className="font-mono text-cyan-300">
              /seo/{tenantSlug}/{localeSlug}/{serviceSlug}
            </span>
          </div>
          <div className="flex items-center gap-3 text-xs">
            <Link
              href="/"
              className="rounded-xl border border-white/15 bg-white/5 px-3.5 py-2 text-slate-200 transition hover:border-cyan-400/40"
            >
              Landing View
            </Link>
            <Link
              href="/dashboard"
              className="rounded-xl bg-cyan-400 px-4 py-2 font-semibold text-slate-950 transition hover:bg-cyan-300"
            >
              Open Dashboard
            </Link>
          </div>
        </div>

        <section
          onPointerMove={handlePointerMove}
          onPointerLeave={() => setSpotlight((prev) => ({ ...prev, active: false }))}
          className="relative overflow-hidden rounded-3xl border border-white/10 bg-slate-950/85 p-8 backdrop-blur-2xl md:p-10"
        >
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -inset-px transition-opacity duration-300"
            style={{
              opacity: spotlight.active ? 1 : 0,
              background: `radial-gradient(360px circle at ${spotlight.x}px ${spotlight.y}px, rgba(34, 211, 238, 0.14), rgba(99, 102, 241, 0.06) 45%, transparent 75%)`,
            }}
          />

          <div className="relative z-10 space-y-5">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="rounded-full border border-cyan-400/30 bg-cyan-500/10 px-3 py-1 font-medium text-cyan-300">
                {humanizeSlug(localeSlug)}
              </span>
              <span className="rounded-full border border-indigo-400/30 bg-indigo-500/10 px-3 py-1 font-medium text-indigo-300">
                {humanizeSlug(serviceSlug)}
              </span>
              <span className="rounded-full border border-emerald-400/30 bg-emerald-500/10 px-3 py-1 font-mono text-[11px] text-emerald-300">
                {isLoading ? "syncing-fastapi..." : doc.source}
              </span>
            </div>

            <h1 className="text-3xl font-semibold tracking-tight text-white md:text-5xl">
              {doc.headline}
            </h1>

            <p className="max-w-3xl text-sm leading-relaxed text-slate-300 md:text-base">
              {doc.summary}
            </p>

            <div className="grid gap-4 pt-2 md:grid-cols-3">
              {doc.deliverables.map((item, idx) => (
                <div
                  key={`${item}-${idx}`}
                  className="rounded-2xl border border-white/10 bg-white/[0.03] p-4 text-xs leading-relaxed text-slate-200"
                >
                  <p className="font-mono text-[11px] text-cyan-300">0{idx + 1}</p>
                  <p className="mt-1.5">{item}</p>
                </div>
              ))}
            </div>
          </div>
        </section>
      </div>

      <GenerativeChatWidget
        tenantSlug={tenantSlug}
        apiEndpoint="/api/chat"
        sandboxUrl="/dashboard"
        brandName={humanizeSlug(tenantSlug).toUpperCase()}
      />
    </main>
  );
}