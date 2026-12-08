"use client";

import { useCallback, useEffect, useState } from "react";

type Health = {
  ok: boolean;
  stage: string;
  rag_wired: boolean;
  score_threshold?: number;
  indexed_points?: number;
  style_points?: number;
  api: string;
  openai_key_set: boolean;
  qdrant: {
    ok: boolean;
    url: string;
    collections: string[];
    points?: number;
    error: string | null;
  };
  sqlite: { ok: boolean; path: string; exists: boolean };
};

type Trainer = { id: string; slug: string; name: string };

type EvalQuestion = {
  id: string;
  question: string;
  in_scope: boolean;
  expected_doc?: string;
  expected_section?: string;
  refuse_reason?: string;
};

type Citation = {
  doc_title: string;
  heading_path: string;
  chunk_index: number;
  snippet: string;
};

type TraceChunk = {
  score?: number;
  heading_path?: string;
  doc_title?: string;
  filename?: string;
  text?: string;
};

type StyleHit = {
  score?: number;
  question?: string;
  answer?: string;
};

type AskResponse = {
  answer: string;
  citations: Citation[];
  trace: {
    chunks?: TraceChunk[];
    style_examples?: StyleHit[];
    max_score?: number;
    dense_max?: number;
    threshold?: number;
    refused?: boolean;
    reason?: string;
    chat_called?: boolean;
    [key: string]: unknown;
  };
};

type ChunkPreview = {
  id: string;
  filename: string;
  heading_path: string;
  chunk_index: number;
  text: string;
};

function Pill({ ok, label, detail }: { ok: boolean; label: string; detail?: string }) {
  return (
    <span
      title={detail}
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-xs ${
        ok ? "border-ok/40 text-ok" : "border-bad/40 text-bad"
      }`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${ok ? "bg-ok" : "bg-bad"}`} />
      {label}
    </span>
  );
}

async function readError(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body?.detail === "string") return body.detail;
    return JSON.stringify(body);
  } catch {
    return res.statusText;
  }
}

export function DebugConsole() {
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [trainers, setTrainers] = useState<Trainer[]>([]);
  const [questions, setQuestions] = useState<EvalQuestion[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [askResult, setAskResult] = useState<AskResponse | null>(null);
  const [askError, setAskError] = useState<string | null>(null);
  const [seedNote, setSeedNote] = useState<string | null>(null);
  const [chunks, setChunks] = useState<ChunkPreview[]>([]);

  const refresh = useCallback(async () => {
    try {
      const res = await fetch("/api/health");
      if (!res.ok) throw new Error(await readError(res));
      const data = (await res.json()) as Health;
      setHealth(data);
      setHealthError(null);
    } catch (err) {
      setHealth(null);
      setHealthError(err instanceof Error ? err.message : "API unreachable");
    }
    try {
      const res = await fetch("/api/trainers");
      if (res.ok) setTrainers(await res.json());
    } catch {
      /* health error is enough */
    }
  }, []);

  useEffect(() => {
    void refresh();
    const id = window.setInterval(() => void refresh(), 4000);
    return () => window.clearInterval(id);
  }, [refresh]);

  useEffect(() => {
    void (async () => {
      try {
        const res = await fetch("/api/eval/questions");
        if (res.ok) setQuestions(await res.json());
      } catch {
        /* eval file may be missing in some runs */
      }
    })();
  }, []);

  const vlad = trainers.find((t) => t.slug === "vlad") ?? trainers[0];
  const vladId = vlad?.id;

  const loadChunks = useCallback(async (trainerId: string) => {
    const res = await fetch(`/api/trainers/${trainerId}/chunks`);
    if (!res.ok) throw new Error(await readError(res));
    setChunks((await res.json()) as ChunkPreview[]);
  }, []);

  useEffect(() => {
    if (!vladId) return;
    void loadChunks(vladId).catch(() => {
      /* empty until ingest */
    });
  }, [vladId, loadChunks]);

  async function seedVlad() {
    setBusy("seed");
    setAskError(null);
    try {
      const res = await fetch("/api/seed", { method: "POST" });
      if (!res.ok) throw new Error(await readError(res));
      const body = await res.json();
      const count = body?.ingest?.chunk_count;
      const styles = body?.style_examples?.example_count;
      setSeedNote(
        typeof count === "number"
          ? `Indexed ${count} chunks` +
            (typeof styles === "number" ? ` and ${styles} style examples` : "")
          : "Seeded Vlad",
      );
      await refresh();
      if (body?.trainer?.id) await loadChunks(body.trainer.id);
    } catch (err) {
      setAskError(err instanceof Error ? err.message : "seed failed");
    } finally {
      setBusy(null);
    }
  }

  async function askVlad() {
    if (!vlad) {
      setAskError("Seed Vlad first.");
      return;
    }
    const text = question.trim();
    if (!text) return;
    setBusy("ask");
    setAskError(null);
    try {
      const res = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ trainer_id: vlad.id, question: text }),
      });
      if (!res.ok) throw new Error(await readError(res));
      setAskResult(await res.json());
    } catch (err) {
      setAskError(err instanceof Error ? err.message : "ask failed");
    } finally {
      setBusy(null);
    }
  }

  const traceChunks = askResult?.trace.chunks ?? [];

  return (
    <div className="flex min-h-full flex-col">
      <header className="border-b border-line px-5 py-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-lg font-medium">Debug console — Vlad RAG + voice</h1>
          </div>
          <div className="flex flex-wrap gap-2">
            <Pill
              ok={health?.api === "ok"}
              label={healthError ? "API down" : "API"}
              detail={healthError ?? "FastAPI /health"}
            />
            <Pill
              ok={Boolean(health?.qdrant.ok)}
              label="Qdrant"
              detail={health?.qdrant.error ?? health?.qdrant.url}
            />
            <Pill
              ok={Boolean(health?.sqlite.ok)}
              label="SQLite"
              detail={health?.sqlite.path}
            />
            <Pill
              ok={Boolean(health?.openai_key_set)}
              label={health?.openai_key_set ? "OpenAI key" : "No OpenAI key"}
              detail="Embeddings + chat"
            />
            <Pill
              ok={(health?.indexed_points ?? 0) > 0}
              label={`${health?.indexed_points ?? 0} chunks`}
              detail="Qdrant points in collection chunks"
            />
            <Pill
              ok={(health?.style_points ?? 0) > 0}
              label={`${health?.style_points ?? 0} style`}
              detail="Qdrant points in collection style_examples"
            />
          </div>
        </div>
        <p className="mt-2 font-mono text-xs text-muted">
          Stage: {health?.stage ?? "unknown"} · RAG wired:{" "}
          {health?.rag_wired ? "yes" : "no"} · score gate{" "}
          {health?.score_threshold ?? "—"} · this panel is the trace, not a chat skin
        </p>
      </header>

      <main className="grid flex-1 gap-4 p-4 lg:grid-cols-2">
        <section className="flex flex-col gap-3 rounded-lg border border-line bg-panel p-4">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-medium">Ask</h2>
            <button
              type="button"
              onClick={() => void seedVlad()}
              disabled={busy !== null}
              className="rounded border border-line px-2.5 py-1 font-mono text-xs text-accent hover:border-accent disabled:opacity-50"
            >
              {busy === "seed"
                ? "Indexing…"
                : vlad
                  ? "Re-ingest Vlad"
                  : "Seed + ingest Vlad"}
            </button>
          </div>
          {seedNote ? (
            <p className="font-mono text-[11px] text-ok">{seedNote}</p>
          ) : null}

          <div className="flex flex-wrap gap-1.5">
            {questions.map((q) => (
              <button
                key={q.id}
                type="button"
                onClick={() => setQuestion(q.question)}
                className={`rounded-full border px-2 py-1 text-left font-mono text-[11px] hover:border-accent ${
                  q.in_scope ? "border-line text-muted" : "border-warn/40 text-warn"
                }`}
                title={
                  q.in_scope
                    ? `${q.expected_doc} / ${q.expected_section}`
                    : `refuse: ${q.refuse_reason}`
                }
              >
                {q.in_scope ? "in" : "out"} · {q.id}
              </button>
            ))}
          </div>

          <textarea
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Pick an eval chip or type a question…"
            className="min-h-28 resize-y rounded border border-line bg-background px-3 py-2 text-sm outline-none focus:border-accent"
          />

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void askVlad()}
              disabled={busy !== null || !question.trim()}
              className="rounded bg-foreground px-3 py-1.5 text-sm font-medium text-background disabled:opacity-40"
            >
              {busy === "ask" ? "Asking…" : "Ask"}
            </button>
            {askError ? <p className="text-sm text-bad">{askError}</p> : null}
          </div>

          <div className="rounded border border-line bg-background p-3">
            <p className="mb-1 font-mono text-[11px] uppercase tracking-wider text-muted">
              Answer
              {askResult?.trace.refused ? " · refused" : ""}
              {askResult?.trace.reason ? ` · ${askResult.trace.reason}` : ""}
            </p>
            <p className="whitespace-pre-wrap text-sm">
              {askResult?.answer ?? "No response yet."}
            </p>
          </div>

          <div className="rounded border border-line bg-background p-3">
            <p className="mb-2 font-mono text-[11px] uppercase tracking-wider text-muted">
              Citations
            </p>
            {askResult?.citations?.length ? (
              <ul className="space-y-1">
                {askResult.citations.map((c, i) => (
                  <li key={`${c.doc_title}-${c.chunk_index}-${i}`}>
                    <details>
                      <summary className="cursor-pointer font-mono text-xs text-accent">
                        {c.doc_title} — {c.heading_path}
                      </summary>
                      <p className="mt-1 whitespace-pre-wrap text-xs text-muted">
                        {c.snippet}
                      </p>
                    </details>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-xs text-muted">
                None. Refusals and answers with no [n] stay empty — the trace still lists retrieved chunks.
              </p>
            )}
          </div>
        </section>

        <section className="flex flex-col gap-3 rounded-lg border border-line bg-panel p-4">
          <h2 className="text-sm font-medium">Trace</h2>
          {traceChunks.length ? (
            <div className="space-y-1 rounded border border-line bg-background p-2">
              <p className="font-mono text-[11px] uppercase tracking-wider text-muted">
                Gate dense_max {(askResult?.trace.dense_max ?? askResult?.trace.max_score ?? 0).toFixed(3)}{" "}
                / {askResult?.trace.threshold ?? "—"} · RRF order below
              </p>
              {traceChunks.map((chunk, i) => (
                <p key={`${chunk.heading_path}-${i}`} className="font-mono text-[11px] text-muted">
                  rrf {i + 1} · dense {(chunk.score ?? 0).toFixed(3)} · {chunk.filename ?? "?"} ·{" "}
                  {chunk.heading_path}
                </p>
              ))}
            </div>
          ) : null}
          {(askResult?.trace.style_examples ?? []).length ? (
            <div className="space-y-2 rounded border border-line bg-background p-2">
              <p className="font-mono text-[11px] uppercase tracking-wider text-muted">
                Style examples above the score floor (voice only — not citations)
              </p>
              {(askResult?.trace.style_examples ?? []).map((ex, i) => (
                <p key={`${ex.question}-${i}`} className="font-mono text-[11px] text-muted">
                  {(ex.score ?? 0).toFixed(3)} · Q: {ex.question}
                </p>
              ))}
            </div>
          ) : null}
          {typeof askResult?.trace.style_error === "string" && askResult.trace.style_error ? (
            <p className="font-mono text-[11px] text-bad">
              Style search failed: {askResult.trace.style_error}
            </p>
          ) : null}
          <pre className="max-h-64 overflow-auto rounded border border-line bg-background p-3 font-mono text-[11px] leading-relaxed text-muted">
            {askResult
              ? JSON.stringify(askResult.trace, null, 2)
              : healthError
                ? JSON.stringify({ api: healthError }, null, 2)
                : JSON.stringify(health, null, 2)}
          </pre>

          <h2 className="pt-1 text-sm font-medium">Chunk preview ({chunks.length})</h2>
          <div className="max-h-72 overflow-auto rounded border border-line bg-background p-2">
            {chunks.length ? (
              <ul className="space-y-2">
                {chunks.map((chunk) => (
                  <li key={chunk.id} className="border-b border-line/60 pb-2 last:border-0">
                    <p className="font-mono text-[11px] text-accent">
                      {chunk.filename} · {chunk.heading_path}
                    </p>
                    <p className="mt-1 line-clamp-3 text-xs text-muted">{chunk.text}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="p-2 text-xs text-muted">
                Empty until you click Seed + ingest Vlad.
              </p>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}
