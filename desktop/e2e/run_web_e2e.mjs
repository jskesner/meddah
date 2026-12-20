import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import { createRequire } from "node:module";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DESKTOP_DIR = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(DESKTOP_DIR, "..");
const BACKEND_DIR = path.join(REPO_ROOT, "backend");
const DIST_DIR = path.join(DESKTOP_DIR, "dist");

function findFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const addr = srv.address();
      if (!addr || typeof addr === "string") {
        srv.close(() => reject(new Error("Could not allocate free TCP port.")));
        return;
      }
      const { port } = addr;
      srv.close(() => resolve(port));
    });
  });
}

function resolvePythonBin() {
  const venvPy = path.join(BACKEND_DIR, ".venv", "bin", "python");
  if (fs.existsSync(venvPy)) return venvPy;
  return process.platform === "win32" ? "python" : "python3";
}

function resolveChromiumBin() {
  const candidates = [
    process.env.MEDDAH_CHROMIUM_BIN,
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/google-chrome",
  ].filter(Boolean);
  for (const bin of candidates) {
    if (bin && fs.existsSync(bin)) return bin;
  }
  return null;
}

async function stopProcessAndWait(proc, timeoutMs = 3000) {
  if (!proc || proc.exitCode !== null || proc.signalCode !== null) {
    return;
  }
  await new Promise((resolve) => {
    let settled = false;
    const finish = () => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      proc.removeListener("exit", finish);
      resolve();
    };
    const timer = setTimeout(() => {
      try {
        proc.kill("SIGKILL");
      } catch {
        // ignore if already exited
      }
      finish();
    }, timeoutMs);
    proc.once("exit", finish);
    try {
      if (!proc.killed) {
        proc.kill("SIGTERM");
      }
    } catch {
      finish();
    }
  });
}

function safeRemoveDir(dirPath) {
  try {
    fs.rmSync(dirPath, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  } catch {
    // Ignore transient temp-dir cleanup errors on runner teardown.
  }
}

async function waitForHttp(url, timeoutMs = 15000, isAborted = null) {
  const deadline = Date.now() + timeoutMs;
  let lastErr = null;
  while (Date.now() < deadline) {
    if (isAborted) {
      const abortReason = isAborted();
      if (abortReason) {
        throw new Error(`Aborted waiting for ${url}: ${abortReason}`);
      }
    }
    try {
      const resp = await fetch(url);
      if (resp.ok) return resp;
    } catch (err) {
      lastErr = err;
    }
    await new Promise((r) => setTimeout(r, 150));
  }
  const causeMsg = lastErr?.cause ? ` (cause: ${String(lastErr.cause)})` : "";
  throw new Error(`Timed out waiting for ${url}: ${String(lastErr ?? "not ready")}${causeMsg}`);
}

async function rpcCall(baseUrl, token, method, params = {}) {
  const resp = await fetch(`${baseUrl}/api/rpc`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ method, params }),
  });
  const body = await resp.json();
  if (!resp.ok || !body?.ok) {
    throw new Error(`RPC ${method} failed (HTTP ${resp.status}): ${body?.error ?? "unknown"}`);
  }
  return body.result;
}

function verifyElectronAndBuildSurface() {
  const distIndex = path.join(DIST_DIR, "index.html");
  if (!fs.existsSync(distIndex)) {
    const build = spawnSync("npm", ["run", "build"], {
      cwd: DESKTOP_DIR,
      stdio: "inherit",
    });
    assert.equal(build.status, 0, "npm run build must succeed before E2E verification");
  }
  assert.ok(fs.existsSync(distIndex), "desktop/dist/index.html must exist");

  const sidecarModule = require(path.join(DESKTOP_DIR, "electron", "sidecarManager.cjs"));
  assert.equal(typeof sidecarModule.SidecarManager, "function");
  assert.equal(typeof sidecarModule.buildServeArgs, "function");
  assert.equal(typeof sidecarModule.resolvePythonBinary, "function");
  assert.equal(typeof sidecarModule.ensureLocalAdminToken, "function");

  const soloArgs = sidecarModule.buildServeArgs({
    launchMode: "solo",
    port: 8765,
    dataDir: "/tmp/meddah-test",
  });
  assert.equal(soloArgs.host, "127.0.0.1");
  assert.ok(soloArgs.args.includes("--serve-web-client"));

  const multiArgs = sidecarModule.buildServeArgs({
    launchMode: "host_multiplayer",
    port: 8765,
    serverMode: "guild-server",
    dataDir: "/tmp/meddah-test",
  });
  assert.equal(multiArgs.host, "0.0.0.0");
  assert.ok(multiArgs.args.includes("guild-server"));

  const preloadSrc = fs.readFileSync(
    path.join(DESKTOP_DIR, "electron", "preload.cjs"),
    "utf-8",
  );
  assert.ok(preloadSrc.includes("meddah:sidecar:start"));
  assert.ok(preloadSrc.includes("meddahDesktop"));
}

class CdpClient {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.nextId = 1;
    this.pending = new Map();
    this.opened = new Promise((resolve, reject) => {
      this.ws.addEventListener("open", () => resolve());
      this.ws.addEventListener("error", (ev) =>
        reject(new Error(`CDP WebSocket error: ${String(ev?.message ?? ev)}`)),
      );
    });
    this.ws.addEventListener("message", (ev) => {
      const msg = JSON.parse(String(ev.data));
      if (typeof msg.id === "number" && this.pending.has(msg.id)) {
        const entry = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) {
          entry.reject(new Error(msg.error.message || JSON.stringify(msg.error)));
        } else {
          entry.resolve(msg.result);
        }
      }
    });
  }

  async connect() {
    await this.opened;
  }

  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async evaluate(expression) {
    const res = await this.send("Runtime.evaluate", {
      expression,
      awaitPromise: true,
      returnByValue: true,
    });
    if (res?.exceptionDetails) {
      throw new Error(
        `Browser JS exception: ${
          res.exceptionDetails.exception?.description || res.exceptionDetails.text
        }`,
      );
    }
    return res?.result?.value;
  }

  close() {
    try {
      this.ws.close();
    } catch {
      // ignore close errors
    }
  }
}

async function waitForCondition(cdp, predicateExpr, label, timeoutMs = 10000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const ok = await cdp.evaluate(predicateExpr);
    if (ok) return ok;
    await new Promise((r) => setTimeout(r, 120));
  }
  throw new Error(`Timed out waiting for browser condition: ${label}`);
}

async function launchChromiumCdp(chromiumBin, maxAttempts = 2) {
  let lastErr = null;
  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    const cdpPort = await findFreePort();
    const profileDir = fs.mkdtempSync(path.join(os.tmpdir(), "meddah-chromium-"));
    const stderrChunks = [];
    const browserProc = spawn(
      chromiumBin,
      [
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--disable-setuid-sandbox",
        "--remote-debugging-address=127.0.0.1",
        `--remote-debugging-port=${cdpPort}`,
        `--user-data-dir=${profileDir}`,
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--disable-background-networking",
        "--disable-component-update",
        "--disable-sync",
        "--metrics-recording-only",
        "about:blank",
      ],
      { stdio: ["ignore", "pipe", "pipe"] },
    );
    browserProc.stderr.on("data", (d) => stderrChunks.push(String(d)));
    try {
      await waitForHttp(`http://127.0.0.1:${cdpPort}/json/list`, 30000, () => {
        if (browserProc.exitCode !== null || browserProc.signalCode !== null) {
          return `Chromium exited early (code=${browserProc.exitCode}, signal=${browserProc.signalCode})`;
        }
        return null;
      });
      return { browserProc, cdpPort, profileDir, stderrChunks };
    } catch (err) {
      lastErr = err;
      console.error(
        `Chromium CDP startup attempt ${attempt}/${maxAttempts} failed (${chromiumBin}, exitCode=${browserProc.exitCode}, signal=${browserProc.signalCode}): ${String(err)}`,
      );
      if (stderrChunks.length > 0) {
        console.error(`Chromium stderr:\n${stderrChunks.join("")}`);
      }
      await stopProcessAndWait(browserProc);
      safeRemoveDir(profileDir);
    }
  }
  throw lastErr ?? new Error("Failed to launch Chromium CDP.");
}

async function runBrowserFlow(baseUrl, adminToken) {
  const chromiumBin = resolveChromiumBin();
  if (!chromiumBin) {
    throw new Error("Chromium binary not found; cannot run live Web Client E2E.");
  }

  const { browserProc, cdpPort, profileDir, stderrChunks } = await launchChromiumCdp(chromiumBin);

  let cdp = null;
  let failed = false;
  try {
    const listResp = await fetch(`http://127.0.0.1:${cdpPort}/json/list`);
    const targets = await listResp.json();
    const pageTarget = targets.find((t) => t.type === "page") ?? targets[0];
    assert.ok(pageTarget?.webSocketDebuggerUrl, "Expected CDP page target debugger URL");

    cdp = new CdpClient(pageTarget.webSocketDebuggerUrl);
    await cdp.connect();
    await cdp.send("Page.enable");
    await cdp.send("Runtime.enable");
    await cdp.send("Page.navigate", { url: `${baseUrl}/` });

    await waitForCondition(
      cdp,
      `Boolean(document.querySelector('#root') && document.body.innerText.includes('Meddah'))`,
      "Meddah web shell render",
      12000,
    );

    const axeScript = fs.readFileSync(
      path.join(DESKTOP_DIR, "node_modules", "axe-core", "axe.min.js"),
      "utf-8",
    );
    await cdp.evaluate(`${axeScript}; true;`);

    await cdp.evaluate(`(() => {
      const btn = Array.from(document.querySelectorAll('button')).find(
        (b) => b.textContent && b.textContent.trim() === 'Library & Server'
      );
      if (!btn) throw new Error('Library & Server tab not found');
      btn.click();
      return true;
    })()`);

    await waitForCondition(
      cdp,
      `document.body.innerText.includes('Connect to Remote Host or Join Table')`,
      "Library & Server Hub connect section",
    );

    await cdp.evaluate(`(() => {
      function setReactInput(el, val) {
        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
        setter.call(el, val);
        el.dispatchEvent(new Event('input', { bubbles: true }));
      }
      const urlInput = document.querySelector('input[type="url"]');
      const tokInput = document.querySelector('input[type="password"]');
      if (!urlInput || !tokInput) throw new Error('Connect inputs not found');
      setReactInput(urlInput, ${JSON.stringify(baseUrl)});
      setReactInput(tokInput, ${JSON.stringify(adminToken)});
      const connectBtn = Array.from(document.querySelectorAll('button')).find(
        (b) => b.textContent && b.textContent.includes('Connect with Token')
      );
      if (!connectBtn) throw new Error('Connect with Token button not found');
      connectBtn.click();
      return true;
    })()`);

    await waitForCondition(
      cdp,
      `document.body.innerText.includes('Play Table & MUD') && document.body.innerText.includes('Connected')`,
      "Web client connected state",
      10000,
    );

    // Switch to Play Table and submit a live MUD turn
    await cdp.evaluate(`(() => {
      const btn = Array.from(document.querySelectorAll('button')).find(
        (b) => b.textContent && b.textContent.trim() === 'Play Table & MUD'
      );
      if (!btn) throw new Error('Play Table & MUD tab not found');
      btn.click();
      return true;
    })()`);

    await waitForCondition(
      cdp,
      `Boolean(document.querySelector('form.mud-command-bar input[type="text"]'))`,
      "Play Table MUD Command form",
    );

    await cdp.evaluate(`(() => {
      const input = document.querySelector('form.mud-command-bar input[type="text"]');
      if (!input) throw new Error('MUD command input not found');
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      setter.call(input, 'look');
      input.dispatchEvent(new Event('input', { bubbles: true }));
      const form = input.closest('form');
      if (form) {
        form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
      }
      return true;
    })()`);

    await new Promise((r) => setTimeout(r, 350));

    // Switch to 2.5D Tactical VTT and test Tactical <-> Macro toggle
    await cdp.evaluate(`(() => {
      const btn = Array.from(document.querySelectorAll('button')).find(
        (b) => b.textContent && b.textContent.includes('2.5D Tactical VTT')
      );
      if (!btn) throw new Error('VTT tab not found');
      btn.click();
      return true;
    })()`);

    await waitForCondition(
      cdp,
      `document.body.innerText.includes('Macro Room Graph')`,
      "VTT stage Macro Room Graph switcher",
    );

    await cdp.evaluate(`(() => {
      const macroBtn = Array.from(document.querySelectorAll('button')).find(
        (b) => b.textContent && b.textContent.includes('Macro Room Graph')
      );
      if (!macroBtn) throw new Error('Macro Room Graph toggle not found');
      macroBtn.click();
      return true;
    })()`);

    await waitForCondition(
      cdp,
      `document.body.innerText.includes('Macro Room Graph & Floor Map')`,
      "Macro Room Graph topology view",
    );

    // Switch to Character Sheet & Vault
    await cdp.evaluate(`(() => {
      const btn = Array.from(document.querySelectorAll('button')).find(
        (b) => b.textContent && b.textContent.includes('Character Sheet')
      );
      if (!btn) throw new Error('Character Sheet tab not found');
      btn.click();
      return true;
    })()`);

    await waitForCondition(
      cdp,
      `document.body.innerText.includes('Spells & Powers')`,
      "Character Sheet Capabilities Deck",
    );

    // Run live WCAG 2.2 AA axe-core check in real Chromium
    const violations = await cdp.evaluate(`(async () => {
      const res = await window.axe.run(document.body, {
        runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'] },
      });
      return res.violations.map((v) => ({
        id: v.id,
        impact: v.impact,
        nodes: v.nodes.map((n) => ({ target: n.target, html: n.html.slice(0, 120), summary: n.failureSummary })),
      }));
    })()`);

    assert.deepEqual(
      violations,
      [],
      `Expected 0 WCAG 2.2 AA violations in live browser, got: ${JSON.stringify(violations)}`,
    );
  } catch (err) {
    failed = true;
    console.error(
      `Browser flow failed (${chromiumBin}, exitCode=${browserProc.exitCode}, signal=${browserProc.signalCode}).`,
    );
    throw err;
  } finally {
    if (cdp) cdp.close();
    await stopProcessAndWait(browserProc);
    safeRemoveDir(profileDir);
    if (stderrChunks.length > 0 && (failed || process.env.MEDDAH_E2E_VERBOSE)) {
      console.error(`Chromium stderr:\n${stderrChunks.join("")}`);
    }
  }
}

async function main() {
  verifyElectronAndBuildSurface();

  const port = await findFreePort();
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "meddah-e2e-data-"));
  const serverLogs = [];
  const pythonBin = resolvePythonBin();
  const serverProc = spawn(
    pythonBin,
    [
      "-m",
      "app.cli.main",
      "--data-dir",
      dataDir,
      "serve",
      "--host",
      "127.0.0.1",
      "--port",
      String(port),
      "--mode",
      "table",
      "--ai-provider",
      "none",
      "--serve-web-client",
      "--web-client-dir",
      DIST_DIR,
    ],
    {
      cwd: BACKEND_DIR,
      stdio: ["ignore", "pipe", "pipe"],
    },
  );
  serverProc.stdout.on("data", (d) => serverLogs.push(String(d)));
  serverProc.stderr.on("data", (d) => serverLogs.push(String(d)));

  const baseUrl = `http://127.0.0.1:${port}`;
  try {
    await waitForHttp(`${baseUrl}/api/health`, 15000);
    const htmlResp = await fetch(`${baseUrl}/`);
    assert.equal(htmlResp.status, 200);
    const htmlText = await htmlResp.text();
    assert.ok(htmlText.includes('<div id="root">'), "Root web client HTML must mount #root");

    const bootstrapResp = await fetch(`${baseUrl}/api/v1/bootstrap`);
    assert.equal(bootstrapResp.status, 200);
    const bootstrap = await bootstrapResp.json();
    assert.equal(bootstrap.ai_provider, "none");

    const adminTokenFile = path.join(dataDir, "config", "meddah_admin_token.secret");
    const deadline = Date.now() + 5000;
    while (!fs.existsSync(adminTokenFile) && Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 100));
    }
    assert.ok(fs.existsSync(adminTokenFile), "Local admin token secret must be created");
    const adminToken = fs.readFileSync(adminTokenFile, "utf-8").trim();

    const gpuInfo = await rpcCall(baseUrl, adminToken, "system.gpu_check");
    assert.ok(gpuInfo.allocation_plan?.hardware_tier, "gpu_check must return allocation_plan");

    const showcaseRulesets = [
      "classic_d20_fantasy",
      "grimdark_d100_investigative",
      "narrative_2d6_clocks",
    ];
    for (const rsId of showcaseRulesets) {
      const cid = `e2e_${rsId}`;
      await rpcCall(baseUrl, adminToken, "campaign.create", {
        campaign_id: cid,
        name: `E2E ${rsId}`,
        ruleset: rsId,
      });
      await rpcCall(baseUrl, adminToken, "session.start", { campaign_id: cid });
      const t0 = performance.now();
      const lookRes = await rpcCall(baseUrl, adminToken, "mud.command", {
        command: "look",
        campaign_id: cid,
      });
      const elapsedMs = performance.now() - t0;
      assert.ok(
        elapsedMs < 2000,
        `MUD command budget exceeded for ${rsId}: ${elapsedMs.toFixed(1)}ms`,
      );
      assert.ok(lookRes.current_room_id, `MUD look for ${rsId} must report current_room_id`);
    }

    // Exercise live Phase 6 VTT, Sheet, and Director RPCs on active session
    const vttOut = await rpcCall(baseUrl, adminToken, "vtt.action", {
      action: "set_scale_preset",
      preset: "battlefield",
    });
    assert.equal(vttOut.scale?.scale_preset, "battlefield");

    const renameOut = await rpcCall(baseUrl, adminToken, "sheet.action", {
      action: "rename_character",
      name: "Rowan Ash",
    });
    assert.equal(renameOut.name, "Rowan Ash");

    const dirOut = await rpcCall(baseUrl, adminToken, "director.action", {
      action: "set_campaign_paradigm",
      paradigm: "west_marches",
    });
    assert.equal(dirOut.campaign_plan?.structure_mode, "open_sandbox_west_marches");

    const snap = await rpcCall(baseUrl, adminToken, "session.snapshot");
    assert.equal(snap.character?.name, "Rowan Ash");
    assert.ok(Array.isArray(snap.studios?.world_state?.dungeon_floors));

    await runBrowserFlow(baseUrl, adminToken);
    console.log(
      `PASS: Live Web Client E2E verified across ${showcaseRulesets.length} showcase rulesets + Chromium CDP + axe-core WCAG 2.2 AA.`,
    );
  } catch (err) {
    console.error("E2E Server Logs:\n" + serverLogs.join(""));
    throw err;
  } finally {
    await stopProcessAndWait(serverProc);
    safeRemoveDir(dataDir);
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
