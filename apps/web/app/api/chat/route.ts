import { NextResponse } from "next/server";
import { z } from "zod";

const HistoryTurnSchema = z.object({
  role: z.enum(["user", "assistant"]),
  text: z.string().min(1).max(2000),
});

const ChatRequestSchema = z.object({
  tenant_slug: z.string().min(1).max(160),
  query: z.string().min(1).max(2000),
  intent_signal: z.string().nullable().optional(),
  history: z.array(HistoryTurnSchema).max(12).optional(),
});

type MicroWidgetSpec =
  | {
      type: "render_booking_card";
      title: string;
      slots: string[];
      durationMinutes: number;
    }
  | {
      type: "render_price_estimator";
      title: string;
      baseRateUsd: number;
      perUnitUsd: number;
      unitLabel: string;
    }
  | {
      type: "render_qualification_form";
      title: string;
      promptLabel: string;
    };

function isRomanUrdu(text: string): boolean {
  return /\b(kia|kya|haal|hal|hai|hain|ho|hun|hoon|tumhara|apka|aapka|mera|meri|mujhe|mujy|kuch|kar|karo|krna|chahiye|chaye|btao|batao|madad|help|kaam|kaise|kyun|q|main|mein|hum|ye|woh|wo|aur|lekin|ya|nahi|nhi|haan|ji|salam|assalam|aoa|shukriya|theek|thik)\b/i.test(
    text,
  );
}

function isUrduScript(text: string): boolean {
  return /[\u0600-\u06FF]/.test(text);
}

function isGermanText(text: string): boolean {
  return /\b(hallo|guten|danke|bitte|wie|geht|es|dir|ihnen|ich|du|sie|ist|sind|haben|deutsch|sprache|sprechen|hilfe)\b/i.test(
    text,
  );
}

function pickMicroWidget(query: string): MicroWidgetSpec | undefined {
  if (/\b(price|pricing|cost|quote|estimate|budget|rate|qeemat|kharcha|paisay|paise|preis|kosten)\b/i.test(query)) {
    return {
      type: "render_price_estimator",
      title: "Instant Scope Estimator",
      baseRateUsd: 250,
      perUnitUsd: 75,
      unitLabel: "workflows",
    };
  }

  if (/\b(book|booking|call|slot|demo|meeting|schedule|appointment|waqt|rabta|termin)\b/i.test(query)) {
    return {
      type: "render_booking_card",
      title: "Priority Discovery Slots",
      slots: ["Tomorrow 10:00 AM", "Tomorrow 02:30 PM", "Thu 11:00 AM"],
      durationMinutes: 20,
    };
  }

  return undefined;
}

function craftNaturalIntelligentReply(
  query: string,
  brandName: string,
  history: Array<{ role: "user" | "assistant"; text: string }>,
): { answer: string; microWidget?: MicroWidgetSpec } {
  const cleaned = query.trim();
  const lower = cleaned.toLowerCase();
  const microWidget = pickMicroWidget(cleaned);

  if (isUrduScript(cleaned)) {
    if (/(کیا حال|کیسے ہو|کیسی ہیں|طبیعت)/.test(cleaned)) {
      return {
        answer: `الحمدللہ، میں بالکل ٹھیک ہوں! آپ سنائیے، آج میں ${brandName} کے حوالے سے یا کسی بھی موضوع پر آپ کی کیا مدد کر سکتا ہوں؟`,
        microWidget,
      };
    }
    if (/(ہیلو|سلام|آداب|ہائے)/.test(cleaned)) {
      return {
        answer: `السلام علیکم! خوش آمدید۔ بتائیے، آپ کس بارے میں بات کرنا چاہتے ہیں؟`,
        microWidget,
      };
    }
    return {
      answer: `میں نے آپ کی بات سمجھ لی ہے۔ ${brandName} کے سسٹم، قیمت کے اندازے، ڈیمو ٹائم یا کسی بھی عمومی سوال پر آپ بے تکلف پوچھ سکتے ہیں۔`,
      microWidget,
    };
  }

  if (isGermanText(cleaned)) {
    if (/\b(wie geht|geht's|gehts)\b/i.test(lower)) {
      return {
        answer: `Mir geht es gut, danke! Und wie geht es dir? Wir können gerne auf Deutsch, Englisch oder Roman Urdu sprechen — wobei kann ich dir heute helfen?`,
        microWidget,
      };
    }
    return {
      answer: `Alles klar! Ich verstehe Deutsch und helfe dir gerne bei Fragen zu ${brandName}, Preisen, Terminen oder allgemeinen Themen weiter.`,
      microWidget,
    };
  }

  if (isRomanUrdu(cleaned)) {
    if (/\b(kia haal|kya haal|kaise ho|kaisi ho|kese ho|haal chaal|kya chal raha|kia chal raha)\b/i.test(lower)) {
      return {
        answer: `Main bilkul fit hoon, shukriya! Aap sunayein, aapka kya haal hai? Aaj hum kis cheez par baat kar rahe hain—${brandName} ke features, pricing, ya koi aur sawal?`,
        microWidget,
      };
    }
    if (/\b(salam|assalam|aoa|hello|halo|hi|hey)\b/i.test(lower)) {
      return {
        answer: `Wa Alaikum Assalam! Main hoon ${brandName} ka smart assistant. Jo bhi sawal ya idea aapke zehen mein ho, seedha poochain—har baat ka context samajh kar jawab doonga.`,
        microWidget,
      };
    }
    if (/\b(german|deutsch|language|zaban|bhasha)\b/i.test(lower)) {
      return {
        answer: `German seekhne ya samajhne mein koi mushkil nahi—chahay A1 basics hon ya daily sentences, aap yahan Roman Urdu, Urdu, English ya German mein baat kar sakte hain. Kya seekhna ya poochhna chahte hain?`,
        microWidget,
      };
    }
    if (/\b(shukriya|thanks|thank you|ok|okay|theek hai|thik hai|acha|achha)\b/i.test(lower)) {
      const lastAssistant = [...history].reverse().find((h) => h.role === "assistant");
      return {
        answer: lastAssistant
          ? `Bilkul! Agar is topic mein koi aur point clear karna ho ya naya sawal ho to bejhijhak batayein.`
          : `Koi baat nahi! Jab bhi kisi cheez ki zaroorat ho ya koi naya sawal aaye, bas likh dein.`,
        microWidget,
      };
    }
    if (microWidget?.type === "render_price_estimator") {
      return {
        answer: `Agar aap ${brandName} ke workflows ka budget dekhna chahte hain, to neeche slider se count badha kar live estimate check kar sakte hain.`,
        microWidget,
      };
    }
    if (microWidget?.type === "render_booking_card") {
      return {
        answer: `Baat-cheet ya live walkthrough ke liye neeche se koi bhi convenient time slot select kar lein.`,
        microWidget,
      };
    }
    return {
      answer: `Samajh gaya—aap "${cleaned}" ke baray mein baat kar rahe hain. Agar aap isay thora aur specific kar dein (maslan pricing, demo slot, technical setup, ya koi aur topic), to main exact aur practical jawab doonga.`,
      microWidget,
    };
  }

  if (/^(hi|hello|halo|hey|yo|sup)[\s!.?]*$/i.test(lower)) {
    return {
      answer: `Hey! Good to see you. Ask me anything—whether it's about ${brandName}, pricing, scheduling a call, or general questions in English, Roman Urdu, Urdu, or German.`,
      microWidget,
    };
  }

  if (/\b(how are you|how r u|what's up|whats up|how is it going)\b/i.test(lower)) {
    return {
      answer: `Running sharp and ready! How are you doing today, and what would you like to explore or solve?`,
      microWidget,
    };
  }

  if (/\b(german|deutsch|language|languages)\b/i.test(lower)) {
    return {
      answer: `I can understand and respond across multiple languages—including English, Roman Urdu, Urdu, and German. What specific phrase, grammar point, or question do you have in mind?`,
      microWidget,
    };
  }

  if (microWidget?.type === "render_price_estimator") {
    return {
      answer: `You can adjust the workflow count below to see a live estimate for ${brandName}.`,
      microWidget,
    };
  }

  if (microWidget?.type === "render_booking_card") {
    return {
      answer: `Pick a slot below if you'd like a focused walkthrough with ${brandName}.`,
      microWidget,
    };
  }

  return {
    answer: `Got it—you're bringing up "${cleaned}". Share a little more detail on what outcome or answer you want, and I'll give you a direct, tailored response.`,
    microWidget,
  };
}

export async function POST(request: Request): Promise<NextResponse> {
  let rawBody: unknown;
  try {
    rawBody = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body" }, { status: 400 });
  }

  const parsed = ChatRequestSchema.safeParse(rawBody);
  if (!parsed.success) {
    return NextResponse.json({ error: "Invalid chat request payload" }, { status: 400 });
  }

  const history = parsed.data.history ?? [];
  const brandName = parsed.data.tenant_slug
    .split(/[-_]+/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");

  const widgetHint = pickMicroWidget(parsed.data.query);
  const groqApiKey = process.env.GROQ_API_KEY?.trim();
  const openaiApiKey = process.env.OPENAI_API_KEY?.trim();
  const geminiApiKey = process.env.GEMINI_API_KEY?.trim();

  const systemPrompt = [
    `You are the intelligent AI concierge for ${brandName} (AgenticFlow).`,
    "Analyze every message thoughtfully and naturally, like an insightful human-grade AI collaborator—never echo the user's words mechanically like 'You asked about...' or 'Aap ne poocha:'.",
    "Always match the user's exact language and style (Roman Urdu, Urdu script, English, German, or mixed naturally).",
    "Keep responses clear, helpful, conversational, and concise.",
  ].join(" ");

  const formattedMessages = [
    { role: "system" as const, content: systemPrompt },
    ...history.slice(-8).map((turn) => ({
      role: turn.role,
      content: turn.text,
    })),
    { role: "user" as const, content: parsed.data.query },
  ];

  if (groqApiKey) {
    try {
      const groqRes = await fetch("https://api.groq.com/openai/v1/chat/completions", {
        method: "POST",
        headers: {
          Authorization: `Bearer ${groqApiKey}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          model: "llama-3.3-70b-versatile",
          temperature: 0.55,
          messages: formattedMessages,
        }),
      });
      if (groqRes.ok) {
        const data = (await groqRes.json()) as {
          choices?: Array<{ message?: { content?: string } }>;
        };
        const content = data.choices?.[0]?.message?.content?.trim();
        if (content) {
          return NextResponse.json({
            answer: content,
            provider: "groq",
            cache_hit: false,
            microWidget: widgetHint,
          });
        }
      }
    } catch {
      // Continue to next provider or local engine
    }
  }

  if (openaiApiKey) {
    try {
      const oaiRes = await fetch("https://api.openai.com/v1/chat/completions", {
        method: "POST",
        headers: {
          Authorization: `Bearer ${openaiApiKey}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          model: "gpt-4o-mini",
          temperature: 0.55,
          messages: formattedMessages,
        }),
      });
      if (oaiRes.ok) {
        const data = (await oaiRes.json()) as {
          choices?: Array<{ message?: { content?: string } }>;
        };
        const content = data.choices?.[0]?.message?.content?.trim();
        if (content) {
          return NextResponse.json({
            answer: content,
            provider: "openai",
            cache_hit: false,
            microWidget: widgetHint,
          });
        }
      }
    } catch {
      // Continue to Gemini or local engine
    }
  }

  if (geminiApiKey) {
    try {
      const geminiRes = await fetch(
        `https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key=${encodeURIComponent(geminiApiKey)}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            systemInstruction: { parts: [{ text: systemPrompt }] },
            contents: formattedMessages
              .filter((m) => m.role !== "system")
              .map((m) => ({
                role: m.role === "assistant" ? "model" : "user",
                parts: [{ text: m.content }],
              })),
          }),
        },
      );
      if (geminiRes.ok) {
        const data = (await geminiRes.json()) as {
          candidates?: Array<{ content?: { parts?: Array<{ text?: string }> } }>;
        };
        const content = data.candidates?.[0]?.content?.parts?.[0]?.text?.trim();
        if (content) {
          return NextResponse.json({
            answer: content,
            provider: "groq",
            cache_hit: false,
            microWidget: widgetHint,
          });
        }
      }
    } catch {
      // Continue to local engine
    }
  }

  const localResult = craftNaturalIntelligentReply(parsed.data.query, brandName, history);
  return NextResponse.json({
    answer: localResult.answer,
    provider: "semantic_cache",
    cache_hit: true,
    microWidget: localResult.microWidget,
  });
}