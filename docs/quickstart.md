# Quickstart Guide

Meddah runs 100% locally in **Zero-AI Mode (`AI_PROVIDER=none`)** out of the box, with optional local **Ollama (Tier B)** and budget-capped **Cloud LLM (Tier C)** providers.

## 1. Install Prerequisites

- **Python 3.12+** with [`uv`](https://docs.astral.sh/uv/)
- **Node.js 22/24+** with `npm`

```bash
uv sync --directory backend --frozen
npm ci --prefix desktop
```

## 2. Run the Unified Browser Web Client (Solo / Zero-AI)

```bash
npm --prefix desktop run build
uv run --directory backend meddah --data-dir ./data serve \
  --host 127.0.0.1 --port 8765 --ai-provider none --serve-web-client
```

Open `http://127.0.0.1:8765` in your browser, paste the printed `admin_token` into **Library & Server Hub -> Remote / Existing Server**, and create or launch a campaign.

## 3. Run the Electron Desktop Shell

```bash
npm --prefix desktop run build
npm --prefix desktop run electron:start
```

Inside Electron, use **Launch & Connect** to start a bundled local Python sidecar in either **Solo** or **Host Multiplayer** mode, or connect to a remote server. Electron enforces a strict Content-Security-Policy and stores credentials in your OS keychain via `safeStorage`.

## 4. Run the Interactive Terminal CLI (`meddah attach`)

```bash
uv run --directory backend meddah --data-dir ./data attach \
  --campaign my_camp --ruleset sample_rulesets/conformance/rules_light_narrative/ruleset.json \
  --actor-name Traveler
```

## 5. Multiplayer Hosting & Guest Join

1. Start the host server (`--host 0.0.0.0 --port 8765`).
2. Create an invite code in **Multiplayer Lobby & Admin** or via CLI:
   ```bash
   uv run --directory backend meddah lobby create-invite --role player --max-uses 4
   ```
3. Guests enter the invite code in **Launch & Connect**, optionally check **Remember this device for fast reconnect**, and wait for Host approval in the Waiting Room.
4. Use the **`host_player`** role for GMless Co-Op play with spoiler shielding enabled by default and an explicit `[Spoiler Peek: Shielded / Peeking]` toggle.

## 6. Optional Local AI (Tier B) & Cloud APIs (Tier C)

- **Ollama (Tier B)**: run Ollama locally and pass `--ai-provider ollama`. Meddah's Onboarding Wizard recommends a model based on detected VRAM (`>=16GB -> qwen2.5:14b`, `>=8GB -> qwen2.5:7b`, else `llama3.2:3b`).
- **Cloud APIs (Tier C)**: store keys safely using the encrypted headless vault:
  ```bash
  uv run --directory backend meddah --data-dir ./data secrets set openai_api_key <KEY>
  uv run --directory backend meddah --data-dir ./data secrets list
  ```
  Configure campaign spend caps and overrun policies (`ask_each_time`, `pause_and_fallback`, `warn_and_continue`) inside **Campaign Ops -> AI & Media Usage Ledger**.

## 7. Containerized Deployment (Docker Compose)

```bash
docker compose -f docker/docker-compose.server.yml --profile ollama-cpu up --build
```

Use `--profile ollama-nvidia`, `--profile ollama-amd`, or `--profile ollama-vulkan` for GPU acceleration. See `docker/docker-compose.server.yml` for environment variables and `*_FILE` secrets support.
