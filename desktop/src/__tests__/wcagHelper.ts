import axe from "axe-core";

let axeQueue: Promise<unknown> = Promise.resolve();

/**
 * Serialize axe-core audits within a worker so an interrupted or overlapping
 * run can never leave axe-core busy for subsequent tests.
 */
export function runWcagAudit(container: HTMLElement): Promise<axe.Result[]> {
  const run = axeQueue.then(async () => {
    const results = await axe.run(container, {
      runOnly: {
        type: "tag",
        values: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"],
      },
      rules: {
        // JSDOM does not compute real stylesheet contrast; color-pair contrast is verified separately.
        "color-contrast": { enabled: false },
      },
    });
    return results.violations;
  });
  axeQueue = run.then(
    () => undefined,
    () => undefined,
  );
  return run;
}
