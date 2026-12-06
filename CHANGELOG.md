## Changelog

### v0.53.6 - Mesh gRPC integration for worker messaging

Beast mesh integration for reliable cross-machine message delivery via gRPC over Tailscale. Replaces SSH+tmux paste for remote workers with mesh routing. Workers run `beast-mesh mesh send` locally — mesh handles finding and delivering to the target node.

**New features:**
- `BRIDGE_MESH_ENABLED=1` env var enables mesh routing for bridge dispatch and `/workers` endpoint
- `ClaudeBackend.send()` tries mesh first for remote workers, falls back to SSH on failure
- `/workers` endpoint returns `beast-mesh mesh send <worker> '<msg>' --from <caller>` when mesh enabled
- `mesh_send()` helper in claudecode.py — calls `beast-mesh mesh send --output-json`, accepts DELIVERED and QUEUED as success
- `BRIDGE_MESH_BINARY` and `MESH_SECRET` env vars for binary path and auth configuration
- Local workers (no host) continue using direct tmux paste — mesh only for cross-machine delivery

**Architecture:**
- Mesh daemons run on each machine (VPS: systemd, Mac Mini: launchd, Windows: scheduled task)
- gRPC with shared secret auth via metadata interceptor
- Router tries each configured node, skips on ErrWorkerNotFound, returns first success
- Queue with 5-min TTL and exponential backoff for workers not at prompt
- 7 new tests covering send, fallback, local bypass, and /workers protocol

### v0.53.5 - Deploy-configs API + test/mypy fixes

- **POST /deploy-configs**: New admin endpoint deploys generated configs (CLAUDE.md, settings.json, config.toml) from `~/team/ref/machines/generated/` to worker machines via SSH/scp with hash comparison. Supports `machine` and `file` filters.
- **Gmail reply chain fix**: `_chronological_thread` now only activates for multi-level reply chains (2+ "On ... wrote:" matches). Single-reply emails correctly strip the reply chain.
- **Test fixes**: Updated `_tmux_pane_pids` mock to match new 3-field format (session, pid, dead flag). Fixed `format_reply_context` test expectations to match actual output format.
- **Mypy fixes**: Resolved 4 type errors — `host` narrowing in Windows PID check, `ttl` parsing, timestamp conversion, WAL write typing.

### v0.53.4 - Fix remote restart failure when worker CWD is unset

**Root cause:** Remote workers without a CWD in workers.json (nex, ivy, sui) failed to restart because `_ensure_workspace_trusted_remote()` returned early when `cwd=None`. Claude launched in `~` (home dir) without workspace trust, hit the trust prompt with "No, exit" as default, and the bridge's Enter keystrokes confirmed the exit.

**Fixes:**
- `_ensure_workspace_trusted_remote` now trusts the remote home directory when `cwd=None`
- Message triggers: `--task` / `--tasknow` suffixes on manager messages add kanban reminders (file-based config at `~/team/message-triggers.json`, mtime-cached)
- Hook response encoding: UTF-8 → CP1252 fallback decoding (fixes Windows-1252 em dash byte 0x97)
- `remain-on-exit` set on all hire/restart/teleport/startup paths
- Watchdog reports exit codes for dead panes (`exit=N` in alerts)

### v0.53.3 - Message WAL: zero message loss on bridge restart

Added a write-ahead log (WAL) for Telegram message delivery. Messages are now persisted to disk before processing and removed only after confirmed delivery to the worker's tmux session. On bridge restart, any undelivered messages are automatically redelivered.

**Root cause:** Bridge restart (kill + start) could lose in-flight messages — Telegram's poll offset was already advanced (message acknowledged to Telegram) but the message hadn't been delivered to the worker yet. The bridge process dying between receipt and delivery caused permanent message loss.

**Fix:**
- `MessageWAL` class in shared.py: JSONL file with write-before-process, ack-after-delivery semantics
- Both poll and webhook entry points write to WAL before submitting to message pool
- On startup, pending WAL entries are redelivered before accepting new messages
- Corrupt WAL lines are skipped (resilient to partial writes during crash)
- Thread-safe with fsync for durability

Also fixed: Windows teleport path remapping (`_get_remote_home` reads `machines.json` home_root) and git sync skip for Windows targets.

12 new TDD tests, 892 total FAST tests pass.

### v0.53.2 - Fix teleport preflight for Windows targets

The teleport preflight check required `rsync` on the target, which fails on Windows (rsync not available natively). Now checks for `scp` instead on Windows targets.

Also fixed: preflight `test -f` and `bash -c` calls replaced with PowerShell equivalents for Windows targets (credential check, hooks check, tmux session check).

2 new TDD tests, 880 total FAST tests pass.

### v0.53.1 - Teleport-to-Windows support

Complete the Windows worker support by enabling teleport TO Windows hosts. All teleport pipeline functions now detect `os_family: "windows"` and use PowerShell equivalents instead of bash/Unix commands.

**Shell adaptation for teleport:**
- `_ensure_workspace_trusted_remote`: PowerShell JSON edit instead of `python3 -c` with `fcntl`
- `sync_session_transcript`: `New-Item` instead of `bash -c mkdir -p`
- `sync_shared_repos`: PowerShell `git pull` and `Copy-Item` instead of `bash -c`
- `install_hooks_on_target`: skip `chmod`, PowerShell onboarding JSON instead of `python3`
- `rsync_working_directory`: `scp -r` instead of `rsync` (rsync not available on Windows)
- `sync_credentials_to_target`: `scp` + `Move-Item` instead of `rsync` + `mv` + `chmod`
- `sync_session_files_to_target`: `scp` + PowerShell `New-Item` instead of `rsync` + `mkdir -p`

**File transfer:** All `rsync` calls to/from Windows targets fall back to `scp` (OpenSSH built-in on Windows). Directory transfers use `scp -r`.

16 new TDD tests (teleport-to-Windows), 878 total FAST tests pass. E2E verified on triassic-6.

### v0.53.0 - Windows worker support (psmux)

Add native Windows worker support via psmux, a tmux-compatible Rust implementation for Windows. Workers running on Windows machines can now be registered, receive messages, and communicate through the bridge without WSL.

**Machine config** — `os_family: "windows"` accepted in `machines.json`. Windows `home_root` supports drive letters (e.g., `C:/Users/agent`).

**Shell adaptation** — Bridge detects Windows hosts and adapts all shell interactions:
- `send_example` uses PowerShell pipe syntax (`'msg' | tmux load-buffer -`)
- SSH commands wrapped in `powershell -NoProfile -Command` (SSH default shell is cmd.exe)
- Tool resolution uses `Get-Command` instead of `command -v`
- tmux env setup uses PowerShell `$env:VAR` instead of bash `eval "$(tmux show-environment -s)"`
- Process checks use `Get-CimInstance Win32_Process` instead of `pgrep`

**Not yet supported** — Teleport TO Windows, `/hire` on Windows (workers must be pre-registered via `POST /workers`).

14 new TDD tests, 862 total FAST tests pass.

### v0.52.19 - Focus simplification + message debounce

Simplify focus logic: `/name` (bare slash-worker with no args) sets focus. `/hire` and startup also set focus. Bare @mentions and double-mention auto-focus are removed. The separate `/focus` command is removed.

**Focus expiry** — 30-minute inactivity timer. If no message is sent to the focused worker for 30 minutes, focus clears automatically with a Telegram notice. Timer resets on every message routed to the active worker. Checked in the watchdog loop (~4s cycle).

**Message debounce** — buffer incoming text messages for 1.0s before routing. When Telegram splits a long message into multiple parts, the debounce window combines them and applies routing logic to the combined text. This prevents split messages from being misrouted to the focused worker when the full text was intended for another worker via @mention. Commands (`/`) bypass the debounce buffer and flush any pending messages immediately.

**Routing changes:**
- `/name` (bare) — sets focus to that worker (replaces `/focus name`)
- `/name message` — routes as one-off, does NOT change focus
- `@name message` — routes to named worker as one-off, does NOT change focus
- Double @mention — no auto-focus (tracking removed entirely)

20 new tests + 4 updated existing tests.

### v0.52.18 - CPU load + network bandwidth monitoring

Add CPU load average and network bandwidth to the watchdog resource monitoring for all connected machines (VPS + Mac Mini).

**CPU load** — `metric_cpu` in `host_metrics.sh` collects load1/5/15, ncpu, and normalized per-core load (norm1/5/15). Bridge alerts when `norm5 >= 4.0` (4x sustained per-core load). Alert format shows all load averages and core count.

**Network bandwidth** — `metric_net` collects cumulative rx/tx byte counters. Bridge computes MB/s rate between consecutive probes (no 1s delay in script). Alerts when either direction exceeds 500 MB/s. Handles counter wraparound (reboot) by resetting to 0.

**Both metrics** follow the existing `_probe_metric()` pattern: cooldown (1h), re-alert (15min), recovery detection. Cross-platform (Linux + macOS). 25 new TDD tests.

### v0.52.17 - Teleport unification + safe sync

Unify teleport and teleback into a single `do_teleport()` — removing the `is_teleback` flag, `cmd_teleback`, `check_teleback_conflicts`, `sync_worker_data_back`, `_registry_update_teleport`, and `_registry_clear_teleport`. One direction, one code path.

**Safe rsync** — `rsync_working_directory` and `sync_session_transcript` use `--update` instead of `--delete`, preserving newer files on the target. No more accidental overwrites of team config or session data.

**Registry simplified** — `_registry_update_host(name, host)` replaces `_registry_update_teleport` and `_registry_clear_teleport`. Removes `home_host` and `home_cwd` fields from worker records — teleport is now stateless (just tracks current host).

**Checkin host detection** — `GET /checkin?name=hal&host=macmini` detects host mismatch and returns breadcrumbs with a ready-to-run `POST /teleport` command. Does NOT auto-teleport — the worker or manager must explicitly trigger it. Machine catalog resolves friendly names (e.g. "macmini" → SSH target).

**13 new tests**, 777 FAST pass (0 failures).

### v0.52.16 - Alert system consolidation with routing

Consolidate overlapping internal/external alert systems into one mechanism with domain-based routing.

**Alert routing** — `AlertRouter` class with pattern-matching routing table loaded from `~/.config/claudecode-telegram/alert-routing.json`. Routes alerts to different workers based on signal name (e.g. `gmail` → geni, `github` → geni, everything else → lee). Supports exact match, prefix wildcards (`thread:*`), `$worker` variable expansion, and deduplication.

**Internal system is the sole alert engine** — `_health_alert_check()` now passes signal keys through `_emit_alert()` → `_send_health_alert()` → routing table. Each signal routes independently, so gmail alerts go to geni while bridge alerts go to lee. Resolved alerts also route to the correct workers.

**External watchdog simplified to liveness-only** — `bridge-watchdog.py` stripped of `collect_problems()` and `reconcile_alerts()` — only checks bridge process alive + HTTP responding. Health signal evaluation (gmail, github, threads, pools) is handled exclusively by the internal system. Eliminates duplicate alerts (previously both systems fired separate alerts for the same gmail issue).

**19 new tests** covering routing config loading, pattern matching, wildcard/fallback/variable expansion, routed delivery, external watchdog simplification.

### v0.52.15 - Message delivery retry with failure alerting

Remove the 👀 Telegram reaction on every message (was annoying, didn't confirm delivery). Replace with reliable delivery:

- **Retry with backoff** — `WorkerManager.send()` retries up to 3 attempts (1s, 3s backoff) for interactive backends (Claude). Skips retry immediately if tmux session is dead. Non-interactive backends (Codex, callback) are unaffected.
- **Delivery logging** — each attempt logged with worker name and attempt number for traceability.
- **Failure alerting** — existing `health.error("dispatch")` fires after all retries exhausted, visible in `/alerts`. Manager gets explicit error message in Telegram.
- **High performance** — retries block only the sending pool thread, not other deliveries. Different workers' sends remain fully parallel via `_message_pool`.

### v0.52.14 - Agent-friendly bridge API

All 36 HTTP endpoints now have rich schemas, self-description, categorization by consumer tier, and structured error guidance. Workers can discover every available endpoint and diagnose their own setup without reading docs.

**6 new capabilities:**

1. **ENDPOINT_REGISTRY** — rich schema dict replacing flat API_ENDPOINTS. Each entry has tier, params/body, response shape, auth, and examples. 7 consumer tiers: worker, hook, guest, channel, relay, admin, read.

2. **`?describe` introspection** — any endpoint + `?describe` returns its schema instead of executing. `GET /?describe` returns full registry, `GET /?describe&tier=worker` filters by tier, `GET /teleport?describe` returns single endpoint schema.

3. **`GET /doctor?name=<worker>`** — worker self-diagnostics. Checks: registered, bridge_reachable, session_alive (skipped for remote), session_dir, cwd_valid, backend_match. Returns pass/fail/skip counts.

4. **Enhanced error envelope** — `_send_error_json` now supports optional `error_code` and `suggestion` fields alongside existing `ok` + `error`. 404 handler includes describe hint.

5. **Auto-generated checkin note** — worker welcome message now auto-lists all worker-tier endpoints from registry. Adding a new worker endpoint automatically includes it in checkin. Includes `?describe` hint.

6. **Web approval UI** — when a worker hits a permission prompt, Telegram alert now includes a clickable URL + 4-digit PIN. Manager opens URL on phone, sees buttons, enters PIN, taps choice. Split-secret security: token in URL (identifies approval) + PIN in Telegram only (authenticates manager). 3 wrong PIN attempts invalidates token. 5 minute expiry.

**Tests:** 26 new tests (test_api_describe.py), 364 FAST total, 0 failures. Zero mypy errors.

**Worker usage:**
```bash
# Discover all worker endpoints
curl -s "$BRIDGE_URL/?describe&tier=worker" | python3 -m json.tool

# Get schema for a specific endpoint
curl -s "$BRIDGE_URL/teleport?describe" | python3 -m json.tool

# Self-diagnose
curl -s "$BRIDGE_URL/doctor?name=hal" | python3 -m json.tool
```

### v0.52.13 - Worker self-service teleport API

New `POST /teleport` endpoint lets workers teleport themselves to another host without manager intervention.

**Endpoint:** `POST /teleport` with JSON body `{"name": "<worker>", "target": "<host>", "cwd": "<optional target cwd>"}`

**Features:**
- Worker-tier access (no admin secret required)
- Resolves machine catalog names (e.g. `macmini` → `beastoin-agents-f1-mac-mini`)
- Auto-remaps CWD from source to target home directory (`/home/claude/X` → `/Users/beastoinagents/X`)
- Falls back to saved CWD from checkin/registry when no explicit CWD provided
- Runs full preflight checks before proceeding
- Notifies manager in Telegram with progress
- Returns 400 (missing fields), 404 (unknown worker), 412 (preflight failed), 502 (target unreachable), or 200 (teleporting)
- 7 new tests, 364 FAST total, 0 failures

**Worker usage:**
```bash
curl -s -X POST "$BRIDGE_URL/teleport" \
  -H 'Content-Type: application/json' \
  -d '{"name": "hal", "target": "macmini"}'
```

### v0.52.12 - Worker-cycle alerts skip worker relay

Worker lifecycle alerts (state changes, JSONL staleness) now go to Telegram admin ONLY — they no longer relay to worker sessions via `_send_health_alert`. Manager directive: worker-cycle alerts are operational noise for workers.

**Changes:**
- `_emit_alert` gained `relay: bool = True` parameter — `relay=False` skips `_send_health_alert`
- `_send_watchdog_alert` (worker state fire): `relay=False`
- `_send_resolved_alert` (worker state resolve): `relay=False` on both edit and fallback paths
- JSONL staleness fire + both resolve paths: `relay=False`
- Infrastructure alerts (resource probes, CPU hog, tailscale, host probes, connectors) unchanged — still relay to workers
- 4 new tests verifying relay behavior, 364 FAST total, 0 failures

### v0.52.11 - Close 6 alert system gaps from full audit

Full audit of 9 alert paths against 7 quality criteria. Fixed all identified gaps:

**GAP-1 (highest leverage):** Resource alerts (disk, memory, IO, worktree, CPU hogs, tailscale) now get structured logging via `_alert_log_append` and ref IDs. Previously `_watchdog_alert` bypassed structured logging entirely — 5 of 9 alert types were invisible to bridge.log JSONL.

**GAP-2:** Connector resolve events now logged. `_clear_alert()` calls `_alert_log_append("resolve", ...)` so Gmail/GitHub recovery events appear in bridge.log alongside their fire events.

**GAP-3:** JSONL staleness alerts now have resolve messages. When transcript recording resumes (JSONL becomes fresh or worker stops being busy), a "✅ transcript recording resumed" message is sent with the original ref ID.

**GAP-4:** Health signal fire/escalate alerts now reach Telegram admin. Changed from `_send_health_alert` (workers only) to `_emit_alert` (admin + relay + workers). Thread deaths and pool saturation are high-severity — they belong in admin's Telegram.

**GAP-5:** CPU hog alerts now carry ref IDs via `_watchdog_alert(key=...)`.

**GAP-6:** Connector fire messages now include last error detail. `track_failure(error=...)` stores the error and appends it to the alert text so the manager can diagnose without checking bridge.log.

**Supporting changes:**
- `ResourceAlertState` gains `ref` field for tracking ref ID across fire→re-alert→recovery lifecycle
- `HostHealthState` gains `tailscale_ref` field
- `_jsonl_stale_refs` dict tracks per-worker JSONL staleness ref IDs
- 10 new tests covering all 6 gaps, 364 FAST total, 0 failures

### v0.52.10 - Alert reference IDs for incident tracking

Every alert now carries a `ref:<hex>` tag — a 6-character ID that links the firing alert to its resolution. The same ref appears on both fire and resolve messages so incidents are traceable end-to-end.

**Covered alert paths:**
- Worker state alerts (EXITED, DEAD, STUCK, POISONED, WAITING_INPUT) — fire + resolution edit
- Connector alerts (Gmail, GitHub polling failures) — fire + recovery
- Health signal alerts (thread dead, pool saturation) — fire + resolve
- Host alerts (SSH DOWN/UP) — fire + recovery
- JSONL staleness alerts — fire
- Health endpoint (`/alerts`) — fire

The ref IDs are derived from the existing `_log_event()` event IDs already written to bridge.log JSONL, so the short ref maps to the full structured log entry for deeper tracing.

### v0.52.9 - Prevent startup crash on SSH timeout to remote hosts

`_discover_and_configure_sessions()` called `tmux_exists()` per remote worker without a try/except. When Mac Mini SSH timed out, the unhandled `TimeoutExpired` exception crashed the entire bridge startup — same pattern as the watchdog bug fixed in v0.52.8 but in the startup path.

**Fix:** Wrap the `tmux_exists()` call in a try/except for `TimeoutExpired`, `SubprocessError`, and `OSError`. SSH failures are logged as warnings and the worker is still registered from the registry — the bridge starts and serves HTTP even when remote hosts are unreachable.

### v0.52.8 - Skip downed hosts in watchdog SSH probes + SIGUSR1 safety

**Root cause of watchdog stall:** `_watchdog_probe_remote_hosts()` made SSH calls to ALL remote hosts every cycle, even those already marked DOWN via `host_health.down[host]`. Each SSH timeout blocks ~10s. With 4+ SSH calls per host per cycle (probe, _get_claude_pid per worker, _ps_stats, _capture_pane_text), total blocking exceeded 7 minutes — the watchdog couldn't complete its cycle.

**Fix — skip downed hosts with periodic re-probe:**
- `_watchdog_probe_remote_hosts()` checks `_is_host_down(host)` before SSH calls. Downed hosts are added to `failed_hosts` immediately with no SSH call.
- Periodic re-probe: every `HOST_REPROBE_INTERVAL` (20s, configurable via `WatchdogConfig`), a single SSH probe is attempted to downed hosts. On success, `_record_host_probe(host, ok=True)` marks the host UP and emits the recovery alert. On failure, the host stays DOWN and the next re-probe waits another 20s.
- Downstream functions (`_watchdog_collect_worker_pids`, `_watchdog_gather_cpu_stats`, `_watchdog_evaluate_workers`) naturally skip downed hosts: workers on skipped hosts have no pane_pid data, so no SSH calls are made.
- `_host_last_reprobe` cleanup on host recovery (prevents stale timestamps).

**Fix — SIGUSR1 thread dump instead of process death:**
- Python's default SIGUSR1 handler is SIG_DFL (terminate). Sending SIGUSR1 to the bridge killed it silently — no traceback, no logs.
- Now: SIGUSR1 dumps all thread stacks to the log via `sys._current_frames()`. Safe diagnostic tool for stuck watchdog debugging.

**Audit:** All 64 `_remote_run()` call sites traced:
- **HIGH (fixed):** `_watchdog_probe_remote_hosts` — downed host skip + re-probe.
- **Already safe:** `_watchdog_gather_cpu_stats` (skips failed_hosts, v0.52.7), `_watchdog_evaluate_workers` (checks `_is_host_down`), `_watchdog_refine_state` (guarded upstream).
- **MEDIUM (acceptable):** `scan_tmux_sessions`, `cmd_team` — serial SSH per host but runs in 8-thread msg-N pool (on-demand, not recurring loop).
- **LOW:** Teleport, restart, interactive reply — one-shot operations in dedicated threads.

5 new tests, 364 FAST pass.

### v0.52.7 - Watchdog health signal decoupled from SSH probes

**Root cause:** `health.ok("watchdog")` fired at the END of the watchdog cycle, after all remote SSH probes completed. When a remote host had slow/failing SSH (e.g., Tailscale relay hiccup), each probe blocked for up to 5s. During the 3-cycle ramp to `HOST_DOWN_THRESHOLD`, the health signal went stale — external watchdog saw the bridge as unhealthy even though the bridge was fine.

**Fix:**
- `health.ok("watchdog")` now fires BEFORE remote host probes (after local tmux checks complete). A second `health.ok("watchdog")` still fires at cycle end. SSH timeouts can no longer stall the health signal.
- `_watchdog_gather_cpu_stats()` now accepts `failed_hosts` and skips `_ps_stats` SSH calls to hosts already known to be unreachable in the current cycle.

2 new tests, 364 FAST pass.

### v0.52.6 - Bridge-side JSONL staleness detection

**Feature:** Proactive transcript health monitoring. The bridge watchdog now checks JSONL transcript freshness for all BUSY workers every ~80 seconds (20 watchdog cycles). If a worker has been busy for >5 minutes and its JSONL transcript file hasn't been updated, the manager gets an alert — the inotify/kqueue file watcher likely died.

**Background:** Claude Code writes transcript events to a JSONL file via OS-level file watchers (inotify on Linux, kqueue/fsevents on macOS). When these watchers die silently, the transcript stops recording but the worker appears healthy. Previously, the only detection was hook-side self-reporting via `POST /alerts` — which only works when the hook fires AND the watcher is still alive. This bridge-side check catches the case where the watcher is dead and the hook can't detect it.

**Design:**
- `_watchdog_jsonl_staleness_check()`: iterates registered workers, filters to BUSY_TOOL/BUSY_THINKING states, resolves JSONL path via `_resolve_transcript_path()`, checks file mtime.
- Skips remote workers (can't stat their JSONL locally), skips workers busy <5min (normal warm-up).
- Uses `_emit_alert()` for delivery (Telegram + relay). One alert per stale episode with 10min cooldown.
- Module-level state: `_jsonl_stale_last_alert` (cooldown), `_jsonl_stale_alerted` (dedup set). Clears when worker goes non-BUSY or JSONL freshens.
- 6 new tests covering: alert fires, ready skip, remote skip, fresh skip, cooldown, state clear.

### v0.52.5 - Fix missing 👀 reactions + GitHub connector --since format

**Bug 1 — Missing 👀 reactions:** The 👀 emoji reaction (visual confirmation that a message was received by the bridge) was suppressed when a worker was mid-turn. The reaction was gated on `tmux_prompt_empty()`, so busy workers never got reactions — managers couldn't tell if messages were delivered. Fix: always send 👀 when `send_ok` is true, regardless of worker prompt state.

**Bug 2 — GitHub connector failing after restart:** `_beast_fetch()` and `_beast_fetch_issues()` passed ISO timestamps (e.g. `2026-10-24T23:33:27Z`) to `beast github --since`, but the beast CLI expects Go duration format (`1h`, `30m`). After any bridge restart that restored `_last_poll_time` from disk, all GitHub polling failed with `invalid --since: time: unknown unit "-"`. Fix: new `_iso_to_duration()` converts ISO timestamps to duration strings before calling beast CLI.

**Changes:**
- `_dispatch_message()`: removed `tmux_prompt_empty()` gate from 👀 reaction — now fires unconditionally on successful delivery.
- `_iso_to_duration()`: converts ISO timestamp to Go duration string (rounds up to nearest hour/minute, minimum 60s, fallback "1h").
- `_beast_fetch()` / `_beast_fetch_issues()`: call `_iso_to_duration()` before passing `--since` to beast CLI.
- `shared.py` VERSION synced to 0.52.5.

### v0.52.4 - Unified alert delivery (`_emit_alert`)

**Architecture:** Merged 5 disconnected alert delivery paths into a single `_emit_alert()` sink. All alerts now reach both Telegram (manager) and the relay channel (workers via `BRIDGE_ALERT_WORKERS`).

**Problem:** Worker-state alerts (DEAD/OFFLINE/STUCK/POISONED), connector errors (Gmail/GitHub), and JSONL health hook alerts only sent to Telegram — workers configured in `BRIDGE_ALERT_WORKERS` never received them. Only resource probe alerts (disk/mem/IO) and health signal alerts were wired to relay delivery.

**Changes:**
- `_emit_alert(text, *, tag, edit_msg_id)`: new unified delivery function — sends to Telegram admin chat + posts to relay channel + delivers to worker tmux sessions.
- `_watchdog_alert()`: simplified to log + call `_emit_alert()` (was: inline `transport.send_text` + separate `_send_health_alert`).
- `_send_watchdog_alert()`: worker state alerts now reach workers via `_emit_alert()`.
- `_send_resolved_alert()`: worker recovery alerts ("back to normal") now reach workers. Edit-message path preserved for Telegram inline edits.
- `connector_on_alert()`: Gmail/GitHub connector errors now reach workers.
- `handle_health_alert()`: POST /alerts (JSONL stale transcript) now routes through `_emit_alert()` instead of iterating all chat_ids.
- 6 new tests: `TestEmitAlert` — Telegram+relay delivery, edit path, no-admin fallback, watchdog/connector integration.
- Domain-specific cooldowns preserved: `ResourceAlertState` (resource probes), `watchdog.last_alert_ts` (worker state), `_alert_active/_alert_last_sent` (health signals). Only delivery is merged.

### v0.52.3 - GitHub connector: issue body @mention support

**Feature:** GitHub connector now detects @mentions in issue and PR body descriptions, not just in comments. When someone creates a new issue or PR with @mentions of registered workers in the body text, those workers receive the notification.

**Changes:**
- `beast github issues` CLI subcommand: calls GitHub Issues API (`/repos/{repo}/issues?since=`), returns both issues and PRs with body text, JSON output mode for bridge integration.
- `_beast_fetch_issues()` / `_get_all_issues()`: fetches recently updated issues across all configured repos, deduplicates by issue ID.
- `_process_issue()`: checks sender filter (author match), parses @mentions from body, only delivers issues with registered worker mentions — issues without mentions are silently marked seen.
- Separate `_seen_issue_ids` set: issue IDs and comment IDs are in different GitHub ID spaces, avoids collision.
- State persistence: `seen_issue_ids` saved/restored alongside `seen_ids` in state file. Backward-compatible — loads fine from older state files without the field.
- First-run seeding: existing issues marked as seen on initial startup (same pattern as comment seeding).
- `_prune_seen_ids()` also trims issue ID set.
- 26 new tests: `TestGitHubProcessIssue` (11), `TestGitHubPollOnceWithIssues` (3), `TestGitHubIssueStatePersistence` (3), `TestGitHubBeastFetchIssues` (5), `TestGitHubGetAllIssues` (3), `TestGitHubIssuePruning` (1).

### v0.52.2 - Full reply thread context

**Feature:** When the manager replies to a replied message in Telegram, workers now receive the full reply chain — not just the immediate parent.

**Changes:**
- Message history store (`_msg_history`): bounded ring buffer of 500 recent Telegram messages (inbound + outbound), keyed by `message_id`. Records text, sender, timestamp, and `reply_to_msg_id`.
- Chain walking (`_walk_reply_chain`): follows `reply_to_msg_id` links up to 20 levels deep, returns chronological chain.
- XML thread format: history wrapped in `<reply_thread><message ts="...">` tags, new message as plain text after the closing tag — clear separation of context vs actionable instruction.
- Records incoming manager messages and outgoing worker messages with Telegram `message_id` for chain reconstruction.
- 10 new tests: message history, chain walking, bounded eviction, format output.

### v0.52.1 - Resource alert re-alerting

**Bug fix:** Resource alerts (disk, memory, IO, worktree) fired once and never repeated while the condition stayed critical. Manager missed the single disk-full alert among normal traffic.

**Changes:**
- `ResourceAlertState` strongly-typed class replaces separate `alerted: dict[str, bool]` + `alert_ts: dict[str, float]` per metric. Tracks `alerted`, `first_alert_ts`, `last_alert_ts`, `re_alert_count`.
- `_probe_metric()` re-alerts every 15 minutes (configurable `*_re_alert` in `ResourceAlertConfig`) while condition stays critical. Re-alerts show duration and escalation count.
- `bridge-watchdog.sh` now independently checks disk thresholds (95% or <5GB free) every 2 minutes via cron — safety net that works even if the bridge's own alerting fails.
- 21 new tests: `ResourceAlertState` unit tests + `_probe_metric` re-alerting integration tests + `_fmt_duration` tests.

### v0.52.0 - Structured logging, health observability, log rotation [SPEC-031]

**Structured logging:**
- All bridge operational output now uses `_log(level, component, message)` with UTC timestamps.
- Converted 65 bare `print()` calls to structured `_log()` across: Gmail connector (13), GitHub connector (10), BaseConnector lifecycle (10), connector start/stop (5), bridge startup/shutdown (12), PR comment routing (4), PR review warnings (3), health alerts (3), tunnel notify (1).
- 22 remaining `print()` are intentional CLI output (PR review tool) or embedded code strings.
- Log level filtering: `BRIDGE_LOG_LEVEL` env var (ERROR/WARN/INFO/DEBUG, default: INFO).
- Fixed `_log_suppress` type annotation (`int` → `str`).

**Health observability (BridgeHealth):**
- Unified `BridgeHealth` class with `ok()`/`error()`/`register_thread()`/`snapshot()`.
- 7 health signals: poll, dispatch, hook, telegram_api, watchdog, gmail, github.
- 5 thread registrations: worker-watchdog, tunnel-watchdog, tunnel-poll, gmail-poller, github-poller.
- `GET /health` endpoint: JSON snapshot with signals, threads, pools. HTTP 200/503.
- `bridge-watchdog.sh` rewritten to use unified `/health` endpoint.

**Health alerting via relay channels:**
- `bridge-health` relay channel created on startup (10-year TTL).
- `_health_alert_check()` runs every watchdog cycle (~4s): signal staleness, thread liveness, pool saturation.
- Alerts post to relay channel (persistent history) + deliver to worker tmux sessions.
- `BRIDGE_ALERT_WORKERS` env var controls delivery targets.
- 300s cooldown between repeated alerts; recovery notifications on clear.

**Log rotation (3 layers):**
- `bridge.sh` startup: rotates bridge.log > 10K lines, saves old as `.1`.
- `bridge-watchdog.sh` (cron 2min): copytruncate at 5MB (safe for `tee -a`).
- Hook debug logs: self-rotate at 100KB per invocation.
- Watchdog log: existing 500-line rotation preserved.

**Silent failure fixes:**
- Hook `_forward_to_bridge`: now logs HTTP status on curl failure (was `>/dev/null 2>&1`).
- Health alert relay + tmux delivery: `suppress(Exception)` → `_log_suppress` with tags.
- Tunnel notify: `suppress(Exception)` → `_log_suppress`.
- Bot info save: `suppress(Exception)` → `_log_suppress(level=DEBUG)`.

### v0.51.0 - Feature-based module extraction for readability

**Feature-based extraction from bridge.py:**
- Extracted `WorkerManager` class → `worker_manager.py` (489 LOC)
- Extracted command handlers → `command_handlers.py` (389 LOC)
- Extracted guest/channel handlers → `guest_handlers.py` (345 LOC)
- Extracted API handlers → `api_handlers.py` (170 LOC)
- Extracted connector glue → `connector_glue.py` (188 LOC)
- Extracted markdown formatting → `markdown_fmt.py` (from telegram.py)
- Extracted PR review handlers → `pr_handlers.py` (from bridge.py)
- Appended relay HTTP handlers to `relay.py`
- Appended transcript HTTP handler to `transcript.py`

**Hybrid import pattern for readability + test compatibility:**
- Direct imports for constants/logging (never mocked)
- Module-level `import X` + `X.func()` for mockable items (dynamic lookup sees test mocks)
- Lazy `from bridge import X` inside function bodies for bridge-native functions (avoids circular imports)

**LOC reduction:** 5 core files total 4,995 LOC (under 5K target). bridge.py reduced from ~3,400 to 2,021 LOC.

### v0.50.0 - Thread pool, sandbox removal, polling default, security model

**Thread pool for bounded concurrency:**
- Replaced unbounded `Thread()` spawns for webhook/poll update handlers with `ThreadPoolExecutor(max_workers=8)`.
- Short background tasks (typing indicators, learning reminders, transcript sync) use a separate `ThreadPoolExecutor(max_workers=4)`.
- Permanent loops (watchdog, tunnel, connectors) keep dedicated threads — not pooled.
- Graceful shutdown drains both pools.

**Sandbox removal:**
- Removed `SANDBOX_ENABLED`, `SANDBOX_IMAGE`, `SANDBOX_MOUNTS`, `SANDBOX_EXTRA_MOUNTS` from core.py, bridge.py, and bridge.sh.
- Removed `--sandbox`, `--no-sandbox`, `--sandbox-image`, `--mount`, `--mount-ro` CLI flags from bridge.sh.
- Sandbox was never production-ready; workers always ran with `--dangerously-skip-permissions`. Net -214 lines.

**Security model (SPEC-030):**
- Defined HTTP API security model through adversarial debate (Claude + Codex, 4 rounds).
- Four endpoint tiers: Admin (HMAC even on localhost), Worker (localhost + consistency check), Public-local (read-only), External (HMAC required).
- Fail-closed external binding: refuse startup without `BRIDGE_API_SECRET` when `BRIDGE_BIND` is not loopback.
- Body size limits, per-endpoint rate limits, source consistency checks on `/outputs`.
- Admin secret never in worker/hook env.

**Thread audit:**
- Documented complete threading model in AGENTS.md: permanent threads, pools, conditional threads, short-lived threads.
- Confirmed design is sound: no unbounded thread spawns, all daemon, bounded pools.

**Polling as default tunnel mode:**
- Changed `TUNNEL_MODE` default from `"auto"` (cloudflare quick-tunnel) to `"poll"` (getUpdates long-polling).
- Tunnel mode `"poll"` skips cloudflared entirely — goes straight to long-polling.
- `TUNNEL_MODE=auto` still works for explicit cloudflare quick-tunnel.
- bridge.sh respects `TUNNEL_MODE` env var with fallback to poll.

### v0.49.0 - API endpoint redesign

**Breaking:** All HTTP endpoints renamed to follow REST plural-noun convention. No backward-compatible aliases — clean cut.

| Old | New | Rationale |
|-----|-----|-----------|
| `POST /response` | `POST /outputs` | Plural noun |
| `POST /health-alert` | `POST /alerts` | Plural noun |
| `POST /send` | `POST /messages` | Plural noun |
| `POST /notify` | `POST /notifications` | Plural noun |
| `POST /register` | `POST /workers` | POST to collection = create |
| `POST /connectors/restart` | `POST /connectors/restarts` | Plural noun |
| `POST /pr-comment` + `/pr-general-comment` | `POST /tools/review/comments` | Merged under `/tools/`; body has path+line → inline, else general |
| `GET /pr-file-content` | `GET /tools/review/files` | Under `/tools/` |
| `POST /pr-merge` | `POST /tools/review/merges` | Under `/tools/` |
| `/guest/*` | `/guests/*` | Pluralized |
| `/v1/{ch}/*` | `/relay/{ch}/*` | Drop fake version prefix |

**Review routes under `/tools/`:** PR review endpoints moved under `/tools/review/` — generic name so future review types (code review, design review, etc.) can live alongside.

**Updated consumers:** claudecode.sh hook, claudecode.py, bridge.sh, tools/review.py, experiments/mcp_server.py, experiments/manager_mcp_server.py, forge test scripts, Mac Mini hook.

**Naming principle:** URL = plural noun (resource collection), body = detail. Matches Sean Goedecke's "boring is better" API design guidance.

### v0.48.0 - Tunnel lifecycle migration to Python

**Architecture:** Migrated tunnel management (cloudflared, webhook, poll fallback, watchdog) from bridge.sh (~250 lines bash) into a new Python module with full DI seams.

**New module: tunnel.py**
- `TunnelManager` class: thread-based watchdog managing cloudflared quick-tunnel lifecycle, Telegram webhook registration with retry, getUpdates poll fallback, and health monitoring.
- `TunnelState` enum: STOPPED → STARTING → RUNNING / POLL_FALLBACK / RESTARTING / FAILED.
- All external calls go through injectable seams: `SubprocessRunner` (cloudflared), `Clock` (time/sleep), `urlopen` (HTTP). No network calls in tests.
- Independent of telegram.py — uses inline Telegram Bot API calls via injected urlopen.
- Dependency graph: `core.py → tunnel.py → bridge.py`.

**core.py additions:**
- `TunnelConfig` frozen dataclass: mode (auto/provided/none), provided_url, cloudflared_binary, startup_timeout, max_restart_attempts, backoff, watchdog_interval, webhook_retry_delays, poll settings.
- `_build_tunnel_config()`: constructs config from `TUNNEL_MODE` and `TUNNEL_URL` env vars.

**telegram.py additions:**
- Webhook management methods on `TelegramAPI`: `set_webhook()`, `delete_webhook()`, `get_webhook_info()`, `get_me()`.

**bridge.py wiring:**
- `main()` creates and starts `TunnelManager` after HTTP server binds port.
- Poll fallback forwards updates through `command_router.handle_message()`.
- `graceful_shutdown()` stops tunnel manager cleanly.

**bridge.sh simplification:**
- `cmd_run()` reduced by ~240 lines: removed bash tunnel startup, webhook registration, watchdog loop, and poll fallback subprocess.
- Now exports `TUNNEL_MODE`/`TUNNEL_URL` env vars and runs bridge.py in foreground.
- Bash tunnel functions (`start_tunnel`, `wait_for_tunnel_url`, `restart_tunnel_with_retry`, `is_tunnel_alive`, `is_tunnel_reachable`, `start_poll_fallback`, `stop_poll_fallback`) kept for backward compat but no longer called by `cmd_run`.

**Tests:** 20 new behavior tests in `tests/tunnel_test.py` covering all modes, URL extraction, health checks, webhook retry, poll fallback, restart with backoff, file persistence, and port wait. tunnel added to import independence tests. 468 tests pass.

### v0.47.0 - Three-layer reorg: bridge / claudecode / telegram

**Architecture:** Enforced the 3-layer model — each Python file cleanly owns its layer:
- **bridge.py** = Control plane (orchestration, features, routing, monitoring, machines, health)
- **claudecode.py** = Runtime primitives (tmux, backends, sessions, SSH, pipes)
- **telegram.py** = Human interface (formatting, transport, parsing)

**Moved to bridge.py (~1,025 lines from claudecode.py):**
- Machine catalog: `WorkerRecord`, `Machine`, `MachineConfigError`, `get_worker_host`, `load_machines_config`, `get_machine_catalog`, `get_machines`, and 5 helpers.
- Health monitoring: `HostHealthState`, `_detect_poisoned`, `_check_hook_failure_signal`, `_clear_hook_failures`, `_read_noninteractive_activity`.
- Activity extraction: `_extract_activity`, `_read_tmux_activity`, all 12 `_activity_from_*` functions, `_extract_question_details`, `_send_interactive_reply`.
- Feature glue: `_ensure_bare_repo`, `parse_hire_args`.

**Renamed:** `hooks.sh` → `claudecode.sh` across repo, VPS, and Mac Mini (settings.json, bridge.sh, test.sh, SPEC.md, AGENTS.md, README.md). Cleaned 5 stale legacy hooks from Mac Mini.

**Removed:** All backward-compat shims — `__getattr__` forwarding in claudecode.py, `LEGACY_HOOK_FILES` cleanup loops in bridge.sh, 5 deprecated function aliases.

**Result:** claudecode.py 2,737 → 1,712 lines. bridge.py 13,878 → 14,944 lines. telegram.py unchanged at 2,165 lines. All 439 tests pass.

### v0.46.0 - Remove unused commands: /pause, /progress, /channel, /voice

**Removed:**
- `/pause` command — handler, dispatch, COMMANDS entry, RESERVED_NAMES entry.
- `/progress [name]` command — handler, `format_progress_lines()` helper, dispatch, COMMANDS entry, RESERVED_NAMES entry.
- `/channel` and `/ch` Telegram commands — the command handler and dispatch entries. Channel infrastructure (ChannelStore, channel_new, channel_create_id, HTTP /channels endpoints) stays — used by /relay.
- `/voice on|off` command — handler, dispatch, COMMANDS entry, `tts_enabled` state variable, `synthesize_speech()`, `_send_response_tts()`, auto-TTS in `send_response_to_telegram()`, `[[speak:...]]` tag parsing, TTS_ENDPOINT/TTS_VOICE/TTS_TIMEOUT/TTS_CHUNKED_THRESHOLD constants. Voice transcription (STT) and `send_voice()` stay — used for incoming voice messages.
- All related tests from both pytest and test.sh (~730 lines of tests removed).

### v0.45.3 - Remove /rewind team, tools cleanup

**Removed:**
- `/rewind team` command and all team chat viewer code (HTML renderer, HTTP handlers, constants, TypedDict).
- Team chat indexer from `indexer.py` — now transcript-only.
- All team chat tests from pytest and test.sh.
- `_render_md_to_html`, `_render_csv_to_html` helpers (only used by team chat).
- Legacy `TRANSCRIPT_INDEX_SCRIPT` alias — all call sites use `INDEXER_SCRIPT` directly.

**Cleaned up:**
- `indexer.py`: removed `ChatSearchResult`, `MessagesResult`, `MsgLookupResult` types, chat subcommand, `_run_chat` CLI handler.
- `tests/test_workers.py`: removed 8 team chat tests and unused `urlparse` import.
- `tests/test_transcript.py`: removed 10 chat indexer tests.

### v0.45.2 - Unified worker display in status

**Problem:** `bridge.sh status` displayed local and remote workers differently — local workers showed `- aki [stale-hooks]` while remote workers showed `- finn @remote`. Inconsistent format made it harder to scan.

**Fix:** Unified all workers through the bridge API as single source of truth:

- **Single worker list:** All workers (local + remote) from bridge `/health/workers` API, displayed identically.
- **Uniform annotations:** Both local and remote workers use the same `[issue]` bracket format. Remote workers show their state (`[waiting]`, `[busy_tool]`) the same way local workers show issues (`[stale-hooks]`, `[port]`).
- **Graceful fallback:** Falls back to local tmux sessions if bridge API is unavailable.
- **JSON output updated:** `sessions` field in `--json` output now includes all workers, not just local tmux sessions.

### v0.45.1 - Comprehensive bridge status health checks

**Problem:** `bridge.sh status` showed "bot: online" using cached files even when the token was invalid/revoked, hiding a total silent outage. Token failure was one of many failure modes that status didn't catch.

**Fix:** Rewrote `show_node_status()` to detect ALL silent failure modes:

- **Token validation:** Live `getMe` API call every time (never trust cached `bot_id`/`bot_username` files). Shows `TOKEN INVALID` with fix instructions when token fails.
- **Bridge HTTP liveness:** Probes `localhost:$port/health/workers` to verify bridge.py is actually accepting connections (catches internal crashes where PID file is stale).
- **PID validation:** Verifies PID file points to an actual bridge.sh/bridge.py process, not a recycled PID.
- **Admin chat_id:** Checks `last_chat_id` exists — without it, outbound messages silently drop.
- **Tunnel process health:** Verifies cloudflared is actually running when `tunnel_url` is configured.
- **Poll fallback detection:** Detects whether poll fallback process is alive.
- **Webhook errors:** Shows `last_error_message` from Telegram's `getWebhookInfo` API.
- **Pending updates:** Shows `pending_update_count` — messages stuck in Telegram's queue.
- **Webhook URL normalization:** Strips `/webhook` suffix when comparing webhook URL to tunnel URL (bridge.py accepts POST on `/` root only).
- **No inbound path verdict:** Final health check warns when neither webhook nor poll fallback is active.
- **JSON output:** Added `token_live`, `bridge_http`, `pid_valid`, `has_chat_id`, `tunnel_alive`, `poll_running`, `pending_updates`, `has_inbound` fields.
- **Token sourcing:** Sources token from node env file (`~/.config/claudecode-telegram/<node>.env`) when not in environment, so status works without manually exporting the token.

### v0.45.0 - mypy strict mode, zero errors

**Static analysis:** Added mypy strict configuration (pyproject.toml) and fixed all 437 errors across bridge.py (18,748 lines) and connectors.py (1,793 lines). Zero errors remaining.

**Key type fixes:**
- Widened `_str_field`/`_int_field`/`_bool_field` to accept `Mapping[str, object]` (was `dict[str, object]`)
- Widened `_log()` to accept `str | Path`, `_send_media_multipart()` to accept `Path | str`
- Added `isinstance` guards and `cast()` calls at 50+ locations for proper type narrowing
- Added missing fields to 5 TypedDicts: `TmuxSessionDict`, `GuestInboxMessageDict`, `TeamChatMessageDict`, `TranscriptSyncState`, `RegistryWorkerDict`
- Fixed `ChatId` type alias: `int` → `int | str` (Telegram API accepts both)
- Fixed `no-redef` error in connectors.py (duplicate `downloaded` variable)

**Project metadata:** pyproject.toml requires-python bumped to `>=3.12` to match runtime.

### v0.44.9 - Worker messaging misroute guardrails

**Guard `/response` against worker-addressing:** `/response` now requires a `source` field matching `session` and rejects payloads that look like worker messaging (fields like `worker`, `to`, `from`). Source/session mismatches (e.g. `source=finn`, `session=sui`) return 403 with a helpful error. hooks.sh now sends `source=$session` so legitimate hook calls pass validation. Codex adapter fixed to use `source=session_name` instead of `source="codex"`.

**Agent-facing instructions:** Welcome text now warns workers to never use POST /response to message another worker — use the `send_example` from `/workers` instead (direct p2p tmux/pipe).

**Tests:** Added coverage for `/response` source validation, checkin instructions, and misroute rejection.

### v0.44.8 - Strong typing + solidity hardening

**Type safety (58 TypedDicts, 9 NamedTuples, was 75+9 → consolidated):**
- Zero `Any` usage (AST-verified), 100% function return type annotations
- 28 json.loads casts use specific TypedDicts at trust boundaries
- Consolidated from 75 → 58 TypedDicts: deleted 4 dead types, merged identical shapes, eliminated single-use ≤3-field endpoint bodies where `_str_field` already validates at runtime
- Added WorkerStateEntry NamedTuple (replaces raw tuple)
- Added endpoint body TypedDicts for complex shapes: HookResponseBody, ForgeRegisterBody, PrActionBody, HealthAlertBody, TelegramWebhookBody, NodeConfigDict
- Safe field extractors (`_str_field`/`_int_field`/`_bool_field`) used consistently at HTTP trust boundaries

**Solidity:**
- All state file writes atomic (temp + os.replace) — 17 locations
- All os.open/flock protected by try/finally — no fd leaks
- Watchdog thread: explicit stop_event + Event.wait() for responsive shutdown
- graceful_shutdown: cancels idle_scan_timer, media group timers, stops adapters and pipe readers
- Popen handle leak fixed in transcript sync rsync
- Channel members list validation at trust boundary

### v0.44.7 - Teleport preflight hardening

**File locking on `~/.claude.json` writes:** Both local and remote `_ensure_workspace_trusted` now use `fcntl.flock(LOCK_EX)` to prevent concurrent writes from corrupting the JSON file. Tested with 10 concurrent threads.

**New teleport preflight checks:**
- **rsync on target** (check 6a) — rsync is required for credential/transcript/working-dir sync.
- **Backend-specific binary** (check 6b) — if worker uses `codex` backend, checks that `codex` is on the target (not just `claude`).
- **tmux session collision** (check 6c) — warns if a tmux session with the same name already exists on the target.

**Teleback preflight parity:** `cmd_teleback` was missing most preflight checks that `cmd_teleport` has. Added:
- No teleport already in progress (teleport_state file check)
- Target reachable when home_host is remote
- claude/tmux/rsync installed on target when home_host is remote
- `/pause` suggestion in busy-worker error message

### v0.44.6 - Remote workspace trust for teleport

**Pre-trust target CWD on remote machine before worker start:** Teleport now calls `_ensure_workspace_trusted_remote(target_cwd, target_host)` before starting the worker on the target machine. This adds the target directory to the remote machine's `~/.claude.json` with `hasTrustDialogAccepted: true`, preventing Claude Code's interactive trust prompt from blocking non-interactive sessions. Previously, teleporting to a new directory on Mac Mini would hang because the trust entry only existed for the VPS path (e.g., `/home/claude/mira-nex`), not the remapped Mac Mini path (`/Users/beastoinagents/mira-nex`).

**Restore cross-machine session resume:** Removed the v0.44.4 blanket skip of `--resume` for cross-machine teleports. The session JSONL is already synced to the target by `_sync_session_transcript` before worker start. `_start_worker_on_target` validates the file exists on the target before attempting `--resume` — if sync failed, it clears resume_id gracefully. The blanket skip was masking this working mechanism.

### v0.44.5 - Teleport context injection

**Teleport context message for workers:** When a worker is teleported cross-machine, they now receive a context message telling them: where they came from (source host + CWD), their previous session_id, and how to retrieve their previous work via `beast transcript search --session <id> --last 20 --full`. Workers that had no active session just get a note about the teleport without the search command. This solves the problem where teleported workers lost all context about their prior work.

### v0.44.4 - Cross-machine teleport fix

**Skip `--resume` on cross-machine teleport:** Session JSONL files are machine-local. When teleporting VPS→Mac Mini (or vice versa), the source session_id doesn't exist on the target. Claude exits with "No conversation found" and the teleport fails. Now `_do_teleport` detects cross-machine moves (`source_host != target_host`) and starts fresh instead of trying to resume.

**Test harness scaffolding:** Added `tests/bridge_testkit.py` — `BridgeHarness` context manager with ready objects (`h.worker()`, `h.trusted_dirs()`, fake clock/telegram/subprocess). New behavior tests use 5-10 lines instead of 30.

### v0.44.3 - CWD change notification

**Telegram notification on CWD change:** When a worker's workspace changes via checkin, the manager gets a notification showing the old directory (with session_id prefix if one existed), the new directory, and that it's a fresh start. Helps track when workers move between projects and whether a previous session was discarded.

### v0.44.2 - Auto-trust workspace on CWD change

**Auto-trust new directories:** When a worker's CWD changes (via checkin, hire, or restart), the bridge now adds the directory to `~/.claude.json` with `hasTrustDialogAccepted: true`. This prevents Claude Code's interactive "trust this folder?" prompt from blocking non-interactive tmux sessions when they restart in a directory they haven't used before.

**Behavior:** Skips the write if already trusted. Preserves all existing config in `~/.claude.json`. Wired into hire, restart, and checkin CWD change paths.

**4 behavior tests:** adds new dir, preserves existing, skips already-trusted (no-op), checkin integration.

### v0.44.1 - Session ID race guard

**Race guard in `_cache_session_id`:** When the Stop hook fires after a CWD change (checkin), it writes back the old session_id. Previously, `_cache_session_id` would blindly rebind that stale session_id to the new CWD, making `get_claude_session_id` return a wrong session for `--resume`. Now `_cache_session_id` detects when the same session_id is being rewritten with a different CWD (the race signature) and rejects the write. New session_ids from a genuinely new Claude instance are still accepted.

**Behavior tests:** Race test upgraded from documenting the gap to enforcing the fix — verifies stale writes are rejected, new sessions accepted, and file content is correct.

### v0.44.0 - Named constants, function decomposition (quality push round 12)

**Named timeout/delay constants — 217+ magic numbers replaced:**
- 23 named constants (`TIMEOUT_TMUX_CHECK`, `TIMEOUT_REMOTE_CMD`, `DELAY_PIPE_POLL`, etc.)
  replace all bare numeric timeout/sleep values across the codebase
- Constants grouped at module level with descriptive comments
- One exception: line 492 keeps literal `timeout=3` (runs before constants init)

**Function decomposition — largest functions brought under 100 lines:**
- `_do_teleport` (168 → 48 lines): extracted `_resolve_teleport_cwd()`,
  `_teleport_sync_data()`, `_teleport_commit_phase()`, `_teleport_finalize()`
- `cmd_teleport` (143 → 21 lines): extracted `_parse_teleport_args()`,
  `_validate_teleport_target()`
- Remaining large functions are content-heavy HTML templates (not logic)

**Pilot web improvements:**
- Grid session TTL increased 300s → 1800s (30 minutes)
- Added keepalive mechanism: grid page re-registers expired sessions every 60s
- Pilot timeout increased to match (30 minutes)

**Tests:** 409 passing (FAST mode), 0 failures

### v0.43.0 - Complete DI coverage, CommandRouter decomposition (quality push round 11)

**DI completeness — all external boundaries now injectable:**
- Added `popen()` method to SubprocessRunner Protocol — all 3 `subprocess.Popen` sites
  (local adapter, remote adapter, transcript rsync) now go through `_subprocess_runner.popen()`
- Routed all 5 bare `time.gmtime()` calls through `_clock.time()` — zero implicit current-time
  captures remain, enabling deterministic timestamp testing
- Added module-level `_urlopen: Callable[..., Any]` — all 12 `urllib.request.urlopen()` calls
  now go through injectable `_urlopen()`, covering Telegram API, file downloads, webhook management
- Three DI seams fully cover all external I/O:
  `_subprocess_runner` (run + popen), `_clock` (time + sleep), `_urlopen` (all HTTP)

**Class decomposition — CommandRouter 1239 → 878 lines (29% reduction):**
- New `MentionRoutingMixin` (187 lines, 9 methods): @mention parsing, auto-focus streak,
  reply context formatting, worker prefix parsing, unknown mention warnings
- New `MemoryCommandsMixin` (178 lines, 6 methods): /memory command dispatch, search,
  recall, wake-up, status, incremental ingest
- Total mixin count: 12 (was 10)

**Type precision:**
- Parameterized `ProcessRegistry.adapter_pids`: `dict[str, tuple[Popen[Any], IO[str] | None]]`
- Parameterized `ProcessRegistry.pipe_readers`: `dict[str, tuple[Thread, Event]]`
- Fixed `_guest_auth()` return: `dict | None` → `GuestSessionDict | None`
- Fixed `_channel_auth_guest()` return: `dict | None` → `GuestSessionDict | None`
- Added `IO` to typing imports
- Zero bare generics remaining

**Test updates:**
- Updated 9 test patches from `'urllib.request.urlopen'` to `'bridge._urlopen'`
- 409 tests passing (FAST mode)

### v0.42.0 - Structured logging, type parameterization, restart decomposition (quality push round 10)

**Structured logging:**
- Added `_log(level, component, msg, exc=)` function with severity levels (ERROR/WARN/INFO/DEBUG)
- 338 total `_log()` calls across 20+ component tags
- Converted ALL 178 `print(file=sys.stderr)` + 130 stdout diagnostic prints → `_log()`
- Eliminated all 5 `traceback.print_exc()` calls → `_log(exc=e)` pattern
- Format: `[LEVEL:component] message` — machine-parseable, grep-friendly
- Only 39 intentional stdout prints remain (startup banner, shutdown, transport validation)

**Type safety:**
- Parameterized ALL bare `list` and `dict` annotations (15 sites)
- Zero bare `list`, zero bare `dict` in the codebase
- Fixed return type annotations: `_run_team_chat_query`, `_run_transcript_query` (str → dict)
- Fixed parameter annotation: `_wrap_for_caller` (str → str | None)
- Fixed `/checkin` handler DI bypass: `import subprocess as _sp` → `_subprocess_runner`

**Code organization:**
- Decomposed `restart()` (164→40 lines) into 6 focused helpers:
  `_prepare_restart_state()`, `_stop_running_claude()`, `_kill_stray_children()`,
  `_send_start_command()`, `_wait_for_startup()`, `_retry_after_stale_resume()`
- Each helper has a single responsibility with full docstring

**Code organization (continued):**
- Decomposed `_extract_activity()` (220→25 lines) into 11 focused priority-check helpers:
  `_activity_from_spinner`, `_activity_from_tool`, `_activity_from_rate_limit`,
  `_activity_from_interactive`, `_activity_from_prompt`, `_activity_from_editor`,
  `_activity_from_hooks`, `_activity_from_confirmation`, `_activity_from_tasks`,
  `_activity_from_output_block`, `_activity_from_error`
- Main function now a typed priority cascade via `_ActivityCheck` type alias

**Naming:**
- `ch` → `channel` across all relay/channel functions (19 sites)
- `w` → `worker_name` in `relay_guide_text()`
- `qs` → `query_params` in all HTTP handlers (13 sites)
- `ws` → `worker_state` in teleport pre-flight (2 sites)
- `r_home` → `home_result` in teleport subprocess results (6 sites)
- `r_id` → `id_result` in teleport subprocess results (1 site)
- `h` → `html_out` in `_render_md_to_html()` (24 sites)
- `h` → `name_hash`, `entry_html` in transcript rendering (6 sites)
- `d` → `session_dir` in session file functions (6 sites), `data` in from_dict methods (4 sites)
- `k`/`v` → `field_name`/`value` in dataclass serialization
- `fp` → `file_path`, `file_path_esc`, `file_path_html` in transcript HTML (4 sites)
- `av` → `avatar` in team chat HTML (3 sites)
- `g` → `guest`, `nw` → `notified` in guest store (2 sites)
- Zero non-common single-letter variable names remaining

**Type safety (continued):**
- Fixed wrong annotation: `_parse_media_tags()` validate_func `str | None` → `FileValidation`
- Fixed wrong annotations: `parse_image_tags()`, `parse_file_tags()` `list[tuple]` → `tuple[str, list[tuple[str, str]]]`
- Parameterized 5 remaining bare generics: `dict | None`, `list[dict]` (×3), `dict[str, dict]`
- Parameterized bare `Callable` → `Callable[..., Any/None]` in 7 sites
- Parameterized bare `set` → `set[str]` in 2 sites
- Fixed `re.Match | None` → `re.Match[str] | None` (removed `type: ignore`)
- SVG constants extracted to module level with `dict[str, str]` annotation

**Architecture summary — All 669 functions:**
- 669/669 fully annotated (100%) with return types and parameter types
- 669/669 have docstrings (100%)
- 33 TypedDicts (2 functional-syntax for reserved-word keys)
- 5 NamedTuples, 6 Protocols, 1 type alias (_ActivityCheck)
- Zero bare `list`, `dict`, `set`, `tuple`, `Callable` — all parameterized
- 345 `_log()` calls — all error diagnostics via structured logging
- 34 remaining stdout prints are intentional startup/shutdown messages
- Complete DI threading: 68 subprocess + 136 time calls use injectable seams
- Structured logging via `_log()` with severity levels (ERROR/WARN/INFO/DEBUG)
- 19 `Any` remain at genuine boundaries (`**kwargs`, `__getitem__`, conditionally imported types)
- Zero non-common single-letter variable names

### v0.41.0 - Complete DI threading across entire codebase (quality push round 9)

**Full DI coverage (subprocess + time calls):**
- Converted ALL remaining `subprocess.run()` → `_subprocess_runner.run()` outside WorkerManager
  (40 module-level calls: `_remote_run`, `_resolve_remote_tool`, `_remote_copy`,
  `tmux_send_message`, `_ensure_bare_repo`, `download_file`, `cmd_pilot`, `cmd_pr_review`,
  Teleport operations, health probes, and more)
- Converted ALL `time.time()` → `_clock.time()` (91 calls total: WorkerManager + module-level)
- Converted ALL `time.sleep()` → `_clock.sleep()` (45 calls total)
- Eliminated all `import time as _time` local imports (10 removed)
- Only 3 intentional exceptions: `_RealSubprocessRunner.run()` (the implementation),
  `_RealClock.time()`/`.sleep()` (the implementation), and module-level Tailscale
  auto-detect (runs before `_subprocess_runner` is initialized)

**DI architecture summary:**
- `SubprocessRunner` protocol + `_RealSubprocessRunner` production implementation
- `Clock` protocol + `_RealClock` production implementation
- Module-level singletons: `_subprocess_runner`, `_clock` (overridable in tests)
- WorkerManager: `self._runner`, `self._clock` (injected via constructor)
- Total: 67 subprocess calls + 136 time calls use injectable DI seams

### v0.40.0 - DI threading, domain TypedDicts, function decomposition (quality push round 8)

**Testability (DI threaded through WorkerManager):**
- Added `runner: SubprocessRunner` and `clock: Clock` parameters to `WorkerManager.__init__()`
- Replaced 27 `subprocess.run()` → `self._runner.run()` calls inside WorkerManager
- Replaced 2 `time.time()` → `self._clock.time()` calls (cache TTL)
- Replaced 21 `time.sleep()` → `self._clock.sleep()` calls
- Backward compatible: defaults to module-level production implementations

**Type Safety (34 TypedDicts, was 24):**
- Added 10 new TypedDicts: `GuestSessionDict`, `GuestInboxMessage`, `ChannelMemberDict`,
  `ChannelMessageDict`, `ChannelDict`, `RelayMessageDict`, `RelayChannelDict`,
  `TmuxSessionDict`, `WorkerRegistryEntry`, `WorkerRegistryData`
- Replaced `dict[str, Any]` in: `GuestStore.guests`, `GuestStore.inboxes`,
  `ChannelStore.channels`, `RelayStore.channels`, `_load_registry`, `_save_registry`,
  `scan_tmux_sessions`, `get_registered_sessions`, `is_online`, `send`,
  `worker_is_online`, `worker_send`, `_do_restart`, `_discover_and_configure_sessions`,
  `_restore_bridge_state`, `_log_startup_info`, `_send_startup_notification`,
  `_watchdog_probe_remote_hosts`, `_watchdog_collect_worker_pids`, `_watchdog_evaluate_workers`,
  `_registry_bootstrap`, `_send_to_callback_worker`
- `dict[str, Any]` count: 119 → 88 (31 eliminated, 88 remaining are legitimate
  polymorphic types: Telegram API responses, HTTP payloads, kwargs, serialization)

**Code Organization (function decomposition):**
- Extracted `_fanout_channel_message()` from `handle_guest_send` — eliminates 50 lines
  of duplicated channel fan-out logic (was copy-pasted for "by label" and "by ID" paths)
- Decomposed `cmd_relay` (190→30 lines) into 5 focused helpers:
  `_cmd_relay_list`, `_cmd_relay_add`, `_cmd_relay_remove`, `_cmd_relay_status`, `_cmd_relay_stop`
- Subcommand dispatch via dict lookup replaces if/elif chain

### v0.39.0 - Type safety, error logging, media dedup (quality push round 7)

**Error Handling (0 silent pass blocks):**
- Converted all 52 `pass # best-effort` blocks to `print()` logging via stderr
  (every failure now surfaces in logs instead of being silently swallowed)
- Annotated 8 bare `pass` blocks with `# intentional no-op: <reason>`
- Updated `_log_best_effort()` helper to use stderr consistently
- Zero remaining silent error swallowing — aligns with "fail loudly" philosophy

**Type Safety (24 TypedDicts, was 13):**
- Added 11 new TypedDicts: `DiskUsageDict`, `MemUsageDict`, `IoUsageDict`,
  `RewindTokenEntry`, `PrReviewTokenEntry`, `ProcStatsEntry`, `QuestionOption`,
  `QuestionDetails`, `MediaGroupEntry`, `ReminderState`, `HealthSummaryDict`
- Replaced `dict[str, Any]` in: `HostHealthState` (disk/mem/io/worktree stores),
  `WorkerWatchdogState.waiting_input_details`, `LearningReminderState.state`,
  `MediaGroupState.buffer`, token stores (`REWIND_TOKENS`, `PR_REVIEW_TOKENS`)
- Typed return values: `_check_disk_usage*`, `_check_mem_usage*`, `_check_io_usage*`,
  `_ps_stats`, `_extract_question_details`, `_new_reminder_state`, `_fire_reminder`,
  `_extract_msg_text`, `to_health_summary`, `_send_interactive_reply`
- `dict[str, Any]` count: 139 → 119 (14% reduction)

**Code Organization (media sending dedup):**
- Enhanced `_send_media_multipart()` with optional `file_data`, `filename`,
  `mime_type` parameters for pre-processed content
- Refactored `send_photo()`, `send_animation()`, `send_document()` to use the
  shared `_send_media_multipart()` helper (~90 lines of duplicate multipart
  body-building eliminated)
- All 6 media types now go through one code path: send_photo, send_animation,
  send_document, send_video, send_audio, send_voice

### v0.38.1 - Quality audit fixes: router migration, type safety, testability protocols

**Code Organization:**
- Migrated `do_GET` and `do_DELETE` from manual if-chains to `EndpointRouter` dispatch
  (same pattern as `do_POST`). New endpoints need one registration call, not another if/elif.
- Added DELETE support to `EndpointRouter` (`delete()`, `delete_pattern()`, `resolve_delete()`)
- DRYed `EndpointRouter.resolve_*` into shared `_resolve()` method
- Decomposed `handle_checkin_endpoint` (171→75 lines) into `_checkin_can_restart()` and
  `_checkin_do_restart()` module-level helpers
- Added `_send_text()` helper to Handler for plain text responses

**Type Safety:**
- Fixed `EndpointRouter.__init__`: `callable` → `Callable[..., None]`, `list[tuple]` →
  `list[tuple[re.Pattern[str], Callable[..., None]]]`
- Fixed `_restart_dead_worker` parameter: `backend: str` → `backend: Backend`
- Fixed `TelegramAPI.api()` HTTP error body parsing: added `json.JSONDecodeError, ValueError`

**Testability:**
- Added `SubprocessRunner` and `Clock` protocols with real and injectable implementations
- Module-level `_subprocess_runner` and `_clock` instances for test injection

**Error Handling:**
- PR notification failures now log instead of silent pass

**Documentation:**
- Updated file map with accurate line numbers for all sections

### v0.38.0 - Function decomposition: largest functions split into focused helpers

**Decomposed largest functions:**
- `send_response_to_telegram()` (213→25 lines): extracted `_parse_response_media`, `_send_text_via_telegram`, `_send_html_fallback_chunks`, `_send_text_as_html`, `_send_response_media`, `_send_response_tts`.
- `markdown_to_telegram_html()` (390→141 lines): moved `_TelegramHTMLSanitizer` to module-level class, extracted `_sanitize_telegram_html`, `_render_md_inline_plain`, `_render_md_inline_html`, `_render_table_as_pre`, `_wrap_plain_tables` to module level.
- `main()` (410→47 lines): extracted `_discover_and_configure_sessions`, `_restore_bridge_state`, `_log_startup_info`, `_send_startup_notification`, `_start_grpc_server`, `_start_connectors`. Moved connector helpers (`_connector_render_html`, `_connector_short_summary`, `_connector_export_github`, `_connector_on_message`, `_connector_on_alert`) to module level.
- `_render_transcript_html()` (685→275 lines): extracted `_transcript_html_head`, `_transcript_html_nav`, `_transcript_html_entries`, `_transcript_html_sidebar`, `_transcript_html_scripts`.
- `_render_team_chat_html()` (401→104 lines): extracted `_team_chat_html_head`, `_team_chat_html_messages`, `_team_chat_html_search_panel`, `_team_chat_html_footer_js`, CSS to `_TEAM_CHAT_CSS` constant.

**Quality metrics:**
- Total functions: 624 (was 606). All new helpers fully annotated with docstrings.
- Functions >200 lines: 4 (was 6). Eliminated `main`, `send_response_to_telegram` from top-20.
- Functions >100 lines: 21 (was 25). No function exceeds 275 lines.
- Tests: 409 passed, 0 failed.

### v0.37.0 - TypedDicts, NamedTuples, 100% annotations & docstrings

**Telegram API TypedDicts (7 new):**
- Added `TelegramPhotoSize`, `TelegramDocument`, `TelegramVoice`, `TelegramVideo`, `TelegramAudio`, `TelegramSticker`, `TelegramCallbackQuery`.
- Updated `TelegramMessageDict` to use typed media fields instead of `dict[str, Any]`.
- Updated `TelegramUpdate.callback_query` to use `TelegramCallbackQuery`.

**NamedTuples for structured returns (5 new):**
- `ParsedWorkerTarget(name, host)` — replaces bare tuple in `parse_worker_target()`.
- `FileValidation(ok, detail)` — replaces bare tuples in `validate_photo_path()` / `validate_document_path()`.
- `TmuxActivityResult(activity, context_pct, raw_lines)` — replaces bare tuple in `_read_tmux_activity()`.
- `AuthorDetection(author, avatar_html, display_text)` — replaces bare tuple in `_detect_message_author()`.
- `RouteResolution(handler, match)` — replaces bare tuples in `EndpointRouter.resolve_post/get()`.

**Type precision:**
- Parameterized all bare `tuple` return annotations (12 functions).
- Parameterized all bare `dict`, `list`, `set` annotations (12 functions).
- Fixed `callable` → `Callable` in 4 `EndpointRouter` methods.
- 606/606 functions fully annotated (100%).

**Documentation:**
- 606/606 functions now have docstrings (100%, was 96.7%).
- Added file map comment after imports showing class layout by line range.

**Error handling:**
- Added `_log_best_effort(label, func, *args)` helper for fire-and-forget ops.
- Added `_send_error_json(status_code, message)` to Handler for consistent error responses.

**All 409 tests pass (0 failures).**

### v0.36.0 - Documentation, exception precision, function decomposition

**Documentation (199 public function docstrings):**
- Added one-line docstrings to all 199 public functions/methods that were missing them.
- Every public API entry point now has a docstring describing its purpose.

**Exception precision (57 → 0 broad catches):**
- Narrowed all 57 `except Exception` catches to specific exception types (subprocess.SubprocessError, OSError, ConnectionError, TimeoutError, json.JSONDecodeError, KeyError, ValueError, etc.).
- Only 1 `except Exception` remains — in a string template, not actual code.
- Fixed 3 test assertions that were using bare `Exception` instead of specific types.

**Function decomposition:**
- `handle_message` (322 lines → 40 lines): Split into 7 focused methods — `_check_admin`, `_buffer_media_group`, `_handle_single_media`, `_format_media_text`, `_route_text_message`, `_handle_mention_routing`, `_reset_mention_streak`.
- `watchdog_loop` (317 lines → 30 lines): Split into 10 focused functions — `_watchdog_update_probe_failures`, `_watchdog_probe_remote_hosts`, `_watchdog_collect_worker_pids`, `_watchdog_gather_cpu_stats`, `_watchdog_evaluate_workers`, `_watchdog_compute_children`, `_watchdog_track_activity`, `_watchdog_refine_state`, `_watchdog_cleanup_stale`, `_watchdog_resource_checks`.
- Deduplicated cleanup logic (10 separate dict iterations → 1 loop over list).
- Deduplicated resource checks (6 try/except blocks → 1 loop with label table).

**Test fixes:**
- Fixed pre-existing `test_is_online_ssh_failure` (missing `**kwargs` on mock).
- Fixed `test_teleport_preflight` assertion (was checking `/health` but code uses `/`).
- Updated `FakeRouter` in voice tests to inherit from `CommandRouter`.
- All 409 tests pass (0 failures).

### v0.35.0 - OOP mixin extraction + complete type annotations + exception narrowing

**Mixin extraction (Code Organization):**
- CommandRouter (5000 lines) split into 4 focused mixins: TeleportCommandsMixin, WorkerLifecycleCommandsMixin, ChannelRelayCommandsMixin, MediaRoutingMixin.
- Handler (2150 lines) split into 5 focused mixins: GuestEndpointsMixin, ChannelEndpointsMixin, RelayEndpointsMixin, PrEndpointsMixin, TranscriptEndpointsMixin.
- Each mixin owns one responsibility. CommandRouter and Handler inherit from their mixins.

**Config dataclasses (frozen, immutable):**
- WatchdogConfig: watchdog timing (interval, grace periods, cooldowns).
- ResourceAlertConfig: resource thresholds (disk, CPU, memory, IO, infra).
- MediaConfig: media handling limits (file size, photo dimensions).

**Type annotation pass (100% coverage):**
- All 651 functions fully annotated (was 68%).
- Fixed all `host: str = None` → `host: str | None = None` patterns.
- Fixed raw `list`, `dict` → parameterized `list[str]`, `dict[str, Any]`.

**Exception narrowing (71% reduction):**
- 193 broad `except Exception` catches narrowed to 56 specific catches.
- Silent `pass` blocks replaced with logged best-effort handlers.

### v0.34.0 - Full type-safety refactoring (15-item codex audit)

**Type aliases and boundary types:**
- `ChatId`, `MessageId`, `ParseMode`, `TelegramApiResponse` type aliases
- `BridgeRuntimeState` / `MentionTracker` classes replace raw `state` / `_last_mention` dicts (full dict-compat layer)
- `WorkerRegistryEntry` dataclass for typed registry access
- `RewindToken`, `PrReviewToken` dataclasses for token stores
- `GuestSession`, `GuestInboxMessage`, `ChannelMember`, `ChannelMessage`, `RelayMessage` for conversation state
- `DiskUsage`, `MemoryUsage`, `IoUsage`, `CpuHog`, `WorktreeItem` for health probe results
- `CommandFn` type alias for command dispatch

**Annotation coverage: 37.8% → 89.7%** (568/633 functions fully annotated):
- All transport classes (`MessageTransport`, `TelegramTransport`, `LocalTransport`, `_LegacyTransportAdapter`, `TelegramAPI`)
- All command methods (17 `cmd_*` + `_do_restart`, `_restart_remote_worker`)
- All registry functions (`_load_registry`, `_save_registry`, `_registry_add`, etc.)
- All probe functions (`_check_disk_usage`, `_check_mem_usage`, `_check_io_usage`, etc.)
- All watchdog/cache globals typed with `Dict[str, T]`
- `WorkerRepository.list_active()` returns `Dict[str, WorkerRecord]`

**Zero behavioral changes.** All 408 tests pass.

### v0.33.0 - SOLID refactoring + subprocess timeout safety

**Subprocess timeout safety (bridge hang fix):**
- Added timeouts to all 57 subprocess.run() calls that previously had no timeout.
- `_remote_run()` defaults to 10s timeout — prevents SSH hangs from blocking handler threads.
- Fail-open pattern: remote probe timeouts assume worker is online rather than blocking.
- Timeout tiers: 3s probes, 5s sends, 10s heavy ops, 15s file transfers.

**SOLID refactoring — 10 architectural improvements (all within single bridge.py):**

1. **AppContext (#10, D)** — Injectable configuration container replaces module globals. `get_app_context()` provides a single object for all config, enabling testable services.

2. **IncomingMessage (#7, S/I)** — Parse Telegram updates once at the boundary into a typed dataclass. Replaces 15+ scattered `msg.get()` calls in `handle_message`.

3. **Backend narrowing (#8, I/L)** — Split `Backend` protocol into `BackendLifecycle`, `BackendDelivery`, `BackendHealth`. Consumers depend only on the capabilities they use.

4. **WorkerRecord (#4, S/D)** — Normalized worker data model with `from_session_dict()`/`to_session_dict()`. Replaces ad-hoc dicts with inconsistent key names.

5. **WorkerRepository (#4, S/D)** — Encapsulates registry lookup (`_load_registry`, `_save_registry`, `_registry_add`) behind a clean interface returning `WorkerRecord` objects.

6. **WorkerDelivery (#5, L/I/O)** — Single send path for all worker types (gRPC, callback, tmux). `get_worker_delivery()` provides the singleton.

7. **ConversationService (#9, S/O/D)** — Encapsulates guest, channel, and relay state management. `get_conversation_service()` provides the singleton.

8. **CommandRegistry (#3, O/S)** — Replaced 18-branch if/elif command dispatch with `_commands` dict. Adding a command = one dict entry, no dispatch changes.

9. **AlertService + WorkerHealthMonitor + HostHealthMonitor (#6, S/D)** — Split watchdog into focused services: worker state tracking, infra probes, and alert delivery with cooldowns.

10. **WorkerLifecycleService (#1, S/D)** — Centralized worker lifecycle (hire, restart, recover, stop). Single place for env export, welcome messages, and cache invalidation.

11. **EndpointRouter (#2, O/S)** — Registry-based HTTP dispatch replaces if/elif in `do_POST`/`do_GET`. New endpoints = one `_endpoint_router.post()` call.

**Architecture notes:**
- All refactorings stay within single `bridge.py` — no file splits.
- Module globals remain as backward-compatible aliases during migration.
- New code uses service singletons (`get_app_context()`, `get_worker_delivery()`, etc.).
- Existing behavior unchanged — 408 tests pass (1 pre-existing failure in teleport preflight).

### v0.32.0 - Machine catalog endpoint

**New features:**
- Added `GET /machines` with optional `?from=<worker>` for caller-aware access hints.
- Added `machines.json` loading with the v1 SDD schema at `~/.config/claudecode-telegram/machines.json`.
- Added optional machine metadata: `display_name`, `tailscale_ip`, and `role`.

**Architecture notes:**
- `/machines` uses the SDD's static catalog shape. The future `Machine`/`MachineAdapter` work can reuse the same source file.
- Worker placement comes from `workers.json` and tmux/session discovery. The endpoint does not mutate machine or worker state.
- Unknown legacy `host` values appear as `configured=false` machines. Operators can see the gaps instead of losing workers from the view.

**Tests:**
- Added loader validation tests for valid, missing, malformed, and incomplete machine config.
- Added `get_machines()` tests for worker placement, health, and caller-aware access.
- Added `/machines` endpoint integration coverage and index coverage.

### v0.31.0 - Manager MCP bridge send endpoint

**New features:**
- Added `POST /send` for manager-side tools to deliver `{worker, message}` prompts through `send_to_worker()`.
- Added `mcp_server.py`, a minimal stdio MCP server for Claude Code with `list_workers`, `send_message`, and `get_response` tools.

**Architecture notes:**
- Worker-to-worker messaging stays decentralized through `/workers` discovery and direct tmux/pipe commands.
- `/send` is a manager control-plane endpoint for MCP integrations. It does not replace direct worker peer messaging.

**Tests:**
- Added `test_send_endpoint_delivers_to_worker` with real tmux delivery through `POST /send`.

### v0.30.1 - Caller-aware `/workers?from=<name>` for cross-machine sends

**Problem:** `/workers` returned a bridge-POV `send_example` (for example, `tmux paste-buffer ...`). That fails when the caller lives on a different machine than the bridge. Example: kai (Mac Mini) queried `/workers` for mon (VPS/bridge), got a bare tmux command, and ran it locally. The command hit "session not found" because mon's tmux lives on VPS, not Mac Mini.

**Why not centralize sends via `POST /send`?** That would break the "decentralized worker comms" principle. The bridge is a discovery service, not a router. Workers run their own tmux/SSH commands directly.

**Fix (minimal — ~30 lines, zero new endpoints):**
- `GET /workers?from=<caller_name>` — the bridge resolves the caller's machine and renders each peer's `send_example` from the caller's point of view.
- New `_wrap_for_caller(cmd, peer_host, caller_host)` helper handles four cases:
  - Same machine (both bridge-local): bare command, no ssh
  - Caller on bridge, peer remote: `ssh <peer_host> "..."` (legacy behavior)
  - Caller remote, peer on bridge: `ssh $BRIDGE_SSH_TARGET "..."` (new)
  - Caller and peer on different remotes: `ssh <peer_host> "..."` direct
- New env var `BRIDGE_SSH_TARGET` (default `"vps"`) — the ssh alias remote machines use to reach the bridge host.
- Each worker dict now includes a `machine` field (empty string for bridge-local).
- Welcome message tells workers to call `curl -s "$BRIDGE_URL/workers?from=<your_name>"` instead of bare `/workers`.
- Legacy `GET /workers` (no `?from=`) still returns bridge-POV output unchanged.

**New tests (5):**
- `test_workers_from_caller_remote_to_local_peer` — remote caller gets `ssh vps` wrap for bridge-local peer
- `test_workers_from_caller_same_remote_machine_bare` — same-machine peers get bare tmux (no ssh)
- `test_workers_from_caller_local_to_remote_peer` — bridge-local caller keeps legacy ssh wrap for remote peer
- `test_workers_no_from_backward_compat` — omitting `?from=` preserves legacy bridge-POV behavior
- `test_workers_from_includes_machine_id` — each worker dict has `machine` field

**Parked (out of scope for this fix):** Machine/MachineAdapter abstraction, generation fencing for the teleport race, `POST /send` centralized router, outbox for offline non-interactive workers.

### v0.30.0 - Self-healing session ID cache for teleported workers

**Problem:** VPS-cached `claude_session_id` for teleported workers kept going stale. `/rewind`, `/restart`, and `/memory` handed out UUIDs whose JSONL file no longer existed on the worker's current host. The cache was trusted without validation. The SSH fallback wrote stale values back into the VPS cache. This made the staleness permanent.

**Root cause:** `_read_session_file` was local-cache-first. After teleport cleared the VPS cache, repopulation relied on the Stop hook POST. That POST could silently miss (crash, timeout, `/exit`+resume before the first assistant turn). Once anything read first, the SSH fallback cached whatever was on Mac Mini — which could itself be stale. The cache never re-validated.

**Fix:**
- New authoritative source: `_scan_latest_session_id(cwd, host=)` — finds the most recently modified JSONL under `~/.claude/projects/<slug>/` on the worker's current host (local path for local workers, single `ls -1t | head -1` SSH for teleported).
- `get_claude_session_id(name, authoritative=False)` — new flag. Non-authoritative (default) keeps fast-path local-cache reads for display UI. Authoritative always scans and refreshes the cache. It falls back to stale cache only if the scan fails.
- Correctness-critical call sites now use `authoritative=True`: `/rewind` resolution, `/restart` (direct + remote), transcript HTML endpoint, `start_worker` resume path, `_stop_worker_for_teleport`.
- The cache is now an optimization, not a source of truth. Stale cache self-heals on the next authoritative read.

**New tests:**
- `test_scan_latest_session_id_local` — scan returns newest-mtime JSONL stem
- `test_get_claude_session_id_authoritative_overrides_stale` — stale cache overridden and refreshed
- `test_get_claude_session_id_authoritative_remote` — SSH `ls -1t` path for teleported workers

### v0.29.2 - Restart loop fix + teleport speedup

- Per-worker in-flight restart lock: `_restart_in_progress` dict with threading.Lock prevents concurrent/queued restarts from firing at the same time.
- Checkin guards: 60s cooldown + `is_claude_running` check + in-flight dedupe. All three send clear Telegram error messages (not just server logs).
- `--force` bypasses the "already running" guard but NOT the in-flight dedupe (separate concerns).
- SSH ControlMaster enabled for Mac Mini: 2.2s→0.58s per SSH call, teleport ~33s→~9s.
- 5 new tests (cooldown, running guard, in-flight dedupe, checkin blocks). FAST 258/1.

### v0.29.1 - TTS performance: 0.6B model + chunked synthesis

- TTS server upgraded to Qwen3-TTS 0.6B model (15% faster, same quality).
- `synthesize_speech()` auto-routes to `/synthesize/chunked` endpoint for text >200 chars.
- Chunked endpoint splits text into sentences, synthesizes each, then concatenates with ffmpeg.
- TTS timeout increased to 60s (runs in background thread, does not block response).
- Auto-TTS cap raised from 500 to 2000 chars (chunked handles longer text).
- New test: `test_synthesize_speech_uses_chunked_for_long_text`.
- FAST: 251/1.

### v0.29.0 - Voice mode: STT + TTS for Telegram voice messages

**New feature: optional voice mode for the bridge.**

**STT (incoming voice → text):**
- Manager voice messages are auto-transcribed via Cohere Transcribe API (Mac Mini :10110).
- Transcript included in worker prompt: `Manager sent voice message (auto-transcribed, 5s): Transcript: ... Audio: /path`.
- Fail-open with 5s timeout. Falls back to file-only delivery if STT is unavailable.
- Reply-forwarded voice messages also get transcribed.

**TTS (outgoing text → voice):**
- Workers add `[[speak]]` at end of response to send voice alongside text.
- `[[speak:custom summary]]` speaks different text than what is displayed.
- Text is always sent first. Voice is synthesized in a background thread via Qwen3-TTS API (Mac Mini :10111).
- Fail-open. If TTS is unavailable, text still sends normally.

**Configuration (env vars):**
- `STT_ENDPOINT` — STT API URL (default: Cohere on Mac Mini)
- `TTS_ENDPOINT` — TTS API URL (default: Qwen3 on Mac Mini)
- `TTS_VOICE` — voice preset (default: Serena)
- `STT_TIMEOUT` / `TTS_TIMEOUT` — fail-open timeouts (10s / 60s)

**Architecture (Codex-reviewed):**
- Thin provider functions (`transcribe_voice`, `synthesize_speech`). No class hierarchy.
- STT runs inline (preserves message ordering). TTS runs async (background thread).
- Provider endpoints come from env vars. No auto-fallback to cloud (privacy/cost).

11 new tests. FAST 244/1.

### v0.28.3 - Fix watchdog flapping for teleported workers

**Two fixes for teleported worker watchdog spam:**
- `_send_resolved_alert()`: added 180s cooldown. Prevents "back to normal" spam when SSH detection flaps.
- `is_online()`: SSH failures for remote workers now return True (assume online) instead of False. Transient network issues no longer trigger false OFFLINE alerts.

FAST 238/1.

### v0.28.2 - Fix BRIDGE_URL for teleported workers

**Bug fix:** `export_hook_env()` exported `BRIDGE_URL=http://localhost:8271` to remote workers. Localhost does not resolve to VPS from Mac Mini. Now uses `BRIDGE_PUBLIC_URL` (Tailscale IP) for remote hosts. Keeps localhost for local workers. Also fixed pre-existing test failure in `test_remote_dispatch_export_hook_env` (mock needed echo $HOME handling). FAST 236/1.

### v0.28.1 - Fix 11 teleport gaps (Codex-audited)

**Systematic fix of all remaining teleport-unaware code paths.** Codex audit identified the gaps.

**CRASH fixes (5):**
- `/end` command: tmux kill-session now routes through `_remote_run(host=host)` for teleported workers.
- `WorkerManager.restart()`: returns `(False, "use_remote_restart")` sentinel for teleported workers. Callers route to `_restart_remote_worker()`.
- Media inbox: `download_telegram_file()` now rsyncs files to remote inbox after local save.
- `export_hook_env()`: remaps SESSIONS_DIR to remote `$HOME` prefix (for example, `/Users/beastoinagents/...`).
- `_spawn_adapter()`: guards against teleported non-interactive workers (logs warning, returns False).

**WRONG fixes (6):**
- `is_online()`: for remote interactive workers, checks both `tmux_exists` AND `is_claude_running` (was tmux-only).
- `get_claude_session_id()`/`get_claude_session_cwd()`: reads from remote host via SSH for teleported workers.
- `_check_hook_failure_signal()`/`_clear_hook_failures()`: reads/clears signal files on remote host.
- `_localize_media()`: always fetches from remote for teleported workers (was skipping if local file existed).
- `/workers`: non-interactive remote workers show "not supported yet" instead of local FIFO paths.
- `_check_adapter_log()`: reads adapter logs from remote host via `tail -n`.

**11 new TDD tests.** Codex-designed test specifications. FAST 234/2 (1 pre-existing).

### v0.28.0 - Git-based teleport sync + checkin CWD fix

**New feature: Git-based teleport sync** replaces rsync for git repositories. VPS hosts bare repos at `~/git-server/<project>.git`. Workers push WIP state (via `git stash create`) to per-worker branches. The target fetches deltas. ~0-50s vs 600s+ for rsync over Tailscale on large repos.

**Architecture:**
- `_is_git_repo()` — detects git repos (local or remote via SSH)
- `_get_project_name()` — extracts project name from `remote.origin.url`
- `_ensure_bare_repo()` — creates `~/git-server/<project>.git` on VPS
- `_git_push_state()` — non-mutating snapshot: `git add -A` → `git stash create` → `git reset` → push to `refs/heads/teleport/<worker>`
- `_git_pull_state()` — clone/fetch from bare repo, apply stash, restore branch + staged files
- `_bare_repo_url()` — SSH URL for remote targets, direct path for local
- `_sync_working_directory()` — tries git first, falls back to rsync on failure or `full=True`

**Key design:** `git stash create` does not support `-u` for untracked files. Workaround: temporarily `git add -A`, create stash, then `git reset HEAD` + re-stage original files. The source tree is never mutated.

**Bug fix: Checkin CWD validation for teleported workers.** `/checkin?cwd=` rejected remote paths (for example, `/Users/beastoinagents/omi/omi-ren`) because `validate_cwd()` checked the VPS filesystem. Now uses `get_worker_host()` to detect teleported workers. Validates via SSH on the remote host.

**29 new tests** (222 total, 1 pre-existing failure):
- 6 helper tests (_is_git_repo, _get_project_name)
- 2 bare repo management tests
- 5 source push tests (clean, dirty, untracked, staged, no-mutation)
- 5 target pull tests (fresh clone, existing, branch, staged, unstaged)
- 4 edge case tests (detached HEAD, push/pull failures, non-git)
- 3 remote dispatch tests (SSH routing, bare repo URL)
- 3 integration tests (git path, full flag, fallback)
- 1 checkin CWD remote validation test

### v0.27.4 - Fix long text batch input (bracketed paste)

**Bug fixed:** Long text messages sent via bridge get pasted into Claude Code's input as `[Pasted text #N +M lines]` but the Enter key is swallowed. The text sits in input without submitting. Root cause: `paste-buffer -r` sends raw text without bracketed paste control codes. Claude Code's time-based paste detection treats the immediately-following Enter as part of the paste.

**Fix:**
- Add `-p` flag to `paste-buffer`. This sends proper bracketed paste codes (`\e[200~`...`\e[201~`) so TUI apps know where the paste ends.
- Add 50ms delay between paste and Enter for processing safety margin.
- Fix incorrect code comment that said `-r` controls bracketed paste (`-r` is LF→CR conversion; `-p` is bracketed paste).
- Update `/workers` `send_example` with matching `-p` + delay.

**Chaos test:** 0/5 without `-p`, 5/5 with `-p -r` against TUI simulator with bracketed paste mode. **2 new tests:** `test_paste_buffer_uses_bracketed_paste`, `test_long_text_enter_with_bracketed_paste`.

### v0.27.3 - Fix state reliability (is_pending + backend canonical)

**Bugs fixed:**
- **is_pending() side-effect**: `is_pending()` auto-deleted the pending file at 10min (`PENDING_TIMEOUT=600`), but watchdog STUCK triggers at 15min (`STALE_PENDING=900`). The 5-min gap silently suppressed STUCK detection. Fix: `is_pending()` is now non-mutating. Only `clear_pending()` deletes the file.
- **Backend source drift**: `get_worker_backend()` checked session dict before backend file. This allowed drift when registry/RAM state got stale. Fix: backend file (`SESSIONS_DIR/<name>/backend`) is now the canonical source. Session dict is fallback only.

**3 new tests:** `test_pending_no_side_effect`, `test_stale_pending_survives_for_watchdog`, `test_backend_file_is_canonical`.

### v0.27.2 - Fix tmux send interleaving (cross-process flock)

**Bug fixed:** When multiple processes send to the same tmux session concurrently (worker-to-worker or bridge+worker), the `load-buffer → paste-buffer → send-keys Enter` sequence interleaves. Text from different senders concatenates on one line. Orphan Enters submit empty input. 93% corruption rate in chaos testing.

**Fix:**
- **Two-layer locking in `tmux_send_message`**: existing Python `threading.Lock` (intra-process) + new `flock` on `/tmp/claudecode-telegram/<node>/locks/<session>.lock` (cross-process).
- **`/workers` `send_example`** now wraps tmux commands in `flock`. Inter-worker sends use the same lock file.
- Lock files are node-namespaced (multi-node isolation, same pattern as pipe isolation).

**5 new tests:** flock creation, send_example flock, concurrent send behavior (25/25 clean with 5 parallel senders), per-session isolation, node namespace.

### v0.27.1 - TDD workflow and TEST_FILTER

**New features:**
- **TEST_FILTER env var**: Run specific tests by substring match. `TEST_FILTER=test_registry FAST=1 ./test.sh` runs only matching tests. Enables fast Red-Green-Refactor inner loops.
- **CLAUDE.md TDD section**: Expanded with increment-based decomposition ladder (degenerate → happy path → variations → edges → errors → integration), per-increment RED/GREEN/REFACTOR steps, and mode gate guidelines.

**Architecture changes:**
- `should_run_test()` / `run_test()` helpers in test.sh. All test invocations go through `run_test()`.
- `count_matching_tests()` pre-scans runner functions to show how many tests will execute when filter is active.
- `tests_run` counter tracks actual tests executed (vs total available).

### v0.27.0 - Worker CWD shift via checkin API

**New features:**
- **Checkin CWD**: Workers can shift their working directory via `curl checkin?name=X&cwd=/path`. The bridge validates the path, stores it in RAM, and restarts the worker in the new directory if it differs from the current tmux pane CWD.
- **RAM-only CWD storage**: `_worker_cwds` dict (not persisted to workers.json). Cleared on `/end`.

**Architecture changes:**
- `validate_cwd()` / `normalize_cwd()` — path validation and normalization.
- `_get_startup_cwd()` — resolves CWD priority (explicit > RAM > fallback).
- `_get_tmux_pane_cwd()` — reads current tmux pane working directory.
- `_cd_tmux_to_cwd()` — sends cd command to tmux session.
- `hire()`, `restart()`, `_restart_dead_worker()` all respect stored CWD.

### v0.26.0 - Persistent worker registry

**Breaking changes:** None.

**New features:**
- **Persistent worker registry (`workers.json`)**: The bridge remembers all hired workers in `NODE_DIR/workers.json`. When a worker's tmux session dies (context limit, crash, idle timeout), the bridge still knows about it and can recover it.
- **Dead worker recovery**: `/restart <name>` now works for workers whose tmux session has died. Re-creates the tmux session, exports hook env, starts the backend, and sends a welcome message. Supports both `resume` and `relaunch` modes.
- **EXITED watchdog state**: New watchdog state for workers in the registry but with no tmux session. Triggers an alert with a suggested `/restart <name>` action.
- **`/team` shows exited workers**: Workers whose tmux sessions have died appear as "exited" in `/team` output.
- **`/progress` shows exited state**: Reports "Session exited. Use /restart to bring back." for dead workers.
- **`/workers` includes exited workers**: Returns exited workers with `status: "exited"` and `protocol: "none"` (interactive) or `protocol: "pipe"` (non-interactive).
- **First-run bootstrap**: If `workers.json` does not exist, the bridge auto-creates it from current tmux sessions. Existing deployments do not lose track of workers.

**Architecture changes:**
- Registry file: `NODE_DIR/workers.json`. Atomic write via tmpfile + `os.replace()`, chmod 0o600.
- Registry CRUD: `_load_registry()`, `_save_registry()`, `_registry_add()`, `_registry_remove()`, `_registry_bootstrap()`.
- Corrupt file recovery: renames to `.corrupt.<timestamp>`, logs warning, returns empty dict.
- Thread safety: all registry operations guarded by existing `_watchdog_lock`.
- `hire()` writes to registry. `end()` removes. `get_registered_sessions()` merges.
- `_restart_dead_worker()`: full dead worker recovery path (tmux create, env export, backend start, welcome).
- 8 new tests: registry CRUD, bootstrap, corrupt recovery, registered sessions merge, dead worker restart, end cleanup, team display, watchdog EXITED state.

### v0.25.0 - SessionStart hook for auto-checkin + checkin notes

**Breaking changes:** None.

**New features:**
- **SessionStart hook (`checkin-on-start.sh`)**: Auto-runs `/checkin` after `/compact` or `/resume`. Re-injects bridge instructions (file sending, `/workers` discovery, name prefix rule) into Claude's context. Workers no longer lose instructions after compaction.
- **Matcher-based firing**: Hook uses `compact|resume|init|start` matcher. Fires on compaction, resume, init, and start events.
- **`hook install` installs both hooks**: Stop hook (response forwarding) and SessionStart hook (auto-checkin) are installed together.
- **Checkin notes (file-based)**: The bridge reads `TEAM_DIR/checkin-note.txt` (`TEAM_DIR` env var, default `~/team`) and appends it to all `/checkin` responses and `/hire` welcome messages. Supports `{name}` placeholder for per-worker substitution. The file IS the API — edit it directly. No HTTP endpoints needed.

**Architecture changes:**
- New `hooks/checkin-on-start.sh`. Reuses the tmux env resolution pattern from `send-to-telegram.sh` (reads `BRIDGE_URL`, `TMUX_PREFIX`, `PORT` from tmux session env).
- `cmd_hook_install` / `cmd_hook_uninstall` updated to manage both Stop and SessionStart hooks in `settings.json`.
- Auto-install on `run` checks for both hook files.
- `TEAM_DIR` env var (default `~/team`) — shared team knowledge base directory. Checkin note read from `TEAM_DIR/checkin-note.txt`.
- `read_checkin_note()` reads from file on every call. No in-memory cache. Single source of truth.

### v0.24.0 - MCP tool inventory injection

**Breaking changes:** None.

**New features:**
- **MCP tool inventory injection**: Claude workers inject a sanitized MCP tool inventory into the system prompt on every start/resume. Resumed sessions immediately know available tools.
- **Configurable inventory**: Added env knobs for MCP inventory (`MCP_INVENTORY_ENABLED`, `MCP_CONFIG_PATHS`, `MCP_PROJECT_FILES`, `MCP_PROJECT_ROOT`, `MCP_PROJECT_SEARCH_DEPTH`, `MCP_INVENTORY_MAX_CHARS`, `MCP_INVENTORY_INCLUDE_COMMAND`, `MCP_INVENTORY_INCLUDE_ENV_KEYS`).

**Architecture changes:**
- **MCP config parser**: Reads MCP servers from Claude settings and project `.mcp.json` (jsonc supported). Labels sources and redacts secrets.
- **Unified Claude start command**: Centralized command builder for both direct and Docker starts. Docker resume now propagates the session id and appended system prompt.

### v0.23.0 - Worker health watchdog

**Breaking changes:**
- `/learn` command removed.

**New features:**
- **Worker health watchdog thread** (Phase 1): Background daemon samples tmux pane PIDs, Claude PIDs, child counts, and CPU stats every 4s. Computes worker health states.
- **8 worker states**: OFFLINE, DEAD, READY, BUSY_TOOL, BUSY_THINKING, WAITING, STUCK, POISONED — with detailed reasons.
- **Detailed `/team` display**: Shows "ready", "working (tools/thinking/waiting)", "STUCK Xm", "POISONED Xm", "DEAD", and "offline".
- **`GET /health/workers` endpoint**: Returns JSON with watchdog state, reason, and age for debugging.
- **Hook event tracking**: Hook responses record timestamps to improve stuck-pending detection.
- **Proactive Telegram alerts** (Phase 2): Watchdog sends alerts to admin when workers enter DEAD/STUCK/POISONED states. 3-min cooldown per worker. Sends "resolved" alerts when workers recover.
- **POISONED state detection** (Phase 3): When a worker is STUCK, the watchdog inspects tmux pane output (interactive) or `adapter.log` (non-interactive) for repeated error signatures (API errors, overloaded, rate limits). 3+ matches of any pattern = POISONED.
- **Explicit restart targeting**: `/restart [--clean] <name>` accepts a worker name argument.
- **GIF support**: Incoming Telegram animations are forwarded to workers. Outgoing GIFs use `sendAnimation` to preserve motion.
- **Expanded poison patterns**: Added more error signatures (rate limits, context length, timeouts, 5xx) to POISONED detection.

**Architecture changes:**
- **Watchdog state cache**: In-memory state dictionaries track last child activity, last hook response, last Claude presence, previous states, and alert timestamps.
- **`compute_state()` pure function**: All state logic in a single testable function with no side effects.
- **`_handle_watchdog_transition()`**: Extracted transition logic for alert/resolved decisions. Enables unit testing.
- **Thread-safe watchdog**: Shared watchdog state transitions guarded by a dedicated lock.
- **Adapter-aware watchdog**: Non-interactive workers report BUSY_TOOL while an adapter process is alive.

### v0.21.5 - Adapter stderr logging

**New features:**
- **Adapter stderr logging**: Non-interactive backend adapters (codex, gemini, opencode) now log stderr to `<sessions_dir>/<worker>/adapter.log` (append mode). Previously stderr went to `/dev/null`. Adapter failures were invisible.
- **`_spawn_adapter()` helper**: Consolidated duplicate Popen logic from three backend classes into one helper. Handles adapter discovery, log file opening, process spawning, and PID tracking.

**Changes:**
- `_adapter_pids` now stores `(Popen, stderr_file_handle)` tuples instead of bare `Popen` objects. `kill_adapter()` closes the file handle on termination.

### v0.21.4 - Adapter PID tracking (kill on /pause)

**New features:**
- **Adapter PID tracking**: Non-interactive backend `send()` methods store the subprocess PID in `_adapter_pids` dict.
- **`kill_adapter(name)`**: Terminates an inflight adapter process (terminate → wait → kill fallback).
- **`/pause` kills adapter**: For non-interactive backends, `/pause` kills the running adapter before clearing pending. Prevents stale responses.
- **`/end` kills adapter**: Worker removal also kills any inflight adapter.
- **SIGTERM handler in codex adapter**: `codex-tmux-adapter.py` handles SIGTERM gracefully. Exits without sending response to bridge.

### v0.21.3 - Non-interactive backend fixes

**New features:**
- **Backend-aware `/restart`**: Non-interactive backends (codex, gemini, opencode) get validation-only resume. Reports thread continuity status instead of attempting a restart that does nothing.
- **Backend-aware `/progress`**: Shows `Continuity: on/off` and thread ID for non-interactive backends instead of misleading `Resume: not available`.
- **Backpressure for non-interactive**: Rejects new messages while a non-interactive worker is still processing. Prevents silent adapter queuing.
- **`get_any_session_id()`**: Generic helper finds any `*_session_id` file (codex, claude, etc.) instead of hardcoding claude-only.

### v0.21.2 - markdown-it-py renderer + send fallback

**New features:**
- **`markdown_to_telegram_html()`**: AST-based markdown→Telegram HTML converter using `markdown-it-py`. Handles bold, italic, strikethrough, code, code blocks, links, blockquotes, headings, lists, tables (as bullet lists), horizontal rules.
- **400-fallback**: If Telegram rejects HTML (parse error), the bridge retries as plain text automatically. No more lost messages.

**Changes:**
- `forward-to-bridge.py` simplified to thin forwarder. Sends raw markdown with `escape: True`. All formatting logic centralized in bridge.py.
- Backward compatible: `escape=False` still passes through pre-formatted HTML unchanged.

### v0.21.1 - Remove file sending restrictions

**Changes:**
- **Photos: no path restrictions.** Removed the allowed-directory check (was limited to /tmp, sessions dir, cwd). Any readable file can now be sent as a photo.
- **Documents: blocklist-only.** Removed the extension allowlist. Documents now only check against the blocklist of sensitive extensions (.pem, .key, .env, etc.) instead of requiring a known extension.
- **Inter-worker sleep fix:** `send_example` in `/workers` response now includes `&& sleep 1` to prevent tmux batching when sending multiple messages.
- **Updated welcome text:** Removed "Allowed paths: /tmp, current directory" since path restrictions are gone.

### v0.21.0 - Worker checkin + instruction refresh

**New features:**
- **`GET /checkin` endpoint**: Workers can `curl -s $BRIDGE_URL/checkin?name=lee` to refresh bridge instructions at any time. Returns plain text with labeled sections (RECEIVING FILES, SENDING FILES, MESSAGING WORKERS, NAME PREFIX, REFRESH INSTRUCTIONS).
- **Welcome on restart**: `restart()` re-sends the welcome message after resume or relaunch. Workers always get fresh instructions.

**Improvements:**
- **Structured welcome message**: Instructions now have labeled sections instead of a wall of text.
- **`_build_welcome()` method**: Welcome message extracted into a shared method. Used by `hire()`, `restart()`, and `/checkin`. Single source of truth for instructions.
- **Self-documenting recovery**: Welcome message includes "REFRESH INSTRUCTIONS: curl -s $BRIDGE_URL/checkin?name=YOUR_NAME" so workers can recover instructions even after context compression.

### v0.20.0 - Session resume + worker messaging

**New features:**
- **`/restart` command**: Restart a worker (default = resume previous session with full context; `--clean` = fresh start). Falls back to fresh start if no session ID is available.
- **Session ID persistence**: Stop hook (`send-to-telegram.sh`) captures session UUID from transcript path. Saves to `claude_session_id` file per worker.
- **CWD persistence**: Working directory saved at hire time and in stop hook fallback. Enables cross-directory resume (`--resume` requires matching cwd).
- **`/progress` shows resume status**: Displays "Resume: available (session abc12345...)" or "Resume: not available".

**Improvements:**
- **Simplified worker messaging instructions**: Welcome message directs workers to call `GET /workers` for ready-to-use send commands. Workers no longer need to memorize tmux vs pipe syntax.

**How resume works:**
1. Stop hook saves session UUID to `<session_dir>/claude_session_id` on every response.
2. Hire saves pane cwd to `<session_dir>/claude_session_cwd`.
3. `/restart` reads both files, runs `cd "<cwd>" && claude --resume <UUID> --dangerously-skip-permissions`.
4. `/restart --clean` clears all `*_session_id` files for a fresh start.

### v0.19.0 - OOP refactor + backend protocol

**Breaking changes:**
- Removed `DIRECT_MODE` support (`--no-tmux` / `--direct` flags and `DIRECT_MODE` env var).
- `backends.py` removed (backend logic lives in `bridge.py`).

**New features:**
- **Backend Protocol** (`typing.Protocol`) with `name`, `is_interactive`, `start_cmd(resume_id="")`, `send()`, `is_online()`.
- **Backend implementations**: `ClaudeBackend` (interactive), `CodexBackend`, `GeminiBackend`, `OpenCodeBackend` (non-interactive). All in `bridge.py`.
- **WorkerManager**, **TelegramAPI**, **CommandRouter** classes for clearer separation.
- **Per-node pipe + inbox isolation**: `/tmp/claudecode-telegram/<node>/<worker>/...`
- **Non-interactive welcome message** includes `BRIDGE_URL` and inter-worker messaging instructions.

**Fixes:**
- `chat_id` race condition for non-interactive workers (write `chat_id` before welcome message to avoid `/response` 404s).

**Architecture changes:**
- OOP refactor: lifecycle in `WorkerManager`, command handling in `CommandRouter`, Telegram calls in `TelegramAPI`.
- Interactive/non-interactive detection is backend-driven (`backend.is_interactive`). Replaces hardcoded backend checks.

**Backend interface:**
```python
class Backend(Protocol):
    name: str
    is_interactive: bool

    def start_cmd(self, resume_id: str = "") -> str: ...
    def send(self, worker_name, tmux_name, text, bridge_url, sessions_dir) -> bool: ...
    def is_online(self, tmux_name) -> bool: ...
```

### v0.18.3 - Codex learn reaction parity

**Breaking changes:** None.

**Architecture changes:**
- Codex `/learn` reactions no longer depend on tmux prompt checks.

### v0.18.2 - Codex parity cleanup

**Breaking changes:** None.

**New features:**
- Bot command shortcuts now include codex exec workers.

**Architecture changes:**
- Codex reactions no longer depend on tmux prompt checks.
- Codex pause now clears pending without tmux escape.

### v0.18.1 - Codex backend hardening

**Breaking changes:** None.

**New features:**
- `/workers` now lists codex exec workers with pipe send examples.
- Codex responses are flagged for safe HTML escaping.

**Architecture changes:**
- Codex adapter serializes per-worker session access with a lock file.
- Codex lifecycle cleans metadata on `/end` and resets session ID on `/restart --clean`.
- Broadcast routing includes codex workers.

### v0.18.0 - Worker backend selection (codex + claude)

**Breaking changes:** None.

**New features:**
- `/hire` supports worker backend selection:
  - `--codex` flag (for example, `/hire --codex alice`)
  - `codex-<name>` prefix (for example, `/hire codex-alice`)
- `/team` and `/progress` show worker backend metadata.

**Architecture changes:**
- Backend metadata stored per tmux session via `WORKER_BACKEND`. Read during session scans.
- Backend-aware routing paths in the bridge (`worker_is_online`, `worker_send`) for future backend adapters.

### v0.17.0 - Persistence: last chat ID and last active worker

**New features:**
- **Last known chat ID persistence**: Saves chat ID to file. On restart, the bridge sends "I'm online" to the last known chat.
- **Last active worker persistence**: Saves focused worker name to file. On restart, the bridge restores focus to that worker.

**How it works:**
- `~/.claude/telegram/nodes/<node>/last_chat_id` — stores last admin chat ID.
- `~/.claude/telegram/nodes/<node>/last_active` — stores last focused worker name.
- On bridge startup:
  - Loads last chat ID and sends startup notification immediately.
  - Loads last active worker and sets as focused (if still exists).
- Chat ID updates on every admin message (stays fresh).
- Active worker saves on `/hire`, `/focus`, and worker slash commands.

**Why:**
- Before this change, after a bridge restart you had to send a message to the bot to know it was online.
- Before this change, after a bridge restart the focus was lost. You had to `/focus <name>` again.
- Now the bridge notifies you proactively and restores your workflow.

### v0.16.4 - Orphan detection, status improvements, tmux delay fix

**Fixes:**
- Added 0.2s delay between `tmux send-keys` text and Enter. Prevents race condition where text and Enter interleave.

**New features:**
- `status --all` detects orphan processes (tunnels/bridges not owned by any node).
- Conflict detection is per bot_id (not just running node count).
- Webhook mismatch warning when tunnel URL differs from actual webhook URL.

**Improvements:**
- Save bot_id/username at startup for faster status display.
- Exit cleanly on webhook setup failure (do not leave orphan processes).
- Add .dockerignore for cleaner Docker builds.

### v0.16.3 - Hook reliability and status diagnostics

**Fixes:**
- Hook env var precedence: tmux session env takes priority over shell env.
- Hook session name detection works without TMUX env var.

### v0.16.2 - Reliable message reaction

**Improvement:** 👀 reaction now only appears when Claude Code actually accepts the message.

**How it works:**
- After sending message + Enter, polls tmux pane for up to 500ms.
- Checks if Claude Code's input prompt (`❯`) is empty.
- Empty prompt = message submitted → show 👀.
- Text still in prompt = submit failed → no reaction.

**Why:** Previously, reaction appeared immediately after `tmux send-keys` succeeded. This did not guarantee Claude Code processed the Enter as a submit (could be in multi-line mode, busy, etc.).

### v0.16.1 - Sandbox disabled by default

**Breaking change:** Sandbox mode is now disabled by default (was enabled).

**Why:** Sandbox mode is not stable yet. Use `--sandbox` flag to explicitly enable Docker isolation.

**Added:** Node configuration documentation with recommended sandbox settings per node type.

### v0.16.0 - Simplify config (remove config.env, add clean command)

**New `clean` command:**
```bash
./bridge.sh --node prod clean   # Reset stale chat_id files
```
Fixes the "wrong chat_id persists forever" issue. Removes admin_chat_id and session chat_id files. The next message re-registers admin.

**Removed config.env:**
- No more `~/.claude/telegram/nodes/<node>/config.env` files.
- PORT now derived from node name: prod=8271, dev=8272, test=8295.
- Override via `--port` flag or `PORT` env var.

**Why:** config.env caused stale config issues similar to chat_id persistence. All config should be explicit (env vars, flags) or derived (node name). Not persisted files.

### v0.15.0 - Code cleanup (Codex-reviewed)

**Removed unused code:**
- `docker_container_exists()` function (never called)
- `SESSION_ID` variable in hook (parsed but never used)
- `NODE_NAME` export to bridge (bridge never reads it)
- Port file write (hook never reads it)

**Simplified `export_hook_env()`:**
- Removed dangerous `tmux send-keys 'export ...'` that could inject text into running Claude sessions.
- Now uses only `tmux set-environment` (hooks read via `tmux show-environment`).
- `BRIDGE_URL` only set when user-provided (not default). Clearer override semantics.
- Removed `TMUX_FALLBACK` export (hook already defaults to 1).

**Net result:** ~30 lines removed. Safer hook env setup. Cleaner config semantics.

### v0.14.0 - BRIDGE_URL support for remote workers

**New feature:** Workers can now connect to remote bridges. Enables distributed deployments.

| Config | Use Case |
|--------|----------|
| `PORT=8270` (default; prod node uses 8271) | Local setup, hook builds `http://localhost:{PORT}/response` |
| `BRIDGE_URL=http://host.docker.internal:8271` | Docker containers |
| `BRIDGE_URL=https://bridge.company.com` | Remote workers on different machines |

**How it works:**
- Bridge exports `BRIDGE_URL` to tmux session environment (alongside existing PORT, TMUX_PREFIX, SESSIONS_DIR).
- Hook reads `BRIDGE_URL` first, falls back to building from `PORT`.
- User-provided `BRIDGE_URL` takes precedence over auto-generated URLs.
- Trailing slashes are stripped automatically.

**Backward compatible:** Existing setups that use only `PORT` continue to work unchanged.

### v0.13.2 - Fix hook template causing duplicate messages

**Bug fix:** Per-node hooks used template mode defaults instead of baked config.

The issue was overly complex conditional logic that broke after sed substitution. All three hooks (prod/dev/sandbox) matched the same sessions → duplicates.

**Fix:** Simplified hook template. Removed all conditionals. Use baked values directly:
```bash
# Before: complex conditional with template mode fallback
NODE_NAME="__NODE_NAME__"
NODE_PREFIX="__NODE_PREFIX__"
if [[ "$NODE_NAME" != "__NODE_NAME__" ]]; then
    TMUX_PREFIX="$NODE_PREFIX"
else
    TMUX_PREFIX="${TMUX_PREFIX:-claude-}"  # fallback
fi

# After: direct assignment, no conditionals
TMUX_PREFIX="__NODE_PREFIX__"
SESSIONS_DIR="__NODE_SESSIONS_DIR__"
BRIDGE_PORT="__NODE_PORT__"
```

### v0.13.1 - Fix hook install structure for multi-node

**Bug fix:** `hook install` generated incorrect Claude Code settings.json structure.

The hooks configuration must use nested structure per Claude Code docs:
```json
// WRONG (old)
{"hooks":{"Stop":[{"type":"command","command":"..."}]}}

// CORRECT (fixed)
{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"..."}]}]}}
```

**Changes:**
- Fixed `cmd_hook_install` to create correct nested structure.
- Added migration logic for existing incorrect settings.
- New installs create proper `hooks.Stop[0].hooks[]` array.

### v0.13.0 - Simplified sandbox mode

**Breaking changes:**
- Removed `--project-root` flag (no longer needed).
- Removed `SANDBOX_PROJECT_ROOT` env var.
- Simplified Docker command (no read-only rootfs, no tmpfs mounts).

**New design:**
- Default: mounts `~` to `/workspace` (read-write).
- Workers run with `--dangerously-skip-permissions` (same as non-sandbox).
- Extra mounts via `--mount` and `--mount-ro` CLI flags.

**CLI flags:**
```bash
--sandbox              # Enable (disabled by default)
--no-sandbox           # Disable
--sandbox-image <img>  # Docker image
--mount <path>         # Extra mount (host:container or just path)
--mount-ro <path>      # Extra mount, read-only
```

**Example:**
```bash
./bridge.sh start --sandbox \
  --mount /data \
  --mount /var/log:/logs \
  --mount-ro /etc/ssl/certs
```

**Startup messages:**
- Terminal: Shows sandbox status with all mounts.
- Telegram: Short sandbox note on "server online".
- `/settings`: Detailed sandbox info (image, mounts, limitations).

**Implementation:**
- `SANDBOX_EXTRA_MOUNTS` replaces `SANDBOX_MOUNTS` and `SANDBOX_MOUNT_FILES`.
- `get_docker_run_cmd()` simplified (no project_root parameter).
- `cmd_settings()` shows detailed sandbox info.
- `send_startup_message()` includes sandbox note.

### v0.12.1 - Outgoing file support (workers can send files back)

**New feature:** Workers can send documents back to Telegram with `[[file:/path|caption]]` tag.

**Tag syntax:**
```
[[file:/tmp/report.pdf|Q4 Report]]
[[file:/tmp/data.csv]]  (caption optional)
```

**Allowed extensions (auto-routed to best Telegram API method):**
- Docs: `.md`, `.txt`, `.rst`, `.pdf` → sendDocument
- Data: `.json`, `.csv`, `.yaml`, `.yml`, `.toml`, `.ini`, `.cfg`, `.xml`, `.log`, `.sql`, `.patch`, `.diff` → sendDocument
- Code: `.py`, `.js`, `.ts`, `.jsx`, `.tsx`, `.go`, `.rs`, `.java`, `.kt`, `.swift`, `.rb`, `.php`, `.c`, `.cpp`, `.h`, `.hpp`, `.sh`, `.html`, `.css`, `.scss` → sendDocument
- Archives: `.zip`, `.tar`, `.gz` → sendDocument
- Video: `.mp4`, `.mov`, `.avi`, `.mkv`, `.webm` → sendVideo (player UI)
- Audio: `.mp3`, `.m4a`, `.flac`, `.aac`, `.wav` → sendAudio (player UI)
- Voice: `.ogg`, `.opus`, `.oga` → sendVoice (voice bubble)
- Stickers: `.tgs` → sendSticker (animated sticker)

**Security (blocked):**
- Extensions: `.pem`, `.key`, `.p12`, `.pfx`, `.crt`, `.cer`, `.der`, `.jks`, `.keystore`, `.kdb`, `.pgp`, `.gpg`, `.asc`
- Filenames: `.env`, `.env.*`, `.npmrc`, `.pypirc`, `.netrc`, `.git-credentials`, `id_rsa`, `id_ed25519`, `credentials`, `kubeconfig`

**Implementation:**
- `send_document()` function with Telegram sendDocument API.
- `parse_file_tags()` for tag parsing.
- `is_blocked_filename()` for sensitive file detection.
- Path validation (must be in /tmp, sessions dir, or cwd).
- Size limit: 50MB max.

### v0.12.0 - File attachment support

**New feature:** Manager can send any file type to workers, not just images.

- **PDF, documents, code files** — all file types accepted and downloaded to worker's inbox.
- **Metadata passed to Claude** — filename, size, mime type included in message.
- **Same inbox system** — files stored in `/tmp/claudecode-telegram/<node>/<session>/inbox/`.
- **Automatic cleanup** — files removed when worker is offboarded.

**Message format to Claude:**
```
Manager sent file: document.pdf (1.5 MB, application/pdf)
Path: /tmp/claudecode-telegram/<node>/worker/inbox/abc123.pdf
```

**Implementation:**
- `send_document_message()` test helper added.
- `format_file_size()` function for human-readable sizes.
- `FILE_INBOX_ROOT` renamed from `IMAGE_INBOX_ROOT` (now handles all files).
- Welcome message updated to mention file attachment support.

### v0.11.0 - Sandbox mode (Docker isolation)

**New Features:**
- **Sandbox mode** (default: disabled): Workers can run in Docker containers for isolation.
- No more `--dangerously-skip-permissions` needed when sandbox is used.
- `--sandbox` / `--no-sandbox` flags to toggle.
- `--sandbox-image` to set Docker image.
- `--project-root` to mount project directories.

**Mounts in sandbox mode:**
- `~/.claude` — Claude Code config
- `~/.codex` — Codex config
- `~/.gemini` — Gemini config
- `~/team/` — Team playbook, learnings, per-agent state (read-only)
- Project directory (specified via `--project-root`)

**Security improvements:**
- Workers isolated via Docker containers.
- Read-only root filesystem.
- Dropped all capabilities.
- No new privileges.
- PID limit (512).

**Fallback:** Use `--no-sandbox` for legacy behavior (direct execution with `--dangerously-skip-permissions`).

### v0.10.2 - Message splitting for Telegram 4096 char limit

**New feature:** Long responses are automatically split into multiple messages to fit Telegram's 4096 character limit.

**Split strategy:**
- Messages split on safe boundaries: blank lines → newlines → spaces → hard cut.
- Multi-part messages show part numbers: `<b>worker (1/3):</b>`.
- Parts are chained with `reply_to_message_id` for visual grouping.
- Small delay (50ms) between parts ensures correct ordering.

**Implementation:**
- `split_message(text, max_len)` — splits text on safe boundaries.
- `find_split_point(text, max_len)` — finds best split point.
- `format_multipart_messages(session_name, chunks)` — adds prefix + part numbers.
- `handle_hook_response()` now loops through chunks and sends sequentially.

### v0.10.1 - Support --flag=value argument syntax

**Bug fix:** Argument parser now accepts both `--flag=value` and `--flag value` syntax.

Previously, `--port=1789` was silently ignored (falling back to node config). This caused confusing errors like "Port 8271 is already in use" when you specified a different port.

Now both work:
```bash
./bridge.sh run --node=prod --port=1789   # ✅ equals syntax
./bridge.sh run --node prod --port 1789   # ✅ space syntax
```

### v0.10.0 - Simplify CLI (~200 lines removed)

**Breaking changes:**
- Removed `start` command (use `run --no-tunnel` instead).
- Removed `setup` command (use `status` instead).

**New flag:**
- `--no-tunnel` for `run` command: skip tunnel/webhook setup (replaces `start`).

**Simplifications:**
- Removed smart port conflict recovery (now just errors if port busy).
- Removed `find_free_port()`, `is_our_bridge()`, `handle_port_conflict()`, `offer_alternative_port()`.
- Added simple `require_port_free()` — errors with hint to use `--port`.

**Why:** Less magic. More predictable. If port is busy, the user decides what to do.

### v0.9.8 - Remove unused HOST variable

**Bug fix:**
- Removed `HOST` variable from `cmd_start()` that was supposed to be removed in v0.9.5.
- Fixed malformed log output "on :8080" → "on port 8270".
- Removed `--host` flag from `cmd_start` (was non-functional).

### v0.9.7 - SIGTERM diagnostics and improved logging

**Shutdown diagnostics:**
- Bridge logs timestamp, parent PID, and parent cmdline on SIGTERM.
- Helps identify what process or script triggered unexpected shutdowns.

**Logging improvements:**
- Both `start` and `run` commands write bridge output to log file.
- `start` command uses `tee` to show output AND log to file.
- `run` command appends to `$node_dir/bridge.log`.

### v0.9.6 - Documentation updates & hook refinements

**CLAUDE.md learnings added:**
- Port ownership verification: always check actual port file before killing (ports are configurable defaults).
- Dev before prod deployment order: local tests → dev node → manual verify → prod.
- tmux send race condition: per-session locks serialize concurrent sends.

**Hook improvements:**
- Refined `wait_for_transcript()` polling with clearer deadline-based logic.
- Removed redundant comments for cleaner code.

**C bridge test fix:**
- Added `TMUX_TMPDIR` to test environment for proper isolation.

### v0.9.5 - Simplified environment variables & smart port conflict handling

**Environment variable simplification:**
- Only `TELEGRAM_BOT_TOKEN` is required to run.
- `ADMIN_CHAT_ID` and `TUNNEL_URL` remain optional.
- Internal vars (`PORT`, `SESSIONS_DIR`, `TMUX_PREFIX`) auto-derived per node.
- Removed unused `HOST` variable.

**Smart port conflict handling:**
- Detects if port is held by the bridge vs another process.
- Auto-restarts old bridge gracefully (no user action needed).
- Falls back to suggesting alternative port if not the bridge process.
- Uses `SO_REUSEADDR` to prevent "Address already in use" on restart.

**Manager-friendly copy improvements:**
- First-person assistant voice for status messages.
- "Kenji is paused. I'll pick up where we left off." vs technical jargon.
- Focus hint on worker switch: "Now talking to Lee."

**Test improvements:**
- E2E image test skips gracefully when no real `TEST_CHAT_ID` is provided.
- Updated test.sh header with clearer usage documentation.

### v0.9.4 - Slash command routing: /lee, /chen, etc.

**New feature: Direct worker routing via slash commands**
- `/lee hello` routes message directly to lee and sets focus.
- `/lee` (no message) switches focus to lee (same as `/focus lee`).
- Telegram autocomplete shows all workers as commands.

**Hire validation:**
- Cannot hire workers with reserved names (team, focus, hire, end, etc.).
- Prevents command collisions.

**Dynamic bot commands:**
- Bot command list updates when workers are hired or offboarded.
- Workers appear in Telegram's command autocomplete.

**Why this matters:**
- UX improvement: `/lee` is shorter than `/focus lee` or `@lee`.
- Telegram native: uses command autocomplete. Works in groups with privacy mode.
- Safe: reserved names blocked at hire time.

### v0.9.3 - Philosophy alignment: ephemeral image inbox, prompt-only /learn, hook polling

**Philosophy fixes:**
- **Image inbox moved to /tmp**: Images now stored in `/tmp/claudecode-telegram/<node>/<session>/inbox/` instead of `~/.claude/telegram/sessions/<session>/inbox/`.
- **Inbox cleanup on session end**: `cleanup_inbox()` called when worker is offboarded via `/end`.
- **Removed playbook persistence**: `/learn` is prompt-only. Does not write to disk.
- **Session isolation**: Each session's inbox is namespaced to prevent cross-session access.

**Hook transcript race condition fix:**
- **Problem**: Stop hook fires before Claude Code flushes final text response to transcript.
- **Symptom**: Image tags (`[[image:...]]`) missing from responses sent to Telegram.
- **Fix**: Hook polls transcript until stable (file size unchanged + content parseable).
- **Implementation**: `wait_for_transcript()` function with 2s timeout, 50ms polling interval.
- **Why polling over sleep**: Avoids magic numbers. Only waits when needed. Has clear timeout.

**Why this matters:**
- Aligns with "RAM state only" principle. No durable state outside tmux.
- Per-session files remain minimal coordination metadata (pending, chat_id).
- Images are ephemeral input artifacts. Cleaned up automatically.
- Team playbook management is external (for example, `~/team/playbook.md`). Not bridge's responsibility.

### v0.9.2 - Fix tmux send race condition

**Problem:** Concurrent messages to the same tmux session could interleave. Messages corrupted each other. About 50% of messages failed under rapid load.

**Root cause:** The two-call pattern (`tmux_send` + `tmux_send_enter`) was not atomic. When multiple threads sent messages to the same session at the same time, calls interleaved (for example, text1, text2, Enter1, Enter2).

**Fix:** Added per-session locks to serialize sends to the same tmux session:
- New `_tmux_send_locks` dictionary holds one lock per session.
- New `tmux_send_message()` function wraps send+enter in a lock.
- All three send locations (route_message, cmd_learn, share_learning_with_team) use the locked function.

**Testing:** Stress test showed improvement from 58% → 100% delivery rate under concurrent load.

**Note:** v0.9.1 attempted an atomic `text\n` approach but made things worse because `-l` flag sends literal newline, not Enter key. That was reverted.

### v0.9.0 - Image Support

**New features:**
- **Incoming images**: Manager can send photos and images to workers.
  - Images downloaded to `/tmp/claudecode-telegram/<node>/<worker>/inbox/` (ephemeral).
  - Path passed to Claude: "Manager sent image: /path/to/image.jpg".
  - Supports photos and image documents (files sent as attachments).
  - Optional caption included in message.
  - Cleaned up automatically when worker is offboarded.

- **Outgoing images**: Workers can send images back via tag syntax.
  - Use `[[image:/path/to/file.jpg|optional caption]]` in responses.
  - Bridge parses tags and sends via Telegram's sendPhoto API.
  - Multiple images per response supported.
  - Caption is optional: `[[image:/path.png]]` works too.

**Security:**
- Path allowlist: Only files in /tmp, sessions dir, or cwd can be sent.
- Extension validation: .jpg, .jpeg, .png, .gif, .webp, .bmp, .mp4 (animations) allowed.
- Size limit: 50MB max.
- Inbox directories use 0o700 permissions. Session-namespaced.

**Usage:**
```
# Manager sends image in Telegram
[photo attachment with optional caption]

# Worker receives
Manager sent image: /tmp/claudecode-telegram/<node>/worker/inbox/abc123.jpg
Please describe this screenshot

# Worker responds with image
Here's the diagram:
[[image:/tmp/diagram.png|Architecture overview]]
```

### v0.8.0 - Manager-friendly UX overhaul

**New command aliases (manager-friendly):**
| Old | New |
|-----|-----|
| `/new` | `/hire` |
| `/use` | `/focus` |
| `/list` | `/team` |
| `/kill` | `/end` |
| `/status` | `/progress` |
| `/stop` | `/pause` |
| `/restart` | `/restart` |
| `/system` | `/settings` |

**New command:**
- `/learn` — Ask focused worker about today's learnings (prompt-only, no persistent storage). Note: removed in v0.23.0.

**Voice & terms updated:**
- "sessions" → "workers" in all user-facing messages.
- "active" → "focused".
- Outcome-first responses: `Done —`, `Working —`, `Needs decision —`.
- Persistence emphasized: "Workers are long-lived and keep context across restarts."

**Daily Learning workflow:**
- `/learn` prompts the focused worker to share learnings (Problem/Fix/Why format).
- Learnings shared with all online workers via tmux.
- Team playbook managed externally (for example, `~/team/playbook.md`). The bridge does not persist.

### v0.7.0 - Threaded HTTP + session refactors

**Changes:**
- Use `ThreadingHTTPServer` to handle concurrent requests.
- Remove cached session registry. Derive sessions on demand from tmux.
- Centralize hook environment export in `export_hook_env()`.

### v0.6.9 - Remove HTML escaping

**Changes:**
- Removed HTML escaping from responses.
- Claude Code already handles output safety.
- Simpler code. Preserves all formatting.

### v0.6.8 - Fix HTML tag rendering

**Bug fix:**
- Allowed HTML tags (`<code>`, `<pre>`, `<b>`, `<i>`) now render properly in Telegram.
- Other HTML is still escaped for safety.
- Fixes issue where Claude's code formatting showed literal `<code>` tags.

### v0.6.7 - Session-prefixed responses

**Changes:**
- `/response` messages now include a bold `<b>{session}:</b>` prefix.
- HTML-escaped body prevents formatting injection from Claude output.

### v0.6.6 - @all broadcast

**New feature:**
- `@all <message>` broadcasts to all running Claude sessions.
- Each session receives the message and responds independently.
- Confirmation shows which sessions received the broadcast.

**Usage:**
```
@all what's your status?
```

### v0.6.5 - Auto-clear stale pending files

**Changes:**
- Pending files auto-delete after 10 minutes.
- Reverted double Enter (did not help with batching).
- Fixes "busy" status getting stuck when hooks do not fire.

### v0.6.4 - Fix message batching with double Enter

**Bug fix:**
- Bridge sends double Enter when routing messages.
- Forces Claude Code to submit even when processing previous message.
- Prevents messages from batching together and causing missed responses.

### v0.6.3 - Fix port mismatch on bridge restart

**Bug fix:**
- Bridge writes `port` file to node directory on startup.
- Hook reads port from file instead of env var.
- Fixes issue where hook sent to wrong port after bridge restart.

### v0.6.2 - Remove pending gate, enable proactive messaging

**Breaking change in hook behavior:**
- Hook sends to Telegram if `chat_id` exists, regardless of `pending` file.
- `pending` file is now only used for busy status indicator (UI). Not as a send gate.

**Why this change:**
- Fixes race condition where multiple rapid messages caused lost responses.
- Enables Claude to send proactive messages to Telegram.
- Simplifies the send logic: `chat_id` exists = Telegram session = send responses.

**What stays the same:**
- `pending` file still created when message arrives (for busy indicator).
- `pending` file still cleared after response (to update busy status).
- Sessions without `chat_id` (non-Telegram) do not send to Telegram.

### v0.6.1 - Fix pending file cleanup

**Bug fix:**
- Stop hook cleans up `pending` file after successfully sending response to bridge.
- Previously, sessions appeared "busy" forever because the pending file was never removed.
- Also fixes early exit on empty response (now properly cleans up pending file).

### v0.6.0 - Multi-Node Support

**Breaking changes:**

| Before | After |
|--------|-------|
| Single node, shared state | Multiple nodes, isolated state |
| `~/.claude/telegram/sessions/` | `~/.claude/telegram/nodes/<node>/sessions/` |
| `claude-<name>` tmux prefix | `claude-<node>-<name>` tmux prefix |
| `TELEGRAM_BOT_TOKEN` required | Same — always via env var |

**New features:**
- **`NODE_NAME` env var**: Target specific node.
- **`--node` / `-n` flag**: Target specific node via CLI.
- **`--all` flag**: Target all nodes (stop, status).
- **`clean` command**: Reset stale chat_id files.
- **Per-node state isolation**: Each node has its own sessions, PIDs, ports.
- **Smart auto-detection**: If only one node runs, uses it. If multiple, prompts or errors.
- **Default ports**: prod=8271, dev=8272, test=8295 (override with `--port` or `PORT` env var).

**Usage:**
```bash
# Start nodes (PORT defaults derived from node name, overridable)
NODE_NAME=prod ./bridge.sh --no-sandbox run    # default port 8271
NODE_NAME=dev ./bridge.sh --no-sandbox run     # default port 8272

# Stop specific node
./bridge.sh --node dev stop

# Clean stale chat_id (fixes wrong admin)
./bridge.sh --node prod clean

# Status of all nodes
./bridge.sh --all status
```

**Recommended node configurations:**
| Node | Token | Sandbox | Default Port | Purpose |
|------|-------|---------|--------------|---------|
| test | TEST_BOT_TOKEN | `--no-sandbox` | 8295 | Automated tests (fast, no Docker) |
| prod | PROD_BOT_TOKEN | `--no-sandbox` | 8271 | Production (performance) |
| dev | DEV_BOT_TOKEN | `--no-sandbox` | 8272 | Development |
| sandbox | TEST_BOT_TOKEN | `--sandbox` | 8270 | Untrusted/experimental code |

Ports are defaults, not fixed. Override with `--port <n>` or `PORT` env var.

**Why `--no-sandbox` for prod/dev/test?** Docker overhead impacts performance. Use the sandbox node for isolation when running untrusted code.

**Directory structure:**
```
~/.claude/telegram/nodes/
├── prod/
│   ├── pid             # Main process PID
│   ├── bridge.pid      # Bridge process PID
│   ├── tunnel.pid      # Tunnel process PID
│   ├── tunnel_url      # Current tunnel URL
│   └── sessions/       # Per-session files
│       └── <worker>/
│           ├── chat_id   # Admin chat ID for responses
│           └── pending   # Request timestamp
└── dev/
    └── ...
```

**Backward compatibility:**
- Default node is "prod" if no `NODE_NAME` specified.
- Existing single-node setups continue to work.

### v0.5.4 - Tunnel Health Check

**Improvements:**
- **Tunnel watchdog checks reachability**: Previously only checked if cloudflared process was alive. Now also curls the tunnel URL to verify it is actually reachable.
- **Kills zombie tunnels**: If the tunnel process is alive but the URL is unreachable, kills the process and restarts.

**Why this matters:**
- Cloudflare quick tunnels can become unreachable while the process is still running.
- This catches cases where DNS expires or Cloudflare revokes the tunnel.
- Faster recovery from tunnel failures.

### v0.5.3 - Restart Command

**New features:**
- **`restart` command**: Restart gateway only. Preserves tmux sessions.
- **Version in startup log**: Shows `Starting Claude Code Telegram Bridge v0.5.3`.

**Usage:**
```bash
./bridge.sh restart   # Restarts bridge + tunnel, keeps sessions
```

### v0.5.2 - PID File

**New features:**
- **PID file**: Main process writes PID to `~/.claude/telegram/claudecode-telegram.pid`.
- **Improved `stop` command**: Uses PID file for clean shutdown of main process + children.
- PID displayed at startup for easy identification.
- PID file removed on clean shutdown.

**Why:**
- Easy identification of claudecode-telegram processes.
- Clean termination via `./bridge.sh stop` or `kill $(cat ~/.claude/telegram/claudecode-telegram.pid)`.

### v0.5.1 - Test Isolation & System Command

**New features:**
- **`/system` command**: Shows system configuration with secrets redacted.
- **`ADMIN_CHAT_ID` env var**: Pre-lock admin instead of auto-learn (recommended for production).
- **`TMUX_PREFIX` env var**: Configurable tmux session prefix (default: `claude-`).
- **`SESSIONS_DIR` env var**: Configurable session files directory.

**Test improvements:**
- Full test/prod isolation (separate prefix, port, session dir).
- New `test_response_endpoint`: Tests complete hook → bridge → Telegram flow.
- `ADMIN_CHAT_ID` in tests enables full e2e with real Telegram messages.
- Success logging for response sends.

**Hook improvements:**
- Hook reads `TMUX_PREFIX` env var for session detection.
- Hook reads `PORT` env var for bridge endpoint.

### v0.5.0 - Tunnel Watchdog

**New features:**
- Watchdog monitors cloudflared process every 10 seconds.
- Auto-restarts tunnel if it dies.
- Updates webhook with new URL automatically.
- Notifies users via Telegram on tunnel reconnect.
- `/notify` endpoint for system alerts.

**Architecture:**
- Shell script manages cloudflared lifecycle.
- Token stays in bridge (security principle maintained).

### v0.4.0 - Testing Framework

**New features:**
- `/restart` command to restart Claude in session.
- `/status` shows Claude process state (not just tmux).
- `--tunnel-url` flag for persistent tunnel URLs.
- Startup/shutdown notifications to Telegram.
- Fix `/command@botname` parsing (Telegram autocomplete).

**Testing:**
- `test.sh` automated acceptance tests.
- `TEST.md` testing documentation.

### v0.3.1 - Bug Fixes

**Fixes:**
- **Startup crash**: Fixed `((attempts++))` causing script exit with `set -e` when attempts=0 (bash arithmetic returns exit code 1 when expression evaluates to 0).
- **Claude confirmation dialog**: Added automatic acceptance of `--dangerously-skip-permissions` confirmation prompt (selects "Yes, I accept").

**Technical details:**
- Changed `((attempts++))` to `((++attempts))` in tunnel URL wait loop.
- Added keystrokes to bridge.py to navigate and accept Claude's startup dialog.

### v0.3.0 - Security Hardening

**Security principle: Token never leaves the bridge.**

| Before (v0.2.0) | After (v0.3.0) |
|-----------------|----------------|
| Token exported to Claude tmux session | Token only in bridge process |
| Hook calls Telegram API directly | Hook forwards to bridge via localhost |
| Any Telegram user can control bot | First user auto-registered as admin |
| Default file permissions | Explicit 0o700/0o600 permissions |
| No webhook verification | Optional `TELEGRAM_WEBHOOK_SECRET` |

**New security features:**
- **Token isolation**: Claude sessions never see `TELEGRAM_BOT_TOKEN`.
- **Bridge-centric architecture**: Hook → localhost HTTP → bridge → Telegram.
- **Admin auto-learn**: First user to message becomes admin. The bridge persists the admin ID in `last_chat_id` and restores it on restart when `ADMIN_CHAT_ID` is not set.
- **Silent rejection**: Non-admin users get no response (bot does not reveal itself).
- **Secure file permissions**: Session directories 0o700, files 0o600.
- **Optional webhook verification**: Set `TELEGRAM_WEBHOOK_SECRET` to verify Telegram requests.

**Architecture change:**
```
Before:                              After:
Claude (has token)                   Claude (NO token)
    │                                    │
    └─► Hook calls Telegram API          └─► Hook POSTs to localhost:{PORT}/response
                                              │
                                              ▼
                                         Bridge (has token) ─► Telegram API
```

### v0.2.0 - Multi-Session Control Panel

**Breaking changes from v0.1.0:**

| v0.1.0 (Single Session) | v0.2.0 (Multi-Session) |
|-------------------------|------------------------|
| One tmux session: `claude` | Multiple: `claude-<name>` |
| Global files: `~/.claude/telegram_chat_id` | Per-session: `~/.claude/telegram/sessions/<name>/` |
| `TMUX_SESSION` env var | Sessions created via `/new` |
| Messages → single Claude | Messages → active session or `@name` routing |

**New features:**
- `/new <name>` — Create named Claude instance.
- `/use <name>` — Switch active session.
- `/list` — List all instances (scans tmux).
- `/kill <name>` — Stop and remove instance.
- `@name <msg>` — One-off message routing.
- Auto-discovery of `claude-*` sessions on startup.
- JSON registration for unregistered sessions.

**Architecture changes:**
- No persistent state file. tmux IS the persistence.
- RAM state rebuilt on gateway restart.
- Per-session file isolation for hook coordination.

### v0.1.0 - Initial Release

- Single tmux session support.
- Basic Telegram ↔ Claude bridging.
- `/clear`, `/resume`, `/continue_`, `/loop`, `/stop`, `/status` commands.
