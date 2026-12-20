export const STORAGE_KEYS = {
  keybindings: "meddah.keybindings.v1",
  workspacePreset: "meddah.workspacePreset.v1",
  hotbarSlots: "meddah.hotbarSlots.v1",
  themeId: "meddah.themeId.v1",
  customTheme: "meddah.customTheme.v1",
  guestSession: "meddah.guestSession.v1",
  cachedRulesetHashes: "meddah.cachedRulesetHashes.v1",
} as const;

export function loadStoredJson<T>(key: string, fallback: T): T {
  if (typeof window === "undefined" || !window.localStorage) {
    return fallback;
  }
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

export function saveStoredJson(key: string, value: unknown): void {
  if (typeof window === "undefined" || !window.localStorage) {
    return;
  }
  try {
    if (value === null || value === undefined) {
      window.localStorage.removeItem(key);
    } else {
      window.localStorage.setItem(key, JSON.stringify(value));
    }
  } catch {
    // ignore storage quota failures cleanly
  }
}

export function formatKeyboardEventShortcut(e: {
  key: string;
  ctrlKey?: boolean;
  metaKey?: boolean;
  altKey?: boolean;
  shiftKey?: boolean;
}): string {
  const parts: string[] = [];
  if (e.ctrlKey || e.metaKey) parts.push("Ctrl");
  if (e.altKey) parts.push("Alt");
  if (e.shiftKey && e.key.length > 1) parts.push("Shift");

  const rawKey = e.key;
  if (!rawKey || rawKey === "Control" || rawKey === "Alt" || rawKey === "Shift" || rawKey === "Meta") {
    return "";
  }
  const normalizedKey = rawKey.length === 1 ? rawKey.toUpperCase() : rawKey;
  parts.push(normalizedKey);
  return parts.join("+");
}
