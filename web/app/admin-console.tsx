"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { enqueue, switchSession, useAccount } from "./session-client";

type Trainer = { id: string; slug: string; name: string };
type Doc = { id: string; title: string; filename: string; created_at: string };
type Chunk = {
  id: string;
  doc_id: string;
  filename: string;
  heading_path: string;
  chunk_index: number;
  text: string;
};
type StyleCard = {
  tone: string | null;
  typical_answer_length: string | null;
  bluntness: number | null;
  signature_rules: string[];
  phrases: string[];
};
type StyleExample = { id: string; question: string; answer: string };
type TrainerPayload = {
  docs: Doc[] | null;
  chunks: Chunk[] | null;
  card: StyleCard | null;
  cardLoaded: boolean;
  examples: StyleExample[] | null;
};

async function readError(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body?.detail === "string") return body.detail;
    return JSON.stringify(body);
  } catch {
    return res.statusText;
  }
}

export function AdminConsole() {
  const account = useAccount();
  const [trainers, setTrainers] = useState<Trainer[]>([]);
  const [docs, setDocs] = useState<Doc[]>([]);
  const [chunks, setChunks] = useState<Chunk[]>([]);
  const [card, setCard] = useState<StyleCard | null>(null);
  const [examples, setExamples] = useState<StyleExample[]>([]);
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [selectedSlug, setSelectedSlug] = useState("vlad");
  const [loadedId, setLoadedId] = useState<string | null>(null);
  const [loadingNotes, setLoadingNotes] = useState(false);
  const selectedIdRef = useRef<string | undefined>(undefined);

  const selected = trainers.find((t) => t.slug === selectedSlug);
  const selectedId = selected?.id;
  selectedIdRef.current = selectedId;
  const loaded = trainers.find((t) => t.id === loadedId);
  const headerName = loaded?.name ?? selected?.name ?? "picker";

  const refresh = useCallback(async () => {
    const list = await fetch("/api/trainers");
    if (list.ok) setTrainers(await list.json());
  }, []);

  const loadTrainer = useCallback(async (trainerId: string): Promise<TrainerPayload> => {
    const [docsRes, chunksRes, cardRes, exRes] = await Promise.all([
      fetch(`/api/trainers/${trainerId}/documents`),
      fetch(`/api/trainers/${trainerId}/chunks`),
      fetch(`/api/trainers/${trainerId}/style-card`),
      fetch(`/api/trainers/${trainerId}/examples`),
    ]);
    return {
      docs: docsRes.ok ? ((await docsRes.json()) as Doc[]) : null,
      chunks: chunksRes.ok ? ((await chunksRes.json()) as Chunk[]) : null,
      card: cardRes.ok ? ((await cardRes.json()) as StyleCard) : null,
      cardLoaded: cardRes.ok || cardRes.status === 404,
      examples: exRes.ok ? ((await exRes.json()) as StyleExample[]) : null,
    };
  }, []);

  const commitTrainer = useCallback((trainerId: string, payload: TrainerPayload) => {
    if (selectedIdRef.current !== trainerId) return;
    if (payload.docs) setDocs(payload.docs);
    if (payload.chunks) setChunks(payload.chunks);
    if (payload.cardLoaded) setCard(payload.card);
    if (payload.examples) setExamples(payload.examples);
    setLoadedId(trainerId);
  }, []);

  function clearNotes() {
    setDocs([]);
    setChunks([]);
    setCard(null);
    setExamples([]);
    setSelectedDocId(null);
    setLoadedId(null);
    setNote(null);
  }

  function chooseCoach(slug: string) {
    if (slug === selectedSlug) return;
    clearNotes();
    setLoadingNotes(true);
    setSelectedSlug(slug);
  }

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (account?.role === "coach" && account.slug) setSelectedSlug(account.slug);
  }, [account]);

  useEffect(() => {
    if (account?.role !== "coach" || !selectedId || !selected?.slug) return;
    const trainerId = selectedId;
    const slug = selected.slug;
    let cancelled = false;
    setLoadingNotes(true);
    void enqueue(async () => {
      await switchSession(slug);
      if (cancelled || selectedIdRef.current !== trainerId) return null;
      return loadTrainer(trainerId);
    })
      .then((payload) => {
        if (cancelled || !payload) return;
        commitTrainer(trainerId, payload);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "load failed");
      })
      .finally(() => {
        if (!cancelled) setLoadingNotes(false);
      });
    return () => {
      cancelled = true;
    };
  }, [account, selectedId, selected?.slug, loadTrainer, commitTrainer]);

  async function upload(file: File) {
    if (!selectedId) return;
    setBusy("upload");
    setError(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await fetch(`/api/trainers/${selectedId}/documents`, {
        method: "POST",
        body: form,
      });
      if (!res.ok) throw new Error(await readError(res));
      const body = await res.json();
      setNote(`Ingested ${body.filename} (${body.chunk_count} chunks)`);
      commitTrainer(selectedId, await loadTrainer(selectedId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "upload failed");
    } finally {
      setBusy(null);
    }
  }

  async function removeDoc(doc: Doc) {
    if (!selectedId) return;
    const ok = window.confirm(
      `Delete ${doc.filename}? It will be removed from SQLite and Qdrant.`,
    );
    if (!ok) return;
    setBusy(`del-${doc.id}`);
    setError(null);
    try {
      const res = await fetch(`/api/trainers/${selectedId}/documents/${doc.id}`, {
        method: "DELETE",
      });
      if (!res.ok) throw new Error(await readError(res));
      setNote(`Deleted ${doc.filename}`);
      if (selectedDocId === doc.id) setSelectedDocId(null);
      commitTrainer(selectedId, await loadTrainer(selectedId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "delete failed");
    } finally {
      setBusy(null);
    }
  }

  const preview = selectedDocId
    ? chunks.filter((c) => c.doc_id === selectedDocId)
    : chunks;

  if (!account) {
    return <div className="min-h-0 flex-1 bg-background" />;
  }

  if (account.role !== "coach") {
    return (
      <div className="flex min-h-0 flex-1 items-center justify-center p-6">
        <p className="text-sm text-muted">Coach login required.</p>
      </div>
    );
  }

  const visibleCoaches = trainers.filter(
    (t) =>
      (t.slug === "vlad" || t.slug === "nico" || t.slug === "rae") && t.slug === account.slug,
  );

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-auto">
      <header className="border-b border-line px-5 py-3">
        <h1 className="text-lg font-medium">
          Admin — {headerName}
          {loadingNotes && loadedId !== selectedId ? " · loading notes" : ""}
        </h1>
        <p className="mt-1 font-mono text-xs text-warn">
          The picker switches the signed session. Notes load only for that coach.
        </p>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {visibleCoaches.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => chooseCoach(t.slug)}
              className={`rounded-full border px-2.5 py-1 font-mono text-[11px] ${
                t.slug === selected?.slug
                  ? "border-accent text-accent"
                  : "border-line text-muted hover:border-accent"
              }`}
            >
              {t.name}
            </button>
          ))}
        </div>
      </header>

      <main className="grid flex-1 gap-4 p-4 lg:grid-cols-2">
        <section className="flex flex-col gap-3 rounded-lg border border-line bg-panel p-4">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-medium">Documents</h2>
            <label className="cursor-pointer rounded border border-line px-2.5 py-1 font-mono text-xs text-accent hover:border-accent">
              {busy === "upload" ? "Uploading…" : "Upload .md / .txt / .pdf"}
              <input
                type="file"
                accept=".md,.txt,.markdown,.pdf"
                className="hidden"
                disabled={busy !== null || !selectedId}
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = "";
                  if (file) void upload(file);
                }}
              />
            </label>
          </div>
          {note ? <p className="font-mono text-[11px] text-ok">{note}</p> : null}
          {error ? <p className="text-sm text-bad">{error}</p> : null}
          {!selectedId ? (
            <p className="text-xs text-muted">Ingest a coach from the Ask page first.</p>
          ) : loadingNotes && loadedId !== selectedId ? (
            <p className="text-xs text-muted">Loading {selected?.name}&apos;s notes…</p>
          ) : (
            <ul className="space-y-1">
              {docs.map((doc) => (
                <li
                  key={doc.id}
                  className={`flex items-center justify-between gap-2 rounded border px-2 py-1.5 ${
                    selectedDocId === doc.id ? "border-accent" : "border-line"
                  }`}
                >
                  <button
                    type="button"
                    className="min-w-0 flex-1 text-left font-mono text-xs"
                    onClick={() =>
                      setSelectedDocId((id) => (id === doc.id ? null : doc.id))
                    }
                  >
                    {doc.filename}
                    <span className="ml-2 text-muted">{doc.title}</span>
                  </button>
                  <button
                    type="button"
                    className="font-mono text-[11px] text-bad hover:underline disabled:opacity-40"
                    disabled={busy !== null}
                    onClick={() => void removeDoc(doc)}
                  >
                    {busy === `del-${doc.id}` ? "Deleting…" : "Delete"}
                  </button>
                </li>
              ))}
            </ul>
          )}

          <h2 className="pt-2 text-sm font-medium">
            Chunk preview ({preview.length}
            {selectedDocId ? " for selected doc" : ""})
          </h2>
          <div className="max-h-80 overflow-auto rounded border border-line bg-background p-2">
            {preview.length ? (
              <ul className="space-y-2">
                {preview.map((chunk) => (
                  <li key={chunk.id} className="border-b border-line/60 pb-2 last:border-0">
                    <p className="font-mono text-[11px] text-accent">
                      {chunk.filename} · {chunk.heading_path}
                    </p>
                    <p className="mt-1 line-clamp-4 text-xs text-muted">{chunk.text}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="p-2 text-xs text-muted">
                {loadingNotes && loadedId !== selectedId
                  ? `Loading ${selected?.name}'s notes…`
                  : "No chunks yet."}
              </p>
            )}
          </div>
        </section>

        <section className="flex flex-col gap-3 rounded-lg border border-line bg-panel p-4">
          <h2 className="text-sm font-medium">Style card</h2>
          {card ? (
            <div className="space-y-1 rounded border border-line bg-background p-3 font-mono text-xs text-muted">
              <p>Tone: {card.tone}</p>
              <p>Length: {card.typical_answer_length}</p>
              <p>Bluntness: {card.bluntness}</p>
              <p>Rules: {card.signature_rules.join(" · ")}</p>
              <p>Phrases: {card.phrases.join(" · ")}</p>
            </div>
          ) : (
            <p className="text-xs text-muted">
              {loadingNotes && loadedId !== selectedId
                ? `Loading ${selected?.name}'s notes…`
                : "No style card loaded."}
            </p>
          )}

          <h2 className="pt-2 text-sm font-medium">
            Style examples ({examples.length}) — voice only
          </h2>
          <div className="max-h-96 overflow-auto rounded border border-line bg-background p-2">
            {examples.length ? (
              <ul className="space-y-3">
                {examples.map((ex) => (
                  <li key={ex.id} className="border-b border-line/60 pb-2 last:border-0">
                    <p className="text-xs text-foreground">Q: {ex.question}</p>
                    <p className="mt-1 text-xs text-muted">A: {ex.answer}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="p-2 text-xs text-muted">
                {loadingNotes && loadedId !== selectedId
                  ? `Loading ${selected?.name}'s notes…`
                  : "Empty until you re-ingest this coach (embeds the Q&A file)."}
              </p>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}
