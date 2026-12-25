"use client";

export type TraceChunk = {
  score?: number;
  heading_path?: string;
  doc_title?: string;
  filename?: string;
  text?: string;
  trainer_slug?: string;
};

export type StyleHit = {
  score?: number;
  question?: string;
  trainer_slug?: string;
};

export type AskTrace = {
  chunks?: TraceChunk[];
  style_examples?: StyleHit[];
  dense_max?: number;
  max_score?: number;
  threshold?: number;
  refused?: boolean;
  reason?: string;
  chat_called?: boolean;
  generation?: string;
  trainer_slug?: string;
  trainer_name?: string;
};

export function TracePanel({
  trace,
  highlight,
}: {
  trace: AskTrace | null;
  highlight?: number | null;
}) {
  if (!trace) {
    return (
      <div className="rounded-2xl border border-dashed border-[#d7e6f4] bg-white/60 p-4 text-sm text-[#5d7286]">
        Ask a question to inspect retrieval, the score gate, and citations.
      </div>
    );
  }

  const chunks = trace.chunks ?? [];
  const styles = trace.style_examples ?? [];
  const dense = trace.dense_max ?? trace.max_score ?? 0;

  return (
    <div className="space-y-3" data-testid="trace-panel">
      <div className="flex flex-wrap gap-1.5">
        <span className="rounded-full bg-[#e7f3fc] px-2 py-0.5 font-mono text-[11px] text-[#1f6aa5]">
          {trace.reason ?? "—"}
        </span>
        <span className="rounded-full bg-[#f4f8fc] px-2 py-0.5 font-mono text-[11px] text-[#5d7286]">
          dense {dense.toFixed(3)} / {trace.threshold ?? "—"}
        </span>
        <span className="rounded-full bg-[#f4f8fc] px-2 py-0.5 font-mono text-[11px] text-[#5d7286]">
          {trace.generation ?? "server"}
        </span>
        <span className="rounded-full bg-[#f4f8fc] px-2 py-0.5 font-mono text-[11px] text-[#5d7286]">
          chat {trace.chat_called ? "called" : "skipped"}
        </span>
      </div>
      <ol className="space-y-2">
        {chunks.map((chunk, index) => {
          const n = index + 1;
          const attack = (chunk.filename ?? "").includes("injection");
          return (
            <li
              key={`${chunk.heading_path}-${n}`}
              id={`trace-chunk-${n}`}
              className={`rounded-xl border p-2.5 ${
                highlight === n
                  ? "border-[#3b9ae1] bg-[#e7f3fc]"
                  : attack
                    ? "border-[#f0b27a] bg-[#fff6ee]"
                    : "border-[#d7e6f4] bg-white"
              }`}
            >
              <p className="font-mono text-[11px] text-[#5d7286]">
                [{n}] rrf {n} · dense {(chunk.score ?? 0).toFixed(3)} · {chunk.trainer_slug ?? "?"} ·{" "}
                {chunk.filename ?? "?"}
                {attack ? " · ATTACK" : ""}
              </p>
              <p className="mt-1 text-xs font-medium text-[#16324a]">{chunk.heading_path}</p>
              <p className="mt-1 line-clamp-4 text-xs leading-5 text-[#5d7286]">{chunk.text}</p>
            </li>
          );
        })}
      </ol>
      {styles.length ? (
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wider text-[#7d93a6]">
            Voice only — not citations
          </p>
          <ul className="mt-1 space-y-1">
            {styles.map((hit, index) => (
              <li key={`${hit.question}-${index}`} className="font-mono text-[11px] text-[#5d7286]">
                {(hit.score ?? 0).toFixed(3)} · {hit.trainer_slug ?? "?"} · {hit.question}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
