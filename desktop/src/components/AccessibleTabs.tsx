import React, { useId, useRef } from "react";

export interface AccessibleTabItem {
  id: string;
  label: string;
}

export function AccessibleTabs({
  label,
  tabs,
  activeTabId,
  onSelectTab,
  renderPanel,
}: {
  label: string;
  tabs: readonly AccessibleTabItem[];
  activeTabId: string;
  onSelectTab: (tabId: string) => void;
  renderPanel: (tabId: string) => React.ReactNode;
}) {
  const baseId = useId();
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  function selectAndFocus(idx: number) {
    const target = tabs[idx];
    if (!target) return;
    onSelectTab(target.id);
    const btn = tabRefs.current[target.id];
    if (btn) {
      btn.focus();
      if (typeof btn.scrollIntoView === "function") {
        btn.scrollIntoView({ block: "nearest", inline: "nearest" });
      }
    }
  }

  function handleTabKeyDown(e: React.KeyboardEvent<HTMLDivElement>) {
    if ("focusGroup" in HTMLElement.prototype) {
      return;
    }
    const activeEl = document.activeElement;
    const currentIndex = tabs.findIndex((t) => tabRefs.current[t.id] === activeEl);
    if (currentIndex === -1) return;

    const rtl =
      typeof getComputedStyle === "function" &&
      getComputedStyle(e.currentTarget).direction === "rtl";

    if (e.key === "ArrowRight") {
      e.preventDefault();
      selectAndFocus((currentIndex + (rtl ? -1 : 1) + tabs.length) % tabs.length);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      selectAndFocus((currentIndex + (rtl ? 1 : -1) + tabs.length) % tabs.length);
    } else if (e.key === "Home") {
      e.preventDefault();
      selectAndFocus(0);
    } else if (e.key === "End") {
      e.preventDefault();
      selectAndFocus(tabs.length - 1);
    }
  }

  return (
    <div className="accessible-tabs">
      <div
        role="tablist"
        aria-label={label}
        className="accessible-tablist"
        onKeyDown={handleTabKeyDown}
        {...({ focusgroup: "tablist nomemory" } as Record<string, string>)}
      >
        {tabs.map((tab) => {
          const isSelected = tab.id === activeTabId;
          const tabDomId = `${baseId}-tab-${tab.id}`;
          return (
            <button
              key={tab.id}
              ref={(el) => {
                tabRefs.current[tab.id] = el;
              }}
              type="button"
              role="tab"
              id={tabDomId}
              aria-selected={isSelected}
              tabIndex={isSelected ? 0 : -1}
              className="accessible-tab-btn"
              onClick={() => onSelectTab(tab.id)}
              {...(isSelected ? ({ focusgroupstart: "" } as Record<string, string>) : {})}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      {tabs.map((tab) => {
        const isSelected = tab.id === activeTabId;
        const tabDomId = `${baseId}-tab-${tab.id}`;
        return (
          <div
            key={tab.id}
            role="tabpanel"
            aria-labelledby={tabDomId}
            hidden={!isSelected}
            tabIndex={isSelected ? 0 : undefined}
          >
            {isSelected && <div className="tab-panel-inner">{renderPanel(tab.id)}</div>}
          </div>
        );
      })}
    </div>
  );
}
