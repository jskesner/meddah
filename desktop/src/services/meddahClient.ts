import type { BootstrapResponse, HealthResponse, MudTurnResult } from "./types.ts";

export interface MudSocketHandlers {
  onOpen?: () => void;
  onTurn: (turn: MudTurnResult) => void;
  onSnapshotUpdated?: (msg: Record<string, unknown>) => void;
  onSafetyAlert?: (msg: Record<string, unknown>) => void;
  onError?: (message: string) => void;
  onClose?: () => void;
}

function normalizeBaseUrl(rawUrl: string): string {
  const trimmed = rawUrl.trim();
  if (!trimmed) return "";
  return trimmed.replace(/\/+$/, "");
}

export class MeddahApiClient {
  readonly baseUrl: string;
  readonly token: string | null;

  constructor(baseUrl: string, token?: string | null) {
    this.baseUrl = normalizeBaseUrl(baseUrl);
    this.token = token && token.trim() ? token.trim() : null;
  }

  async health(): Promise<HealthResponse> {
    const resp = await fetch(`${this.baseUrl}/api/health`);
    if (!resp.ok) {
      throw new Error(`Health check failed (HTTP ${resp.status})`);
    }
    return (await resp.json()) as HealthResponse;
  }

  async bootstrap(): Promise<BootstrapResponse> {
    const resp = await fetch(`${this.baseUrl}/api/v1/bootstrap`);
    if (!resp.ok) {
      throw new Error(`Bootstrap failed (HTTP ${resp.status})`);
    }
    return (await resp.json()) as BootstrapResponse;
  }

  async rpc<T = Record<string, unknown>>(
    method: string,
    params: Record<string, unknown> = {},
  ): Promise<T> {
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
    };
    if (this.token) {
      headers.Authorization = `Bearer ${this.token}`;
    }
    const resp = await fetch(`${this.baseUrl}/api/rpc`, {
      method: "POST",
      headers,
      body: JSON.stringify({ method, params }),
    });
    const text = await resp.text();
    let parsed: { ok?: boolean; result?: T; error?: string } | null = null;
    try {
      parsed = JSON.parse(text) as { ok?: boolean; result?: T; error?: string };
    } catch {
      parsed = null;
    }
    if (!resp.ok || !parsed || !parsed.ok) {
      const msg = parsed?.error || `RPC ${method} failed (HTTP ${resp.status})`;
      throw new Error(msg);
    }
    return parsed.result as T;
  }

  buildWsUrl(): string {
    let origin = this.baseUrl;
    if (!origin && typeof window !== "undefined") {
      origin = window.location.origin;
    }
    const wsOrigin = origin.replace(/^http:/i, "ws:").replace(/^https:/i, "wss:");
    const qs = this.token ? `?token=${encodeURIComponent(this.token)}` : "";
    return `${wsOrigin}/ws/mud${qs}`;
  }

  openMudSocket(handlers: MudSocketHandlers): WebSocket | null {
    if (typeof WebSocket === "undefined") {
      return null;
    }
    const ws = new WebSocket(this.buildWsUrl());
    ws.onopen = () => handlers.onOpen?.();
    ws.onmessage = (evt) => {
      try {
        const msg = JSON.parse(String(evt.data)) as {
          type?: string;
          result?: MudTurnResult;
          error?: string;
        };
        if (msg.type === "mud_turn" && msg.result) {
          handlers.onTurn(msg.result);
        } else if (msg.type === "snapshot_updated") {
          handlers.onSnapshotUpdated?.(msg as Record<string, unknown>);
        } else if (msg.type === "xcard_paused") {
          handlers.onSafetyAlert?.(msg as Record<string, unknown>);
        } else if (msg.type === "error" && msg.error) {
          handlers.onError?.(msg.error);
        }
      } catch {
        // ignore malformed frame
      }
    };
    ws.onerror = () => handlers.onError?.("WebSocket connection error.");
    ws.onclose = () => handlers.onClose?.();
    return ws;
  }
}
