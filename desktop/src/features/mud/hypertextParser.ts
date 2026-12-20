import type {
  ChronicleFormat,
  ChronicleMode,
  MudChannelFilter,
  MudLogEntry,
} from "./mudTypes.ts";

export type HypertextLinkType = "entity" | "item" | "exit" | "capability";

export type HypertextSegment =
  | { kind: "text"; value: string }
  | { kind: "link"; linkType: HypertextLinkType; targetId: string; label: string };

const HYPERTEXT_TOKEN_RE = /\[\[(entity|item|exit|capability):([^|\]]+)\|([^\]]+)\]\]/g;

export function parseHypertextSegments(text: string): HypertextSegment[] {
  const segments: HypertextSegment[] = [];
  let cursor = 0;

  for (const match of text.matchAll(HYPERTEXT_TOKEN_RE)) {
    const idx = match.index ?? 0;
    if (idx > cursor) {
      segments.push({ kind: "text", value: text.slice(cursor, idx) });
    }
    segments.push({
      kind: "link",
      linkType: match[1] as HypertextLinkType,
      targetId: match[2],
      label: match[3],
    });
    cursor = idx + match[0].length;
  }

  if (cursor < text.length) {
    segments.push({ kind: "text", value: text.slice(cursor) });
  }

  return segments.length > 0 ? segments : [{ kind: "text", value: text }];
}

export function stripHypertextMarkup(text: string): string {
  return parseHypertextSegments(text)
    .map((seg) => (seg.kind === "text" ? seg.value : seg.label))
    .join("");
}

export function filterMudEntries(
  entries: readonly MudLogEntry[],
  channel: MudChannelFilter,
  query: string,
): MudLogEntry[] {
  const terms = query
    .trim()
    .toLowerCase()
    .split(/\s+/)
    .filter((t) => t.length > 0);

  return entries.filter((entry) => {
    if (channel === "bookmarks") {
      if (!entry.bookmarked) return false;
    } else if (channel !== "all" && entry.channel !== channel) {
      return false;
    }

    if (terms.length === 0) {
      return true;
    }
    const haystack = [
      stripHypertextMarkup(entry.text),
      entry.speaker,
      entry.roomId,
      entry.bookmarkTag ?? "",
    ]
      .join(" ")
      .toLowerCase();
    return terms.every((term) => haystack.includes(term));
  });
}

function escapeHtml(text: string): string {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function exportChronicle(
  entries: readonly MudLogEntry[],
  format: ChronicleFormat,
  mode: ChronicleMode,
): string {
  const scoped = mode === "clean_narrative" ? entries.filter((e) => e.channel !== "ooc") : entries;

  if (format === "jsonl") {
    return `${scoped
      .map((entry) =>
        JSON.stringify({
          seq: entry.seq,
          channel: entry.channel,
          speaker: entry.speaker,
          roomId: entry.roomId,
          language: entry.language ?? null,
          bookmarked: entry.bookmarked,
          text: stripHypertextMarkup(entry.text),
        }),
      )
      .join("\n")}\n`;
  }

  if (format === "html" || format === "pdf") {
    const items = scoped
      .map((entry) => {
        const cleanText = escapeHtml(stripHypertextMarkup(entry.text));
        const meta = escapeHtml(`${entry.timestampLabel} [${entry.speaker}]`);
        return `  <li><strong>${meta}</strong> ${cleanText}</li>`;
      })
      .join("\n");
    if (format === "pdf") {
      return `<!doctype html><html><head><meta charset="utf-8"/><style>@media print { body { color: #000; background: #fff; font-family: Georgia, serif; } }</style></head><body><article data-chronicle-mode="${mode}">\n<h1>Meddah Campaign Chronicle</h1>\n<ul>\n${items}\n</ul>\n</article></body></html>\n`;
    }
    return `<article data-chronicle-mode="${mode}">\n<h1>Meddah Campaign Chronicle</h1>\n<ul>\n${items}\n</ul>\n</article>\n`;
  }

  const lines = ["# Meddah Campaign Chronicle", ""];
  for (const entry of scoped) {
    const cleanText = stripHypertextMarkup(entry.text);
    const bm = entry.bookmarked ? ` _(Bookmark${entry.bookmarkTag ? `: ${entry.bookmarkTag}` : ""})_` : "";
    lines.push(`- **${entry.timestampLabel} · ${entry.speaker}**: ${cleanText}${bm}`);
  }
  return `${lines.join("\n")}\n`;
}
