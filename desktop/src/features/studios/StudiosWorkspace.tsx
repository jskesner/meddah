import { useState } from "react";
import { AccessibleTabs } from "../../components/AccessibleTabs.tsx";
import type { SessionSnapshot } from "../../services/types.ts";
import { RulesetAndCompendiumStudio } from "./RulesetAndCompendiumStudio.tsx";
import { WorldAndDirectorStudio } from "./WorldAndDirectorStudio.tsx";

const STUDIO_TOP_TABS = [
  { id: "ruleset_studio", label: "Ruleset, Compendium & Command Studio" },
  { id: "world_studio", label: "World, Dungeon, NPC, Oracle & Linter Studio" },
] as const;

export function StudiosWorkspace({
  liveStudios,
  onStudioAction,
  onDirectorAction,
}: {
  liveStudios?: SessionSnapshot["studios"] | null;
  onStudioAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
  onDirectorAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
} = {}) {
  const [activeStudio, setActiveStudio] = useState<string>("ruleset_studio");

  return (
    <section className="studio-workspace" aria-label="Ruleset and World Studios">
      <AccessibleTabs
        label="Creator Studios"
        tabs={STUDIO_TOP_TABS}
        activeTabId={activeStudio}
        onSelectTab={setActiveStudio}
        renderPanel={(tabId) =>
          tabId === "ruleset_studio" ? (
            <RulesetAndCompendiumStudio
              liveStudios={liveStudios}
              onStudioAction={onStudioAction}
            />
          ) : (
            <WorldAndDirectorStudio
              liveStudios={liveStudios}
              onStudioAction={onStudioAction}
              onDirectorAction={onDirectorAction}
            />
          )
        }
      />
    </section>
  );
}
