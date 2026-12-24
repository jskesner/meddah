import { useState } from "react";
import { AccessibleTabs } from "../../components/AccessibleTabs.tsx";
import type { RulesetSummary, SeatRoleId, SessionSnapshot } from "../../services/types.ts";
import { AdventureModuleStudio } from "./AdventureModuleStudio.tsx";
import { RulesetAndCompendiumStudio } from "./RulesetAndCompendiumStudio.tsx";
import { WorldAndDirectorStudio } from "./WorldAndDirectorStudio.tsx";

const STUDIO_TOP_TABS = [
  { id: "ruleset_studio", label: "Ruleset, Compendium & Command Studio" },
  { id: "world_studio", label: "World, Dungeon, NPC, Oracle & Linter Studio" },
  { id: "adventure_studio", label: "Adventure Module Studio" },
] as const;

export function StudiosWorkspace({
  liveStudios,
  liveDirector,
  liveQuests,
  availableRulesets,
  seatRole,
  isAdmin = true,
  isConnected = false,
  onStudioAction,
  onLibraryRpc,
  onDirectorAction,
  onRefreshLibrary,
}: {
  liveStudios?: SessionSnapshot["studios"] | null;
  liveDirector?: SessionSnapshot["director"] | null;
  liveQuests?: SessionSnapshot["quests"] | null;
  availableRulesets?: readonly RulesetSummary[];
  seatRole?: SeatRoleId;
  isAdmin?: boolean;
  isConnected?: boolean;
  onStudioAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
  onLibraryRpc?: <T = Record<string, unknown>>(
    method: string,
    params?: Record<string, unknown>,
  ) => Promise<T>;
  onDirectorAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
  onRefreshLibrary?: () => Promise<void>;
} = {}) {
  const [activeStudio, setActiveStudio] = useState<string>("ruleset_studio");
  const gmAccess = !isConnected || (isAdmin && liveStudios?.gm_access !== false);

  return (
    <section className="studio-workspace" aria-label="Ruleset and World Studios">
      {isConnected && !gmAccess && (
        <div role="status" className="panel" data-testid="studio-rbac-notice">
          <strong>Read-Only View ({seatRole ?? "player"}):</strong> Creator Studios and GM
          Director controls require Host, GM, or Co-GM permissions.
        </div>
      )}
      <AccessibleTabs
        label="Creator Studios"
        tabs={STUDIO_TOP_TABS}
        activeTabId={activeStudio}
        onSelectTab={setActiveStudio}
        renderPanel={(tabId) =>
          tabId === "ruleset_studio" ? (
            <RulesetAndCompendiumStudio
              liveStudios={liveStudios}
              availableRulesets={availableRulesets}
              readOnly={!gmAccess}
              onStudioAction={onStudioAction}
              onLibraryRpc={onLibraryRpc}
              onRefreshLibrary={onRefreshLibrary}
            />
          ) : tabId === "adventure_studio" ? (
            <AdventureModuleStudio
              availableRulesets={availableRulesets}
              activeSessionMode={isConnected}
              readOnly={!gmAccess}
              onLibraryRpc={onLibraryRpc}
            />
          ) : (
            <WorldAndDirectorStudio
              liveStudios={liveStudios}
              liveDirector={liveDirector}
              liveQuests={liveQuests}
              readOnly={!gmAccess}
              onStudioAction={onStudioAction}
              onDirectorAction={onDirectorAction}
              onLibraryRpc={onLibraryRpc}
            />
          )
        }
      />
    </section>
  );
}
