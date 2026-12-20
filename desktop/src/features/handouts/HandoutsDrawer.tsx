import { useEffect, useId, useRef, useState } from "react";
import { useAccessibility } from "../../accessibility/AccessibilityContext.tsx";
import type { SessionSnapshot } from "../../services/types.ts";

export type HandoutDrawerTab = "handouts" | "journals" | "codex";
export type JournalTier = "private" | "party" | "gm";

export interface JournalEntryItem {
  id: string;
  tier: JournalTier;
  title: string;
  body: string;
}

export interface CodexEntryItem {
  id: string;
  title: string;
  category: string;
  discovered: boolean;
  summary: string;
}

const SAMPLE_HANDOUTS = [
  {
    id: "handout_seal",
    title: "Warden's Astrolabe Writ",
    language: "High Ashfall Cipher",
    cipherText: "A'va-keth sul'mar dor-ten (Unknown glyph sequence).",
    decodedText: "Recite the Ward Litany before striking the Bone Sentinel at midnight.",
  },
  {
    id: "handout_map",
    title: "Vestibule Rubbing",
    language: "Common",
    cipherText: "North passage descends into Z-1 Vault.",
    decodedText: "North passage descends into Z-1 Vault.",
  },
];

const INITIAL_CODEX: readonly CodexEntryItem[] = [
  {
    id: "codex_archivist",
    title: "Archivist Shade",
    category: "Spectral Watcher",
    discovered: true,
    summary: "Bound keeper of the astrolabe chamber; responds to polite scholarly inquiry.",
  },
  {
    id: "codex_sentinel",
    title: "Undiscovered Sovereign Construct",
    category: "Vault Guardian",
    discovered: false,
    summary: "Secret weakness hidden until discovered in play.",
  },
];

export function HandoutsDrawer({
  open,
  seatRole = "player",
  liveHandouts,
  onHandoutAction,
  onClose,
}: {
  open: boolean;
  seatRole?: "player" | "gm";
  liveHandouts?: SessionSnapshot["handouts"] | null;
  onHandoutAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const titleId = useId();
  const noteTitleId = useId();
  const noteBodyId = useId();
  const { announce } = useAccessibility();

  const [tab, setTab] = useState<HandoutDrawerTab>("handouts");
  const [fluentCipher, setFluentCipher] = useState(false);
  const [journalTier, setJournalTier] = useState<JournalTier>("party");
  const [journals, setJournals] = useState<JournalEntryItem[]>([
    {
      id: "j1",
      tier: "party",
      title: "Vault Entry Lead",
      body: "Check [[entity:npc_archivist|Archivist Shade]] for the litany wording.",
    },
    {
      id: "j2",
      tier: "private",
      title: "Personal Observation",
      body: "Notice the silver chime resonance near the north seal.",
    },
  ]);
  const [noteTitle, setNoteTitle] = useState("");
  const [noteBody, setNoteBody] = useState("");
  const [codex, setCodex] = useState<CodexEntryItem[]>([...INITIAL_CODEX]);

  useEffect(() => {
    if (!liveHandouts) return;
    if (liveHandouts.journals.length > 0) {
      setJournals(
        liveHandouts.journals.map((j) => {
          const rawTier: string = j.tier ?? j.visibility ?? "shared_party";
          const mappedTier: JournalTier =
            rawTier === "gm_only" || rawTier === "gm"
              ? "gm"
              : rawTier === "private_player" || rawTier === "private"
                ? "private"
                : "party";
          return {
            id: j.entry_id,
            tier: mappedTier,
            title: j.title,
            body: j.markdown_body ?? j.body ?? "",
          };
        }),
      );
    }
    if (liveHandouts.codex.length > 0) {
      setCodex(
        liveHandouts.codex.map((c) => ({
          id: c.entry_id,
          title: c.title,
          category: c.category,
          discovered: c.discovered_all_party ?? c.discovered ?? true,
          summary: c.summary,
        })),
      );
    }
  }, [liveHandouts]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open) {
      if (!dialog.open) {
        if (typeof dialog.showModal === "function") dialog.showModal();
        else dialog.setAttribute("open", "");
      }
    } else if (dialog.open) {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    }
  }, [open]);

  const visibleJournals = journals.filter((j) => j.tier === journalTier);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      className="a11y-dialog drawer-dialog"
      onClose={() => {
        if (dialogRef.current) dialogRef.current.returnValue = "";
        onClose();
      }}
    >
      <div className="a11y-dialog-body">
        <header className="a11y-dialog-header">
          <h1 id={titleId}>Handouts, Journals &amp; Lore Codex</h1>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
        </header>

        <div className="mud-tabs" role="group" aria-label="Handouts and Codex Sections">
          <button
            type="button"
            className="nav-tab"
            aria-pressed={tab === "handouts"}
            onClick={() => setTab("handouts")}
          >
            Handouts
          </button>
          <button
            type="button"
            className="nav-tab"
            aria-pressed={tab === "journals"}
            onClick={() => setTab("journals")}
          >
            Journals (3-Tier)
          </button>
          <button
            type="button"
            className="nav-tab"
            aria-pressed={tab === "codex"}
            onClick={() => setTab("codex")}
          >
            Lore Codex
          </button>
        </div>

        {tab === "handouts" && (
          <div className="drawer-section">
            <div className="field-check">
              <input
                id="handout-fluency-toggle"
                type="checkbox"
                checked={fluentCipher}
                onChange={(e) => setFluentCipher(e.target.checked)}
              />
              <label htmlFor="handout-fluency-toggle">
                Character Fluent in High Ashfall Cipher
              </label>
            </div>
            <ul className="drawer-list" aria-label="Shared Handouts">
              {(liveHandouts && liveHandouts.handouts.length > 0
                ? liveHandouts.handouts.map((h) => ({
                    id: h.handout_id,
                    title: h.title,
                    language: h.language_id || h.language || "Common",
                    cipherText: h.markdown_body ?? h.body ?? "",
                    decodedText: h.markdown_body ?? h.body ?? "",
                  }))
                : SAMPLE_HANDOUTS
              ).map((item) => (
                <li key={item.id} className="panel">
                  <strong>{item.title}</strong> ({item.language})
                  <p>
                    {item.language !== "Common" && !fluentCipher
                      ? item.cipherText
                      : item.decodedText}
                  </p>
                </li>
              ))}
            </ul>
          </div>
        )}

        {tab === "journals" && (
          <div className="drawer-section">
            <div className="mud-tabs" role="group" aria-label="Journal Visibility Tier">
              <button
                type="button"
                className="nav-tab"
                aria-pressed={journalTier === "private"}
                onClick={() => setJournalTier("private")}
              >
                Private
              </button>
              <button
                type="button"
                className="nav-tab"
                aria-pressed={journalTier === "party"}
                onClick={() => setJournalTier("party")}
              >
                Party Shared
              </button>
              {seatRole === "gm" && (
                <button
                  type="button"
                  className="nav-tab"
                  aria-pressed={journalTier === "gm"}
                  onClick={() => setJournalTier("gm")}
                >
                  GM Only
                </button>
              )}
            </div>

            <form
              className="a11y-field-grid"
              onSubmit={(e) => {
                e.preventDefault();
                if (!noteTitle.trim() || !noteBody.trim()) return;
                setJournals((prev) => [
                  ...prev,
                  {
                    id: `j_${prev.length + 1}`,
                    tier: journalTier,
                    title: noteTitle.trim(),
                    body: noteBody.trim(),
                  },
                ]);
                if (onHandoutAction) {
                  void onHandoutAction("add_journal", {
                    title: noteTitle.trim(),
                    markdown_body: noteBody.trim(),
                    tier:
                      journalTier === "gm"
                        ? "gm_only"
                        : journalTier === "private"
                          ? "private_player"
                          : "shared_party",
                  });
                }
                setNoteTitle("");
                setNoteBody("");
                announce(`Added ${journalTier} journal entry`);
              }}
            >
              <div className="field-group">
                <label htmlFor={noteTitleId}>Note Title</label>
                <input
                  id={noteTitleId}
                  type="text"
                  value={noteTitle}
                  onChange={(e) => setNoteTitle(e.target.value)}
                  placeholder="Entry title..."
                />
              </div>
              <div className="field-group">
                <label htmlFor={noteBodyId}>Journal Text (@backlinks supported)</label>
                <input
                  id={noteBodyId}
                  type="text"
                  value={noteBody}
                  onChange={(e) => setNoteBody(e.target.value)}
                  placeholder="Found clue near @astrolabe..."
                />
              </div>
              <button type="submit" className="btn btn-primary">
                Save Note
              </button>
            </form>

            <ul className="drawer-list" aria-label="Journal Entries">
              {visibleJournals.map((entry) => (
                <li key={entry.id} className="panel">
                  <strong>{entry.title}</strong> [{entry.tier}]
                  <p>{entry.body}</p>
                </li>
              ))}
            </ul>
          </div>
        )}

        {tab === "codex" && (
          <section className="drawer-section" aria-label="Fog-of-War Lore Codex">
            {codex.map((item) => (
              <details key={item.id} className="panel">
                <summary>{item.discovered ? item.title : "??? (Undiscovered Lore Entry)"}</summary>
                <p>
                  {item.discovered
                    ? `${item.category}: ${item.summary}`
                    : "Explore further or pass a Lore check to reveal this Codex entry."}
                </p>
                {!item.discovered && (
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => {
                      setCodex((prev) =>
                        prev.map((c) => (c.id === item.id ? { ...c, discovered: true } : c)),
                      );
                      if (onHandoutAction) {
                        void onHandoutAction("reveal_codex", { entry_id: item.id });
                      }
                      announce(`Revealed codex entry ${item.title}`);
                    }}
                  >
                    Reveal Discovery
                  </button>
                )}
              </details>
            ))}
          </section>
        )}
      </div>
    </dialog>
  );
}
