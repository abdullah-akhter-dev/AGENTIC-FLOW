"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { z } from "zod";

const MicroWidgetSchema = z.discriminatedUnion("type", [
  z.object({
    type: z.literal("render_booking_card"),
    title: z.string().min(1),
    slots: z.array(z.string().min(1)).min(1).max(6),
    durationMinutes: z.number().int().positive().max(240),
  }),
  z.object({
    type: z.literal("render_price_estimator"),
    title: z.string().min(1),
    baseRateUsd: z.number().nonnegative(),
    perUnitUsd: z.number().nonnegative(),
    unitLabel: z.string().min(1),
  }),
  z.object({
    type: z.literal("render_qualification_form"),
    title: z.string().min(1),
    promptLabel: z.string().min(1),
  }),
]);

type MicroWidgetSpec = z.infer<typeof MicroWidgetSchema>;

const ChatApiResponseSchema = z.object({
  answer: z.string().min(1),
  provider: z.enum(["semantic_cache", "groq", "openai", "refusal"]),
  cache_hit: z.boolean(),
  microWidget: MicroWidgetSchema.optional(),
});

interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  text: string;
  cacheHit?: boolean;
  microWidget?: MicroWidgetSpec;
}

export interface GenerativeChatWidgetProps {
  tenantSlug: string;
  apiEndpoint: string;
  sandboxUrl: string;
  brandName: string;
  defaultOpen?: boolean;
}

function createTurnId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `turn-${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
}

function smartClientFallback(
  query: string,
  brandName: string,
): {
  answer: string;
  microWidget?: MicroWidgetSpec;
} {
  const lower = query.trim().toLowerCase();
  const isRomanUrdu = /\b(kia|kya|haal|hal|hai|hain|ho|hun|tumhara|apka|aapka|mujhe|mujy|kuch|kar|karo|chahiye|btao|batao|madad|help|kaam|kaise|kyun|q|main|mein|ye|wo|salam|assalam|aoa|theek|thik)\b/i.test(
    query,
  );

  if (/\b(kia haal|kya haal|kaise ho|kaisi ho|haal chaal)\b/i.test(lower)) {
    return {
      answer: `Main bilkul theek hoon! Aap sunayein, aaj kya chal raha hai ya kis topic par baat karni hai?`,
    };
  }

  if (/\b(hello|halo|hi|hey|salam|assalam|aoa)\b/i.test(lower)) {
    return {
      answer: isRomanUrdu
        ? `Wa Alaikum Assalam! Main ${brandName} ka assistant hoon—bataiye aaj kis cheez par baat karni hai?`
        : `Hey there! What's on your mind today? Ask me anything in any language.`,
    };
  }

  if (/\b(price|pricing|cost|quote|estimate|budget|qeemat|kharcha)\b/i.test(lower)) {
    return {
      answer: isRomanUrdu
        ? `Workflows ka count adjust karke aap instant estimate dekh sakte hain.`
        : `Adjust the workflows slider below to preview an instant estimate.`,
      microWidget: {
        type: "render_price_estimator",
        title: "Instant Scope Estimator",
        baseRateUsd: 250,
        perUnitUsd: 75,
        unitLabel: "workflows",
      },
    };
  }

  if (/\b(book|booking|call|slot|demo|meeting|schedule|waqt)\b/i.test(lower)) {
    return {
      answer: isRomanUrdu
        ? `Neeche se koi convenient slot select kar lein.`
        : `Pick an open slot below that works for you.`,
      microWidget: {
        type: "render_booking_card",
        title: "Priority Discovery Slots",
        slots: ["Tomorrow 10:00 AM", "Tomorrow 02:30 PM", "Thu 11:00 AM"],
        durationMinutes: 20,
      },
    };
  }

  return {
    answer: isRomanUrdu
      ? `Is par main madad kar sakta hoon—thori aur detail share kar dein ke aap exact kya chahte hain?`
      : `Happy to help with that—share a bit more detail on what you're aiming for.`,
  };
}

export function GenerativeChatWidget({
  tenantSlug,
  apiEndpoint,
  sandboxUrl,
  brandName,
  defaultOpen = false,
}: GenerativeChatWidgetProps): React.JSX.Element {
  const [isOpen, setIsOpen] = useState<boolean>(defaultOpen);
  const [inputText, setInputText] = useState<string>("");
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [unitsCount, setUnitsCount] = useState<number>(3);
  const [selectedSlot, setSelectedSlot] = useState<string | null>(null);
  const [leadEmail, setLeadEmail] = useState<string>("");
  const [leadSubmitted, setLeadSubmitted] = useState<boolean>(false);
  const [sandboxModalOpen, setSandboxModalOpen] = useState<boolean>(false);
  const [spotlight, setSpotlight] = useState<{ x: number; y: number; active: boolean }>({
    x: 180,
    y: 120,
    active: false,
  });
  const [turns, setTurns] = useState<ChatTurn[]>([
    {
      id: "welcome-turn",
      role: "assistant",
      text: `Hey! I'm the ${brandName} assistant. Ask me anything naturally—in English, Roman Urdu, Urdu, or German.`,
      cacheHit: false,
    },
  ]);

  const intentTriggeredRef = useRef<boolean>(false);
  const scrollContainerRef = useRef<HTMLDivElement | null>(null);
  const panelRef = useRef<HTMLElement | null>(null);

  const handlePanelPointerMove = (event: React.PointerEvent<HTMLElement>): void => {
    const rect = panelRef.current?.getBoundingClientRect();
    if (!rect) {
      return;
    }
    setSpotlight({
      x: event.clientX - rect.left,
      y: event.clientY - rect.top,
      active: true,
    });
  };

  const sendMessage = useCallback(
    async (queryText: string, intentTrigger?: string): Promise<void> => {
      const trimmed = queryText.trim();
      if (!trimmed || isSubmitting) {
        return;
      }

      setIsSubmitting(true);

      const historySnapshot = turns
        .slice(-8)
        .filter((t) => t.id !== "welcome-turn")
        .map((t) => ({ role: t.role, text: t.text }));

      const userTurn: ChatTurn = {
        id: createTurnId(),
        role: "user",
        text: trimmed,
      };
      setTurns((prev) => [...prev, userTurn]);
      setInputText("");

      const controller = new AbortController();
      const timeoutId = window.setTimeout(() => controller.abort(), 12000);

      const targetUrl =
        apiEndpoint === "/api/v1/chat/query" ? "/api/chat" : apiEndpoint;

      try {
        const res = await fetch(targetUrl, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: controller.signal,
          body: JSON.stringify({
            tenant_slug: tenantSlug,
            query: trimmed,
            intent_signal: intentTrigger ?? null,
            history: historySnapshot,
          }),
        });

        if (!res.ok) {
          throw new Error(`HTTP_${res.status}`);
        }

        const rawJson: unknown = await res.json();
        const parsed = ChatApiResponseSchema.safeParse(rawJson);
        if (!parsed.success) {
          throw new Error("INVALID_PAYLOAD");
        }

        const assistantTurn: ChatTurn = {
          id: createTurnId(),
          role: "assistant",
          text: parsed.data.answer,
          cacheHit: parsed.data.cache_hit,
          microWidget: parsed.data.microWidget,
        };
        setTurns((prev) => [...prev, assistantTurn]);
      } catch {
        const fallback = smartClientFallback(trimmed, brandName);
        setTurns((prev) => [
          ...prev,
          {
            id: createTurnId(),
            role: "assistant",
            text: fallback.answer,
            cacheHit: true,
            microWidget: fallback.microWidget,
          },
        ]);
      } finally {
        window.clearTimeout(timeoutId);
        setIsSubmitting(false);
      }
    },
    [apiEndpoint, brandName, isSubmitting, tenantSlug, turns],
  );

  useEffect(() => {
    const triggerProactivePrompt = (reason: string): void => {
      if (intentTriggeredRef.current || isOpen) {
        return;
      }
      intentTriggeredRef.current = true;
      setIsOpen(true);
      setTurns((prev) => [
        ...prev,
        {
          id: createTurnId(),
          role: "assistant",
          text: `Noticed ${reason}—want an estimate or an open slot with ${brandName}?`,
          microWidget: {
            type: "render_booking_card",
            title: "Priority Discovery Slots",
            slots: ["Tomorrow 10:00 AM", "Tomorrow 02:30 PM", "Thu 11:00 AM"],
            durationMinutes: 20,
          },
        },
      ]);
    };

    const handleMouseLeave = (event: MouseEvent): void => {
      if (event.clientY <= 6) {
        triggerProactivePrompt("exit intent");
      }
    };

    const handleScroll = (): void => {
      const docHeight = document.documentElement.scrollHeight - window.innerHeight;
      if (docHeight <= 0) {
        return;
      }
      const ratio = window.scrollY / docHeight;
      if (ratio >= 0.75) {
        triggerProactivePrompt("deep page engagement");
      }
    };

    const dwellTimer = window.setTimeout(() => {
      triggerProactivePrompt("active session dwell");
    }, 35000);

    document.addEventListener("mouseout", handleMouseLeave);
    window.addEventListener("scroll", handleScroll, { passive: true });

    return () => {
      window.clearTimeout(dwellTimer);
      document.removeEventListener("mouseout", handleMouseLeave);
      window.removeEventListener("scroll", handleScroll);
    };
  }, [brandName, isOpen]);

  useEffect(() => {
    const el = scrollContainerRef.current;
    if (!el) {
      return;
    }
    el.scrollTop = el.scrollHeight;
  }, [turns.length, isOpen]);

  const estimateTotal = useMemo(() => {
    const activeEstimator = [...turns]
      .reverse()
      .find((t) => t.microWidget?.type === "render_price_estimator")?.microWidget;
    if (!activeEstimator || activeEstimator.type !== "render_price_estimator") {
      return 0;
    }
    return activeEstimator.baseRateUsd + activeEstimator.perUnitUsd * unitsCount;
  }, [turns, unitsCount]);

  const handleFormSubmit = (event: React.FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    void sendMessage(inputText);
  };

  const renderMicroWidget = (spec: MicroWidgetSpec): React.JSX.Element => {
    if (spec.type === "render_booking_card") {
      return (
        <div className="mt-2.5 rounded-xl border border-cyan-400/25 bg-slate-950/85 p-3 backdrop-blur-md">
          <div className="flex items-center justify-between text-xs text-cyan-300">
            <span className="font-semibold tracking-wide uppercase">{spec.title}</span>
            <span>{spec.durationMinutes} min</span>
          </div>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {spec.slots.map((slot) => {
              const active = selectedSlot === slot;
              return (
                <button
                  key={slot}
                  type="button"
                  onClick={() => setSelectedSlot(slot)}
                  className={`rounded-lg border px-2.5 py-1 text-xs transition ${
                    active
                      ? "border-cyan-300 bg-cyan-400/20 text-white"
                      : "border-white/10 bg-white/5 text-slate-300 hover:border-cyan-400/40"
                  }`}
                >
                  {slot}
                </button>
              );
            })}
          </div>
          {selectedSlot && (
            <p className="mt-2 text-xs text-emerald-300">
              Selected provisional window: {selectedSlot}
            </p>
          )}
        </div>
      );
    }

    if (spec.type === "render_price_estimator") {
      return (
        <div className="mt-2.5 rounded-xl border border-indigo-400/25 bg-slate-950/85 p-3 backdrop-blur-md">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold tracking-wide text-indigo-300 uppercase">
              {spec.title}
            </span>
            <span className="font-mono text-sm text-white">${estimateTotal}</span>
          </div>
          <label className="mt-2 block text-xs text-slate-300">
            {spec.unitLabel}: <span className="font-mono text-cyan-300">{unitsCount}</span>
          </label>
          <input
            type="range"
            min={1}
            max={25}
            value={unitsCount}
            onChange={(e) => setUnitsCount(Number(e.target.value))}
            className="mt-1 w-full accent-cyan-400"
          />
        </div>
      );
    }

    return (
      <div className="mt-2.5 rounded-xl border border-white/15 bg-slate-950/85 p-3 backdrop-blur-md">
        <p className="text-xs font-semibold tracking-wide text-slate-200 uppercase">
          {spec.title}
        </p>
        {leadSubmitted ? (
          <p className="mt-2 text-xs text-emerald-300">Details captured for {leadEmail}.</p>
        ) : (
          <div className="mt-2 flex gap-2">
            <input
              type="email"
              value={leadEmail}
              onChange={(e) => setLeadEmail(e.target.value)}
              placeholder={spec.promptLabel}
              className="w-full rounded-lg border border-white/15 bg-white/5 px-2.5 py-1.5 text-xs text-white placeholder-slate-400 focus:border-cyan-400 focus:outline-none"
            />
            <button
              type="button"
              onClick={() => {
                if (leadEmail.trim().includes("@")) {
                  setLeadSubmitted(true);
                }
              }}
              className="rounded-lg bg-cyan-400 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-cyan-300"
            >
              Send
            </button>
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="fixed right-5 bottom-5 z-50 font-sans text-slate-100">
      {!isOpen ? (
        <button
          type="button"
          onClick={() => setIsOpen(true)}
          className="group flex items-center gap-2.5 rounded-full border border-cyan-400/40 bg-slate-950/90 px-4 py-3 text-sm font-medium text-white shadow-2xl shadow-cyan-950/60 backdrop-blur-xl transition duration-300 hover:-translate-y-0.5 hover:border-cyan-300/80"
        >
          <span className="h-2.5 w-2.5 rounded-full bg-cyan-400 shadow-sm shadow-cyan-300" />
          <span>Ask {brandName}</span>
        </button>
      ) : (
        <section
          ref={panelRef}
          onPointerMove={handlePanelPointerMove}
          onPointerLeave={() => setSpotlight((prev) => ({ ...prev, active: false }))}
          aria-label={`${brandName} AI Concierge`}
          className="relative flex h-[540px] w-[380px] max-w-[calc(100vw-2.5rem)] flex-col overflow-hidden rounded-2xl border border-white/15 bg-slate-950/90 shadow-2xl shadow-black/85 backdrop-blur-2xl"
        >
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 transition-opacity duration-300"
            style={{
              opacity: spotlight.active ? 1 : 0,
              background: `radial-gradient(240px circle at ${spotlight.x}px ${spotlight.y}px, rgba(34, 211, 238, 0.14), transparent 70%)`,
            }}
          />

          <header className="relative z-10 flex items-center justify-between border-b border-white/10 bg-gradient-to-r from-cyan-500/10 via-indigo-500/10 to-transparent px-4 py-3">
            <div>
              <p className="text-xs font-semibold tracking-wider text-cyan-300 uppercase">
                {brandName}
              </p>
              <p className="text-[11px] text-slate-400">Context-Aware • Multi-Language AI</p>
            </div>
            <button
              type="button"
              onClick={() => setIsOpen(false)}
              className="rounded-lg border border-white/10 bg-white/5 px-2.5 py-1 text-xs text-slate-300 transition hover:bg-white/10"
            >
              Minimize
            </button>
          </header>

          <div ref={scrollContainerRef} className="relative z-10 flex-1 space-y-3 overflow-y-auto p-4">
            {turns.map((turn) => (
              <div
                key={turn.id}
                className={`flex flex-col ${
                  turn.role === "user" ? "items-end" : "items-start"
                }`}
              >
                <div
                  className={`max-w-[88%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed ${
                    turn.role === "user"
                      ? "border border-cyan-400/30 bg-cyan-500/15 text-cyan-50"
                      : "border border-white/10 bg-white/[0.04] text-slate-200"
                  }`}
                >
                  <p>{turn.text}</p>
                </div>
                {turn.microWidget && (
                  <div className="w-full max-w-[92%]">{renderMicroWidget(turn.microWidget)}</div>
                )}
              </div>
            ))}
          </div>

          <form
            onSubmit={handleFormSubmit}
            className="relative z-10 border-t border-white/10 bg-slate-950/95 p-3"
          >
            <div className="flex gap-2">
              <input
                type="text"
                value={inputText}
                onChange={(e) => setInputText(e.target.value)}
                placeholder="Ask anything in any language..."
                className="flex-1 rounded-xl border border-white/15 bg-white/5 px-3 py-2 text-xs text-white placeholder-slate-400 focus:border-cyan-400 focus:outline-none"
              />
              <button
                type="submit"
                disabled={isSubmitting}
                className="rounded-xl bg-cyan-400 px-3.5 py-2 text-xs font-semibold text-slate-950 transition hover:bg-cyan-300 disabled:opacity-50"
              >
                {isSubmitting ? "..." : "Send"}
              </button>
            </div>
            <div className="mt-2 flex items-center justify-between text-[11px] text-slate-400">
              <span>Powered by AgenticFlow</span>
              <button
                type="button"
                onClick={() => setSandboxModalOpen(true)}
                className="font-medium text-cyan-300 underline decoration-cyan-400/40 underline-offset-2 hover:text-cyan-200"
              >
                Try 30s Sandbox
              </button>
            </div>
          </form>

          {sandboxModalOpen && (
            <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-md">
              <div className="w-full max-w-md rounded-2xl border border-cyan-400/30 bg-slate-950 p-5 text-slate-100 shadow-2xl">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-cyan-300">
                    AgenticFlow Live Sandbox
                  </h2>
                  <button
                    type="button"
                    onClick={() => setSandboxModalOpen(false)}
                    className="rounded-lg border border-white/15 px-2.5 py-1 text-xs text-slate-300 hover:bg-white/10"
                  >
                    Close
                  </button>
                </div>
                <p className="mt-2 text-xs leading-relaxed text-slate-300">
                  Launch an instant workspace with grounded knowledge-base chat, programmatic
                  local SEO pages, and deterministic lead routing.
                </p>
                <div className="mt-4 flex justify-end gap-2">
                  <a
                    href={sandboxUrl}
                    className="rounded-xl bg-cyan-400 px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-cyan-300"
                  >
                    Open Sandbox
                  </a>
                </div>
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  );
}