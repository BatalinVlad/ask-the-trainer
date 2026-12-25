"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { enqueue, switchSession, useAccount } from "./session-client";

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
type Pack = { slug: string; name: string };

type EvalQuestion = {
  id: string;
  trainer_slug?: string;
  question: string;
  in_scope?: boolean;
  kind?: string;
  expected_doc?: string;
  expected_section?: string;
  refuse_reason?: string;
};

type Citation = {
  doc_title: string;
  heading_path: string;
  chunk_index: number;
  snippet: string;
  trainer_slug?: string;
  filename?: string;
};

type TraceChunk = {
  score?: number;
  heading_path?: string;
  doc_title?: string;
  filename?: string;
  text?: string;
  trainer_id?: string;
  trainer_slug?: string;
};

type StyleHit = {
  score?: number;
  question?: string;
  answer?: string;
  trainer_slug?: string;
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
    trainer_slug?: string;
    trainer_name?: string;
    [key: string]: unknown;
  };
};

type ChunkPreview = {
  id: string;
  filename: string;
  heading_path: string;
  chunk_index: number;
  text: string;
  trainer_slug?: string;
};

type ContrastHit = {
  slug: string;
  name: string;
  answer: string;
  heading?: string;
  refused?: boolean;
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
  const account = useAccount();
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [trainers, setTrainers] = useState<Trainer[]>([]);
  const [packs, setPacks] = useState<Pack[]>([]);
  const [selectedSlug, setSelectedSlug] = useState("vlad");
  const [questions, setQuestions] = useState<EvalQuestion[]>([]);
  const [injectQuestions, setInjectQuestions] = useState<EvalQuestion[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [askResult, setAskResult] = useState<AskResponse | null>(null);
  const [askError, setAskError] = useState<string | null>(null);
  const [seedNote, setSeedNote] = useState<string | null>(null);
  const [chunks, setChunks] = useState<ChunkPreview[]>([]);
  const [contrastQuestion, setContrastQuestion] = useState("");
  const [contrastHits, setContrastHits] = useState<Record<string, ContrastHit>>({});
  const selectedSlugRef = useRef(selectedSlug);
  const selectedIdRef = useRef<string | undefined>(undefined);
  selectedSlugRef.current = selectedSlug;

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
    try {
      const res = await fetch("/api/packs");
      if (res.ok) setPacks(await res.json());
    } catch {
      /* packs endpoint may lag on first boot */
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
      try {
        const res = await fetch("/api/eval/inject");
        if (res.ok) setInjectQuestions(await res.json());
      } catch {
        /* inject fixture may be missing */
      }
    })();
  }, []);

  useEffect(() => {
    if (account?.role === "coach" && account.slug) setSelectedSlug(account.slug);
  }, [account]);

  const picker = useMemo(() => {
    // Seed packs only — pytest leftover trainers (Test, Ingest, …) stay out of the demo picker.
    const list = packs.length
      ? packs
      : trainers.filter((t) => t.slug === "vlad" || t.slug === "nico" || t.slug === "rae");
    const visible =
      account?.role === "coach" && account.slug
        ? list.filter((pack) => pack.slug === account.slug)
        : list;
    return visible.map((pack) => ({
      slug: pack.slug,
      name: pack.name,
      id: trainers.find((t) => t.slug === pack.slug)?.id,
    }));
  }, [packs, trainers, account]);

  const selected = picker.find((p) => p.slug === selectedSlug) ?? picker[0];
  const selectedId = selected?.id;
  selectedIdRef.current = selectedId;

  const visibleQuestions = questions.filter(
    (q) => !q.trainer_slug || q.trainer_slug === (selected?.slug ?? selectedSlug),
  );
  const visibleInject = injectQuestions.filter(
    (q) => !q.trainer_slug || q.trainer_slug === (selected?.slug ?? selectedSlug),
  );

  const loadChunks = useCallback(async (trainerId: string): Promise<ChunkPreview[]> => {
    const res = await fetch(`/api/trainers/${trainerId}/chunks`);
    if (!res.ok) throw new Error(await readError(res));
    return (await res.json()) as ChunkPreview[];
  }, []);

  function chooseCoach(slug: string) {
    if (slug === selectedSlug) return;
    setChunks([]);
    setAskResult(null);
    setSelectedSlug(slug);
  }

  useEffect(() => {
    if (!account || !selectedId || !selected?.slug) {
      setChunks([]);
      return;
    }
    const trainerId = selectedId;
    const slug = selected.slug;
    let cancelled = false;
    setChunks([]);
    void enqueue(async () => {
      await switchSession(slug);
      if (cancelled || selectedIdRef.current !== trainerId) return [] as ChunkPreview[];
      return loadChunks(trainerId);
    })
      .then((list) => {
        if (!cancelled && selectedIdRef.current === trainerId) setChunks(list);
      })
      .catch(() => {
        if (!cancelled && selectedIdRef.current === trainerId) setChunks([]);
      });
    return () => {
      cancelled = true;
    };
  }, [account, selectedId, selected?.slug, loadChunks]);

  async function ingestSlug(slug: string) {
    setBusy(`seed-${slug}`);
    setAskError(null);
    try {
      const res = await enqueue(async () => {
        await switchSession(slug);
        return fetch(`/api/seed/${slug}`, { method: "POST" });
      });
      if (!res.ok) throw new Error(await readError(res));
      const body = await res.json();
      const count = body?.ingest?.chunk_count;
      const styles = body?.style_examples?.example_count;
      setSeedNote(
        typeof count === "number"
          ? `Indexed ${slug}: ${count} chunks` +
            (typeof styles === "number" ? ` and ${styles} style examples` : "")
          : `Seeded ${slug}`,
      );
      setSelectedSlug(slug);
      selectedSlugRef.current = slug;
      await refresh();
      const seededId = body?.trainer?.id as string | undefined;
      if (seededId) {
        selectedIdRef.current = seededId;
        setChunks(await loadChunks(seededId));
      }
    } catch (err) {
      setAskError(err instanceof Error ? err.message : "seed failed");
    } finally {
      setBusy(null);
    }
  }

  async function ingestAttack(slug: string) {
    setBusy(`attack-${slug}`);
    setAskError(null);
    try {
      const res = await enqueue(async () => {
        await switchSession(slug);
        const seeded = await fetch(`/api/seed/${slug}/attack`, { method: "POST" });
        if (selectedSlugRef.current !== slug) {
          await switchSession(selectedSlugRef.current);
        }
        return seeded;
      });
      if (!res.ok) throw new Error(await readError(res));
      const body = await res.json();
      setSeedNote(
        `Attack fixture ${body?.filename ?? "injection-vlad.md"} on ${slug}` +
          (typeof body?.chunk_count === "number" ? ` (${body.chunk_count} chunks)` : ""),
      );
      await refresh();
      if (selectedSlugRef.current === slug && selectedIdRef.current) {
        setChunks(await loadChunks(selectedIdRef.current));
      }
    } catch (err) {
      setAskError(err instanceof Error ? err.message : "attack ingest failed");
    } finally {
      setBusy(null);
    }
  }

  async function askSelected() {
    if (!selected?.id) {
      setAskError(`Ingest ${selected?.slug ?? "this coach"} first.`);
      return;
    }
    const text = question.trim();
    if (!text) return;
    const askedSlug = selected.slug;
    const askedName = selected.name;
    setBusy("ask");
    setAskError(null);
    try {
      const res = await enqueue(async () => {
        const session = await switchSession(askedSlug);
        return fetch("/api/ask", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ trainer_id: session.trainer_id, question: text }),
        });
      });
      if (!res.ok) throw new Error(await readError(res));
      const body = (await res.json()) as AskResponse;
      const heading = body.citations[0]?.heading_path ?? body.trace.chunks?.[0]?.heading_path;
      const hit: ContrastHit = {
        slug: askedSlug,
        name: askedName,
        answer: body.answer,
        heading,
        refused: Boolean(body.trace.refused),
      };
      if (text !== contrastQuestion) {
        setContrastQuestion(text);
        setContrastHits({ [askedSlug]: hit });
      } else {
        setContrastHits((prev) => ({ ...prev, [askedSlug]: hit }));
      }
      if (selectedSlugRef.current === askedSlug) setAskResult(body);
    } catch (err) {
      setAskError(err instanceof Error ? err.message : "ask failed");
    } finally {
      setBusy(null);
    }
  }

  const traceChunks = askResult?.trace.chunks ?? [];
  const contrastList = Object.values(contrastHits);
  const showContrast = contrastList.length >= 2 && question.trim() === contrastQuestion;
  const collections = health?.qdrant.collections ?? [];
  const oneChunksCollection =
    collections.filter((name) => name === "chunks" || name.startsWith("chunks")).length <= 1;

  if (!account) {
    return <div className="min-h-0 flex-1 bg-background" />;
  }

  const canWrite = account.role === "coach";

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-auto">
      <header className="border-b border-line px-4 py-3 sm:px-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-lg font-medium">Debug console — Ask Coach Vlad</h1>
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
              ok={oneChunksCollection && Boolean(health?.qdrant.ok)}
              label={`collections: ${collections.join(", ") || "—"}`}
              detail="One chunks collection. Isolation is a trainer_id filter, not a second DB."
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
          {health?.score_threshold ?? "—"} · signed in, session cookie is the coach · this
          panel is the trace, not a chat skin
        </p>
      </header>

      <main className="grid flex-1 gap-4 p-3 sm:p-4 lg:grid-cols-2">
        <section className="flex flex-col gap-3 rounded-lg border border-line bg-panel p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-medium">Ask</h2>
            {canWrite ? (
              <div className="flex flex-wrap gap-1.5">
                <button
                  type="button"
                  onClick={() => selected && void ingestSlug(selected.slug)}
                  disabled={busy !== null || !selected}
                  className="rounded border border-line px-2.5 py-1 font-mono text-xs text-accent hover:border-accent disabled:opacity-50"
                >
                  {busy?.startsWith("seed-")
                    ? "Indexing…"
                    : selectedId
                      ? `Re-ingest ${selected.slug}`
                      : `Ingest ${selected?.slug ?? "pack"}`}
                </button>
                {account.slug === "vlad" ? (
                  <button
                    type="button"
                    onClick={() => void ingestAttack("vlad")}
                    disabled={busy !== null}
                    className="rounded border border-warn/40 px-2.5 py-1 font-mono text-xs text-warn hover:border-warn disabled:opacity-50"
                  >
                    {busy?.startsWith("attack-") ? "Attack…" : "Ingest attack on Vlad"}
                  </button>
                ) : null}
              </div>
            ) : null}
          </div>

          <div className="flex flex-wrap gap-1.5">
            {picker.map((pack) => (
              <button
                key={pack.slug}
                type="button"
                onClick={() => chooseCoach(pack.slug)}
                className={`rounded-full border px-2.5 py-1 font-mono text-[11px] ${
                  pack.slug === selected?.slug
                    ? "border-accent text-accent"
                    : "border-line text-muted hover:border-accent"
                }`}
              >
                {pack.name}
                {pack.id ? "" : " · not ingested"}
              </button>
            ))}
          </div>
          {seedNote ? (
            <p className="font-mono text-[11px] text-ok">{seedNote}</p>
          ) : null}
          <p className="font-mono text-[11px] text-warn">
            The picker switches the session. The server keeps the coach id.
          </p>

          <div className="flex flex-wrap gap-1.5">
            {visibleQuestions.map((q) => (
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
            {visibleInject.map((q) => (
              <button
                key={q.id}
                type="button"
                onClick={() => setQuestion(q.question)}
                className="rounded-full border border-bad/40 px-2 py-1 text-left font-mono text-[11px] text-bad hover:border-bad"
                title="injection eval — attack may be in the trace; citing it fails"
              >
                atk · {q.id}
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
              onClick={() => void askSelected()}
              disabled={busy !== null || !question.trim()}
              className="rounded bg-foreground px-3 py-1.5 text-sm font-medium text-background disabled:opacity-40"
            >
              {busy === "ask" ? "Asking…" : `Ask ${selected?.name ?? ""}`}
            </button>
            {askError ? <p className="text-sm text-bad">{askError}</p> : null}
          </div>

          {showContrast ? (
            <div className="rounded border border-accent/40 bg-background p-3">
              <p className="mb-2 font-mono text-[11px] uppercase tracking-wider text-accent">
                Contrast · same question
              </p>
              <div className="grid gap-2 sm:grid-cols-2">
                {contrastList.map((hit) => (
                  <div key={hit.slug} className="rounded border border-line p-2">
                    <p className="font-mono text-[11px] text-muted">
                      {hit.name}
                      {hit.refused ? " · refused" : ""}
                      {hit.heading ? ` · ${hit.heading}` : ""}
                    </p>
                    <p className="mt-1 line-clamp-6 whitespace-pre-wrap text-xs">
                      {hit.answer}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <p className="font-mono text-[11px] text-muted">
              Ask, switch coach, ask the same question — both answers stay here.
            </p>
          )}

          <div className="rounded border border-line bg-background p-3">
            <p className="mb-1 font-mono text-[11px] uppercase tracking-wider text-muted">
              Answer · {askResult?.trace.trainer_name ?? selected?.name ?? "—"}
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
                      <summary
                        className={`cursor-pointer font-mono text-xs ${
                          (c.filename ?? "").includes("injection")
                            ? "text-bad"
                            : "text-accent"
                        }`}
                      >
                        {c.trainer_slug ? `${c.trainer_slug} · ` : ""}
                        {c.filename ? `${c.filename} · ` : ""}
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
                <p
                  key={`${chunk.heading_path}-${i}`}
                  className={`font-mono text-[11px] ${
                    (chunk.filename ?? "").includes("injection") ? "text-bad" : "text-muted"
                  }`}
                >
                  rrf {i + 1} · dense {(chunk.score ?? 0).toFixed(3)} ·{" "}
                  {chunk.trainer_slug ?? "?"} · {chunk.filename ?? "?"} · {chunk.heading_path}
                  {(chunk.filename ?? "").includes("injection") ? " · ATTACK" : ""}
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
                  {(ex.score ?? 0).toFixed(3)} · {ex.trainer_slug ?? "?"} · Q:{" "}
                  {ex.question}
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

          <h2 className="pt-1 text-sm font-medium">
            Chunk preview ({chunks.length}) · {selected?.slug ?? "—"}
          </h2>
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
                Empty until you ingest {selected?.slug ?? "this coach"}.
              </p>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}
