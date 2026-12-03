import { NextResponse } from "next/server";
import { z } from "zod";

const SeoRequestSchema = z.object({
  tenant_slug: z.string().trim().min(1).max(160),
  locale_slug: z.string().trim().min(1).max(160),
  service_slug: z.string().trim().min(1).max(160),
});

interface SeoDocumentPayload {
  tenant_slug: string;
  locale_slug: string;
  service_slug: string;
  headline: string;
  summary: string;
  deliverables: string[];
  source: "fastapi_backend" | "local_fallback";
}

function formatTitle(slug: string): string {
  return slug
    .split(/[-_]+/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function buildSeoPayload(
  input: { tenant_slug: string; locale_slug: string; service_slug: string },
  source: "fastapi_backend" | "local_fallback",
  overrides?: Partial<Pick<SeoDocumentPayload, "headline" | "summary" | "deliverables">>,
): SeoDocumentPayload {
  const brand = formatTitle(input.tenant_slug) || "AgenticFlow";
  const locale = formatTitle(input.locale_slug) || "Regional Hub";
  const service = formatTitle(input.service_slug) || "Workflow Automation";

  const validDeliverables =
    Array.isArray(overrides?.deliverables) &&
    overrides.deliverables.every((item): item is string => typeof item === "string" && item.trim().length > 0)
      ? overrides.deliverables
      : [
          `Localized landing architecture for ${service} in ${locale}`,
          "Grounded knowledge-base chat with quote & slot micro-widgets",
          "Atomic lead suppression & follow-up queue protection",
        ];

  return {
    tenant_slug: input.tenant_slug,
    locale_slug: input.locale_slug,
    service_slug: input.service_slug,
    headline:
      typeof overrides?.headline === "string" && overrides.headline.trim().length > 0
        ? overrides.headline.trim()
        : `${service} in ${locale} — ${brand}`,
    summary:
      typeof overrides?.summary === "string" && overrides.summary.trim().length > 0
        ? overrides.summary.trim()
        : `Programmatic local SEO document for ${brand} targeting ${locale} prospects for ${service}.`,
    deliverables: validDeliverables,
    source,
  };
}

export async function POST(request: Request): Promise<NextResponse> {
  let rawBody: unknown;
  try {
    rawBody = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body" }, { status: 400 });
  }

  const parsed = SeoRequestSchema.safeParse(rawBody);
  if (!parsed.success) {
    return NextResponse.json({ error: "Invalid SEO document request" }, { status: 400 });
  }

  const backendBase =
    process.env.FASTAPI_BACKEND_URL?.trim() || "http://127.0.0.1:8000";

  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 4000);

  try {
    const res = await fetch(`${backendBase}/api/v1/seo/document`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: controller.signal,
      body: JSON.stringify(parsed.data),
    });

    if (res.ok) {
      const json: unknown = await res.json();
      const record =
        json && typeof json === "object" ? (json as Record<string, unknown>) : {};

      const payload = buildSeoPayload(parsed.data, "fastapi_backend", {
        headline: typeof record.headline === "string" ? record.headline : undefined,
        summary: typeof record.summary === "string" ? record.summary : undefined,
        deliverables: Array.isArray(record.deliverables)
          ? (record.deliverables as string[])
          : undefined,
      });
      return NextResponse.json(payload);
    }
  } catch {
    // Fallback to deterministic local payload when FastAPI is unreachable
  } finally {
    clearTimeout(timeoutId);
  }

  return NextResponse.json(buildSeoPayload(parsed.data, "local_fallback"));
}