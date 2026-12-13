import { useEffect, useId, useRef } from "react";
import type { AccessibilityFont, CvdMode } from "../themes/types.ts";
import { useAccessibility } from "./AccessibilityContext.tsx";

export function AccessibilityDialog({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const { profile, updateProfile, announce } = useAccessibility();

  const titleId = useId();
  const cvdId = useId();
  const fontId = useId();
  const scaleId = useId();
  const mudFontId = useId();
  const highContrastId = useId();
  const reducedMotionId = useId();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }
    if (open) {
      if (!dialog.open) {
        if (typeof dialog.showModal === "function") {
          dialog.showModal();
        } else {
          dialog.setAttribute("open", "");
        }
      }
    } else if (dialog.open) {
      if (typeof dialog.close === "function") {
        dialog.close();
      } else {
        dialog.removeAttribute("open");
      }
    }
  }, [open]);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      className="a11y-dialog"
      onClose={() => {
        if (dialogRef.current) {
          dialogRef.current.returnValue = "";
        }
        onClose();
      }}
    >
      <div className="a11y-dialog-body">
        <header className="a11y-dialog-header">
          <h1 id={titleId}>Accessibility &amp; Visual Comfort</h1>
          <form method="dialog">
            <button type="submit" className="btn btn-secondary" onClick={onClose}>
              Close
            </button>
          </form>
        </header>

        <div className="a11y-field-grid">
          <div className="field-group">
            <label htmlFor={cvdId}>Color Vision Palette</label>
            <select
              id={cvdId}
              value={profile.cvdMode}
              onChange={(e) => {
                const next = e.target.value as CvdMode;
                updateProfile({ cvdMode: next });
                announce(`Color vision mode set to ${next}`);
              }}
            >
              <option value="none">Standard Palette (Dual-Encoded)</option>
              <option value="protanopia">Protanopia Safe</option>
              <option value="deuteranopia">Deuteranopia Safe</option>
              <option value="tritanopia">Tritanopia Safe</option>
              <option value="monochromacy">Monochromacy / Pattern First</option>
            </select>
          </div>

          <div className="field-group">
            <label htmlFor={fontId}>Typography Profile</label>
            <select
              id={fontId}
              value={profile.fontFamily}
              onChange={(e) => {
                const next = e.target.value as AccessibilityFont;
                updateProfile({ fontFamily: next });
                announce(`Typography changed to ${next}`);
              }}
            >
              <option value="default">Theme Default</option>
              <option value="atkinson_hyperlegible">Atkinson Hyperlegible</option>
              <option value="opendyslexic">OpenDyslexic</option>
            </select>
          </div>

          <div className="field-group">
            <label htmlFor={scaleId}>UI Scale ({profile.uiScalePercent}%)</label>
            <input
              id={scaleId}
              type="range"
              min={100}
              max={200}
              step={10}
              value={profile.uiScalePercent}
              onChange={(e) => updateProfile({ uiScalePercent: Number(e.target.value) })}
            />
          </div>

          <div className="field-group">
            <label htmlFor={mudFontId}>MUD Font Size ({profile.mudFontSizePx}px)</label>
            <input
              id={mudFontId}
              type="range"
              min={12}
              max={32}
              step={1}
              value={profile.mudFontSizePx}
              onChange={(e) => updateProfile({ mudFontSizePx: Number(e.target.value) })}
            />
          </div>

          <div className="field-check">
            <input
              id={highContrastId}
              type="checkbox"
              checked={profile.highContrast}
              onChange={(e) => {
                updateProfile({ highContrast: e.target.checked });
                announce(
                  e.target.checked
                    ? "High-contrast mode enabled; Time-of-Day LUT clamped."
                    : "High-contrast mode disabled.",
                );
              }}
            />
            <label htmlFor={highContrastId}>Ultra-High-Contrast Mode (Clamps LUT overlays)</label>
          </div>

          <div className="field-check">
            <input
              id={reducedMotionId}
              type="checkbox"
              checked={profile.reducedMotion}
              onChange={(e) => updateProfile({ reducedMotion: e.target.checked })}
            />
            <label htmlFor={reducedMotionId}>Reduced Motion &amp; Effects</label>
          </div>
        </div>
      </div>
    </dialog>
  );
}
