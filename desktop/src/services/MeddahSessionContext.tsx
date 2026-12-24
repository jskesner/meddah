import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { loadStoredJson, saveStoredJson, STORAGE_KEYS } from "../features/workspace/workspaceStorage.ts";
import { MeddahApiClient } from "./meddahClient.ts";
import type {
  CampaignSummary,
  ConnectionState,
  GpuCheckResult,
  HandoutPopupPayload,
  HealthResponse,
  LaunchMode,
  LobbyInvite,
  LobbyStatus,
  MudTurnResult,
  RulesetSummary,
  RulesetSyncStatus,
  RulesetValidationResult,
  SavedGuestSession,
  SeatRoleId,
  SessionSnapshot,
  SessionStatus,
  SidecarStartOptions,
  SidecarStatus,
} from "./types.ts";

export interface MeddahSessionContextValue {
  connectionState: ConnectionState;
  launchMode: LaunchMode;
  serverUrl: string;
  token: string;
  isElectron: boolean;
  hasSidecarBridge: boolean;
  isAdmin: boolean;
  seatRole: SeatRoleId;
  wsConnected: boolean;
  health: HealthResponse | null;
  sidecarStatus: SidecarStatus | null;
  campaigns: CampaignSummary[];
  rulesets: RulesetSummary[];
  sessionStatus: SessionStatus | null;
  lobbyStatus: LobbyStatus | null;
  snapshot: SessionSnapshot | null;
  gpuInfo: GpuCheckResult | null;
  lastValidation: RulesetValidationResult | null;
  latestInvite: { invite: LobbyInvite; connection_descriptor: Record<string, unknown> } | null;
  latestApprovedSeatToken: string | null;
  waitingRequestId: string | null;
  prefillInviteCode: string;
  activePopupHandout: HandoutPopupPayload | null;
  savedGuestSession: SavedGuestSession | null;
  rulesetSyncStatus: RulesetSyncStatus | null;
  errorMessage: string | null;
  busy: boolean;
  startLocalSidecar: (options: SidecarStartOptions) => Promise<void>;
  stopLocalSidecar: () => Promise<void>;
  connectRemote: (url: string, authToken: string, mode?: LaunchMode) => Promise<void>;
  joinViaInvite: (
    url: string,
    inviteCode: string,
    displayName: string,
    opts?: { rememberDevice?: boolean; deviceToken?: string },
  ) => Promise<void>;
  reconnectSavedGuest: () => Promise<void>;
  clearSavedGuest: () => void;
  dismissPopupHandout: () => void;
  disconnect: () => void;
  refreshAll: () => Promise<void>;
  refreshSnapshot: () => Promise<void>;
  sendMudCommand: (
    command: string,
    opts?: { channel?: string; language?: string },
  ) => Promise<MudTurnResult | null>;
  createCampaign: (params: {
    campaign_id: string;
    name: string;
    ruleset: string;
    adventure_id?: string;
    description?: string;
  }) => Promise<void>;
  deleteCampaign: (campaignId: string) => Promise<void>;
  importCampaign: (archivePath: string, campaignId?: string) => Promise<void>;
  exportCampaign: (campaignId: string, outputPath: string) => Promise<string>;
  importRuleset: (sourcePath: string) => Promise<void>;
  validateRuleset: (targetPathOrId: string) => Promise<RulesetValidationResult>;
  startSession: (campaignId: string) => Promise<void>;
  switchSession: (campaignId: string) => Promise<void>;
  checkpointSession: (label?: string) => Promise<void>;
  rewindSession: (eventSeq: number) => Promise<void>;
  backupSession: (campaignId?: string) => Promise<string>;
  endSession: () => Promise<void>;
  configureLobby: (params: Record<string, unknown>) => Promise<void>;
  createInvite: (params: Record<string, unknown>) => Promise<void>;
  revokeInvite: (inviteCode: string) => Promise<void>;
  approveWaitingRequest: (requestId: string) => Promise<void>;
  rejectWaitingRequest: (requestId: string, reason?: string) => Promise<void>;
  kickSeat: (seatId: string) => Promise<void>;
  banSeat: (seatId: string) => Promise<void>;
  rotateAdminToken: () => Promise<string>;
  runGpuCheck: () => Promise<void>;
  callVttAction: (action: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>;
  callSheetAction: (action: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>;
  callHandoutAction: (action: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>;
  callDirectorAction: (action: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>;
  callStudioAction: (action: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>;
  callSafetyAction: (action: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>;
  callModuleAction: (action: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>;
  callRpc: <T = Record<string, unknown>>(method: string, params?: Record<string, unknown>) => Promise<T>;
  clearError: () => void;
}

const MeddahSessionContext = createContext<MeddahSessionContextValue | null>(null);

function extractInviteCodeFromLocation(): string {
  if (typeof window === "undefined") return "";
  try {
    const sp = new URLSearchParams(window.location.search);
    return sp.get("code")?.trim() ?? "";
  } catch {
    return "";
  }
}

export function MeddahSessionProvider({ children }: { children: React.ReactNode }) {
  const isElectron =
    typeof window !== "undefined" && window.meddahDesktop?.shellKind === "electron";
  const hasSidecarBridge =
    typeof window !== "undefined" && Boolean(window.meddahDesktop?.sidecar);

  const [connectionState, setConnectionState] = useState<ConnectionState>("offline");
  const [launchMode, setLaunchMode] = useState<LaunchMode>("offline");
  const [serverUrl, setServerUrl] = useState("");
  const [token, setToken] = useState("");
  const [isAdmin, setIsAdmin] = useState(false);
  const [seatRole, setSeatRole] = useState<SeatRoleId>("gm");
  const [wsConnected, setWsConnected] = useState(false);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [sidecarStatus, setSidecarStatus] = useState<SidecarStatus | null>(null);
  const [campaigns, setCampaigns] = useState<CampaignSummary[]>([]);
  const [rulesets, setRulesets] = useState<RulesetSummary[]>([]);
  const [sessionStatus, setSessionStatus] = useState<SessionStatus | null>(null);
  const [lobbyStatus, setLobbyStatus] = useState<LobbyStatus | null>(null);
  const [snapshot, setSnapshot] = useState<SessionSnapshot | null>(null);
  const [gpuInfo, setGpuInfo] = useState<GpuCheckResult | null>(null);
  const [lastValidation, setLastValidation] = useState<RulesetValidationResult | null>(null);
  const [latestInvite, setLatestInvite] = useState<{
    invite: LobbyInvite;
    connection_descriptor: Record<string, unknown>;
  } | null>(null);
  const [latestApprovedSeatToken, setLatestApprovedSeatToken] = useState<string | null>(null);
  const [waitingRequestId, setWaitingRequestId] = useState<string | null>(null);
  const [prefillInviteCode] = useState<string>(() => extractInviteCodeFromLocation());
  const [activePopupHandout, setActivePopupHandout] = useState<HandoutPopupPayload | null>(null);
  const [savedGuestSession, setSavedGuestSession] = useState<SavedGuestSession | null>(() =>
    loadStoredJson<SavedGuestSession | null>(STORAGE_KEYS.guestSession, null),
  );
  const [rulesetSyncStatus, setRulesetSyncStatus] = useState<RulesetSyncStatus | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const clientRef = useRef<MeddahApiClient | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const explicitDisconnectRef = useRef(false);
  const reconnectAttemptsRef = useRef(0);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const isAdminRef = useRef(false);
  isAdminRef.current = isAdmin;

  const clearReconnectTimer = useCallback(() => {
    if (reconnectTimerRef.current !== null) {
      clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
  }, []);

  const closeSocket = useCallback(() => {
    clearReconnectTimer();
    if (wsRef.current) {
      try {
        wsRef.current.close();
      } catch {
        // ignore close error
      }
      wsRef.current = null;
    }
    setWsConnected(false);
  }, [clearReconnectTimer]);

  const refreshSnapshotWithClient = useCallback(async (client: MeddahApiClient, activeCid: string | null) => {
    if (!activeCid) {
      setSnapshot(null);
      return;
    }
    try {
      const snap = await client.rpc<SessionSnapshot>("session.snapshot");
      setSnapshot(snap);
      if (snap.campaign?.campaign_id) {
        setSessionStatus((prev) => {
          if (prev?.active_campaign_id === snap.campaign.campaign_id) return prev;
          return {
            active_campaign_id: snap.campaign.campaign_id,
            active_ruleset: snap.campaign.ruleset ?? prev?.active_ruleset ?? null,
            ruleset_hash: prev?.ruleset_hash ?? null,
            server_mode: prev?.server_mode ?? "table",
            ai_provider: prev?.ai_provider ?? "none",
            checkpoint_count: prev?.checkpoint_count ?? 0,
            event_seq: prev?.event_seq ?? 0,
          };
        });
      }
      if (snap.filtered_seat_view?.seat_role) {
        setSeatRole(snap.filtered_seat_view.seat_role);
      }
    } catch {
      setSnapshot(null);
    }
  }, []);

  const syncWithClient = useCallback(
    async (client: MeddahApiClient, preferAdmin: boolean) => {
      const h = await client.health();
      setHealth(h);
      const st = await client.rpc<SessionStatus>("mud.attach_info");
      setSessionStatus(st);

      let adminOk = preferAdmin;
      if (preferAdmin) {
        try {
          const [camps, rsets, lobby, gpu] = await Promise.all([
            client.rpc<CampaignSummary[]>("campaign.list"),
            client.rpc<RulesetSummary[]>("ruleset.list"),
            client.rpc<LobbyStatus>("lobby.status"),
            client.rpc<GpuCheckResult>("system.gpu_check"),
          ]);
          setCampaigns(camps);
          setRulesets(rsets);
          setLobbyStatus(lobby);
          setGpuInfo(gpu);
          isAdminRef.current = true;
          setIsAdmin(true);
        } catch {
          adminOk = false;
          isAdminRef.current = false;
          setIsAdmin(false);
        }
      } else {
        isAdminRef.current = false;
        setIsAdmin(false);
      }

      if (adminOk) {
        setSeatRole("gm");
      }
      await refreshSnapshotWithClient(client, st.active_campaign_id);
      return { health: h, sessionStatus: st, adminOk };
    },
    [refreshSnapshotWithClient],
  );

  const attachSocket = useCallback(
    (client: MeddahApiClient, cacheKey: string, isReconnect = false) => {
      closeSocket();
      explicitDisconnectRef.current = false;
      if (!isReconnect) {
        reconnectAttemptsRef.current = 0;
      }
      const cachedHashes = loadStoredJson<Record<string, string>>(
        STORAGE_KEYS.cachedRulesetHashes,
        {},
      );
      const clientCachedHash = cachedHashes[cacheKey] ?? null;
      const ws = client.openMudSocket(
        {
          onOpen: () => {
            reconnectAttemptsRef.current = 0;
            setWsConnected(true);
          },
          onTurn: () => {
            void refreshSnapshotWithClient(client, "active");
          },
          onSnapshotUpdated: () => {
            void refreshSnapshotWithClient(client, "active");
          },
          onSafetyAlert: () => {
            void refreshSnapshotWithClient(client, "active");
          },
          onHandshakeAck: (msg) => {
            const serverHash = typeof msg.ruleset_hash === "string" ? msg.ruleset_hash : null;
            const sync: RulesetSyncStatus = {
              compatible: msg.compatible !== false,
              ruleset_mismatch: Boolean(msg.ruleset_mismatch),
              ruleset_hash: serverHash,
              reason: typeof msg.reason === "string" ? msg.reason : undefined,
            };
            setRulesetSyncStatus(sync);
            const persistHash = (hash: string | null) => {
              if (!hash) return;
              const current = loadStoredJson<Record<string, string>>(
                STORAGE_KEYS.cachedRulesetHashes,
                {},
              );
              saveStoredJson(STORAGE_KEYS.cachedRulesetHashes, {
                ...current,
                [cacheKey]: hash,
              });
            };
            if (sync.ruleset_mismatch) {
              void client
                .downloadActiveRulesetArchive()
                .then((blob) => {
                  if (!blob || blob.size === 0) {
                    throw new Error("Downloaded ruleset archive was empty.");
                  }
                  persistHash(serverHash);
                  setRulesetSyncStatus({
                    ...sync,
                    ruleset_mismatch: false,
                    reason: `Synced active ruleset archive (${blob.size} bytes)`,
                  });
                })
                .catch((err) => {
                  setRulesetSyncStatus({
                    ...sync,
                    ruleset_mismatch: true,
                    reason:
                      err instanceof Error
                        ? `Ruleset sync failed: ${err.message}`
                        : "Ruleset sync failed.",
                  });
                });
            } else if (serverHash) {
              persistHash(serverHash);
            }
          },
          onHandoutPopup: (raw) => {
            if (raw && typeof raw.title === "string") {
              setActivePopupHandout({
                handout_id: typeof raw.handout_id === "string" ? raw.handout_id : "popup",
                title: raw.title,
                markdown_body: typeof raw.markdown_body === "string" ? raw.markdown_body : undefined,
                body: typeof raw.body === "string" ? raw.body : undefined,
                language_id: typeof raw.language_id === "string" ? raw.language_id : null,
                media_sha256: typeof raw.media_sha256 === "string" ? raw.media_sha256 : undefined,
                media_mime: typeof raw.media_mime === "string" ? raw.media_mime : undefined,
              });
            }
            void refreshSnapshotWithClient(client, "active");
          },
          onServerShutdown: (notice) => {
            explicitDisconnectRef.current = true;
            clearReconnectTimer();
            setErrorMessage(notice);
            setWsConnected(false);
          },
          onError: (msg) => setErrorMessage(msg),
          onClose: () => {
            setWsConnected(false);
            const isTestEnv =
              typeof import.meta !== "undefined" &&
              (import.meta as { env?: { MODE?: string } }).env?.MODE === "test";
            if (
              !explicitDisconnectRef.current &&
              !isTestEnv &&
              clientRef.current === client &&
              reconnectAttemptsRef.current < 5
            ) {
              const attempt = reconnectAttemptsRef.current;
              reconnectAttemptsRef.current += 1;
              const delayMs = Math.min(8000, 1000 * 2 ** attempt);
              clearReconnectTimer();
              reconnectTimerRef.current = setTimeout(() => {
                if (!explicitDisconnectRef.current && clientRef.current === client) {
                  attachSocket(client, cacheKey, true);
                }
              }, delayMs);
            }
          },
        },
        { protocol_version: "1.0", ruleset_hash: clientCachedHash },
      );
      wsRef.current = ws;
    },
    [clearReconnectTimer, closeSocket, refreshSnapshotWithClient],
  );

  const refreshAll = useCallback(async () => {
    const client = clientRef.current;
    if (!client) return;
    await syncWithClient(client, isAdmin);
    if (window.meddahDesktop?.sidecar) {
      const st = await window.meddahDesktop.sidecar.status();
      setSidecarStatus(st);
    }
  }, [isAdmin, syncWithClient]);

  const refreshSnapshot = useCallback(async () => {
    const client = clientRef.current;
    if (!client) return;
    await refreshSnapshotWithClient(client, sessionStatus?.active_campaign_id ?? "active");
  }, [refreshSnapshotWithClient, sessionStatus?.active_campaign_id]);

  const connectRemote = useCallback(
    async (url: string, authToken: string, mode: LaunchMode = "remote_server") => {
      setBusy(true);
      setErrorMessage(null);
      setConnectionState("connecting");
      try {
        const client = new MeddahApiClient(url, authToken);
        const preferAdmin = !authToken.trim().startsWith("mdh_seat_");
        const synced = await syncWithClient(client, preferAdmin);
        clientRef.current = client;
        setServerUrl(url.trim());
        setToken(authToken.trim());
        setLaunchMode(mode);
        setConnectionState("connected");
        const cacheKey = `${url.trim()}::${synced.sessionStatus.active_campaign_id ?? "default"}`;
        attachSocket(client, cacheKey);
      } catch (err) {
        setConnectionState("error");
        setErrorMessage(err instanceof Error ? err.message : String(err));
        throw err;
      } finally {
        setBusy(false);
      }
    },
    [attachSocket, syncWithClient],
  );

  const startLocalSidecar = useCallback(
    async (options: SidecarStartOptions) => {
      if (!window.meddahDesktop?.sidecar) {
        throw new Error("Local Python sidecar is only available inside the Electron Desktop app.");
      }
      setBusy(true);
      setErrorMessage(null);
      setConnectionState("connecting");
      try {
        const started = await window.meddahDesktop.sidecar.start(options);
        setSidecarStatus(started);
        if (!started.url || !started.adminToken) {
          throw new Error("Sidecar started without a valid URL or admin token.");
        }
        const client = new MeddahApiClient(started.url, started.adminToken);
        const synced = await syncWithClient(client, true);
        clientRef.current = client;
        setServerUrl(started.url);
        setToken(started.adminToken);
        setLaunchMode(options.launchMode);
        setConnectionState("connected");
        const cacheKey = `${started.url}::${synced.sessionStatus.active_campaign_id ?? "default"}`;
        attachSocket(client, cacheKey);
      } catch (err) {
        setConnectionState("error");
        setErrorMessage(err instanceof Error ? err.message : String(err));
        throw err;
      } finally {
        setBusy(false);
      }
    },
    [attachSocket, syncWithClient],
  );

  const stopLocalSidecar = useCallback(async () => {
    explicitDisconnectRef.current = true;
    closeSocket();
    clientRef.current = null;
    if (window.meddahDesktop?.sidecar) {
      const stopped = await window.meddahDesktop.sidecar.stop();
      setSidecarStatus((prev) => ({
        running: false,
        url: null,
        bindHost: null,
        port: null,
        adminToken: null,
        pid: null,
        launchMode: prev?.launchMode ?? null,
        serverMode: prev?.serverMode ?? null,
        aiProvider: prev?.aiProvider ?? null,
        dataDir: prev?.dataDir ?? null,
        logs: stopped.logs,
      }));
    }
    setConnectionState("offline");
    setLaunchMode("offline");
    isAdminRef.current = false;
    setIsAdmin(false);
    setToken("");
    setCampaigns([]);
    setRulesets([]);
    setGpuInfo(null);
    setLastValidation(null);
    setLatestInvite(null);
    setLatestApprovedSeatToken(null);
    setWaitingRequestId(null);
    setRulesetSyncStatus(null);
    setActivePopupHandout(null);
    setSessionStatus(null);
    setLobbyStatus(null);
    setSnapshot(null);
  }, [closeSocket]);

  const joinViaInvite = useCallback(
    async (
      url: string,
      inviteCode: string,
      displayName: string,
      opts?: { rememberDevice?: boolean; deviceToken?: string },
    ) => {
      setBusy(true);
      setErrorMessage(null);
      setConnectionState("connecting");
      try {
        const anonClient = new MeddahApiClient(url);
        const h = await anonClient.health();
        setHealth(h);
        const hs = await anonClient.rpc<{
          handshake: {
            accepted?: boolean;
            status: string;
            waiting_request_id?: string | null;
            reason?: string;
          };
          seat_token?: string;
          device_token?: string | null;
        }>("lobby.handshake", {
          invite_code: inviteCode.trim(),
          display_name: displayName.trim() || "Guest Player",
          client_kind: isElectron ? "desktop" : "web",
          remember_device: Boolean(opts?.rememberDevice),
          ...(opts?.deviceToken ? { device_token: opts.deviceToken } : {}),
        });
        if (opts?.rememberDevice && hs.device_token) {
          const saved: SavedGuestSession = {
            serverUrl: url.trim(),
            deviceToken: hs.device_token,
            displayName: displayName.trim() || "Guest Player",
            inviteCode: inviteCode.trim(),
            savedAtIso: new Date().toISOString(),
          };
          if (typeof window !== "undefined" && window.meddahDesktop?.secrets) {
            try {
              await window.meddahDesktop.secrets.set("guest_device_token", hs.device_token);
              saveStoredJson(STORAGE_KEYS.guestSession, {
                serverUrl: saved.serverUrl,
                displayName: saved.displayName,
                inviteCode: saved.inviteCode,
                savedAtIso: saved.savedAtIso,
                deviceToken: "",
              });
            } catch {
              saveStoredJson(STORAGE_KEYS.guestSession, saved);
            }
          } else {
            saveStoredJson(STORAGE_KEYS.guestSession, saved);
          }
          setSavedGuestSession(saved);
        }
        setServerUrl(url.trim());
        setLaunchMode("invite_guest");
        if (hs.seat_token) {
          const seatClient = new MeddahApiClient(url, hs.seat_token);
          const synced = await syncWithClient(seatClient, false);
          clientRef.current = seatClient;
          setToken(hs.seat_token);
          if (!synced.sessionStatus.active_campaign_id) {
            setSeatRole("player");
          }
          setConnectionState("connected");
          const cacheKey = `${url.trim()}::${synced.sessionStatus.active_campaign_id ?? "default"}`;
          attachSocket(seatClient, cacheKey);
          return;
        }
        if (hs.handshake.accepted === false || hs.handshake.status === "rejected") {
          throw new Error(hs.handshake.reason || "Invite handshake rejected by server.");
        }
        if (hs.handshake.waiting_request_id) {
          setWaitingRequestId(hs.handshake.waiting_request_id);
          setConnectionState("waiting_room");
          return;
        }
        throw new Error(hs.handshake.reason || "Server did not issue a seat token or waiting ID.");
      } catch (err) {
        setConnectionState("error");
        setErrorMessage(err instanceof Error ? err.message : String(err));
        throw err;
      } finally {
        setBusy(false);
      }
    },
    [attachSocket, isElectron, syncWithClient],
  );

  const reconnectSavedGuest = useCallback(async () => {
    if (!savedGuestSession) {
      throw new Error("No saved guest device session found.");
    }
    let resolvedToken = savedGuestSession.deviceToken;
    if (!resolvedToken && typeof window !== "undefined" && window.meddahDesktop?.secrets) {
      try {
        resolvedToken = (await window.meddahDesktop.secrets.get("guest_device_token")) ?? "";
      } catch {
        resolvedToken = "";
      }
    }
    await joinViaInvite(
      savedGuestSession.serverUrl,
      savedGuestSession.inviteCode ?? "",
      savedGuestSession.displayName,
      { rememberDevice: true, deviceToken: resolvedToken },
    );
  }, [joinViaInvite, savedGuestSession]);

  const clearSavedGuest = useCallback(() => {
    saveStoredJson(STORAGE_KEYS.guestSession, null);
    if (typeof window !== "undefined" && window.meddahDesktop?.secrets) {
      void window.meddahDesktop.secrets.delete("guest_device_token").catch(() => undefined);
    }
    setSavedGuestSession(null);
  }, []);

  const dismissPopupHandout = useCallback(() => {
    setActivePopupHandout(null);
  }, []);

  const disconnect = useCallback(() => {
    explicitDisconnectRef.current = true;
    closeSocket();
    clientRef.current = null;
    setConnectionState("offline");
    setLaunchMode("offline");
    isAdminRef.current = false;
    setIsAdmin(false);
    setToken("");
    setCampaigns([]);
    setRulesets([]);
    setGpuInfo(null);
    setLastValidation(null);
    setLatestInvite(null);
    setLatestApprovedSeatToken(null);
    setWaitingRequestId(null);
    setRulesetSyncStatus(null);
    setActivePopupHandout(null);
    setSessionStatus(null);
    setLobbyStatus(null);
    setSnapshot(null);
    setErrorMessage(null);
  }, [closeSocket]);

  // Hydrate OS keychain guest device token when running in Electron.
  useEffect(() => {
    if (typeof window === "undefined" || !window.meddahDesktop?.secrets) return;
    let active = true;
    void window.meddahDesktop.secrets
      .get("guest_device_token")
      .then((secretToken) => {
        if (!active || !secretToken) return;
        setSavedGuestSession((prev) =>
          prev && !prev.deviceToken ? { ...prev, deviceToken: secretToken } : prev,
        );
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  // Poll server while queued in waiting room so Host approval auto-connects the guest.
  useEffect(() => {
    if (connectionState !== "waiting_room" || !waitingRequestId || !serverUrl) return;
    let cancelled = false;
    const poll = async () => {
      try {
        const anonClient = new MeddahApiClient(serverUrl);
        const res = await anonClient.rpc<{
          status: string;
          seat_token?: string;
          device_token?: string | null;
          reason?: string;
        }>("lobby.waiting_status", { request_id: waitingRequestId });
        if (cancelled) return;
        if (res.status === "approved" && res.seat_token) {
          if (res.device_token) {
            const saved: SavedGuestSession = {
              serverUrl: serverUrl.trim(),
              deviceToken: res.device_token,
              displayName: savedGuestSession?.displayName || "Guest Player",
              inviteCode: savedGuestSession?.inviteCode || "",
              savedAtIso: new Date().toISOString(),
            };
            if (typeof window !== "undefined" && window.meddahDesktop?.secrets) {
              try {
                await window.meddahDesktop.secrets.set("guest_device_token", res.device_token);
                saveStoredJson(STORAGE_KEYS.guestSession, { ...saved, deviceToken: "" });
              } catch {
                saveStoredJson(STORAGE_KEYS.guestSession, saved);
              }
            } else {
              saveStoredJson(STORAGE_KEYS.guestSession, saved);
            }
            setSavedGuestSession(saved);
          }
          const seatClient = new MeddahApiClient(serverUrl, res.seat_token);
          const synced = await syncWithClient(seatClient, false);
          if (cancelled) return;
          clientRef.current = seatClient;
          setToken(res.seat_token);
          setWaitingRequestId(null);
          if (!synced.sessionStatus.active_campaign_id) {
            setSeatRole("player");
          }
          setConnectionState("connected");
          const cacheKey = `${serverUrl.trim()}::${synced.sessionStatus.active_campaign_id ?? "default"}`;
          attachSocket(seatClient, cacheKey);
        } else if (res.status === "rejected") {
          setWaitingRequestId(null);
          setConnectionState("error");
          setErrorMessage(res.reason || "Host declined your request to join.");
        }
      } catch {
        // Keep polling on transient network blips while waiting
      }
    };
    const timer = setInterval(() => {
      void poll();
    }, 1500);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [
    attachSocket,
    connectionState,
    savedGuestSession?.displayName,
    savedGuestSession?.inviteCode,
    serverUrl,
    syncWithClient,
    waitingRequestId,
  ]);

  // Same-origin detection when served via `meddah serve --serve-web-client` (skipped in Vitest).
  useEffect(() => {
    const mode = (import.meta as { env?: { MODE?: string } }).env?.MODE;
    if (mode === "test" || typeof window === "undefined") return;
    if (!window.location.protocol.startsWith("http")) return;
    const probe = new MeddahApiClient("");
    void probe
      .health()
      .then((h) => {
        setHealth(h);
        setServerUrl(window.location.origin);
      })
      .catch(() => {
        // Standalone Vite dev/preview without backend health
      });
  }, []);

  const requireClient = (): MeddahApiClient => {
    if (!clientRef.current) {
      throw new Error("Not connected to a Meddah server.");
    }
    return clientRef.current;
  };

  const runAndRefresh = async <T,>(fn: (c: MeddahApiClient) => Promise<T>): Promise<T> => {
    setErrorMessage(null);
    try {
      const client = requireClient();
      const out = await fn(client);
      await syncWithClient(client, isAdminRef.current);
      return out;
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : String(err));
      throw err;
    }
  };

  const sendMudCommand = useCallback(
    async (
      command: string,
      opts?: { channel?: string; language?: string },
    ): Promise<MudTurnResult | null> => {
      const client = clientRef.current;
      if (!client) return null;
      setErrorMessage(null);
      try {
        const res = await client.rpc<MudTurnResult>("mud.command", {
          command,
          ...(opts?.channel ? { channel: opts.channel } : {}),
          ...(opts?.language ? { language: opts.language } : {}),
        });
        await syncWithClient(client, isAdminRef.current);
        return res;
      } catch (err) {
        setErrorMessage(err instanceof Error ? err.message : String(err));
        throw err;
      }
    },
    [syncWithClient],
  );

  const createCampaign = useCallback(
    async (params: {
      campaign_id: string;
      name: string;
      ruleset: string;
      adventure_id?: string;
      description?: string;
    }) => {
      await runAndRefresh((c) => c.rpc("campaign.create", params));
    },
    [isAdmin, syncWithClient],
  );

  const deleteCampaign = useCallback(
    async (campaignId: string) => {
      await runAndRefresh((c) => c.rpc("campaign.delete", { campaign_id: campaignId }));
    },
    [isAdmin, syncWithClient],
  );

  const importCampaign = useCallback(
    async (archivePath: string, campaignId?: string) => {
      await runAndRefresh((c) =>
        c.rpc("campaign.import", {
          archive_path: archivePath,
          ...(campaignId ? { campaign_id: campaignId } : {}),
        }),
      );
    },
    [isAdmin, syncWithClient],
  );

  const exportCampaign = useCallback(async (campaignId: string, outputPath: string) => {
    const client = requireClient();
    const res = await client.rpc<{ archive_path: string }>("campaign.export", {
      campaign_id: campaignId,
      output_path: outputPath,
    });
    return res.archive_path;
  }, []);

  const importRuleset = useCallback(
    async (sourcePath: string) => {
      await runAndRefresh((c) => c.rpc("ruleset.import", { path: sourcePath }));
    },
    [isAdmin, syncWithClient],
  );

  const validateRuleset = useCallback(async (targetPathOrId: string) => {
    const client = requireClient();
    const res = await client.rpc<RulesetValidationResult>("ruleset.validate", {
      path: targetPathOrId,
    });
    setLastValidation(res);
    return res;
  }, []);

  const startSession = useCallback(
    async (campaignId: string) => {
      await runAndRefresh((c) => c.rpc("session.start", { campaign_id: campaignId }));
    },
    [isAdmin, syncWithClient],
  );

  const switchSession = useCallback(
    async (campaignId: string) => {
      await runAndRefresh((c) => c.rpc("session.switch", { campaign_id: campaignId }));
    },
    [isAdmin, syncWithClient],
  );

  const checkpointSession = useCallback(
    async (label = "manual") => {
      await runAndRefresh((c) => c.rpc("session.checkpoint", { label }));
    },
    [isAdmin, syncWithClient],
  );

  const rewindSession = useCallback(
    async (eventSeq: number) => {
      await runAndRefresh((c) => c.rpc("session.rewind", { event_seq: eventSeq }));
    },
    [isAdmin, syncWithClient],
  );

  const backupSession = useCallback(async (campaignId?: string) => {
    const client = requireClient();
    const res = await client.rpc<{ backup_path: string }>(
      "session.backup",
      campaignId ? { campaign_id: campaignId } : {},
    );
    return res.backup_path;
  }, []);

  const endSession = useCallback(async () => {
    await runAndRefresh((c) => c.rpc("session.end"));
  }, [isAdmin, syncWithClient]);

  const configureLobby = useCallback(
    async (params: Record<string, unknown>) => {
      await runAndRefresh((c) => c.rpc("lobby.configure", params));
    },
    [isAdmin, syncWithClient],
  );

  const createInvite = useCallback(
    async (params: Record<string, unknown>) => {
      const client = requireClient();
      const res = await client.rpc<{
        invite: LobbyInvite;
        connection_descriptor: Record<string, unknown>;
      }>("lobby.create_invite", params);
      setLatestInvite(res);
      await syncWithClient(client, isAdminRef.current);
    },
    [syncWithClient],
  );

  const revokeInvite = useCallback(
    async (inviteCode: string) => {
      await runAndRefresh((c) => c.rpc("lobby.revoke_invite", { invite_code: inviteCode }));
    },
    [syncWithClient],
  );

  const approveWaitingRequest = useCallback(
    async (requestId: string) => {
      const client = requireClient();
      const res = await client.rpc<{ seat_token: string }>("lobby.approve_request", {
        request_id: requestId,
      });
      setLatestApprovedSeatToken(res.seat_token);
      await syncWithClient(client, isAdminRef.current);
    },
    [syncWithClient],
  );

  const rejectWaitingRequest = useCallback(
    async (requestId: string, reason = "") => {
      await runAndRefresh((c) =>
        c.rpc("lobby.reject_request", { request_id: requestId, reason }),
      );
    },
    [isAdmin, syncWithClient],
  );

  const kickSeat = useCallback(
    async (seatId: string) => {
      await runAndRefresh((c) => c.rpc("lobby.kick_seat", { seat_id: seatId }));
    },
    [isAdmin, syncWithClient],
  );

  const banSeat = useCallback(
    async (seatId: string) => {
      await runAndRefresh((c) => c.rpc("lobby.ban_seat", { seat_id: seatId }));
    },
    [isAdmin, syncWithClient],
  );

  const rotateAdminToken = useCallback(async () => {
    const client = requireClient();
    const res = await client.rpc<{ admin_token: string }>("admin.rotate_token");
    const nextClient = new MeddahApiClient(client.baseUrl, res.admin_token);
    clientRef.current = nextClient;
    setToken(res.admin_token);
    const synced = await syncWithClient(nextClient, true);
    attachSocket(nextClient, `${client.baseUrl}::${synced.sessionStatus.active_campaign_id ?? "default"}`);
    return res.admin_token;
  }, [attachSocket, syncWithClient]);

  const runGpuCheck = useCallback(async () => {
    const client = requireClient();
    const res = await client.rpc<GpuCheckResult>("system.gpu_check");
    setGpuInfo(res);
  }, []);

  const callDomainAction = useCallback(
    async (
      method:
        | "vtt.action"
        | "sheet.action"
        | "handout.action"
        | "director.action"
        | "studio.action"
        | "safety.action"
        | "module.action"
        | "media.action",
      action: string,
      params: Record<string, unknown> = {},
    ) => {
      const client = requireClient();
      setErrorMessage(null);
      try {
        const out = await client.rpc<Record<string, unknown>>(method, { action, ...params });
        await refreshSnapshotWithClient(client, sessionStatus?.active_campaign_id ?? "active");
        return out;
      } catch (err) {
        setErrorMessage(err instanceof Error ? err.message : String(err));
        throw err;
      }
    },
    [refreshSnapshotWithClient, sessionStatus?.active_campaign_id],
  );

  const callVttAction = useCallback(
    (action: string, params: Record<string, unknown> = {}) =>
      callDomainAction("vtt.action", action, params),
    [callDomainAction],
  );
  const callSheetAction = useCallback(
    (action: string, params: Record<string, unknown> = {}) =>
      callDomainAction("sheet.action", action, params),
    [callDomainAction],
  );
  const callHandoutAction = useCallback(
    (action: string, params: Record<string, unknown> = {}) =>
      callDomainAction("handout.action", action, params),
    [callDomainAction],
  );
  const callDirectorAction = useCallback(
    (action: string, params: Record<string, unknown> = {}) =>
      callDomainAction("director.action", action, params),
    [callDomainAction],
  );
  const callStudioAction = useCallback(
    (action: string, params: Record<string, unknown> = {}) =>
      callDomainAction("studio.action", action, params),
    [callDomainAction],
  );
  const callSafetyAction = useCallback(
    (action: string, params: Record<string, unknown> = {}) =>
      callDomainAction("safety.action", action, params),
    [callDomainAction],
  );
  const callModuleAction = useCallback(
    (action: string, params: Record<string, unknown> = {}) =>
      callDomainAction("module.action", action, params),
    [callDomainAction],
  );

  const callRpc = useCallback(
    async <T = Record<string, unknown>,>(method: string, params: Record<string, unknown> = {}) => {
      const client = requireClient();
      setErrorMessage(null);
      let out: T;
      try {
        out = await client.rpc<T>(method, params);
      } catch (err) {
        setErrorMessage(err instanceof Error ? err.message : String(err));
        throw err;
      }
      if (
        method === "ruleset.save" ||
        method === "ruleset.wizard" ||
        method === "ruleset.workbench_commit" ||
        method === "ruleset.import"
      ) {
        try {
          const rsets = await client.rpc<RulesetSummary[]>("ruleset.list");
          setRulesets(rsets);
        } catch {
          // ignore if non-admin or offline
        }
      }
      return out;
    },
    [],
  );

  return (
    <MeddahSessionContext.Provider
      value={{
        connectionState,
        launchMode,
        serverUrl,
        token,
        isElectron,
        hasSidecarBridge,
        isAdmin,
        seatRole,
        wsConnected,
        health,
        sidecarStatus,
        campaigns,
        rulesets,
        sessionStatus,
        lobbyStatus,
        snapshot,
        gpuInfo,
        lastValidation,
        latestInvite,
        latestApprovedSeatToken,
        waitingRequestId,
        prefillInviteCode,
        activePopupHandout,
        savedGuestSession,
        rulesetSyncStatus,
        errorMessage,
        busy,
        startLocalSidecar,
        stopLocalSidecar,
        connectRemote,
        joinViaInvite,
        reconnectSavedGuest,
        clearSavedGuest,
        dismissPopupHandout,
        disconnect,
        refreshAll,
        refreshSnapshot,
        sendMudCommand,
        createCampaign,
        deleteCampaign,
        importCampaign,
        exportCampaign,
        importRuleset,
        validateRuleset,
        startSession,
        switchSession,
        checkpointSession,
        rewindSession,
        backupSession,
        endSession,
        configureLobby,
        createInvite,
        revokeInvite,
        approveWaitingRequest,
        rejectWaitingRequest,
        kickSeat,
        banSeat,
        rotateAdminToken,
        runGpuCheck,
        callVttAction,
        callSheetAction,
        callHandoutAction,
        callDirectorAction,
        callStudioAction,
        callSafetyAction,
        callModuleAction,
        callRpc,
        clearError: () => setErrorMessage(null),
      }}
    >
      {children}
    </MeddahSessionContext.Provider>
  );
}

export function useMeddahSession(): MeddahSessionContextValue {
  const ctx = useContext(MeddahSessionContext);
  if (!ctx) {
    throw new Error("useMeddahSession must be used inside <MeddahSessionProvider>");
  }
  return ctx;
}
