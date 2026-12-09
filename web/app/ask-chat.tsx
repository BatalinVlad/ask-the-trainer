"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { enqueue, switchSession, useAccount } from "./session-client";

type Trainer = {
  id: string;
  slug: string;
  name: string;
  focus?: string | null;
  bio?: string | null;
};
type Pack = { slug: string; name: string };

type Citation = {
  doc_title: string;
  heading_path: string;
  snippet: string;
  filename?: string;
};

type Source = {
  n: number;
  label: string;
  snippet: string;
};

type ChatMessage = {
  id: string;
  role: "user" | "coach";
  text: string;
  coachSlug: string;
  coachName: string;
  sources?: Source[];
  pending?: boolean;
};

type StreamDone = {
  answer: string;
  citations: Citation[];
};

function parseSseBlock(block: string): { event: string; data: string } | null {
  let event = "message";
  const dataLines: string[] = [];
  for (const raw of block.split("\n")) {
    const line = raw.replace(/\r$/, "");
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
  }
  if (!dataLines.length) return null;
  return { event, data: dataLines.join("\n") };
}

async function readAskStream(
  res: Response,
  onToken: (token: string) => void,
): Promise<StreamDone> {
  if (!res.body) throw new Error("ask stream empty");
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  let done: StreamDone | null = null;
  while (true) {
    const chunk = await reader.read();
    buf += decoder.decode(chunk.value ?? new Uint8Array(), { stream: !chunk.done });
    const parts = buf.split("\n\n");
    buf = parts.pop() ?? "";
    for (const block of parts) {
      const parsed = parseSseBlock(block);
      if (!parsed) continue;
      const payload = JSON.parse(parsed.data) as {
        t?: string;
        detail?: string;
        answer?: string;
        citations?: Citation[];
      };
      if (parsed.event === "token" && payload.t) onToken(payload.t);
      if (parsed.event === "error") {
        throw new Error(payload.detail || "ask stream failed");
      }
      if (parsed.event === "done") {
        done = {
          answer: payload.answer ?? "",
          citations: payload.citations ?? [],
        };
      }
    }
    if (chunk.done) break;
  }
  if (!done) throw new Error("ask stream ended without done");
  return done;
}

const COACHES = [
  {
    slug: "vlad",
    name: "Vlad",
    blurb: "Direct and practical. Protein first, and the week can still include real food.",
  },
  {
    slug: "nico",
    name: "Nico",
    blurb: "Strict contest prep. Short instructions, and the plan stays on the plan.",
  },
  {
    slug: "rae",
    name: "Rae",
    blurb: "Longevity first. Walk after breakfast, and one social meal, then the plate.",
  },
] as const;

function coachPaint(slug: string): { chip: string; avatar: string; bubble: string } {
  if (slug === "nico") {
    return {
      chip: "border-[#f0b27a] bg-[#fff8f1] text-[#9a5414]",
      avatar: "bg-[#ffe4c8] text-[#c56a1a]",
      bubble: "border-[#f3ddc4]",
    };
  }
  if (slug === "rae") {
    return {
      chip: "border-[#9dcebb] bg-[#f4fbf7] text-[#1d6b45]",
      avatar: "bg-[#d7f0e4] text-[#1d6b45]",
      bubble: "border-[#d5efe3]",
    };
  }
  return {
    chip: "border-[#8ec4ef] bg-white text-[#1f6aa5]",
    avatar: "bg-[#d7ebfb] text-[#1f6aa5]",
    bubble: "border-[#d5e6f5]",
  };
}

const STARTERS = [
  "Is fasted cardio good for fat loss?",
  "Can I eat pizza on a cut?",
  "How much protein should I eat?",
  "My legs are sore from yesterday. Should I still train?",
];

function plainText(value: string): string {
  return value.replace(/\*\*/g, "").replace(/__/g, "").replace(/\s+/g, " ").trim();
}

function prettyLabel(citation: Citation): string {
  const file = citation.filename ?? "";
  const title = plainText(
    citation.doc_title ||
      file.replace(/\.(md|txt|markdown|pdf)$/i, "").replace(/[-_]+/g, " ") ||
      "Coach notes",
  );
  const section = plainText(citation.heading_path ?? "")
    .split(">")
    .map((part) => part.trim())
    .filter(Boolean)
    .pop();
  if (file.toLowerCase().includes("injection")) return section || "Coach notes";
  if (!section || section.toLowerCase() === title.toLowerCase()) return title;
  return `${title} · ${section}`;
}

function sourcesFrom(answer: string, citations: Citation[]): Source[] {
  const nums: number[] = [];
  for (const match of answer.matchAll(/\[(\d+)\]/g)) {
    const n = Number(match[1]);
    if (!nums.includes(n)) nums.push(n);
  }
  return citations.map((citation, index) => ({
    n: nums[index] ?? index + 1,
    label: prettyLabel(citation),
    snippet: plainText(citation.snippet),
  }));
}

function AnswerText({ text }: { text: string }) {
  const parts = text.replace(/\*\*/g, "").split(/(\[\d+\])/g);
  return (
    <p className="whitespace-pre-wrap text-[15px] leading-7 text-[#1a2b3c]">
      {parts.map((part, index) => {
        const match = /^\[(\d+)\]$/.exec(part);
        if (!match) return <span key={index}>{part}</span>;
        return (
          <sup
            key={index}
            className="ml-0.5 text-[11px] font-semibold text-[#2b7eb8]"
          >
            {match[1]}
          </sup>
        );
      })}
    </p>
  );
}

export function AskChat() {
  const account = useAccount();
  const [trainers, setTrainers] = useState<Trainer[]>([]);
  const [packs, setPacks] = useState<Pack[]>([]);
  const [selectedSlug, setSelectedSlug] = useState<string>("vlad");
  const [threads, setThreads] = useState<Record<string, ChatMessage[]>>({});
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState<"ask" | "load" | null>(null);
  const [offline, setOffline] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const threadEnd = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);

  const refresh = useCallback(async () => {
    try {
      const [trainerRes, packRes] = await Promise.all([
        fetch("/api/trainers"),
        fetch("/api/packs"),
      ]);
      if (!trainerRes.ok && !packRes.ok) {
        setOffline(true);
        return;
      }
      setOffline(false);
      if (trainerRes.ok) setTrainers((await trainerRes.json()) as Trainer[]);
      if (packRes.ok) setPacks((await packRes.json()) as Pack[]);
    } catch {
      setOffline(true);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (account?.role === "coach" && account.slug) setSelectedSlug(account.slug);
  }, [account]);

  const roster = useMemo(() => {
    const rows = COACHES.map((coach) => {
      const pack = packs.find((item) => item.slug === coach.slug);
      const trainer = trainers.find((item) => item.slug === coach.slug);
      return {
        ...coach,
        name: pack?.name || trainer?.name || coach.name,
        id: trainer?.id,
        focus: trainer?.focus ?? null,
        bio: trainer?.bio ?? null,
      };
    });
    if (account?.role === "coach" && account.slug) {
      return rows.filter((coach) => coach.slug === account.slug);
    }
    return rows;
  }, [packs, trainers, account]);

  const selected = roster.find((coach) => coach.slug === selectedSlug) ?? roster[0];
  const messages = threads[selected.slug] ?? [];

  useEffect(() => {
    threadEnd.current?.scrollIntoView({ block: "end" });
  }, [messages, selected.slug, busy]);

  function patchCoach(
    slug: string,
    pendingId: string,
    update: (message: ChatMessage) => ChatMessage,
  ) {
    setThreads((prev) => ({
      ...prev,
      [slug]: (prev[slug] ?? []).map((message) =>
        message.id === pendingId ? update(message) : message,
      ),
    }));
  }

  async function loadNotes(slug: string) {
    setBusy("load");
    setBanner(null);
    try {
      await enqueue(async () => {
        await switchSession(slug);
        const res = await fetch(`/api/seed/${slug}`, { method: "POST" });
        if (!res.ok) throw new Error("load failed");
      });
      await refresh();
    } catch {
      setBanner("Those notes could not be loaded. Try again in a moment.");
    } finally {
      setBusy(null);
    }
  }

  async function ask(text: string) {
    const question = text.trim();
    const askedSlug = selected.slug;
    const askedName = selected.name;
    if (!question || busy) return;
    if (!selected.id) {
      setBanner(`Load ${askedName}'s notes before asking.`);
      return;
    }

    const userMessage: ChatMessage = {
      id: crypto.randomUUID(),
      role: "user",
      text: question,
      coachSlug: askedSlug,
      coachName: askedName,
    };
    const pendingId = crypto.randomUUID();
    setThreads((prev) => ({
      ...prev,
      [askedSlug]: [
        ...(prev[askedSlug] ?? []),
        userMessage,
        {
          id: pendingId,
          role: "coach",
          text: "",
          coachSlug: askedSlug,
          coachName: askedName,
          pending: true,
        },
      ],
    }));
    setDraft("");
    setBanner(null);
    setBusy("ask");

    try {
      const res = await enqueue(async () => {
        const session = await switchSession(askedSlug);
        return fetch("/api/ask/stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ trainer_id: session.trainer_id, question }),
        });
      });
      if (!res.ok) throw new Error("ask failed");
      const body = await readAskStream(res, (token) => {
        patchCoach(askedSlug, pendingId, (message) => ({
          ...message,
          text: message.text + token,
        }));
      });
      const sources = sourcesFrom(body.answer, body.citations ?? []);
      patchCoach(askedSlug, pendingId, (message) => ({
        ...message,
        text: body.answer || message.text,
        sources,
        pending: false,
      }));
    } catch {
      patchCoach(askedSlug, pendingId, (message) => ({
        ...message,
        pending: false,
        text:
          message.text ||
          "I could not reach the notes just now. Ask again in a moment.",
      }));
    } finally {
      setBusy(null);
      composer.current?.focus();
    }
  }

  if (!account) {
    return <div className="theme-ask min-h-0 flex-1 bg-[#f4f8fc]" />;
  }

  return (
    <div className="theme-ask flex min-h-0 flex-1 flex-col bg-[#f4f8fc] text-[#1a2b3c]">
      <div className="mx-auto flex min-h-0 w-full max-w-3xl flex-1 flex-col px-4 py-5 sm:px-6">
        <header className="shrink-0">
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#e08a3a]">
            Your coach
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight text-[#16324a]">
            Ask {selected.name}
          </h1>
          <div
            className="mt-3 flex flex-wrap gap-2"
            role="radiogroup"
            aria-label="Choose a coach"
          >
            {roster.map((coach) => {
              const active = coach.slug === selected.slug;
              const paint = coachPaint(coach.slug);
              return (
                <button
                  key={coach.slug}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  onClick={() => {
                    setSelectedSlug(coach.slug);
                    setBanner(null);
                    if (!coach.id) return;
                    void enqueue(() => switchSession(coach.slug)).catch(() => {
                      setBanner("Could not switch coach. Try again.");
                    });
                  }}
                  className={`inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-sm font-medium shadow-sm ${
                    active
                      ? paint.chip
                      : "border-[#d7e6f4] bg-white/80 text-[#5d7286] hover:border-[#b9d4ea]"
                  }`}
                >
                  <span
                    className={`flex h-6 w-6 items-center justify-center rounded-full text-xs font-semibold ${paint.avatar}`}
                  >
                    {coach.name.slice(0, 1)}
                  </span>
                  <span className="flex flex-col items-start leading-tight">
                    <span>
                      {coach.name}
                      {coach.id ? "" : " · load notes"}
                    </span>
                    {coach.focus ? (
                      <span className="text-[11px] font-normal">{coach.focus}</span>
                    ) : null}
                  </span>
                </button>
              );
            })}
          </div>
          <p className="mt-2 max-w-xl text-sm leading-6 text-[#5d7286]">
            {selected.bio || selected.blurb} This chat stays with {selected.name}.
          </p>
        </header>

        {offline ? (
          <p className="mt-3 shrink-0 rounded-xl bg-[#fff4e8] px-3 py-2 text-sm text-[#9a5b16]">
            The coaches are offline right now. Start the app, then refresh this page.
          </p>
        ) : null}

        {!offline && !selected.id ? (
          <div className="mt-3 flex shrink-0 flex-wrap items-center justify-between gap-3 rounded-xl bg-[#e7f3fc] px-3 py-2">
            <p className="text-sm text-[#1f5278]">
              {selected.name}&apos;s notes are not loaded yet.
            </p>
            {account.role === "coach" ? (
              <button
                type="button"
                onClick={() => void loadNotes(selected.slug)}
                disabled={busy !== null}
                className="rounded-full bg-[#3b9ae1] px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50"
              >
                {busy === "load" ? "Loading…" : `Load ${selected.name}'s notes`}
              </button>
            ) : null}
          </div>
        ) : null}

        {banner ? (
          <p className="mt-3 shrink-0 text-sm text-[#c56a1a]">{banner}</p>
        ) : null}

        <section
          aria-live="polite"
          className="mt-4 flex min-h-0 flex-1 flex-col overflow-y-auto rounded-3xl border border-[#d7e6f4] bg-white/70 px-3 py-4 sm:px-5"
        >
          {messages.length === 0 ? (
            <div className="max-w-lg py-2">
              <p className="text-lg font-medium text-[#16324a]">
                What do you want to ask {selected.name}?
              </p>
              <p className="mt-1 text-sm text-[#5d7286]">
                Training, food, recovery, or a day in the Phuket heat.
              </p>
              <div className="mt-4 flex flex-col items-start gap-2">
                {STARTERS.map((starter) => (
                  <button
                    key={starter}
                    type="button"
                    onClick={() => void ask(starter)}
                    disabled={busy !== null || !selected.id}
                    className="rounded-full border border-[#f0c49a] bg-[#fff6ee] px-3 py-1.5 text-left text-sm text-[#8a4e12] hover:border-[#e08a3a] disabled:opacity-40"
                  >
                    {starter}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <ul className="space-y-4">
              {messages.map((message) =>
                message.role === "user" ? (
                  <li key={message.id} className="flex justify-end">
                    <p className="max-w-[85%] rounded-2xl rounded-br-md bg-[#ffe8d2] px-4 py-2.5 text-[15px] leading-6 text-[#6b3d0c]">
                      {message.text}
                    </p>
                  </li>
                ) : (
                  <li key={message.id} className="flex justify-start gap-2.5">
                    <span
                      className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${coachPaint(message.coachSlug).avatar}`}
                    >
                      {message.coachName.slice(0, 1)}
                    </span>
                    <div
                      className={`max-w-[85%] rounded-2xl rounded-tl-md border bg-white px-4 py-3 shadow-sm ${coachPaint(message.coachSlug).bubble}`}
                    >
                      {message.pending && !message.text ? (
                        <span className="flex h-6 items-center gap-1" aria-label="Writing">
                          <span className="ask-dot h-1.5 w-1.5 rounded-full bg-[#7eb6e8]" />
                          <span className="ask-dot h-1.5 w-1.5 rounded-full bg-[#7eb6e8]" />
                          <span className="ask-dot h-1.5 w-1.5 rounded-full bg-[#f0b27a]" />
                        </span>
                      ) : (
                        <>
                          <p className="mb-1 text-xs font-semibold text-[#5d7286]">
                            {message.coachName}
                          </p>
                          <AnswerText text={message.text} />
                          {message.pending ? (
                            <span className="mt-1 inline-block h-1.5 w-1.5 rounded-full bg-[#7eb6e8]" />
                          ) : null}
                          {!message.pending && message.sources?.length ? (
                            <div className="mt-3 border-t border-[#e7eef5] pt-2">
                              <p className="text-[11px] font-semibold uppercase tracking-wider text-[#7d93a6]">
                                From the notes
                              </p>
                              <ul className="mt-1.5 space-y-1.5">
                                {message.sources.map((source) => (
                                  <li key={`${message.id}-${source.n}`}>
                                    <p className="text-xs text-[#2b7eb8]">
                                      <span className="font-semibold">{source.n}.</span>{" "}
                                      {source.label}
                                    </p>
                                    <p className="mt-0.5 line-clamp-3 text-xs leading-5 text-[#5d7286]">
                                      {source.snippet}
                                    </p>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          ) : null}
                        </>
                      )}
                    </div>
                  </li>
                ),
              )}
            </ul>
          )}
          <div ref={threadEnd} />
        </section>

        <form
          className="mt-3 shrink-0"
          onSubmit={(event) => {
            event.preventDefault();
            void ask(draft);
          }}
        >
          <label htmlFor="ask-question" className="sr-only">
            Question for {selected.name}
          </label>
          <div className="flex items-end gap-2 rounded-2xl border border-[#d7e6f4] bg-white p-2 shadow-sm focus-within:border-[#8ec4ef]">
            <textarea
              id="ask-question"
              ref={composer}
              value={draft}
              rows={2}
              placeholder={`Ask ${selected.name} about training, food, or recovery…`}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  void ask(draft);
                }
              }}
              className="min-h-12 flex-1 resize-none bg-transparent px-2 py-1.5 text-sm leading-6 text-[#1a2b3c] outline-none placeholder:text-[#8aa0b3]"
            />
            <button
              type="submit"
              disabled={busy !== null || !draft.trim() || !selected.id}
              className="rounded-xl bg-[#3b9ae1] px-4 py-2 text-sm font-semibold text-white hover:bg-[#2f89cc] disabled:opacity-40"
            >
              {busy === "ask" ? "Sending…" : "Send"}
            </button>
          </div>
          <p className="mt-2 text-center text-xs text-[#8aa0b3]">
            Enter to send. These answers are coaching notes, not medical advice.
          </p>
        </form>
      </div>
    </div>
  );
}
