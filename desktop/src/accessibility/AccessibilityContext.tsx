import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import type { AccessibilityProfileState } from "../themes/types.ts";

export interface LiveAnnouncement {
  politeText: string;
  assertiveText: string;
}

interface AccessibilityContextValue {
  profile: AccessibilityProfileState;
  updateProfile: (patch: Partial<AccessibilityProfileState>) => void;
  announce: (message: string, urgency?: "polite" | "assertive") => void;
}

const DEFAULT_PROFILE: AccessibilityProfileState = {
  cvdMode: "none",
  dualEncoding: true,
  uiScalePercent: 100,
  mudFontSizePx: 16,
  fontFamily: "default",
  highContrast: false,
  reducedMotion: false,
};

const AccessibilityContext = createContext<AccessibilityContextValue | null>(null);

export function AccessibilityProvider({
  children,
  initialProfile,
}: {
  children: React.ReactNode;
  initialProfile?: Partial<AccessibilityProfileState>;
}) {
  const [profile, setProfile] = useState<AccessibilityProfileState>(() => {
    const prefersReduced =
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    return {
      ...DEFAULT_PROFILE,
      reducedMotion: prefersReduced,
      ...initialProfile,
    };
  });

  const [announcement, setAnnouncement] = useState<LiveAnnouncement>({
    politeText: "",
    assertiveText: "",
  });

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return;
    }
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const listener = (event: MediaQueryListEvent) => {
      setProfile((prev) => ({ ...prev, reducedMotion: event.matches }));
    };
    mq.addEventListener("change", listener);
    return () => mq.removeEventListener("change", listener);
  }, []);

  const updateProfile = useCallback((patch: Partial<AccessibilityProfileState>) => {
    setProfile((prev) => ({ ...prev, ...patch }));
  }, []);

  const announce = useCallback((message: string, urgency: "polite" | "assertive" = "polite") => {
    setAnnouncement((prev) =>
      urgency === "assertive"
        ? { ...prev, assertiveText: message }
        : { ...prev, politeText: message },
    );
  }, []);

  return (
    <AccessibilityContext.Provider value={{ profile, updateProfile, announce }}>
      {children}
      <div className="visually-hidden" aria-live="polite" aria-atomic="true">
        {announcement.politeText}
      </div>
      <div className="visually-hidden" aria-live="assertive" aria-atomic="true">
        {announcement.assertiveText}
      </div>
    </AccessibilityContext.Provider>
  );
}

export function useAccessibility(): AccessibilityContextValue {
  const ctx = useContext(AccessibilityContext);
  if (!ctx) {
    throw new Error("useAccessibility must be used inside AccessibilityProvider.");
  }
  return ctx;
}
