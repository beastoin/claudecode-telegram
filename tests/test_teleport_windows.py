"""TDD tests for teleport-to-Windows support.

Teleporting TO a Windows host requires adapting all bash-specific helpers
in the teleport pipeline to use PowerShell equivalents:
  - _ensure_workspace_trusted_remote: fcntl → PowerShell JSON edit
  - sync_session_transcript: bash mkdir → PowerShell New-Item
  - sync_shared_repos: bash -c git/rsync → skip or PowerShell
  - install_hooks_on_target: chmod/python3/fcntl → PowerShell
  - rsync_working_directory: mkdir -p → PowerShell New-Item
  - _remap_path: Linux /home/claude → Windows C:/Users/...
"""

import contextlib
import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch, call
import subprocess

import pytest


@pytest.fixture(autouse=True)
def _bridge_env(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fake:token")
    monkeypatch.setenv("ADMIN_CHAT_ID", "12345")
    monkeypatch.setenv("NODE_NAME", "test")
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setenv("BRIDGE_SESSIONS_DIR", str(sessions))
    monkeypatch.setenv("TEAM_DIR", str(tmp_path / "team"))
    import bridge

    saved = {
        "SESSIONS_DIR": bridge.SESSIONS_DIR,
        "WORKER_REGISTRY_FILE": bridge.WORKER_REGISTRY_FILE,
        "NODE_DIR": bridge.NODE_DIR,
        "WORKER_PIPE_ROOT": getattr(bridge, "WORKER_PIPE_ROOT", None),
        "admin_chat_id": bridge.admin_chat_id,
        "transport": bridge.transport,
        "BRIDGE_PUBLIC_URL": bridge.BRIDGE_PUBLIC_URL,
    }
    bridge.SESSIONS_DIR = sessions
    bridge.WORKER_REGISTRY_FILE = tmp_path / "workers.json"
    bridge.NODE_DIR = tmp_path / "node"
    bridge.NODE_DIR.mkdir(exist_ok=True)
    bridge.WORKER_PIPE_ROOT = tmp_path / "pipes"
    bridge.WORKER_PIPE_ROOT.mkdir(exist_ok=True)
    bridge.admin_chat_id = 12345
    bridge.transport = MagicMock()
    bridge.BRIDGE_PUBLIC_URL = "http://100.125.36.102:8271"
    yield
    bridge.SESSIONS_DIR = saved["SESSIONS_DIR"]
    bridge.WORKER_REGISTRY_FILE = saved["WORKER_REGISTRY_FILE"]
    bridge.NODE_DIR = saved["NODE_DIR"]
    if saved["WORKER_PIPE_ROOT"] is not None:
        bridge.WORKER_PIPE_ROOT = saved["WORKER_PIPE_ROOT"]
    bridge.admin_chat_id = saved["admin_chat_id"]
    bridge.transport = saved["transport"]
    bridge.BRIDGE_PUBLIC_URL = saved["BRIDGE_PUBLIC_URL"]
    bridge.worker_manager.invalidate_sessions_cache()


def _win_machine():
    import bridge

    return bridge.Machine(
        id="winbox",
        ssh_target="windows-triassic-6",
        bridge_base_url="http://100.125.36.102:8271",
        home_root="C:/Users/beastoinagents",
        os_family="windows",
    )


def _mock_remote_run_ok(stdout=""):
    r = MagicMock()
    r.returncode = 0
    r.stdout = stdout
    r.stderr = ""
    return r


# ── 0. _win_to_wsl_path: Windows→WSL path conversion ─────────────────────


class TestWinToWslPath:
    def test_drive_letter_conversion(self):
        from claudecode import _win_to_wsl_path

        assert _win_to_wsl_path("C:/Users/foo/bar") == "/mnt/c/Users/foo/bar"
        assert _win_to_wsl_path("D:\\Projects\\test") == "/mnt/d/Projects/test"

    def test_lowercase_drive(self):
        from claudecode import _win_to_wsl_path

        assert _win_to_wsl_path("c:/data") == "/mnt/c/data"

    def test_unix_path_passthrough(self):
        from claudecode import _win_to_wsl_path

        assert _win_to_wsl_path("/home/claude/project") == "/home/claude/project"

    def test_trailing_slash_preserved(self):
        from claudecode import _win_to_wsl_path

        assert _win_to_wsl_path("C:/Users/foo/") == "/mnt/c/Users/foo/"


# ── 1. _remap_path: Linux→Windows path mapping ────────────────────────────


class TestRemapPathWindows:
    def test_remap_linux_path_to_windows_target(self):
        """When target is a Windows host, remap $HOME → C:/Users/beastoinagents."""
        import bridge

        local_home = os.path.expanduser("~")
        with (
            patch("claudecode._get_remote_home", return_value="C:/Users/beastoinagents"),
            patch("bridge._get_machine_for_host", return_value=_win_machine()),
        ):
            result = bridge._remap_path(f"{local_home}/claudecode-telegram", "windows-triassic-6")
        assert result == "C:/Users/beastoinagents/claudecode-telegram"

    def test_remap_preserves_subpath(self):
        """Subpaths after $HOME are preserved during remap."""
        import bridge

        local_home = os.path.expanduser("~")
        with (
            patch("claudecode._get_remote_home", return_value="C:/Users/beastoinagents"),
            patch("bridge._get_machine_for_host", return_value=_win_machine()),
        ):
            result = bridge._remap_path(f"{local_home}/team/lee/charter.md", "windows-triassic-6")
        assert result == "C:/Users/beastoinagents/team/lee/charter.md"


# ── 2. _ensure_workspace_trusted_remote: no fcntl on Windows ──────────────


class TestEnsureWorkspaceTrustedWindows:
    def test_uses_powershell_instead_of_python3_fcntl_on_windows(self):
        """On Windows targets, workspace trust must NOT use python3 -c with fcntl
        (fcntl doesn't exist on Windows). Should scp a .ps1 script and run via ssh."""
        import bridge

        subprocess_calls = []

        def capture_subprocess(cmd, **kwargs):
            subprocess_calls.append(cmd)
            r = MagicMock()
            r.returncode = 0
            r.stdout = "trusted"
            r.stderr = ""
            return r

        with (
            patch("bridge._is_windows_host", return_value=True),
            patch("bridge._subprocess_runner") as mock_subproc,
        ):
            mock_subproc.run = capture_subprocess
            bridge._ensure_workspace_trusted_remote(
                "C:/Users/beastoinagents/project",
                "windows-triassic-6",
            )

        all_cmds = " ".join(str(a) for c in subprocess_calls for a in c)
        assert "fcntl" not in all_cmds, "fcntl doesn't exist on Windows"
        scp_calls = [c for c in subprocess_calls if c[0] == "scp"]
        assert len(scp_calls) >= 1, f"Expected scp call to upload .ps1 script, got: {subprocess_calls}"
        ssh_calls = [c for c in subprocess_calls if c[0] == "ssh" and "powershell" in " ".join(str(a) for a in c)]
        assert len(ssh_calls) >= 1, f"Expected ssh+powershell call, got: {subprocess_calls}"

    def test_still_uses_python3_on_linux(self):
        """Linux targets still use the python3 -c approach (regression check)."""
        import bridge

        calls = []

        def capture_remote_run(cmd, **kwargs):
            calls.append(cmd)
            return _mock_remote_run_ok("trusted")

        with (
            patch("bridge._remote_run", side_effect=capture_remote_run),
            patch("bridge._is_windows_host", return_value=False),
        ):
            bridge._ensure_workspace_trusted_remote(
                "/home/claude/project",
                "linux-host",
            )

        all_cmds = " ".join(str(a) for c in calls for a in c)
        assert "python3" in all_cmds


# ── 3. sync_session_transcript: mkdir on Windows ──────────────────────────


class TestSyncSessionTranscriptWindows:
    def test_mkdir_uses_powershell_on_windows_target(self):
        """When syncing transcript TO a Windows host, mkdir should use PowerShell,
        not 'bash -c mkdir -p $HOME/...'."""
        import bridge

        calls = []

        def capture_remote_run(cmd, **kwargs):
            calls.append(cmd)
            return _mock_remote_run_ok()

        subprocess_calls = []

        def capture_subprocess(cmd, **kwargs):
            subprocess_calls.append(cmd)
            r = MagicMock()
            r.returncode = 0
            return r

        with (
            patch("bridge._remote_run", side_effect=capture_remote_run),
            patch("bridge._is_windows_host", return_value=True),
            patch("bridge._get_remote_home", return_value="C:/Users/beastoinagents"),
            patch("bridge._subprocess_runner") as mock_subproc,
        ):
            mock_subproc.run = capture_subprocess
            bridge.sync_session_transcript(
                "abc123",
                "/home/claude/project",
                "C:/Users/beastoinagents/project",
                source_host=None,
                target_host="windows-triassic-6",
            )

        all_cmds = " ".join(str(a) for c in calls for a in c)
        assert "bash" not in all_cmds, "Windows host cannot run bash -c"


# ── 4. sync_shared_repos: skip bash on Windows target ─────────────────────


class TestSyncSharedReposWindows:
    def test_skips_bash_commands_on_windows_target(self):
        """sync_shared_repos uses 'bash -c' for git pull and rsync deploy.
        On Windows targets, these must NOT use bash."""
        import bridge

        calls = []

        def capture_remote_run(cmd, **kwargs):
            calls.append(cmd)
            return _mock_remote_run_ok()

        with (
            patch("bridge._remote_run", side_effect=capture_remote_run),
            patch("bridge._is_windows_host", return_value=True),
            patch("bridge._get_remote_home", return_value="C:/Users/beastoinagents"),
            patch("bridge._subprocess_runner") as mock_subproc,
        ):
            mock_subproc.run.return_value = _mock_remote_run_ok()
            warnings = bridge.sync_shared_repos("windows-triassic-6", chat_id=12345)

        for c in calls:
            cmd_str = " ".join(str(a) for a in c)
            assert "bash -c" not in cmd_str, f"Windows host cannot run bash: {c}"


# ── 5. install_hooks_on_target: no chmod on Windows ───────────────────────


class TestInstallHooksWindows:
    def test_skips_chmod_on_windows_target(self):
        """chmod is a Unix command. On Windows, hook installation must not call chmod."""
        import bridge

        calls = []

        def capture_remote_run(cmd, **kwargs):
            calls.append(cmd)
            return _mock_remote_run_ok()

        with (
            patch("bridge._remote_run", side_effect=capture_remote_run),
            patch("bridge._is_windows_host", return_value=True),
            patch("bridge._get_remote_home", return_value="C:/Users/beastoinagents"),
            patch("bridge._subprocess_runner") as mock_subproc,
        ):
            mock_subproc.run.return_value = _mock_remote_run_ok()
            warnings = bridge.install_hooks_on_target("windows-triassic-6")

        for c in calls:
            assert c[0] != "chmod", f"Windows host cannot run chmod: {c}"

    def test_no_fcntl_in_python_script_on_windows(self):
        """If install_hooks runs python3 on the target, it must not import fcntl."""
        import bridge

        calls = []

        def capture_remote_run(cmd, **kwargs):
            calls.append(cmd)
            return _mock_remote_run_ok()

        with (
            patch("bridge._remote_run", side_effect=capture_remote_run),
            patch("bridge._is_windows_host", return_value=True),
            patch("bridge._get_remote_home", return_value="C:/Users/beastoinagents"),
            patch("bridge._subprocess_runner") as mock_subproc,
        ):
            mock_subproc.run.return_value = _mock_remote_run_ok()
            bridge.install_hooks_on_target("windows-triassic-6")

        for c in calls:
            cmd_str = " ".join(str(a) for a in c)
            if "python3" in cmd_str or "python" in cmd_str:
                assert "fcntl" not in cmd_str, f"fcntl doesn't exist on Windows: {c}"


# ── 6. rsync_working_directory: mkdir on Windows target ───────────────────


class TestRsyncWorkingDirectoryWindows:
    def test_mkdir_uses_powershell_on_windows_target(self):
        """rsync_working_directory calls mkdir -p on the target. On Windows,
        this must use PowerShell New-Item or equivalent."""
        import bridge

        calls = []

        def capture_remote_run(cmd, **kwargs):
            calls.append(cmd)
            return _mock_remote_run_ok()

        with (
            patch("bridge._remote_run", side_effect=capture_remote_run),
            patch("bridge._is_windows_host", return_value=True),
            patch("bridge._subprocess_runner") as mock_subproc,
        ):
            mock_subproc.run.return_value = _mock_remote_run_ok()
            bridge.rsync_working_directory(
                "/home/claude/project",
                "C:/Users/beastoinagents/project",
                source_host=None,
                target_host="windows-triassic-6",
            )

        mkdir_calls = [c for c in calls if "mkdir" in " ".join(str(a) for a in c)]
        for c in mkdir_calls:
            cmd_str = " ".join(str(a) for a in c)
            assert "bash" not in cmd_str, f"Windows host cannot run bash: {c}"


# ── 7. do_teleport: full pipeline to Windows target ───────────────────────


class TestDoTeleportToWindows:
    def test_teleport_to_windows_does_not_use_bash(self):
        """Full teleport pipeline to Windows must never invoke 'bash' on the target."""
        import bridge

        remote_calls = []

        def capture_remote_run(cmd, **kwargs):
            remote_calls.append((cmd, kwargs))
            r = _mock_remote_run_ok()
            if cmd[0] == "tmux" and "display-message" in cmd:
                r.stdout = "12345"
            return r

        workers_mock = MagicMock()
        workers_mock.get_registered_sessions.return_value = {
            "testworker": {"tmux": "claude-test-testworker", "host": None, "backend": "claude"},
        }
        workers_mock.send = MagicMock()
        workers_mock._build_welcome = MagicMock(return_value="welcome")

        patches = {
            "_remote_run": patch("bridge._remote_run", side_effect=capture_remote_run),
            "_is_windows_host": patch("bridge._is_windows_host", return_value=True),
            "_get_machine_for_host": patch("bridge._get_machine_for_host", return_value=_win_machine()),
            "_get_remote_home": patch("bridge._get_remote_home", return_value="C:/Users/beastoinagents"),
            "get_worker_host": patch("bridge.get_worker_host", return_value=None),
            "get_claude_session_cwd": patch("bridge.get_claude_session_cwd", return_value="/home/claude/project"),
            "_remap_path": patch("bridge._remap_path", return_value="C:/Users/beastoinagents/project"),
            "ensure_session_dir": patch("bridge.ensure_session_dir"),
            "_atomic_write": patch("bridge._atomic_write"),
            "stop_worker_for_teleport": patch("bridge.stop_worker_for_teleport", return_value="sess123"),
            "sync_working_directory": patch("bridge.sync_working_directory", return_value=True),
            "sync_session_transcript": patch("bridge.sync_session_transcript"),
            "sync_shared_repos": patch("bridge.sync_shared_repos", return_value=[]),
            "install_hooks_on_target": patch("bridge.install_hooks_on_target", return_value=[]),
            "save_claude_session_cwd": patch("bridge.save_claude_session_cwd"),
            "clear_claude_session_id": patch("bridge.clear_claude_session_id"),
            "_ensure_workspace_trusted_remote": patch("bridge._ensure_workspace_trusted_remote"),
            "start_worker_on_target": patch("bridge.start_worker_on_target", return_value=True),
            "_registry_update_host": patch("bridge._registry_update_host"),
            "teleport_notify": patch("bridge.teleport_notify"),
            "get_worker_backend": patch("bridge.get_worker_backend", return_value="claude"),
        }
        with contextlib.ExitStack() as stack:
            for p in patches.values():
                stack.enter_context(p)
            mock_be = stack.enter_context(patch("bridge.get_backend"))
            mock_be.return_value = MagicMock(is_interactive=True, start_cmd=MagicMock(return_value="claude"))
            mock_clock = stack.enter_context(patch("bridge._clock"))
            mock_clock.sleep = MagicMock()
            mock_clock.time = MagicMock(return_value=1000)

            bridge.do_teleport(
                name="testworker",
                target_host="windows-triassic-6",
                target_cwd="C:/Users/beastoinagents/project",
                full_sync=False,
                chat_id=12345,
                workers=workers_mock,
            )

        for cmd, kwargs in remote_calls:
            cmd_str = " ".join(str(a) for a in cmd)
            assert "bash -c" not in cmd_str, f"bash -c used in teleport to Windows: {cmd}"


# ── 8. _ensure_workspace_trusted_remote: PowerShell approach works ────────


class TestEnsureWorkspaceTrustedWindowsDetail:
    def test_powershell_trust_script_edits_claude_json(self):
        """The PowerShell workspace trust script must:
        1. scp a .ps1 script that edits ~/.claude.json
        2. Set projects.<cwd>.hasTrustDialogAccepted = true
        3. Run via ssh + powershell -File
        Without using fcntl (Unix-only)."""
        import bridge

        subprocess_calls = []

        def capture_subprocess(cmd, **kwargs):
            subprocess_calls.append(cmd)
            r = MagicMock()
            r.returncode = 0
            r.stdout = "trusted"
            r.stderr = ""
            return r

        with (
            patch("bridge._is_windows_host", return_value=True),
            patch("bridge._subprocess_runner") as mock_subproc,
        ):
            mock_subproc.run = capture_subprocess
            bridge._ensure_workspace_trusted_remote(
                "C:/Users/beastoinagents/project",
                "windows-triassic-6",
            )

        scp_calls = [c for c in subprocess_calls if c[0] == "scp"]
        assert len(scp_calls) >= 1, "Expected scp to upload .ps1 trust script"
        scp_dst = str(scp_calls[0][-1])
        assert "trust-workspace.ps1" in scp_dst


# ── 9. install_hooks_on_target: onboarding JSON without fcntl ─────────────


class TestInstallHooksOnboardingWindows:
    def test_onboarding_json_uses_powershell_on_windows(self):
        """When .claude.json doesn't exist on a Windows target, the fallback
        script that creates it must not use python3 with fcntl."""
        import bridge

        calls = []

        def capture_remote_run(cmd, **kwargs):
            calls.append(cmd)
            return _mock_remote_run_ok()

        with (
            patch("bridge._remote_run", side_effect=capture_remote_run),
            patch("bridge._is_windows_host", return_value=True),
            patch("bridge._get_remote_home", return_value="C:/Users/beastoinagents"),
            patch("bridge._subprocess_runner") as mock_subproc,
            patch("os.path.exists", return_value=False),
        ):  # no .claude.json locally
            mock_subproc.run.return_value = _mock_remote_run_ok()
            bridge.install_hooks_on_target("windows-triassic-6")

        python_calls = [c for c in calls if any("python3" in str(a) or "python" == str(a) for a in c)]
        for c in python_calls:
            cmd_str = " ".join(str(a) for a in c)
            assert "fcntl" not in cmd_str, f"fcntl used in Windows onboarding: {c}"


# ── 10. File transfer uses scp instead of rsync for Windows ────────────────


class TestScpFallbackWindows:
    def test_rsync_working_directory_uses_wsl_rsync_for_windows_target(self):
        """Windows targets use rsync via WSL with path conversion."""
        import bridge

        subprocess_calls = []

        def capture_subprocess(cmd, **kwargs):
            subprocess_calls.append(cmd)
            r = MagicMock()
            r.returncode = 0
            r.stderr = ""
            return r

        with (
            patch("bridge._remote_run", return_value=_mock_remote_run_ok()),
            patch("bridge._is_windows_host", return_value=True),
            patch("bridge._subprocess_runner") as mock_subproc,
        ):
            mock_subproc.run = capture_subprocess
            bridge.rsync_working_directory(
                "/home/claude/project",
                "C:/Users/beastoinagents/project",
                source_host=None,
                target_host="windows-triassic-6",
            )

        transfer_cmds = [c for c in subprocess_calls if c[0] == "rsync"]
        assert len(transfer_cmds) >= 1, f"Expected rsync transfer call, got: {subprocess_calls}"
        cmd = transfer_cmds[0]
        assert "--rsync-path" in cmd, f"Windows rsync must use --rsync-path: {cmd}"
        rp_idx = cmd.index("--rsync-path")
        assert cmd[rp_idx + 1] == "wsl rsync", f"rsync-path must be 'wsl rsync': {cmd}"
        dst_arg = [a for a in cmd if "windows-triassic-6:" in a][0]
        assert "/mnt/c/" in dst_arg, f"Windows path must be converted to WSL mount: {dst_arg}"

    def test_rsync_working_directory_still_uses_rsync_for_linux(self):
        """Linux targets still use rsync (regression check)."""
        import bridge

        subprocess_calls = []

        def capture_subprocess(cmd, **kwargs):
            subprocess_calls.append(cmd)
            r = MagicMock()
            r.returncode = 0
            r.stderr = ""
            return r

        with (
            patch("bridge._remote_run", return_value=_mock_remote_run_ok()),
            patch("bridge._is_windows_host", return_value=False),
            patch("bridge._subprocess_runner") as mock_subproc,
        ):
            mock_subproc.run = capture_subprocess
            bridge.rsync_working_directory(
                "/home/claude/project",
                "/home/otheruser/project",
                source_host=None,
                target_host="linux-host",
            )

        transfer_cmds = [c for c in subprocess_calls if c[0] in ("rsync", "scp")]
        assert len(transfer_cmds) >= 1
        for c in transfer_cmds:
            assert c[0] == "rsync", f"Expected rsync for Linux, got {c[0]}: {c}"

    def test_sync_credentials_uses_scp_for_windows(self):
        """Credential sync must use scp instead of rsync on Windows."""
        import bridge

        subprocess_calls = []

        def capture_subprocess(cmd, **kwargs):
            subprocess_calls.append(cmd)
            r = MagicMock()
            r.returncode = 0
            r.stderr = ""
            r.stdout = ""
            return r

        with (
            patch("bridge._remote_run", return_value=_mock_remote_run_ok()),
            patch("bridge._is_windows_host", return_value=True),
            patch("bridge._subprocess_runner") as mock_subproc,
            patch("os.path.exists", return_value=True),
            patch("builtins.open", MagicMock()),
            patch.object(Path, "read_text", return_value="{}"),
            patch("bridge._clock") as mock_clock,
        ):
            mock_subproc.run = capture_subprocess
            mock_clock.time = MagicMock(return_value=1000)
            bridge.sync_credentials_to_target("windows-triassic-6")

        transfer_cmds = [c for c in subprocess_calls if c[0] in ("rsync", "scp")]
        assert len(transfer_cmds) >= 1
        for c in transfer_cmds:
            assert c[0] == "scp", f"Expected scp for Windows, got {c[0]}: {c}"


# ── 11. Teleport preflight: scp instead of rsync in tool check ────────────


class TestPreflightToolCheckWindows:
    def test_preflight_checks_wsl_rsync_on_windows(self):
        """The teleport preflight must check rsync via WSL on Windows."""
        import bridge

        remote_run_calls = []

        def capture_remote_run(cmd, **kwargs):
            remote_run_calls.append(cmd)
            r = MagicMock()
            r.returncode = 0
            r.stdout = "/usr/bin/rsync"
            r.stderr = ""
            return r

        with (
            patch("bridge._remote_run", side_effect=capture_remote_run),
            patch("bridge._is_windows_host", return_value=True),
            patch("bridge._resolve_remote_tool", return_value="/usr/bin/tool"),
            patch("bridge.run_teleport_preflight", return_value=[]),
            patch("bridge.teleport_notify"),
            patch("bridge.BRIDGE_PUBLIC_URL", "http://100.125.36.102:8271"),
            patch("bridge._teleport_preflight_common", return_value={"host": ""}),
            patch("bridge.get_machine_catalog", return_value={}),
        ):
            mock_router = MagicMock()
            mock_router.workers.tmux_prefix = "claude-"
            bridge.cmd_teleport(
                router=mock_router,
                arg="testworker windows-triassic-6",
                chat_id=12345,
                check_only=True,
            )

        wsl_rsync_checks = [c for c in remote_run_calls if c == ["wsl", "which", "rsync"]]
        assert len(wsl_rsync_checks) >= 1, f"Windows preflight must check rsync via WSL, got: {remote_run_calls}"

    def test_preflight_checks_rsync_on_linux(self):
        """Linux targets check rsync via 'which rsync'."""
        import bridge

        remote_run_calls = []

        def capture_remote_run(cmd, **kwargs):
            remote_run_calls.append(cmd)
            r = MagicMock()
            r.returncode = 0
            r.stdout = "/usr/bin/rsync"
            r.stderr = ""
            return r

        with (
            patch("bridge._remote_run", side_effect=capture_remote_run),
            patch("bridge._is_windows_host", return_value=False),
            patch("bridge._resolve_remote_tool", return_value="/usr/bin/tool"),
            patch("bridge.run_teleport_preflight", return_value=[]),
            patch("bridge.teleport_notify"),
            patch("bridge.BRIDGE_PUBLIC_URL", "http://100.125.36.102:8271"),
            patch("bridge._teleport_preflight_common", return_value={"host": ""}),
            patch("bridge.get_machine_catalog", return_value={}),
        ):
            mock_router = MagicMock()
            mock_router.workers.tmux_prefix = "claude-"
            bridge.cmd_teleport(
                router=mock_router,
                arg="testworker linux-host",
                chat_id=12345,
                check_only=True,
            )

        rsync_checks = [c for c in remote_run_calls if c == ["which", "rsync"]]
        assert len(rsync_checks) >= 1, f"Linux preflight must check rsync via which, got: {remote_run_calls}"


# ── 12. Teleport preflight scripts: don't crash on Windows ───────────────


class TestTeleportPreflightWindows:
    def test_preflight_checks_rsync_on_windows(self):
        """run_teleport_preflight should work for Windows targets
        (preflight scripts that use bash -c should be skipped on Windows)."""
        import bridge

        with patch("bridge._is_windows_host", return_value=True):
            # Preflight runs .sh scripts — these should be skipped on Windows
            # or at minimum not crash
            fails = bridge.run_teleport_preflight(
                target_host="windows-triassic-6",
                worker_name="testworker",
                backend_name="claude",
            )
        # Should not crash — returns list of failures (may be empty if no scripts exist)
        assert isinstance(fails, list)


class TestClaudeMdSync:
    """Tests for CLAUDE.md auto-deploy during teleport."""

    def test_resolve_machine_claude_md_by_name(self, tmp_path: Path) -> None:
        import bridge

        machines_dir = tmp_path / "generated"
        machines_dir.mkdir()
        (machines_dir / "macmini.md").write_text("# Mac Mini")
        with patch.object(bridge, "_MACHINE_CLAUDE_MD_DIR", machines_dir):
            with patch(
                "bridge.get_machine_catalog",
                return_value={
                    "macmini": type(
                        "M", (), {"ssh_target": "mac-host", "os_family": "darwin", "home_root": "/Users/x"}
                    )(),
                },
            ):
                result = bridge._resolve_machine_claude_md("mac-host")
                assert result is not None
                assert result.name == "macmini.md"

    def test_resolve_machine_claude_md_direct_mapping(self, tmp_path: Path) -> None:
        import bridge

        machines_dir = tmp_path / "generated"
        machines_dir.mkdir()
        (machines_dir / "triassic-6.md").write_text("# Windows triassic-6")
        with patch.object(bridge, "_MACHINE_CLAUDE_MD_DIR", machines_dir):
            with patch(
                "bridge.get_machine_catalog",
                return_value={
                    "triassic-6": type(
                        "M", (), {"ssh_target": "windows-triassic-6", "os_family": "windows", "home_root": "C:/Users/x"}
                    )(),
                },
            ):
                result = bridge._resolve_machine_claude_md("windows-triassic-6")
                assert result is not None
                assert result.name == "triassic-6.md"

    def test_sync_deploys_missing(self, tmp_path: Path) -> None:
        import bridge

        machines_dir = tmp_path / "machines"
        machines_dir.mkdir()
        (machines_dir / "triassic-6.md").write_text("# Windows machine instructions")
        notifications: list[str] = []
        with (
            patch.object(bridge, "_MACHINE_CLAUDE_MD_DIR", machines_dir),
            patch(
                "bridge.get_machine_catalog",
                return_value={
                    "triassic-6": type(
                        "M", (), {"ssh_target": "windows-triassic-6", "os_family": "windows", "home_root": "C:/Users/x"}
                    )(),
                },
            ),
            patch("bridge._remote_run", return_value=type("R", (), {"returncode": 1, "stdout": "", "stderr": ""})()),
            patch(
                "bridge._subprocess_runner",
                type(
                    "R", (), {"run": lambda *a, **kw: type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()}
                )(),
            ),
            patch("bridge.teleport_notify", side_effect=lambda _cid, msg: notifications.append(msg)),
        ):
            bridge._sync_machine_claude_md("windows-triassic-6", True, 123)
        assert any("Deploying" in n for n in notifications)

    def test_sync_skips_matching_hash(self, tmp_path: Path) -> None:
        import bridge
        import hashlib

        machines_dir = tmp_path / "machines"
        machines_dir.mkdir()
        content = b"# Windows machine instructions"
        (machines_dir / "triassic-6.md").write_bytes(content)
        local_hash = hashlib.md5(content).hexdigest()
        notifications: list[str] = []
        with (
            patch.object(bridge, "_MACHINE_CLAUDE_MD_DIR", machines_dir),
            patch(
                "bridge.get_machine_catalog",
                return_value={
                    "triassic-6": type(
                        "M", (), {"ssh_target": "windows-triassic-6", "os_family": "windows", "home_root": "C:/Users/x"}
                    )(),
                },
            ),
            patch(
                "bridge._remote_run",
                return_value=type("R", (), {"returncode": 0, "stdout": local_hash.upper() + "\n", "stderr": ""})(),
            ),
            patch("bridge.teleport_notify", side_effect=lambda _cid, msg: notifications.append(msg)),
        ):
            bridge._sync_machine_claude_md("windows-triassic-6", True, 123)
        assert not notifications  # no deploy, no warning

    def test_sync_updates_different_hash(self, tmp_path: Path) -> None:
        import bridge

        machines_dir = tmp_path / "machines"
        machines_dir.mkdir()
        (machines_dir / "triassic-6.md").write_text("# Updated instructions")
        notifications: list[str] = []
        with (
            patch.object(bridge, "_MACHINE_CLAUDE_MD_DIR", machines_dir),
            patch(
                "bridge.get_machine_catalog",
                return_value={
                    "triassic-6": type(
                        "M", (), {"ssh_target": "windows-triassic-6", "os_family": "windows", "home_root": "C:/Users/x"}
                    )(),
                },
            ),
            patch(
                "bridge._remote_run",
                return_value=type("R", (), {"returncode": 0, "stdout": "oldhash123\n", "stderr": ""})(),
            ),
            patch(
                "bridge._subprocess_runner",
                type(
                    "R", (), {"run": lambda *a, **kw: type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()}
                )(),
            ),
            patch("bridge.teleport_notify", side_effect=lambda _cid, msg: notifications.append(msg)),
        ):
            bridge._sync_machine_claude_md("windows-triassic-6", True, 123)
        assert any("Updating" in n for n in notifications)
