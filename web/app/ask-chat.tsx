"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useAiConnect } from "@tensorpass/aiconnect-react";

import { visitorChat } from "./aiconnect-generate";
import { splitAnswer, sourcesFrom, type Citation, type Source } from "./citations";
import { ConnectBar } from "./connect-bar";
import { enqueue, switchSession, useAccount } from "./session-client";
import { TracePanel, type AskTrace } from "./trace-panel";

type Trainer = {
  id: string;
  slug: string;
  name: string;
  focus?: string | null;
  bio?: string | null;
};
type Pack = { slug: string; name: string };

type ChatMessage = {
  id: string;
  role: "user" | "coach";
  text: string;
  coachSlug: string;
  coachName: string;
  sources?: Source[];
  pending?: boolean;
  trace?: AskTrace | null;
};

type StreamDone = {
  answer: string;
  citations: Citation[];
  trace?: AskTrace;
};

type PrepareBody = {
  ready: boolean;
  messages: { role: "system" | "user" | "assistant"; content: string }[] | null;
  answer: string | null;
  citations: Citation[];
  trace: AskTrace;
};

type AskMode = "server" | "aiconnect";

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
        trace?: AskTrace;
      };
      if (parsed.event === "token" && payload.t) onToken(payload.t);
      if (parsed.event === "error") {
        throw new Error(payload.detail || "ask stream failed");
      }
      if (parsed.event === "done") {
        done = {
          answer: payload.answer ?? "",
          citations: payload.citations ?? [],
          trace: payload.trace,
        };
      }
    }
    if (chunk.done) break;
  }
  if (!done) throw new Error("ask stream ended without done");
  return done;
}

async function readError(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: string };
    if (typeof body.detail === "string") return body.detail;
  } catch {
    /* keep fallback */
  }
  return "ask failed";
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

function AnswerText({
  text,
  onCite,
}: {
  text: string;
  onCite?: (n: number) => void;
}) {
  return (
    <p className="whitespace-pre-wrap text-[15px] leading-7 text-[#1a2b3c]">
      {splitAnswer(text).map((part, index) => {
        if (part.kind === "text") return <span key={index}>{part.value}</span>;
        const n = Number(part.value);
        return (
          <button
            key={index}
            type="button"
            onClick={() => onCite?.(n)}
            className="ml-0.5 align-super text-[11px] font-semibold text-[#2b7eb8] underline decoration-[#8ec4ef]"
            aria-label={`Citation ${n}`}
          >
            {n}
          </button>
        );
      })}
    </p>
  );
}

export function AskChat() {
  const account = useAccount();
  const { client, state, openPicker } = useAiConnect();
  const [trainers, setTrainers] = useState<Trainer[]>([]);
  const [packs, setPacks] = useState<Pack[]>([]);
  const [selectedSlug, setSelectedSlug] = useState<string>("vlad");
  const [threads, setThreads] = useState<Record<string, ChatMessage[]>>({});
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState<"ask" | "load" | null>(null);
  const [offline, setOffline] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [mode, setMode] = useState<AskMode>("aiconnect");
  const [activeTrace, setActiveTrace] = useState<AskTrace | null>(null);
  const [highlight, setHighlight] = useState<number | null>(null);
  const [traceOpen, setTraceOpen] = useState(false);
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
  const messages = useMemo(() => threads[selected.slug] ?? [], [threads, selected.slug]);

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

  function showTrace(trace: AskTrace | null | undefined) {
    if (!trace) return;
    setActiveTrace(trace);
    setHighlight(null);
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
    if (mode === "aiconnect" && state.status !== "connected") {
      setBanner("Connect your AI to answer on your own ChatGPT, Claude, Gemini, or OpenRouter account.");
      openPicker();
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
      if (mode === "server") {
        const res = await enqueue(async () => {
          const session = await switchSession(askedSlug);
          return fetch("/api/ask/stream", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ trainer_id: session.trainer_id, question }),
          });
        });
        if (!res.ok) throw new Error(await readError(res));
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
          trace: body.trace ?? null,
        }));
        showTrace(body.trace);
      } else {
        const prepared = await enqueue(async () => {
          const session = await switchSession(askedSlug);
          const res = await fetch("/api/ask/prepare", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ trainer_id: session.trainer_id, question }),
          });
          if (!res.ok) throw new Error(await readError(res));
          return { session, body: (await res.json()) as PrepareBody };
        });
        showTrace(prepared.body.trace);
        if (!prepared.body.ready || !prepared.body.messages) {
          const refusal = prepared.body.answer || "I'd check with your coach on this.";
          patchCoach(askedSlug, pendingId, (message) => ({
            ...message,
            text: refusal,
            sources: [],
            pending: false,
            trace: prepared.body.trace,
          }));
        } else {
          const answer = await visitorChat(client)(prepared.body.messages, (token) => {
            patchCoach(askedSlug, pendingId, (message) => ({
              ...message,
              text: message.text + token,
            }));
          });
          const cited = await fetch("/api/ask/cite", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              trainer_id: prepared.session.trainer_id,
              question,
              answer,
              chunks: prepared.body.trace.chunks ?? [],
              style_examples: prepared.body.trace.style_examples ?? [],
              max_score: prepared.body.trace.max_score ?? prepared.body.trace.dense_max ?? 0,
              threshold: prepared.body.trace.threshold,
            }),
          });
          if (!cited.ok) throw new Error(await readError(cited));
          const done = (await cited.json()) as StreamDone;
          const sources = sourcesFrom(done.answer, done.citations ?? []);
          patchCoach(askedSlug, pendingId, (message) => ({
            ...message,
            text: done.answer || answer,
            sources,
            pending: false,
            trace: done.trace,
          }));
          showTrace(done.trace);
        }
      }
    } catch (err) {
      const detail = err instanceof Error ? err.message : "";
      patchCoach(askedSlug, pendingId, (message) => ({
        ...message,
        pending: false,
        text:
          message.text ||
          (detail.includes("Wallet") || detail.includes("not connected")
            ? "Your AI is not connected. Connect ChatGPT, Claude, Gemini, or OpenRouter and ask again."
            : "I could not reach the notes just now. Ask again in a moment."),
      }));
      if (detail) setBanner(detail);
    } finally {
      setBusy(null);
      composer.current?.focus();
    }
  }

  function jumpToCitation(n: number) {
    setHighlight(n);
    setTraceOpen(true);
    document.getElementById(`trace-chunk-${n}`)?.scrollIntoView({ block: "nearest" });
    document.getElementById(`source-${n}`)?.scrollIntoView({ block: "nearest" });
  }

  if (!account) {
    return <div className="theme-ask min-h-0 flex-1 bg-[#f4f8fc]" />;
  }

  const canAsk = busy === null && Boolean(selected.id);

  return (
    <div className="theme-ask flex min-h-0 flex-1 flex-col bg-[#f4f8fc] text-[#1a2b3c]">
      <div className="mx-auto flex min-h-0 w-full max-w-6xl flex-1 flex-col px-4 py-4 sm:px-6">
        <header className="shrink-0">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#e08a3a]">
                Debug-first RAG
              </p>
              <h1 className="mt-1 text-2xl font-semibold tracking-tight text-[#16324a] sm:text-3xl">
                Ask Coach {selected.name}
              </h1>
            </div>
            <div
              className="inline-flex rounded-full border border-[#d7e6f4] bg-white p-1"
              role="tablist"
              aria-label="Answer mode"
            >
              {(
                [
                  ["aiconnect", "Your AI"],
                  ["server", "Server model"],
                ] as const
              ).map(([value, label]) => (
                <button
                  key={value}
                  type="button"
                  role="tab"
                  aria-selected={mode === value}
                  onClick={() => setMode(value)}
                  className={`rounded-full px-3 py-1 text-xs font-medium ${
                    mode === value ? "bg-[#16324a] text-white" : "text-[#5d7286]"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          {mode === "aiconnect" ? (
            <div className="mt-3">
              <ConnectBar
                state={state}
                installUrl={client.installUrl}
                onConnect={() => openPicker()}
                onDisconnect={() => {
                  void client.disconnect();
                }}
              />
            </div>
          ) : null}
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
                    setActiveTrace(null);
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
          <p className="mt-2 hidden max-w-2xl text-sm leading-6 text-[#5d7286] sm:block">
            {selected.bio || selected.blurb} Answers stay grounded in {selected.name}&apos;s notes,
            with citations you can open and a retrieval trace you can inspect.
          </p>
          <button
            type="button"
            className="mt-2 rounded-full border border-[#d7e6f4] bg-white px-3 py-1 text-xs font-medium text-[#2b7eb8] lg:hidden"
            onClick={() => setTraceOpen(true)}
          >
            Inspect retrieval trace
          </button>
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
          <p className="mt-3 shrink-0 text-sm text-[#c56a1a]" role="alert">
            {banner}
          </p>
        ) : null}

        <div className="mt-4 grid min-h-0 flex-1 gap-3 lg:grid-cols-[minmax(0,1.4fr)_minmax(18rem,0.9fr)]">
          <section
            aria-live="polite"
            className="flex min-h-0 flex-col overflow-y-auto rounded-3xl border border-[#d7e6f4] bg-white/80 px-3 py-4 shadow-sm sm:px-5"
          >
            {messages.length === 0 ? (
              <div className="max-w-lg py-2">
                <p className="text-lg font-medium text-[#16324a]">
                  What do you want to ask {selected.name}?
                </p>
                <p className="mt-1 text-sm text-[#5d7286]">
                  Training, food, recovery, or a day in the Phuket heat. Every answer can show its
                  sources.
                </p>
                <div className="mt-4 flex flex-col items-start gap-2">
                  {STARTERS.map((starter) => (
                    <button
                      key={starter}
                      type="button"
                      onClick={() => void ask(starter)}
                      disabled={!canAsk}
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
                            <AnswerText
                              text={message.text}
                              onCite={(n) => {
                                showTrace(message.trace);
                                jumpToCitation(n);
                              }}
                            />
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
                                    <li key={`${message.id}-${source.n}`} id={`source-${source.n}`}>
                                      <button
                                        type="button"
                                        onClick={() => {
                                          showTrace(message.trace);
                                          jumpToCitation(source.n);
                                        }}
                                        className="text-left text-xs text-[#2b7eb8]"
                                      >
                                        <span className="font-semibold">{source.n}.</span>{" "}
                                        {source.label}
                                      </button>
                                      <p className="mt-0.5 line-clamp-3 text-xs leading-5 text-[#5d7286]">
                                        {source.snippet}
                                      </p>
                                    </li>
                                  ))}
                                </ul>
                              </div>
                            ) : null}
                            {!message.pending && message.trace ? (
                              <button
                                type="button"
                                className="mt-2 text-xs font-medium text-[#2b7eb8] lg:hidden"
                                onClick={() => {
                                  showTrace(message.trace);
                                  setTraceOpen(true);
                                }}
                              >
                                Inspect retrieval trace
                              </button>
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

          <aside className="hidden min-h-0 flex-col overflow-y-auto rounded-3xl border border-[#d7e6f4] bg-white/80 p-4 shadow-sm lg:flex">
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-[#7d93a6]">
              Retrieval trace
            </p>
            <h2 className="mt-1 text-sm font-medium text-[#16324a]">Why this answer</h2>
            <div className="mt-3">
              <TracePanel trace={activeTrace} highlight={highlight} />
            </div>
          </aside>
        </div>

        {traceOpen ? (
          <div className="fixed inset-0 z-20 lg:hidden" role="dialog" aria-label="Retrieval trace">
            <button
              type="button"
              className="absolute inset-0 bg-[#16324a]/40"
              aria-label="Close trace"
              onClick={() => setTraceOpen(false)}
            />
            <div className="absolute inset-x-0 bottom-0 max-h-[75dvh] overflow-y-auto rounded-t-3xl bg-white p-4 shadow-xl">
              <div className="mb-3 flex items-center justify-between">
                <p className="text-sm font-medium text-[#16324a]">Retrieval trace</p>
                <button
                  type="button"
                  className="text-xs text-[#2b7eb8]"
                  onClick={() => setTraceOpen(false)}
                >
                  Close
                </button>
              </div>
              <TracePanel trace={activeTrace} highlight={highlight} />
            </div>
          </div>
        ) : null}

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
              disabled={!canAsk || !draft.trim()}
              className="rounded-xl bg-[#3b9ae1] px-4 py-2 text-sm font-semibold text-white hover:bg-[#2f89cc] disabled:opacity-40"
            >
              {busy === "ask" ? "Sending…" : "Send"}
            </button>
          </div>
          <p className="mt-2 text-center text-xs text-[#8aa0b3]">
            {mode === "aiconnect"
              ? "Your AI writes the answer. This server still retrieves, gates, and cites."
              : "The server model writes the answer. Debug and eval still use JSON /ask."}{" "}
            Coaching notes, not medical advice.
          </p>
        </form>
      </div>
    </div>
  );
}
