import { useEffect, useId, useState } from "react";
import { useAccessibility } from "../../accessibility/AccessibilityContext.tsx";
import { AccessibleTabs } from "../../components/AccessibleTabs.tsx";
import { useMeddahSession } from "../../services/MeddahSessionContext.tsx";
import type { AdventureSummary, SeatRoleId, ServerMode } from "../../services/types.ts";
import { AdventureModuleStudio } from "../studios/AdventureModuleStudio.tsx";

const HUB_TABS = [
  { id: "launch_connect", label: "Launch & Connect" },
  { id: "campaigns_sessions", label: "Campaigns & Sessions" },
  { id: "rulesets_library", label: "Rulesets Library" },
  { id: "adventure_studio", label: "Adventure Module Studio" },
  { id: "lobby_admin", label: "Multiplayer Lobby & Admin" },
] as const;

export function LibraryAndServerHub() {
  const session = useMeddahSession();
  const { announce } = useAccessibility();

  const [subTab, setSubTab] = useState<string>("launch_connect");
  const [statusMessage, setStatusMessage] = useState<string>("");

  // Launch & Connect state
  const [sidecarMode, setSidecarMode] = useState<"solo" | "host_multiplayer">("solo");
  const [dataDir, setDataDir] = useState("./data");
  const [bindHost, setBindHost] = useState("127.0.0.1");
  const [port, setPort] = useState("8765");
  const [serverMode, setServerMode] = useState<ServerMode>("table");
  const [aiProvider, setAiProvider] = useState("none");

  const [remoteUrl, setRemoteUrl] = useState(
    () => session.serverUrl || "http://127.0.0.1:8765",
  );
  const [remoteUrlEdited, setRemoteUrlEdited] = useState(false);
  const [remoteToken, setRemoteToken] = useState("");
  const [rememberTokenInKeychain, setRememberTokenInKeychain] = useState(false);

  useEffect(() => {
    if (!remoteUrlEdited && session.serverUrl) {
      setRemoteUrl(session.serverUrl);
    }
  }, [remoteUrlEdited, session.serverUrl]);

  useEffect(() => {
    if (typeof window === "undefined" || !window.meddahDesktop?.secrets) return;
    let active = true;
    void window.meddahDesktop.secrets
      .get("remote_auth_token")
      .then((saved) => {
        if (active && saved) {
          setRemoteToken((prev) => prev || saved);
          setRememberTokenInKeychain(true);
        }
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);
  const [inviteCode, setInviteCode] = useState(session.prefillInviteCode || "");
  const [guestName, setGuestName] = useState("Guest Player");
  const [rememberDevice, setRememberDevice] = useState(true);

  // Campaigns & Sessions state
  const [newCampaignId, setNewCampaignId] = useState("");
  const [newCampaignName, setNewCampaignName] = useState("");
  const [newCampaignRuleset, setNewCampaignRuleset] = useState("");
  const [newCampaignAdventure, setNewCampaignAdventure] = useState("");
  const [availableAdventures, setAvailableAdventures] = useState<AdventureSummary[]>([]);
  const [newCampaignDesc, setNewCampaignDesc] = useState("");
  const [importArchivePath, setImportArchivePath] = useState("");
  const [exportCampaignId, setExportCampaignId] = useState("");
  const [exportArchivePath, setExportArchivePath] = useState("");
  const [checkpointLabel, setCheckpointLabel] = useState("manual");
  const [rewindSeq, setRewindSeq] = useState("0");

  // Ruleset import state
  const [importRulesetPath, setImportRulesetPath] = useState("");

  // Lobby & Admin state
  const [lobbyTier, setLobbyTier] = useState(
    session.lobbyStatus?.connection.tier || "lan_direct",
  );
  const [publicUrl, setPublicUrl] = useState(session.lobbyStatus?.connection.public_url || "");
  const [requireWaitingRoom, setRequireWaitingRoom] = useState(
    session.lobbyStatus?.connection.require_waiting_room ?? true,
  );
  const [spectatorDelay, setSpectatorDelay] = useState(
    String(session.lobbyStatus?.connection.spectator_delay_seconds ?? 0),
  );
  const [pvpCovertPolicy, setPvpCovertPolicy] = useState(
    session.lobbyStatus?.policy.pvp_covert_policy || "disabled",
  );
  useEffect(() => {
    const lobby = session.lobbyStatus;
    if (!lobby) return;
    setLobbyTier(lobby.connection.tier || "lan_direct");
    setPublicUrl(lobby.connection.public_url || "");
    setRequireWaitingRoom(Boolean(lobby.connection.require_waiting_room));
    setSpectatorDelay(String(lobby.connection.spectator_delay_seconds ?? 0));
    setPvpCovertPolicy(lobby.policy.pvp_covert_policy || "disabled");
  }, [session.lobbyStatus]);
  const [inviteRole, setInviteRole] = useState<SeatRoleId>("player");
  const [inviteMaxUses, setInviteMaxUses] = useState("1");
  const [rotatedToken, setRotatedToken] = useState<string | null>(null);

  // Unique IDs for WCAG 2.2 AA form labeling
  const sidecarModeId = useId();
  const dataDirId = useId();
  const bindHostId = useId();
  const portId = useId();
  const serverModeId = useId();
  const aiProviderId = useId();
  const remoteUrlId = useId();
  const remoteTokenId = useId();
  const inviteCodeId = useId();
  const guestNameId = useId();
  const rememberDeviceId = useId();

  const campIdInputId = useId();
  const campNameInputId = useId();
  const campRulesetSelectId = useId();
  const campAdventureSelectId = useId();
  const campDescInputId = useId();
  const importCampPathId = useId();
  const exportCampId = useId();
  const exportCampPathId = useId();
  const checkpointLabelId = useId();
  const rewindSeqId = useId();

  const rulesetPathId = useId();

  const lobbyTierId = useId();
  const publicUrlId = useId();
  const waitingRoomCheckId = useId();
  const spectatorDelayId = useId();
  const covertPolicyId = useId();
  const inviteRoleId = useId();
  const inviteMaxUsesId = useId();

  const selectedRuleset =
    newCampaignRuleset ||
    (session.rulesets.length > 0 ? session.rulesets[0].package_id : "");

  useEffect(() => {
    if (!session.callRpc || session.connectionState !== "connected") return;
    let active = true;
    void session
      .callRpc<AdventureSummary[]>("adventure.list", {
        ruleset_id: selectedRuleset || undefined,
      })
      .then((res) => {
        if (active && Array.isArray(res)) setAvailableAdventures(res);
      })
      .catch(() => {
        if (active) setAvailableAdventures([]);
      });
    return () => {
      active = false;
    };
  }, [session.callRpc, session.connectionState, selectedRuleset, subTab]);

  function notify(msg: string) {
    setStatusMessage(msg);
    announce(msg);
  }

  async function handleStartSidecar(mode: "solo" | "host_multiplayer") {
    const resolvedHost =
      mode === "host_multiplayer" && bindHost === "127.0.0.1"
        ? "0.0.0.0"
        : mode === "solo" && bindHost === "0.0.0.0"
          ? "127.0.0.1"
          : bindHost;
    setSidecarMode(mode);
    if (resolvedHost !== bindHost) setBindHost(resolvedHost);
    try {
      await session.startLocalSidecar({
        launchMode: mode,
        dataDir,
        host: resolvedHost,
        port: Number(port) || 8765,
        serverMode,
        aiProvider,
      });
      notify(
        mode === "solo"
          ? "Started local Solo sidecar and connected."
          : "Started local Multiplayer Host sidecar and connected.",
      );
    } catch (err) {
      notify(err instanceof Error ? err.message : String(err));
    }
  }

  return (
    <section className="hub-workspace" aria-label="Library and Server Hub">
      <div className="hub-status-banner" role="status" aria-live="polite">
        <span className="status-pill">
          <span>Connection: {session.connectionState}</span>
        </span>
        <span className="status-pill">
          <span>Mode: {session.launchMode}</span>
        </span>
        {session.sessionStatus?.active_campaign_id && (
          <span className="status-pill">
            <span>Active Campaign: {session.sessionStatus.active_campaign_id}</span>
          </span>
        )}
        {session.errorMessage && (
          <span className="hub-error-text" role="alert">
            {session.errorMessage}
          </span>
        )}
        {statusMessage && <span className="hub-status-note">{statusMessage}</span>}
      </div>

      <AccessibleTabs
        label="Library and Server Management"
        tabs={HUB_TABS}
        activeTabId={subTab}
        onSelectTab={setSubTab}
        renderPanel={(tabId) => {
          if (tabId === "launch_connect") {
            return (
              <div className="hub-grid">
                <section className="panel hub-card" aria-label="Local Sidecar Launcher">
                  <h3>Local Python Sidecar (Desktop)</h3>
                  {session.hasSidecarBridge ? (
                    <div className="a11y-field-grid">
                      <div className="field-group">
                        <label htmlFor={sidecarModeId}>Sidecar Profile</label>
                        <select
                          id={sidecarModeId}
                          value={sidecarMode}
                          onChange={(e) => {
                            const next = e.target.value as "solo" | "host_multiplayer";
                            setSidecarMode(next);
                            setBindHost(next === "host_multiplayer" ? "0.0.0.0" : "127.0.0.1");
                          }}
                        >
                          <option value="solo">Solo Mode (127.0.0.1 loopback)</option>
                          <option value="host_multiplayer">Host Multiplayer (0.0.0.0 / LAN)</option>
                        </select>
                      </div>

                      <div className="field-group">
                        <label htmlFor={dataDirId}>Library Data Directory</label>
                        <div className="hub-inline-row">
                          <input
                            id={dataDirId}
                            type="text"
                            value={dataDir}
                            onChange={(e) => setDataDir(e.target.value)}
                          />
                          {window.meddahDesktop?.pickDirectory && (
                            <button
                              type="button"
                              className="btn btn-secondary"
                              onClick={async () => {
                                const picked = await window.meddahDesktop?.pickDirectory?.();
                                if (picked) setDataDir(picked);
                              }}
                            >
                              Browse
                            </button>
                          )}
                        </div>
                      </div>

                      <div className="hub-two-col">
                        <div className="field-group">
                          <label htmlFor={bindHostId}>Bind Host</label>
                          <input
                            id={bindHostId}
                            type="text"
                            value={bindHost}
                            onChange={(e) => setBindHost(e.target.value)}
                          />
                        </div>
                        <div className="field-group">
                          <label htmlFor={portId}>Port</label>
                          <input
                            id={portId}
                            type="number"
                            value={port}
                            onChange={(e) => setPort(e.target.value)}
                          />
                        </div>
                      </div>

                      <div className="hub-two-col">
                        <div className="field-group">
                          <label htmlFor={serverModeId}>Server Topology</label>
                          <select
                            id={serverModeId}
                            value={serverMode}
                            onChange={(e) => setServerMode(e.target.value as ServerMode)}
                          >
                            <option value="table">Table Mode</option>
                            <option value="guild-server">Guild Server</option>
                          </select>
                        </div>
                        <div className="field-group">
                          <label htmlFor={aiProviderId}>AI Provider</label>
                          <select
                            id={aiProviderId}
                            value={aiProvider}
                            onChange={(e) => setAiProvider(e.target.value)}
                          >
                            <option value="none">None (Zero-AI Deterministic)</option>
                            <option value="ollama">Local Ollama</option>
                            <option value="openai">OpenAI</option>
                            <option value="anthropic">Anthropic</option>
                            <option value="gemini">Gemini</option>
                          </select>
                        </div>
                      </div>

                      <div className="hub-actions-row">
                        <button
                          type="button"
                          className="btn btn-primary"
                          onClick={() => void handleStartSidecar("solo")}
                        >
                          Launch Solo Mode
                        </button>
                        <button
                          type="button"
                          className="btn btn-primary"
                          onClick={() => void handleStartSidecar("host_multiplayer")}
                        >
                          Launch Host Multiplayer
                        </button>
                        {session.sidecarStatus?.running && (
                          <button
                            type="button"
                            className="btn btn-secondary"
                            onClick={() =>
                              void session.stopLocalSidecar().then(() => notify("Sidecar stopped."))
                            }
                          >
                            Stop Sidecar
                          </button>
                        )}
                      </div>

                      {session.sidecarStatus && (
                        <div className="hub-log-box" aria-label="Sidecar Process Status">
                          <p>
                            PID: {session.sidecarStatus.pid ?? "stopped"} · URL:{" "}
                            {session.sidecarStatus.url ?? "inactive"}
                          </p>
                          {session.sidecarStatus.logs.length > 0 && (
                            <pre className="theme-export-preview">
                              <code>{session.sidecarStatus.logs.slice(-6).join("\n")}</code>
                            </pre>
                          )}
                        </div>
                      )}
                    </div>
                  ) : (
                    <p>
                      Local Python sidecar process controls are available in the Electron Desktop
                      shell. In browser mode, connect directly to any running Meddah server below.
                    </p>
                  )}
                </section>

                <section className="panel hub-card" aria-label="Remote Server & Invite Connection">
                  <h3>Connect to Remote Host or Join Table</h3>
                  <div className="a11y-field-grid">
                    <div className="field-group">
                      <label htmlFor={remoteUrlId}>Server URL</label>
                      <input
                        id={remoteUrlId}
                        type="url"
                        value={remoteUrl}
                        onChange={(e) => {
                          setRemoteUrlEdited(true);
                          setRemoteUrl(e.target.value);
                        }}
                        placeholder="http://127.0.0.1:8765"
                      />
                    </div>
                    <div className="field-group">
                      <label htmlFor={remoteTokenId}>Admin or Seat Bearer Token</label>
                      <input
                        id={remoteTokenId}
                        type="password"
                        value={remoteToken}
                        onChange={(e) => setRemoteToken(e.target.value)}
                        placeholder="mdh_adm_... or mdh_seat_..."
                      />
                    </div>
                    {typeof window !== "undefined" && Boolean(window.meddahDesktop?.secrets) && (
                      <div className="field-check">
                        <input
                          id={`${remoteTokenId}-keychain`}
                          type="checkbox"
                          checked={rememberTokenInKeychain}
                          onChange={(e) => {
                            const checked = e.target.checked;
                            setRememberTokenInKeychain(checked);
                            if (!checked && window.meddahDesktop?.secrets) {
                              void window.meddahDesktop.secrets
                                .delete("remote_auth_token")
                                .catch(() => undefined);
                            }
                          }}
                        />
                        <label htmlFor={`${remoteTokenId}-keychain`}>
                          Remember token in OS keychain (safeStorage)
                        </label>
                      </div>
                    )}
                    <div className="hub-actions-row">
                      <button
                        type="button"
                        className="btn btn-primary"
                        onClick={() =>
                          void session
                            .connectRemote(remoteUrl, remoteToken, "remote_server")
                            .then(async () => {
                              if (
                                rememberTokenInKeychain &&
                                remoteToken.trim() &&
                                window.meddahDesktop?.secrets
                              ) {
                                try {
                                  await window.meddahDesktop.secrets.set(
                                    "remote_auth_token",
                                    remoteToken.trim(),
                                  );
                                } catch {
                                  // OS keychain unavailable
                                }
                              }
                              notify("Connected to remote server.");
                            })
                            .catch((err) => notify(String(err)))
                        }
                      >
                        Connect with Token
                      </button>
                      {session.connectionState === "connected" && (
                        <>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            onClick={() => void session.refreshAll()}
                          >
                            Refresh State
                          </button>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            onClick={() => {
                              session.disconnect();
                              notify("Disconnected from server.");
                            }}
                          >
                            Disconnect
                          </button>
                        </>
                      )}
                    </div>

                    <hr />

                    <div className="hub-two-col">
                      <div className="field-group">
                        <label htmlFor={inviteCodeId}>Invite Code (RPG-XXXX-YYYY)</label>
                        <input
                          id={inviteCodeId}
                          type="text"
                          value={inviteCode}
                          onChange={(e) => setInviteCode(e.target.value)}
                          placeholder="RPG-XXXX-YYYY"
                        />
                      </div>
                      <div className="field-group">
                        <label htmlFor={guestNameId}>Player Display Name</label>
                        <input
                          id={guestNameId}
                          type="text"
                          value={guestName}
                          onChange={(e) => setGuestName(e.target.value)}
                        />
                      </div>
                    </div>
                    <div className="field-check">
                      <input
                        id={rememberDeviceId}
                        type="checkbox"
                        checked={rememberDevice}
                        onChange={(e) => setRememberDevice(e.target.checked)}
                      />
                      <label htmlFor={rememberDeviceId}>
                        Remember this device for fast reconnect
                      </label>
                    </div>
                    <div className="hub-actions-row">
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() =>
                          void session
                            .joinViaInvite(remoteUrl, inviteCode, guestName, { rememberDevice })
                            .then(() => notify("Submitted lobby invite handshake."))
                            .catch((err) => notify(String(err)))
                        }
                      >
                        Join via Invite Code
                      </button>
                      {session.savedGuestSession && (
                        <>
                          <button
                            type="button"
                            className="btn btn-primary"
                            onClick={() =>
                              void session
                                .reconnectSavedGuest()
                                .then(() => notify("Reconnected saved guest device."))
                                .catch((err) => notify(String(err)))
                            }
                          >
                            Reconnect Saved Guest Device
                          </button>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            onClick={() => {
                              session.clearSavedGuest();
                              notify("Forgot saved guest device.");
                            }}
                          >
                            Forget Device
                          </button>
                        </>
                      )}
                    </div>
                    {session.connectionState === "waiting_room" && (
                      <p role="status">
                        In Waiting Room — Request ID: <code>{session.waitingRequestId}</code>.
                        Await Host approval.
                      </p>
                    )}

                    {session.gpuInfo && (
                      <div className="hub-meta-box" aria-label="Server Hardware Tier">
                        <strong>Hardware Allocation:</strong>{" "}
                        {session.gpuInfo.allocation_plan.hardware_tier} · Image:{" "}
                        {session.gpuInfo.allocation_plan.default_image_backend} · TTS:{" "}
                        {session.gpuInfo.allocation_plan.default_tts_backend}
                      </div>
                    )}
                  </div>
                </section>
              </div>
            );
          }

          if (tabId === "campaigns_sessions") {
            return (
              <div className="hub-grid">
                <section className="panel hub-card" aria-label="Campaign Library List">
                  <h3>Library Campaigns ({session.campaigns.length})</h3>
                  {session.campaigns.length === 0 ? (
                    <p>No campaigns returned yet. Connect to a server or create a campaign.</p>
                  ) : (
                    <ul className="drawer-list" aria-label="Available Campaigns">
                      {session.campaigns.map((camp) => (
                        <li key={camp.campaign_id} className="panel">
                          <div className="hub-inline-row">
                            <div>
                              <strong>{camp.name}</strong> (<code>{camp.campaign_id}</code>)
                              <div>
                                Ruleset: <code>{camp.ruleset_id || camp.ruleset}</code>
                              </div>
                            </div>
                            <div className="hub-actions-row">
                              <button
                                type="button"
                                className="btn btn-primary"
                                onClick={() =>
                                  void (session.sessionStatus?.active_campaign_id
                                    ? session.switchSession(camp.campaign_id)
                                    : session.startSession(camp.campaign_id)
                                  )
                                    .then(() => notify(`Loaded campaign ${camp.campaign_id}.`))
                                    .catch((err) => notify(String(err)))
                                }
                              >
                                {session.sessionStatus?.active_campaign_id === camp.campaign_id
                                  ? "Reload Session"
                                  : "Start Session"}
                              </button>
                              <button
                                type="button"
                                className="btn btn-secondary"
                                onClick={() =>
                                  void session
                                    .deleteCampaign(camp.campaign_id)
                                    .then(() => notify(`Deleted campaign ${camp.campaign_id}.`))
                                    .catch((err) => notify(String(err)))
                                }
                              >
                                Delete
                              </button>
                            </div>
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}

                  <div className="a11y-field-grid">
                    <h4>Active Session Lifecycle</h4>
                    <div className="hub-two-col">
                      <div className="field-group">
                        <label htmlFor={checkpointLabelId}>Checkpoint Label</label>
                        <input
                          id={checkpointLabelId}
                          type="text"
                          value={checkpointLabel}
                          onChange={(e) => setCheckpointLabel(e.target.value)}
                        />
                      </div>
                      <div className="field-group">
                        <label htmlFor={rewindSeqId}>Rewind Event Seq</label>
                        <input
                          id={rewindSeqId}
                          type="number"
                          value={rewindSeq}
                          onChange={(e) => setRewindSeq(e.target.value)}
                        />
                      </div>
                    </div>
                    <div className="hub-actions-row">
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() =>
                          void session
                            .checkpointSession(checkpointLabel)
                            .then(() => notify(`Created checkpoint '${checkpointLabel}'.`))
                        }
                      >
                        Checkpoint
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() =>
                          void session
                            .rewindSession(Number(rewindSeq) || 0)
                            .then(() => notify(`Rewound session to seq ${rewindSeq}.`))
                        }
                      >
                        Rewind
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() =>
                          void session
                            .backupSession()
                            .then((path) => notify(`Backup saved to ${path}.`))
                        }
                      >
                        Backup
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() =>
                          void session.endSession().then(() => notify("Ended active session."))
                        }
                      >
                        End Session
                      </button>
                    </div>
                  </div>
                </section>

                <section className="panel hub-card" aria-label="Create or Import Campaign">
                  <h3>Create Campaign</h3>
                  <form
                    className="a11y-field-grid"
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (!newCampaignId.trim() || !selectedRuleset) return;
                      void session
                        .createCampaign({
                          campaign_id: newCampaignId.trim(),
                          name: newCampaignName.trim() || newCampaignId.trim(),
                          ruleset: selectedRuleset,
                          adventure_id: newCampaignAdventure || undefined,
                          description: newCampaignDesc.trim(),
                        })
                        .then(() => {
                          notify(`Created campaign ${newCampaignId.trim()}.`);
                          setNewCampaignId("");
                          setNewCampaignName("");
                          setNewCampaignDesc("");
                        })
                        .catch((err) => notify(String(err)));
                    }}
                  >
                    <div className="field-group">
                      <label htmlFor={campIdInputId}>Campaign ID</label>
                      <input
                        id={campIdInputId}
                        type="text"
                        value={newCampaignId}
                        onChange={(e) => setNewCampaignId(e.target.value)}
                        placeholder="my_chronicle"
                      />
                    </div>
                    <div className="field-group">
                      <label htmlFor={campNameInputId}>Campaign Title</label>
                      <input
                        id={campNameInputId}
                        type="text"
                        value={newCampaignName}
                        onChange={(e) => setNewCampaignName(e.target.value)}
                        placeholder="My Campaign Title"
                      />
                    </div>
                    <div className="field-group">
                      <label htmlFor={campRulesetSelectId}>Ruleset Package</label>
                      <select
                        id={campRulesetSelectId}
                        value={selectedRuleset}
                        onChange={(e) => {
                          setNewCampaignRuleset(e.target.value);
                          setNewCampaignAdventure("");
                        }}
                      >
                        {session.rulesets.map((rs) => (
                          <option key={rs.package_id} value={rs.package_id}>
                            {rs.name} ({rs.package_id})
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="field-group">
                      <label htmlFor={campAdventureSelectId}>Adventure Module</label>
                      <select
                        id={campAdventureSelectId}
                        value={newCampaignAdventure}
                        onChange={(e) => setNewCampaignAdventure(e.target.value)}
                      >
                        <option value="">Default for Ruleset</option>
                        <option value="sandbox">Neutral Sandbox</option>
                        {availableAdventures.map((adv) => (
                          <option key={`${adv.source}:${adv.module_id}`} value={adv.module_id}>
                            [{adv.source === "user" ? "User" : "Showcase"}] {adv.title}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="field-group">
                      <label htmlFor={campDescInputId}>Description</label>
                      <input
                        id={campDescInputId}
                        type="text"
                        value={newCampaignDesc}
                        onChange={(e) => setNewCampaignDesc(e.target.value)}
                      />
                    </div>
                    <button type="submit" className="btn btn-primary">
                      Create Campaign
                    </button>
                  </form>

                  <hr />
                  <h4>Import / Export Archive (.rpgcampaign)</h4>
                  <div className="a11y-field-grid">
                    <div className="field-group">
                      <label htmlFor={importCampPathId}>Import Archive Path</label>
                      <div className="hub-inline-row">
                        <input
                          id={importCampPathId}
                          type="text"
                          value={importArchivePath}
                          onChange={(e) => setImportArchivePath(e.target.value)}
                          placeholder="/path/to/campaign.rpgcampaign"
                        />
                        {window.meddahDesktop?.pickFile && (
                          <button
                            type="button"
                            className="btn btn-secondary"
                            onClick={async () => {
                              const f = await window.meddahDesktop?.pickFile?.([
                                { name: "Campaign Archives", extensions: ["rpgcampaign", "zip"] },
                              ]);
                              if (f) setImportArchivePath(f);
                            }}
                          >
                            Pick File
                          </button>
                        )}
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() =>
                        void session
                          .importCampaign(importArchivePath)
                          .then(() => notify("Imported campaign archive."))
                      }
                    >
                      Import Archive
                    </button>

                    <div className="hub-two-col">
                      <div className="field-group">
                        <label htmlFor={exportCampId}>Campaign to Export</label>
                        <input
                          id={exportCampId}
                          type="text"
                          value={exportCampaignId}
                          onChange={(e) => setExportCampaignId(e.target.value)}
                          placeholder="campaign_id"
                        />
                      </div>
                      <div className="field-group">
                        <label htmlFor={exportCampPathId}>Export Output Path</label>
                        <input
                          id={exportCampPathId}
                          type="text"
                          value={exportArchivePath}
                          onChange={(e) => setExportArchivePath(e.target.value)}
                          placeholder="/tmp/export.rpgcampaign"
                        />
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() =>
                        void session
                          .exportCampaign(exportCampaignId, exportArchivePath)
                          .then((p) => notify(`Exported archive to ${p}.`))
                      }
                    >
                      Export Campaign Archive
                    </button>
                  </div>
                </section>
              </div>
            );
          }

          if (tabId === "rulesets_library") {
            return (
              <div className="hub-grid">
                <section className="panel hub-card" aria-label="Installed Rulesets">
                  <h3>Installed Rulesets ({session.rulesets.length})</h3>
                  {session.rulesets.length === 0 ? (
                    <p>No rulesets loaded yet. Connect to a server or import a ruleset file.</p>
                  ) : (
                    <ul className="drawer-list" aria-label="Available Rulesets">
                      {session.rulesets.map((rs) => (
                        <li key={rs.package_id} className="panel">
                          <div className="hub-inline-row">
                            <div>
                              <strong>{rs.name}</strong> (<code>{rs.package_id}</code> · v
                              {rs.version})
                              <div>
                                Hash: <code>{rs.ruleset_hash.slice(0, 12)}</code>
                              </div>
                            </div>
                            <button
                              type="button"
                              className="btn btn-secondary"
                              onClick={() =>
                                void session
                                  .validateRuleset(rs.package_id)
                                  .then((res) =>
                                    notify(
                                      `Validated ${res.package_id}: valid=${String(res.valid)}`,
                                    ),
                                  )
                              }
                            >
                              Validate
                            </button>
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>

                <section className="panel hub-card" aria-label="Import & Validate Ruleset">
                  <h3>Import Ruleset (.rpgrules / .json / .yaml)</h3>
                  <div className="a11y-field-grid">
                    <div className="field-group">
                      <label htmlFor={rulesetPathId}>Ruleset Source File Path</label>
                      <div className="hub-inline-row">
                        <input
                          id={rulesetPathId}
                          type="text"
                          value={importRulesetPath}
                          onChange={(e) => setImportRulesetPath(e.target.value)}
                          placeholder="/path/to/ruleset.json"
                        />
                        {window.meddahDesktop?.pickFile && (
                          <button
                            type="button"
                            className="btn btn-secondary"
                            onClick={async () => {
                              const f = await window.meddahDesktop?.pickFile?.([
                                { name: "Rulesets", extensions: ["rpgrules", "json", "yaml", "yml"] },
                              ]);
                              if (f) setImportRulesetPath(f);
                            }}
                          >
                            Browse
                          </button>
                        )}
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() =>
                        void session
                          .importRuleset(importRulesetPath)
                          .then(() => notify("Imported ruleset into library."))
                      }
                    >
                      Import Ruleset
                    </button>

                    {session.lastValidation && (
                      <div className="panel" aria-label="Ruleset Validation Report">
                        <strong>
                          Validation: {session.lastValidation.package_id} (
                          {session.lastValidation.valid ? "PASS" : "ISSUES"})
                        </strong>
                        <p>
                          Graph errors: {session.lastValidation.graph_errors.length} · Lint
                          diagnostics: {session.lastValidation.lint_diagnostics.length}
                        </p>
                      </div>
                    )}
                  </div>
                </section>
              </div>
            );
          }

          if (tabId === "adventure_studio") {
            return (
              <AdventureModuleStudio
                availableRulesets={session.rulesets}
                activeSessionMode={false}
                onLibraryRpc={session.callRpc}
                onLaunchAdventure={async (moduleId, rulesetId, title) => {
                  const cid = `camp_${moduleId.slice(0, 24)}_${Date.now().toString(36).slice(-4)}`;
                  await session.createCampaign({
                    campaign_id: cid,
                    name: title || moduleId,
                    ruleset: rulesetId,
                    adventure_id: moduleId,
                  });
                  await session.startSession(cid);
                  notify(`Launched campaign '${cid}' with adventure '${moduleId}'.`);
                }}
              />
            );
          }

          return (
            <div className="hub-grid">
              <section className="panel hub-card" aria-label="Lobby Configuration & Invites">
                <h3>Multiplayer Lobby &amp; Connection Tier</h3>
                <div className="a11y-field-grid">
                  <div className="field-group">
                    <label htmlFor={lobbyTierId}>Connection Tier</label>
                    <select
                      id={lobbyTierId}
                      value={lobbyTier}
                      onChange={(e) => setLobbyTier(e.target.value)}
                    >
                      <option value="lan_direct">Local LAN</option>
                      <option value="one_click_tunnel">One-Click Tunnel</option>
                      <option value="vpn">Private VPN Mesh</option>
                    </select>
                  </div>
                  <div className="field-group">
                    <label htmlFor={publicUrlId}>Public Join Base URL</label>
                    <input
                      id={publicUrlId}
                      type="url"
                      value={publicUrl}
                      onChange={(e) => setPublicUrl(e.target.value)}
                      placeholder="https://table.example.org"
                    />
                  </div>
                  <div className="field-check">
                    <input
                      id={waitingRoomCheckId}
                      type="checkbox"
                      checked={requireWaitingRoom}
                      onChange={(e) => setRequireWaitingRoom(e.target.checked)}
                    />
                    <label htmlFor={waitingRoomCheckId}>Require Waiting Room Approval</label>
                  </div>
                  <div className="hub-two-col">
                    <div className="field-group">
                      <label htmlFor={spectatorDelayId}>Spectator Delay (seconds)</label>
                      <input
                        id={spectatorDelayId}
                        type="number"
                        value={spectatorDelay}
                        onChange={(e) => setSpectatorDelay(e.target.value)}
                      />
                    </div>
                    <div className="field-group">
                      <label htmlFor={covertPolicyId}>PvP Covert Policy</label>
                      <select
                        id={covertPolicyId}
                        value={pvpCovertPolicy}
                        onChange={(e) => setPvpCovertPolicy(e.target.value)}
                      >
                        <option value="disabled">Disabled</option>
                        <option value="npc_only">NPC Only</option>
                        <option value="pvp_opt_in">PvP Opt-In</option>
                        <option value="pvp_full">PvP Full</option>
                      </select>
                    </div>
                  </div>
                  <div className="vtt-badge-row">
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() =>
                        void session
                          .configureLobby({
                            tier: lobbyTier,
                            public_url: publicUrl || undefined,
                            require_waiting_room: requireWaitingRoom,
                            spectator_delay_seconds: Number(spectatorDelay) || 0,
                            pvp_covert_policy: pvpCovertPolicy,
                          })
                          .then(() => notify("Updated Phase 5A lobby configuration."))
                      }
                    >
                      Save Lobby Settings
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() =>
                        void session
                          .callRpc<{ tunnel: { public_url?: string | null; error?: string | null } }>(
                            "lobby.start_tunnel",
                            {
                              tunnel_provider: "cloudflare_tunnel",
                              public_url: publicUrl || undefined,
                            },
                          )
                          .then(async (res) => {
                            if (res.tunnel?.public_url) {
                              setPublicUrl(res.tunnel.public_url);
                            }
                            await session.refreshAll();
                            notify(
                              res.tunnel?.public_url
                                ? `Tunnel active at ${res.tunnel.public_url}`
                                : res.tunnel?.error || "Tunnel start requested.",
                            );
                          })
                      }
                    >
                      Start 1-Click Tunnel
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() =>
                        void session
                          .callRpc("lobby.stop_tunnel", {})
                          .then(async () => {
                            await session.refreshAll();
                            notify("Stopped managed tunnel.");
                          })
                      }
                    >
                      Stop Tunnel
                    </button>
                  </div>
                  {session.lobbyStatus?.tunnel && (
                    <p className="vtt-muted-note">
                      Tunnel Status: <strong>{session.lobbyStatus.tunnel.status}</strong>
                      {session.lobbyStatus.tunnel.public_url
                        ? ` (${session.lobbyStatus.tunnel.public_url})`
                        : ""}
                    </p>
                  )}

                  <hr />
                  <h4>Issue Invite Code (RPG-XXXX-YYYY)</h4>
                  <div className="hub-two-col">
                    <div className="field-group">
                      <label htmlFor={inviteRoleId}>Seat Role</label>
                      <select
                        id={inviteRoleId}
                        value={inviteRole}
                        onChange={(e) => setInviteRole(e.target.value as SeatRoleId)}
                      >
                        <option value="player">Player</option>
                        <option value="co_gm">Co-GM</option>
                        <option value="spectator">Spectator</option>
                        <option value="host_player">Host-Player</option>
                      </select>
                    </div>
                    <div className="field-group">
                      <label htmlFor={inviteMaxUsesId}>Max Uses</label>
                      <input
                        id={inviteMaxUsesId}
                        type="number"
                        value={inviteMaxUses}
                        onChange={(e) => setInviteMaxUses(e.target.value)}
                      />
                    </div>
                  </div>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() =>
                      void session
                        .createInvite({
                          seat_role: inviteRole,
                          max_uses: Number(inviteMaxUses) || 1,
                        })
                        .then(() => notify("Created new multiplayer invite code."))
                    }
                  >
                    Create Invite Code
                  </button>

                  {session.latestInvite && (
                    <div className="panel" aria-label="Latest Created Invite">
                      <strong>Code: {session.latestInvite.invite.invite_code}</strong>
                      {Boolean(session.latestInvite.connection_descriptor.join_url) && (
                        <div>
                          Join URL:{" "}
                          <code>{String(session.latestInvite.connection_descriptor.join_url)}</code>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </section>

              <section className="panel hub-card" aria-label="Waiting Room, Seats & Admin Controls">
                <h3>Waiting Room &amp; Active Seats</h3>
                <ul className="drawer-list" aria-label="Waiting Room Requests">
                  {(session.lobbyStatus?.waiting_room ?? [])
                    .filter((w) => w.status === "pending")
                    .map((req) => (
                      <li key={req.request_id} className="panel">
                        <div className="hub-inline-row">
                          <span>
                            <strong>{req.display_name}</strong> ({req.requested_role ?? req.seat_role ?? "player"}) ·{" "}
                            <code>{req.request_id}</code>
                          </span>
                          <div className="hub-actions-row">
                            <button
                              type="button"
                              className="btn btn-primary"
                              onClick={() =>
                                void session
                                  .approveWaitingRequest(req.request_id)
                                  .then(() => notify(`Approved guest ${req.display_name}.`))
                              }
                            >
                              Approve
                            </button>
                            <button
                              type="button"
                              className="btn btn-secondary"
                              onClick={() =>
                                void session
                                  .rejectWaitingRequest(req.request_id)
                                  .then(() => notify(`Rejected guest ${req.display_name}.`))
                              }
                            >
                              Reject
                            </button>
                          </div>
                        </div>
                      </li>
                    ))}
                </ul>

                {session.latestApprovedSeatToken && (
                  <div className="panel" aria-label="Minted Seat Token">
                    <strong>Approved Seat Token:</strong>{" "}
                    <code>{session.latestApprovedSeatToken}</code>
                  </div>
                )}

                <ul className="drawer-list" aria-label="Active Lobby Seats">
                  {(session.lobbyStatus?.seats ?? []).map((seat) => (
                    <li key={seat.seat_id} className="panel">
                      <div className="hub-inline-row">
                        <span>
                          <strong>{seat.display_name}</strong> [{seat.seat_role ?? seat.role ?? "player"}] (
                          <code>{seat.seat_id}</code>)
                        </span>
                        {seat.seat_id !== "seat_host" && (
                          <div className="hub-actions-row">
                            <button
                              type="button"
                              className="btn btn-secondary"
                              onClick={() => void session.kickSeat(seat.seat_id)}
                            >
                              Kick
                            </button>
                            <button
                              type="button"
                              className="btn btn-secondary"
                              onClick={() => void session.banSeat(seat.seat_id)}
                            >
                              Ban
                            </button>
                          </div>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>

                <hr />
                <h4>Local Admin Controls</h4>
                <div className="hub-actions-row">
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() =>
                      void session.rotateAdminToken().then((tok) => {
                        setRotatedToken(tok);
                        notify("Rotated local MEDDAH_ADMIN_TOKEN.");
                      })
                    }
                  >
                    Rotate Admin Token
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() =>
                      void session.runGpuCheck().then(() => notify("Completed GPU capability check."))
                    }
                  >
                    Run GPU Check
                  </button>
                </div>
                {rotatedToken && (
                  <p>
                    New Admin Token active for current client: <code>{rotatedToken.slice(0, 14)}...</code>
                  </p>
                )}
              </section>
            </div>
          );
        }}
      />
    </section>
  );
}
