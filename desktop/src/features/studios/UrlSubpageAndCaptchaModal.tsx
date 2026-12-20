import { useId, useState } from "react";

export interface DiscoveryCandidateItem {
  url: string;
  title: string;
  chapter_group: string;
  depth: number;
  selected: boolean;
}

export interface PausedCaptchaSubpage {
  url: string;
  title: string;
  status: string;
  challenge_vendor?: string | null;
  error_message?: string | null;
}

export interface UrlJobCaptchaState {
  job_id: string;
  source_name: string;
  status: string;
  subpages?: PausedCaptchaSubpage[];
  captcha_pause?: {
    paused_url: string;
    challenge_vendor: string;
    reason: string;
  } | null;
}

export function UrlSubpageAndCaptchaModal({
  candidates,
  pausedJob,
  readOnly = false,
  onToggleCandidate,
  onIngestSelected,
  onResumeBrowserCapture,
  onSubmitManualContent,
  onSkipSubpage,
  onClose,
}: {
  candidates: readonly DiscoveryCandidateItem[];
  pausedJob: UrlJobCaptchaState | null;
  readOnly?: boolean;
  onToggleCandidate: (url: string) => void;
  onIngestSelected: () => void;
  onResumeBrowserCapture: (url: string, html: string) => void;
  onSubmitManualContent: (
    url: string,
    content: string,
    kind: "html" | "markdown" | "txt",
  ) => void;
  onSkipSubpage: (url: string) => void;
  onClose: () => void;
}) {
  const captureHtmlId = useId();
  const manualKindId = useId();
  const manualTextId = useId();
  const [captureHtml, setCaptureHtml] = useState("");
  const [manualKind, setManualKind] = useState<"html" | "markdown" | "txt">("markdown");
  const [manualText, setManualText] = useState("");

  if (candidates.length === 0 && !pausedJob) {
    return null;
  }

  const pausedUrl =
    pausedJob?.captcha_pause?.paused_url ??
    pausedJob?.subpages?.find((s) => s.status === "paused_captcha")?.url ??
    "";

  return (
    <div
      className="panel drawer-section"
      role="region"
      aria-label="URL Sub-Page Discovery and CAPTCHA Recovery"
      data-testid="url-discovery-captcha-panel"
    >
      <div className="a11y-dialog-header">
        <h4>Polite Multi-Page Discovery &amp; CAPTCHA Recovery</h4>
        <button type="button" className="btn btn-secondary" onClick={onClose}>
          Dismiss Panel
        </button>
      </div>

      {candidates.length > 0 && (
        <div className="drawer-section">
          <p>
            Select same-origin SRD sub-pages to queue sequentially ({candidates.filter((c) => c.selected).length}{" "}
            / {candidates.length} selected):
          </p>
          <ul className="drawer-list" aria-label="Discovered SRD Sub-Pages">
            {candidates.map((cand) => {
              const boxId = `subpage-chk-${cand.url}`;
              return (
                <li key={cand.url} className="mud-log-row">
                  <div className="control-inline">
                    <input
                      id={boxId}
                      type="checkbox"
                      checked={cand.selected}
                      disabled={readOnly}
                      onChange={() => onToggleCandidate(cand.url)}
                    />
                    <label htmlFor={boxId}>
                      [{cand.chapter_group}] {cand.title || cand.url}
                    </label>
                  </div>
                  <span className="status-pill">{cand.url}</span>
                </li>
              );
            })}
          </ul>
          <button
            type="button"
            className="btn btn-primary"
            disabled={readOnly || candidates.every((c) => !c.selected)}
            onClick={onIngestSelected}
          >
            Ingest Selected Sub-Pages
          </button>
        </div>
      )}

      {pausedJob && pausedUrl && (
        <div className="timeskip-banner" role="alert" aria-label="CAPTCHA Recovery Prompt">
          <p>
            <strong>Anti-Bot Challenge Paused Fetch:</strong> {pausedUrl} (
            {pausedJob.captcha_pause?.challenge_vendor ?? "anti_bot"})
          </p>
          <div className="vtt-tool-subpanel">
            <div className="control-inline">
              <label htmlFor={captureHtmlId}>Option A: Verified Browser HTML Capture</label>
              <textarea
                id={captureHtmlId}
                rows={2}
                disabled={readOnly}
                value={captureHtml}
                onChange={(e) => setCaptureHtml(e.target.value)}
                placeholder="Paste verified HTML from browser capture..."
              />
            </div>
            <button
              type="button"
              className="btn btn-primary"
              disabled={readOnly || !captureHtml.trim()}
              onClick={() => {
                onResumeBrowserCapture(pausedUrl, captureHtml);
                setCaptureHtml("");
              }}
            >
              Resume Browser Capture
            </button>
            {typeof window !== "undefined" && window.meddahDesktop?.openCaptchaWindow && (
              <button
                type="button"
                className="btn btn-secondary"
                disabled={readOnly}
                onClick={() => {
                  void window.meddahDesktop
                    ?.openCaptchaWindow?.(pausedUrl)
                    .then((res) => {
                      if (res?.html) {
                        onResumeBrowserCapture(res.url || pausedUrl, res.html);
                      }
                    });
                }}
              >
                Open Browser Verification Window (Option A)
              </button>
            )}
          </div>

          <div className="vtt-tool-subpanel">
            <div className="control-inline">
              <label htmlFor={manualKindId}>Option B Format</label>
              <select
                id={manualKindId}
                disabled={readOnly}
                value={manualKind}
                onChange={(e) => setManualKind(e.target.value as "html" | "markdown" | "txt")}
              >
                <option value="markdown">Markdown</option>
                <option value="html">HTML</option>
                <option value="txt">Plain Text</option>
              </select>
            </div>
            <div className="control-inline">
              <label htmlFor={manualTextId}>Option B: Paste Manual Content</label>
              <textarea
                id={manualTextId}
                rows={2}
                disabled={readOnly}
                value={manualText}
                onChange={(e) => setManualText(e.target.value)}
                placeholder="# Chapter Rules..."
              />
            </div>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={readOnly || !manualText.trim()}
              onClick={() => {
                onSubmitManualContent(pausedUrl, manualText, manualKind);
                setManualText("");
              }}
            >
              Submit Manual Content
            </button>
          </div>

          <button
            type="button"
            className="btn btn-secondary"
            disabled={readOnly}
            onClick={() => onSkipSubpage(pausedUrl)}
          >
            Option C: Skip Blocked Page &amp; Continue
          </button>
        </div>
      )}
    </div>
  );
}
