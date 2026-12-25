export type Citation = {
  doc_title: string;
  heading_path: string;
  snippet: string;
  filename?: string;
  chunk_index?: number;
};

export type Source = {
  n: number;
  label: string;
  snippet: string;
};

export function plainText(value: string): string {
  return value.replace(/\*\*/g, "").replace(/__/g, "").replace(/\s+/g, " ").trim();
}

export function prettyLabel(citation: Citation): string {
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

export function citationNumbers(answer: string): number[] {
  const nums: number[] = [];
  for (const match of answer.matchAll(/\[(\d+)\]/g)) {
    const n = Number(match[1]);
    if (!nums.includes(n)) nums.push(n);
  }
  return nums;
}

export function sourcesFrom(answer: string, citations: Citation[]): Source[] {
  const nums = citationNumbers(answer);
  return citations.map((citation, index) => ({
    n: nums[index] ?? index + 1,
    label: prettyLabel(citation),
    snippet: plainText(citation.snippet),
  }));
}

export function splitAnswer(text: string): Array<{ kind: "text" | "cite"; value: string }> {
  return text
    .replace(/\*\*/g, "")
    .split(/(\[\d+\])/g)
    .filter(Boolean)
    .map((part) =>
      /^\[\d+\]$/.test(part)
        ? { kind: "cite" as const, value: part.slice(1, -1) }
        : { kind: "text" as const, value: part },
    );
}
