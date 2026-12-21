"use strict";

const { spawn } = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");

const MAX_LOG_LINES = 200;

/**
 * Resolve Python interpreter binary, preferring explicit env override or backend venv.
 * @param {string} repoRoot
 * @param {Record<string, string | undefined>} [env]
 * @returns {string}
 */
function resolvePythonBinary(repoRoot, env = process.env) {
  const override = env.MEDDAH_PYTHON_BIN && env.MEDDAH_PYTHON_BIN.trim();
  if (override) return override;

  const candidates = [
    path.join(repoRoot, "backend", ".venv", "bin", "python"),
    path.join(repoRoot, "backend", ".venv", "Scripts", "python.exe"),
  ];
  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) {
      return candidate;
    }
  }
  return process.platform === "win32" ? "python" : "python3";
}

/**
 * Normalize CLI args matching `backend/app/cli/main.py` `meddah serve`.
 * @param {{
 *   launchMode?: "solo" | "host_multiplayer",
 *   dataDir?: string,
 *   host?: string,
 *   port?: number,
 *   serverMode?: "table" | "guild-server",
 *   aiProvider?: string,
 *   campaign?: string,
 *   ruleset?: string,
 *   webClientDir?: string,
 * }} [options]
 * @returns {{ args: string[], host: string, port: number, serverMode: string, aiProvider: string, dataDir: string, launchMode: string }}
 */
function buildServeArgs(options = {}) {
  const launchMode = options.launchMode === "host_multiplayer" ? "host_multiplayer" : "solo";
  const host =
    (options.host && options.host.trim()) ||
    (launchMode === "host_multiplayer" ? "0.0.0.0" : "127.0.0.1");
  const port = Number.isFinite(Number(options.port)) && Number(options.port) > 0
    ? Math.trunc(Number(options.port))
    : 8765;
  const serverMode =
    options.serverMode === "guild-server" ? "guild-server" : "table";
  const aiProvider = (options.aiProvider && options.aiProvider.trim()) || "none";
  const dataDir = (options.dataDir && options.dataDir.trim()) || "./data";

  const args = [
    "-m",
    "app.cli.main",
    "--data-dir",
    dataDir,
    "serve",
    "--host",
    host,
    "--port",
    String(port),
    "--mode",
    serverMode,
    "--ai-provider",
    aiProvider,
    "--serve-web-client",
  ];
  if (options.webClientDir && options.webClientDir.trim()) {
    args.push("--web-client-dir", options.webClientDir.trim());
  }
  if (options.campaign && options.campaign.trim()) {
    args.push("--campaign", options.campaign.trim());
  }
  if (options.ruleset && options.ruleset.trim()) {
    args.push("--ruleset", options.ruleset.trim());
  }
  return { args, host, port, serverMode, aiProvider, dataDir, launchMode };
}

/**
 * Read or initialize local admin token matching `HeadlessLibraryStore.ensure_admin_token()`.
 * @param {string} dataDir
 * @returns {string}
 */
function ensureLocalAdminToken(dataDir) {
  const configDir = path.join(dataDir, "config");
  const secretFile = path.join(configDir, "meddah_admin_token.secret");
  if (fs.existsSync(secretFile)) {
    const existing = fs.readFileSync(secretFile, "utf-8").trim();
    if (existing) return existing;
  }
  fs.mkdirSync(configDir, { recursive: true });
  const token = `mdh_adm_${crypto.randomBytes(24).toString("base64url")}`;
  fs.writeFileSync(secretFile, token, { encoding: "utf-8", mode: 0o600 });
  return token;
}

function sanitizeLogLine(line) {
  return String(line).replace(/mdh_adm_[A-Za-z0-9_-]{8,}/g, "mdh_adm_[REDACTED]");
}

function probeHealth(port) {
  return new Promise((resolve) => {
    const req = http.get(
      {
        hostname: "127.0.0.1",
        port,
        path: "/api/health",
        timeout: 1000,
      },
      (res) => {
        let body = "";
        res.on("data", (chunk) => {
          body += String(chunk);
        });
        res.on("end", () => {
          if (res.statusCode !== 200) {
            resolve(false);
            return;
          }
          try {
            const parsed = JSON.parse(body);
            resolve(parsed && parsed.status === "ok");
          } catch {
            resolve(false);
          }
        });
      },
    );
    req.on("error", () => resolve(false));
    req.on("timeout", () => {
      req.destroy();
      resolve(false);
    });
  });
}

class SidecarManager {
  /**
   * @param {string} repoRoot
   * @param {{ defaultDataDir?: string, webClientDir?: string, isPackaged?: boolean }} [options]
   */
  constructor(repoRoot, options = {}) {
    this.repoRoot = repoRoot;
    this.defaultDataDir =
      (options.defaultDataDir && options.defaultDataDir.trim()) ||
      path.join(repoRoot, "data");
    this.webClientDir = (options.webClientDir && options.webClientDir.trim()) || "";
    this.isPackaged = Boolean(options.isPackaged);
    this.child = null;
    this.logs = [];
    this.meta = null;
  }

  /**
   * Resolve sidecar data directory consistently across dev & packaged Electron.
   * @param {string | undefined} rawOption
   * @returns {string}
   */
  resolveDataDir(rawOption) {
    const trimmed = typeof rawOption === "string" ? rawOption.trim() : "";
    if (!trimmed || (this.isPackaged && trimmed === "./data")) {
      return this.defaultDataDir;
    }
    return path.isAbsolute(trimmed) ? trimmed : path.resolve(this.repoRoot, trimmed);
  }

  _appendLogs(rawText) {
    const lines = String(rawText)
      .split(/\r?\n/)
      .map((s) => s.trimEnd())
      .filter(Boolean)
      .map(sanitizeLogLine);
    if (lines.length === 0) return;
    this.logs = [...this.logs, ...lines].slice(-MAX_LOG_LINES);
  }

  status() {
    const running = Boolean(this.child && this.child.exitCode === null && !this.child.killed);
    return {
      running,
      url: running && this.meta ? this.meta.url : null,
      bindHost: running && this.meta ? this.meta.bindHost : null,
      port: running && this.meta ? this.meta.port : null,
      adminToken: running && this.meta ? this.meta.adminToken : null,
      pid: running && this.child ? this.child.pid : null,
      launchMode: this.meta ? this.meta.launchMode : null,
      serverMode: this.meta ? this.meta.serverMode : null,
      aiProvider: this.meta ? this.meta.aiProvider : null,
      dataDir: this.meta ? this.meta.dataDir : null,
      logs: [...this.logs],
    };
  }

  async stop() {
    const proc = this.child;
    if (!proc) {
      this.meta = null;
      return { running: false, logs: [...this.logs] };
    }
    this.child = null;
    if (proc.exitCode === null) {
      await new Promise((resolve) => {
        const timer = setTimeout(() => {
          try {
            proc.kill("SIGKILL");
          } catch {
            // ignore already exited
          }
          resolve();
        }, 3000);
        proc.once("exit", () => {
          clearTimeout(timer);
          resolve();
        });
        try {
          proc.kill("SIGTERM");
        } catch {
          clearTimeout(timer);
          resolve();
        }
      });
    }
    this.meta = null;
    return { running: false, logs: [...this.logs] };
  }

  async start(options = {}) {
    await this.stop();
    this.logs = [];

    const backendDir = path.join(this.repoRoot, "backend");
    const resolvedDataDir = this.resolveDataDir(options.dataDir);
    fs.mkdirSync(resolvedDataDir, { recursive: true });
    const webClientDir =
      this.webClientDir && fs.existsSync(this.webClientDir) ? this.webClientDir : undefined;

    const built = buildServeArgs({
      ...options,
      dataDir: resolvedDataDir,
      webClientDir,
    });
    const adminToken = ensureLocalAdminToken(resolvedDataDir);
    const pythonBin = resolvePythonBinary(this.repoRoot, process.env);

    const child = spawn(pythonBin, built.args, {
      cwd: backendDir,
      env: {
        ...process.env,
        MEDDAH_ADMIN_TOKEN: adminToken,
        MEDDAH_DATA_DIR: resolvedDataDir,
        AI_PROVIDER: built.aiProvider,
        PYTHONUNBUFFERED: "1",
      },
      stdio: ["ignore", "pipe", "pipe"],
    });

    this.child = child;
    this.meta = {
      url: `http://127.0.0.1:${built.port}`,
      bindHost: built.host,
      port: built.port,
      adminToken,
      launchMode: built.launchMode,
      serverMode: built.serverMode,
      aiProvider: built.aiProvider,
      dataDir: resolvedDataDir,
    };

    if (child.stdout) {
      child.stdout.on("data", (chunk) => this._appendLogs(chunk));
    }
    if (child.stderr) {
      child.stderr.on("data", (chunk) => this._appendLogs(chunk));
    }

    let exitedEarly = null;
    child.once("exit", (code, signal) => {
      exitedEarly = `Sidecar exited (code=${code}, signal=${signal})`;
      this._appendLogs(exitedEarly);
      if (this.child === child) {
        this.child = null;
      }
    });

    const deadline = Date.now() + 10000;
    while (Date.now() < deadline) {
      if (exitedEarly) {
        throw new Error(`${exitedEarly}\n${this.logs.slice(-8).join("\n")}`);
      }
      // eslint-disable-next-line no-await-in-loop
      const healthy = await probeHealth(built.port);
      if (healthy) {
        return this.status();
      }
      // eslint-disable-next-line no-await-in-loop
      await new Promise((r) => setTimeout(r, 150));
    }

    await this.stop();
    throw new Error(
      `Meddah sidecar did not pass /api/health within 10s.\n${this.logs.slice(-8).join("\n")}`,
    );
  }
}

module.exports = {
  SidecarManager,
  buildServeArgs,
  ensureLocalAdminToken,
  resolvePythonBinary,
};
