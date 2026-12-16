import { useEffect, useId, useState } from "react";
import { parseRpgThemeJson } from "../../themes/themeEngine.ts";
import type { MeddahThemeDefinition } from "../../themes/types.ts";

export function ThemeCustomizerDialog({
  open,
  activeTheme,
  onApplyCustomTheme,
  onResetCustomTheme,
  onClose,
}: {
  open: boolean;
  activeTheme: MeddahThemeDefinition;
  onApplyCustomTheme: (theme: MeddahThemeDefinition) => void;
  onResetCustomTheme: () => void;
  onClose: () => void;
}) {
  const [surface, setSurface] = useState(activeTheme.tokens.surface);
  const [elevated, setElevated] = useState(activeTheme.tokens.elevated);
  const [accent, setAccent] = useState(activeTheme.tokens.accent);
  const [textPrimary, setTextPrimary] = useState(activeTheme.tokens.textPrimary);
  const [vttGrid, setVttGrid] = useState(activeTheme.tokens.vttGrid);
  const [uiFont, setUiFont] = useState(activeTheme.fonts.ui);
  const [radiusPx, setRadiusPx] = useState(String(activeTheme.effects.borderRadiusPx));
  const [importJson, setImportJson] = useState("");
  const [importError, setImportError] = useState<string | null>(null);
  const [statusNote, setStatusNote] = useState("");

  const surfaceId = useId();
  const elevatedId = useId();
  const accentId = useId();
  const textId = useId();
  const gridId = useId();
  const fontId = useId();
  const radiusId = useId();
  const importId = useId();

  useEffect(() => {
    setSurface(activeTheme.tokens.surface);
    setElevated(activeTheme.tokens.elevated);
    setAccent(activeTheme.tokens.accent);
    setTextPrimary(activeTheme.tokens.textPrimary);
    setVttGrid(activeTheme.tokens.vttGrid);
    setUiFont(activeTheme.fonts.ui);
    setRadiusPx(String(activeTheme.effects.borderRadiusPx));
  }, [activeTheme]);

  if (!open) return null;

  function handleApplyEdits() {
    const next: MeddahThemeDefinition = {
      ...activeTheme,
      id: "obsidian_grimdark",
      name: `${activeTheme.name} (Custom)`,
      tokens: {
        ...activeTheme.tokens,
        surface,
        elevated,
        accent,
        textPrimary,
        vttGrid,
      },
      fonts: {
        ...activeTheme.fonts,
        ui: uiFont.trim() || activeTheme.fonts.ui,
      },
      effects: {
        ...activeTheme.effects,
        borderRadiusPx: Math.max(0, Math.min(24, Number(radiusPx) || 0)),
      },
    };
    setImportError(null);
    onApplyCustomTheme(next);
    setStatusNote(`Applied custom styling for ${next.name}.`);
  }

  function handleImportTheme() {
    try {
      const parsed = parseRpgThemeJson(importJson);
      setImportError(null);
      onApplyCustomTheme(parsed);
      setStatusNote(`Imported .rpgtheme '${parsed.name}'.`);
    } catch (err) {
      setImportError(err instanceof Error ? err.message : "Failed to import .rpgtheme JSON.");
    }
  }

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Theme Customizer and Importer"
    >
      <section className="modal-panel">
        <div className="modal-header">
          <h2>Theme Customizer &amp; .rpgtheme Importer</h2>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close Theme Customizer
          </button>
        </div>

        {statusNote && (
          <p role="status" className="vtt-status-line">
            {statusNote}
          </p>
        )}
        {importError && (
          <p role="alert" className="conflict-banner">
            {importError}
          </p>
        )}

        <div className="a11y-field-grid">
          <div className="field-group">
            <label htmlFor={surfaceId}>Surface Background Hex</label>
            <input id={surfaceId} type="text" value={surface} onChange={(e) => setSurface(e.target.value)} />
          </div>
          <div className="field-group">
            <label htmlFor={elevatedId}>Elevated Panel Hex</label>
            <input id={elevatedId} type="text" value={elevated} onChange={(e) => setElevated(e.target.value)} />
          </div>
          <div className="field-group">
            <label htmlFor={accentId}>Accent Color Hex</label>
            <input id={accentId} type="text" value={accent} onChange={(e) => setAccent(e.target.value)} />
          </div>
          <div className="field-group">
            <label htmlFor={textId}>Primary Text Hex</label>
            <input id={textId} type="text" value={textPrimary} onChange={(e) => setTextPrimary(e.target.value)} />
          </div>
          <div className="field-group">
            <label htmlFor={gridId}>VTT Grid Stroke</label>
            <input id={gridId} type="text" value={vttGrid} onChange={(e) => setVttGrid(e.target.value)} />
          </div>
          <div className="field-group">
            <label htmlFor={fontId}>UI Font Family</label>
            <input id={fontId} type="text" value={uiFont} onChange={(e) => setUiFont(e.target.value)} />
          </div>
          <div className="field-group">
            <label htmlFor={radiusId}>Panel Radius (px)</label>
            <input
              id={radiusId}
              type="number"
              min={0}
              max={24}
              value={radiusPx}
              onChange={(e) => setRadiusPx(e.target.value)}
            />
          </div>
        </div>

        <div className="vtt-badge-row">
          <button type="button" className="btn btn-primary" onClick={handleApplyEdits}>
            Apply Custom Theme
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => {
              onResetCustomTheme();
              setStatusNote("Reset to built-in theme preset.");
            }}
          >
            Reset Built-In Theme
          </button>
        </div>

        <hr />
        <div className="field-group">
          <label htmlFor={importId}>Import .rpgtheme JSON</label>
          <textarea
            id={importId}
            rows={4}
            value={importJson}
            onChange={(e) => setImportJson(e.target.value)}
            placeholder='{"schemaVersion":"1.0","id":"obsidian_grimdark","name":"Custom Theme",...}'
          />
        </div>
        <button type="button" className="btn btn-secondary" onClick={handleImportTheme}>
          Import .rpgtheme JSON
        </button>
      </section>
    </div>
  );
}
