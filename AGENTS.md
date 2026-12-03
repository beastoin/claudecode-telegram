# claudecode-telegram Agent Guide

These rules apply to every AI agent that works in this repository.
This file is the single source of truth for agent workflow.
`CLAUDE.md` points here.

## Doc Contract

Authority flows downstream: `SPEC.md → AGENTS.md → Code → Tests`. Citations point upstream only: `[SPEC-NNN]` for product specs, `[GOAL-NNN]` for process constraints. Manager owns approval authority over all layers. Agent drafts and owns AGENTS.md, code, and tests. When code diverges from spec, STOP and notify manager. See SPEC.md "Documentation Contract" for the full rules.

## Version Management

Do these three steps when you make changes that need a new version:

1. Update the version in `bridge.sh`:
   ```bash
   VERSION="x.y.z"
   ```

2. Update `SPEC.md` and `CHANGELOG.md`:
   - Set the new version number in the SPEC.md header.
   - Add a changelog entry in `CHANGELOG.md`. Describe breaking changes, new features, and architecture changes.
   - Update the design philosophy sections in SPEC.md if core principles changed.

3. Run the acceptance tests before you commit:
   ```bash
   TEST_BOT_TOKEN='...' ./test.sh
   ```
   See `TEST.md` for the full testing documentation.

### When to Bump the Version

- **Patch (0.0.x):** Bug fixes and minor corrections.
- **Minor (0.x.0):** New features and backward-compatible changes.
- **Major (x.0.0):** Breaking changes and architecture overhauls.

## Update Surfaces

When you change a message path (inbound, outbound, worker-to-worker, connector, management, or error), update the **Message Flow Map** below — it is the audit surface.

## Message Flow Map

Every path a message takes through the system. Check here before changing any message behavior.

### Inbound: Telegram → Worker

| Flow | Trigger | Behavior |
|------|---------|----------|
| Hire worker | `/hire <name>` | Creates tmux session, registers worker, sets focus |
| Bare message | Text (no `/` or `@`) | Debounced 1s, routed to focused worker |
| @mention | `@name <msg>` | One-off delivery, focus unchanged |
| @all broadcast | `@all <msg>` | Delivered to all active workers |
| Implicit `/name` | Bare `<name>` as entire message | Ignored (no implicit focus) |
| Reply-to | Telegram reply to a worker message | Routes to originating worker |
| Focus switch | `/name` (bare, no args) | Changes active worker, resets 30min expiry timer |
| Focus expiry | 30min no message to focused worker | Clears focus, sends Telegram notice |
| File/image | Telegram attachment | Downloads to temp, path injected into message |
| Non-admin | Message from unknown chat_id | Silently rejected |

### Outbound: Worker → Telegram

| Flow | Trigger | Behavior |
|------|---------|----------|
| Worker reply | Claude stop hook fires | `claudecode.sh stop` → `POST /outputs` → `name: <text>` in Telegram |
| Media tags | `[[image:/path\|caption]]` in output | Hook sends raw text; bridge parses and sends via `sendPhoto`/`sendDocument` |
| Long reply | Output > 4096 chars | Bridge splits into multiple messages, preserves code blocks |
| Proactive message | Worker outputs without pending request | Hook sends if `chat_id` file exists |

### Worker ↔ Worker

| Flow | Trigger | Behavior |
|------|---------|----------|
| tmux send | Worker calls send command from `/workers` | `flock` + `tmux paste-buffer` (serialized) |
| Pipe send | Worker writes to named pipe | `echo "msg" > /tmp/claudecode-telegram/<node>/<worker>/in.pipe` |
| Cross-machine | Worker calls SSH + send command | SSH wraps the tmux send |

### Connector Inbound

| Flow | Trigger | Behavior |
|------|---------|----------|
| Gmail | New email from allowed sender | Connector polls → bridge → Telegram + workers |
| GitHub | New comment from allowed user | Connector polls → bridge → Telegram + workers |
| Blocked sender | Email/comment from non-allowed sender | Silently dropped (fail-closed allowlist) |

### Management

| Flow | Trigger | Behavior |
|------|---------|----------|
| Team status | `/team` | Scans tmux sessions, health state per worker |
| Pause worker | `/pause <name>` | Kills Claude process, keeps worker registered. `/restart` resumes |
| Worker restart | `/restart <name>` | Kills + restarts tmux session |
| Teleport | `/teleport <name> <host>` | Syncs state, starts on target, stops source |
| Remote register | `POST /workers` | Registers pre-existing worker session from remote host |
| End worker | `/end <name>` | Kills tmux session, removes from registry |
| Bridge restart | Process restart | Scans tmux + reads `workers.json`, recovers all workers |

### Error Paths

| Flow | Trigger | Behavior |
|------|---------|----------|
| Session missing | Message to non-existent worker | Bridge replies with error in Telegram |
| Worker dead | tmux session exited | Health check marks EXITED, visible in `/team` |
| Hook no chat_id | Hook fires but no `chat_id` file | Hook exits silently |
| Stale transcript | JSONL not updated recently | Hook sends health alert to `/alerts` endpoint |

## Process Constraints

These process-level GOALs constrain how agents work, not what the product does.

- **Facts before fixes** [GOAL-019]: Check logs and trace execution before writing any fix. Never guess at root cause.
- **Precise terminology** [GOAL-023]: Machine, host, node, worker, tmux session, Claude session, working directory, CWD — use terms consistently and precisely across all docs and code.
- **Single-source guidance** [GOAL-028]: Worker-facing docs teach only the P2P discovery path (`/workers?from=<name>` → `send_example`). Never reference internal endpoints in worker guidance.
- **Portable commands** [GOAL-029]: Commands serve managers, not infrastructure. Don't couple to deployment targets.

## Testing Requirements

- Write tests alongside features. Focus on end-to-end behavior, not scaffolding [SPEC-021].
- Both integration tests AND user acceptance tests are required [GOAL-013]. They are distinct: integration verifies wiring, acceptance verifies user-visible behavior.
- Use FAST mode during development. Run default mode before you commit. Run FULL mode before you push.
- Follow TDD: Red-Green-Refactor per increment.
- See `TEST.md` for mode definitions, commands, env vars, TDD workflow, and test inventories.

## Learnings

These capture operational gotchas not covered by SPEC.md. For spec-level rules, see `SPEC.md` directly.

### Env var propagation [SPEC-022]

Export env vars explicitly at each process boundary. Use `tmux set-environment`, not `tmux send-keys "export ..."`. Check all entry points: `hire()`, `restart()`, `_restart_dead_worker()`, `POST /workers`.

### Audit all code paths when adding config [SPEC-022]

When you make something configurable, search for all usages of the old hardcoded value. Verify all entry points handle the option consistently.

### Watchdog architecture [SPEC-031]

Two watchdog layers exist:
- **Internal:** `BridgeHealth` in Python — signal staleness, thread liveness, pool saturation checks every watchdog cycle (~4s). See SPEC-031.
- **External:** `bridge-watchdog.sh` via cron every 2min — hits `/health`, alerts via direct Telegram API (bypasses bridge).

If modifying either: test manually first, use `stdbuf -oL` for unbuffered output, add delays between kill and port check.

### Bridge lifecycle: always use Makefile or bridge.sh, never raw kill

Use the Makefile for all bridge operations:
```bash
make status              # check bridge state
make health              # watchdog, poll, dispatch health
make restart             # stop + start (the ONLY correct way)
make deploy              # lint → test → restart → verify
make dev                 # lint + fast tests (no restart)
make logs                # tail live bridge output
```

Or `bridge.sh` directly when needed:
```bash
./bridge.sh --node prod stop
./bridge.sh --node prod run
./bridge.sh --node prod status
```

**Never use `kill`, `pkill`, or `kill -9` on bridge processes.** The script tracks PIDs, cleans up tunnels, and preserves worker state. Raw kill skips all of that and causes outages.

**Deploying code changes:** Always `make deploy`. It enforces: lint → fast tests → restart → health check. Never restart manually after editing bridge.py.

**Deployment order for breaking changes:** restart the bridge (server) first, verify with `status`, THEN deploy hooks/clients. Never update consumers before the server is running the new code.

### Node credentials [SPEC-006]

Token env files live at `~/.config/claudecode-telegram/<node>.env`. The Makefile loads `prod.env` automatically. For manual use:
```bash
source ~/.config/claudecode-telegram/prod.env
TELEGRAM_BOT_TOKEN="$TELEGRAM_BOT_TOKEN" ./bridge.sh --node prod run
```

### tmux send race condition [SPEC-001]

Concurrent sends to the same tmux session interleave. Fix: per-session locks in `tmux_send_message()` serialize sends. Two subprocess calls (`send-keys -l text`, `send-keys Enter`) are not atomic.

### macOS vs Linux shell compatibility

| Operation | Linux (GNU) | macOS (BSD) |
|-----------|-------------|-------------|
| File size | `stat -c %s file` | `stat -f%z file` |
| Milliseconds | `date +%s%3N` | Not supported |
| sed in-place | `sed -i 's/a/b/'` | `sed -i '' 's/a/b/'` |
| grep -P | Supported | Not supported (use `grep -E`) |

Always use portable alternatives or a try-fallback pattern.

### Windows worker support (psmux)

Windows workers use psmux (tmux-compatible Rust implementation). The tmux commands are identical. The bridge handles platform differences:

| Concern | Linux/macOS | Windows |
|---------|-------------|---------|
| `send_example` | `echo ... \| tmux load-buffer -` | PowerShell pipe: `'...' \| tmux load-buffer -` |
| SSH shell | bash (default) | cmd.exe → wrapped in `powershell -NoProfile -Command` |
| Tool resolution | `command -v` | `Get-Command` |
| tmux env setup | `eval "$(tmux show-environment -s)"` | PowerShell `$env:VAR = (tmux show-environment VAR).Split('=',2)[1]` |
| Process check | `pgrep -P <pid>` | `Get-CimInstance Win32_Process \| Where-Object ParentProcessId` |
| `machines.json` | `os_family: "linux"` or `"darwin"` | `os_family: "windows"`, `home_root: "C:/Users/..."` |

Teleport TO Windows is not yet supported (teleport FROM Windows works via standard bridge API).

### Sed placeholders in conditionals

`sed` substitution is global — it replaces the placeholder in comparison strings too. Don't use conditionals in templates that reference the placeholder. Bake values directly.

### Test behavior, not scaffolding [SPEC-021]

Tests must verify actual behavior users care about. Don't test that code structure exists.

```bash
# BAD — tests scaffolding
test_bridge_starts() {
    curl -s /health/workers >/dev/null  # 200 OK, but doesn't prove workers run
}

# GOOD — tests behavior
test_tmux_mode_session_stays_alive() {
    curl -s /hire  # Create worker
    sleep 3
    tmux has-session -t claude-test-worker  # Still running?
}
```

### Bridge threading model

The bridge uses a structured threading model with bounded concurrency:

**Permanent threads** (always running):
| Name | What | Why |
|------|------|-----|
| `MainThread` | `HTTPServer.serve_forever()` | Accept webhook/API requests |
| `worker-watchdog` | `watchdog_loop()` daemon | Monitor worker health, restart dead workers |
| `tunnel-watchdog` | `TunnelManager._watchdog_loop()` daemon | Monitor tunnel/poll health |
| `tunnel-poll` | `TunnelManager._poll_loop()` daemon | Long-poll `getUpdates` (when polling) |

**Thread pools** (bounded, permanent):
| Name prefix | Workers | Purpose |
|-------------|---------|---------|
| `msg-N` | 8 | Process incoming updates (webhook or poll) |
| `task-N` | 4 | Short background tasks (typing indicators, learning reminders, transcript sync) |

**Conditional threads** (only when enabled):
| Name | When | What |
|------|------|------|
| `gmail-poller` | `GMAIL_ENABLED=1` | Poll Gmail for manager emails |
| `github-poller` | `BRIDGE_GHPOLL_ENABLED=1` | Poll GitHub for comments |

**Short-lived threads** (spawn on demand, daemon):
| Name | Trigger | Duration |
|------|---------|----------|
| `idle-scan` | Timer 1800s | Self-rescheduling 30min idle worker scan |
| `media-flush-{id}` | Timer 0.5s | Flush buffered media group photos/docs |
| `teleport-{worker}` | `/teleport` command | Duration of rsync+restart |
| `teleback-{worker}` | `/teleback` command | Duration of rsync+restart |
| `restart-all` | `/restart all` | Sequential restart cycle |

**Design rules:**
- ThreadPoolExecutors bound all message processing — no unbounded `Thread()` for updates.
- All daemon threads: no orphan threads block shutdown.
- ThreadingHTTPServer spawns per-request threads but handlers dispatch to pools immediately.
- Per-session `threading.Lock` serializes tmux sends (prevents interleaving).
- Connector locks guard shared log/state data.

Do NOT add new unbounded `Thread()` spawns. Use `_message_pool` for update handling and `_task_pool` for background tasks. Only create dedicated threads for permanent loops (like connectors).

### Logging and observability [SPEC-031]

All operational output uses `_log(level, component, message)` from `shared.py`. Never use bare `print()` for bridge operational messages — only for user-facing CLI output (e.g., PR review tool).

**Levels:** `_LOG_ERROR`, `_LOG_WARN`, `_LOG_INFO`, `_LOG_DEBUG`. Default minimum: INFO. Override: `BRIDGE_LOG_LEVEL=DEBUG`.

**Error suppression:** Use `_log_suppress(*exc_types, level=, tag=, msg=)` instead of `contextlib.suppress()` for any error path that could indicate operational issues. Only use bare `suppress()` for truly expected conditions (fd cleanup on shutdown, optional file reads).

**Health signals:** When adding a new subsystem or error path, wire `health.ok("signal")` on success and `health.error("signal")` on failure. Register any new permanent threads with `health.register_thread()`.

### HTTP API security model [SPEC-030]

See SPEC-030 for the full model. Key rules for agents:

- **Admin secret** (`BRIDGE_API_SECRET`) must NEVER be injected into worker env, hook env, or tmux env. Only the bridge process reads it.
- **New mutating endpoints** default to admin tier (`BRIDGE_API_SECRET` check required when external binding is active). Only downgrade to worker tier with explicit justification. On localhost, no per-request HMAC — same OS user means no isolation benefit (SPEC-030 explicit non-goal).
- **Classify first, then serve**: endpoint tier check runs before any request handling. New endpoints must be added to the tier classification in the handler, not just the route table.
- **External binding** (`BRIDGE_BIND != 127.0.0.1/::1`) refuses startup without `BRIDGE_API_SECRET`. Never weaken this check.
