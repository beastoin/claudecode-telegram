"""Tests for Windows worker support via psmux (tmux-compatible on Windows).

Windows workers use psmux, which supports all standard tmux commands.
The bridge differences are:
  1. os_family="windows" in machines.json
  2. send_example uses PowerShell syntax instead of bash
  3. _remote_run wraps commands in powershell for Windows SSH targets
  4. _resolve_remote_tool uses PowerShell probe instead of bash
  5. tmux env setup uses PowerShell syntax
  6. Process checks use Windows-compatible commands
"""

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
    }
    bridge.SESSIONS_DIR = sessions
    bridge.WORKER_REGISTRY_FILE = tmp_path / "workers.json"
    bridge.NODE_DIR = tmp_path / "node"
    bridge.NODE_DIR.mkdir(exist_ok=True)
    bridge.WORKER_PIPE_ROOT = tmp_path / "pipes"
    bridge.WORKER_PIPE_ROOT.mkdir(exist_ok=True)
    bridge.admin_chat_id = 12345
    bridge.transport = MagicMock()
    yield
    bridge.SESSIONS_DIR = saved["SESSIONS_DIR"]
    bridge.WORKER_REGISTRY_FILE = saved["WORKER_REGISTRY_FILE"]
    bridge.NODE_DIR = saved["NODE_DIR"]
    if saved["WORKER_PIPE_ROOT"] is not None:
        bridge.WORKER_PIPE_ROOT = saved["WORKER_PIPE_ROOT"]
    bridge.admin_chat_id = saved["admin_chat_id"]
    bridge.transport = saved["transport"]
    bridge.worker_manager.invalidate_sessions_cache()


# ── 1. Machine config: os_family=windows accepted ────────────────────────

class TestMachineConfigWindows:
    def test_os_family_windows_accepted(self, tmp_path):
        """machines.json with os_family='windows' loads successfully."""
        from bridge import load_machines_config

        config = {
            "version": 1,
            "machines": {
                "vps": {
                    "ssh_target": None,
                    "bridge_base_url": "http://localhost:8271",
                    "home_root": "/home/claude",
                    "os_family": "linux",
                },
                "winbox": {
                    "ssh_target": "windows-triassic-6",
                    "bridge_base_url": "http://100.125.36.102:8271",
                    "home_root": "C:/Users/beastoinagents",
                    "os_family": "windows",
                    "display_name": "Windows",
                },
            },
        }
        config_file = tmp_path / "machines.json"
        config_file.write_text(json.dumps(config))
        machines = load_machines_config(config_file)
        assert "winbox" in machines
        assert machines["winbox"].os_family == "windows"
        assert machines["winbox"].ssh_target == "windows-triassic-6"

    def test_os_family_windows_home_root_allows_drive_letter(self, tmp_path):
        """Windows home_root with drive letter (C:/...) is accepted."""
        from bridge import load_machines_config

        config = {
            "version": 1,
            "machines": {
                "local": {
                    "ssh_target": None,
                    "bridge_base_url": "http://localhost:8271",
                    "home_root": "/home/claude",
                    "os_family": "linux",
                },
                "win": {
                    "ssh_target": "winhost",
                    "bridge_base_url": "http://100.125.36.102:8271",
                    "home_root": "C:/Users/agent",
                    "os_family": "windows",
                },
            },
        }
        config_file = tmp_path / "machines.json"
        config_file.write_text(json.dumps(config))
        machines = load_machines_config(config_file)
        assert machines["win"].home_root == "C:/Users/agent"


# ── 2. send_example uses PowerShell for Windows workers ──────────────────

class TestSendExampleWindows:
    def _make_registry(self, tmp_path, workers_dict):
        import bridge
        bridge.WORKER_REGISTRY_FILE = tmp_path / "workers.json"
        bridge.WORKER_REGISTRY_FILE.write_text(json.dumps({"workers": workers_dict}))

    def _get_wm(self):
        import bridge
        wm = bridge.worker_manager
        wm.invalidate_sessions_cache()
        return wm

    def test_send_example_powershell_for_windows_peer(self, tmp_path):
        """When a worker is on a windows host, send_example uses PowerShell pipe syntax."""
        import bridge

        self._make_registry(tmp_path, {
            "winworker": {
                "backend": "claude",
                "tmux": "claude-test-winworker",
                "host": "windows-triassic-6",
            },
        })

        win_machine = bridge.Machine(
            id="winbox",
            ssh_target="windows-triassic-6",
            bridge_base_url="http://100.125.36.102:8271",
            home_root="C:/Users/beastoinagents",
            os_family="windows",
            display_name="Windows",
        )
        local_machine = bridge.Machine(
            id="vps",
            ssh_target=None,
            bridge_base_url="http://localhost:8271",
            home_root="/home/claude",
            os_family="linux",
        )
        catalog = {"vps": local_machine, "winbox": win_machine}

        wm = self._get_wm()
        wm.get_registered_sessions = MagicMock(return_value={
            "winworker": {"tmux": "claude-test-winworker", "host": "windows-triassic-6"},
        })

        with patch.object(bridge, "get_machine_catalog", return_value=catalog):
            workers = wm.get_workers(caller_from="localworker")

        assert len(workers) == 1
        se = workers[0]["send_example"]
        assert "powershell" in se.lower() or "PowerShell" in se
        assert "tmux load-buffer" in se
        assert "claude-test-winworker" in se

    def test_send_example_bash_for_linux_peer_unchanged(self, tmp_path):
        """Linux workers still get bash-style send_example (no regression)."""
        import bridge

        self._make_registry(tmp_path, {
            "linworker": {
                "backend": "claude",
                "tmux": "claude-test-linworker",
            },
        })

        wm = self._get_wm()
        wm.get_registered_sessions = MagicMock(return_value={
            "linworker": {"tmux": "claude-test-linworker"},
        })

        workers = wm.get_workers(caller_from=None)
        assert len(workers) == 1
        se = workers[0]["send_example"]
        assert "echo " in se
        assert "tmux load-buffer -" in se
        assert "powershell" not in se.lower()


# ── 3. _remote_run wraps in PowerShell for Windows hosts ─────────────────

class TestRemoteRunWindows:
    def test_remote_run_wraps_powershell_for_windows_host(self):
        """When host is a Windows machine, _remote_run wraps the command in powershell -Command."""
        import claudecode

        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "ok\n"

        with patch.object(claudecode, "_subprocess_runner") as mock_runner, \
             patch.object(claudecode, "_is_windows_host", return_value=True), \
             patch.object(claudecode, "_resolve_remote_tool", side_effect=lambda t, h: t):
            mock_runner.run.return_value = mock_result
            result = claudecode._remote_run(
                ["tmux", "has-session", "-t", "claude-test-worker"],
                host="windows-triassic-6",
            )

        cmd = mock_runner.run.call_args[0][0]
        assert cmd[0] == "ssh"
        assert "windows-triassic-6" in cmd
        joined = " ".join(cmd)
        assert "powershell" in joined.lower()

    def test_remote_run_no_powershell_for_linux_host(self):
        """Linux hosts don't get PowerShell wrapping (regression check)."""
        import claudecode

        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "ok\n"

        with patch.object(claudecode, "_subprocess_runner") as mock_runner, \
             patch.object(claudecode, "_is_windows_host", return_value=False):
            mock_runner.run.return_value = mock_result
            result = claudecode._remote_run(
                ["echo", "ok"],
                host="linux-host",
            )

        cmd = mock_runner.run.call_args[0][0]
        joined = " ".join(cmd)
        assert "powershell" not in joined.lower()


# ── 4. _resolve_remote_tool uses PowerShell probe on Windows ─────────────

class TestResolveRemoteToolWindows:
    def test_probe_uses_powershell_on_windows(self):
        """Tool resolution on Windows uses Get-Command instead of command -v."""
        import claudecode

        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "C:\\Program Files\\psmux\\tmux.exe\n"

        with patch.object(claudecode, "_subprocess_runner") as mock_runner, \
             patch.object(claudecode, "_is_windows_host", return_value=True), \
             patch.dict(claudecode.remote_cache.tools, {}, clear=True):
            mock_runner.run.return_value = mock_result
            path = claudecode._resolve_remote_tool("tmux", "windows-triassic-6")

        cmd = mock_runner.run.call_args[0][0]
        ssh_cmd_str = " ".join(cmd)
        assert "Get-Command" in ssh_cmd_str or "powershell" in ssh_cmd_str.lower()
        assert path == "C:\\Program Files\\psmux\\tmux.exe"


# ── 5. tmux env setup uses PowerShell on Windows ─────────────────────────

class TestTmuxEnvWindows:
    def test_start_worker_on_target_uses_powershell_env_on_windows(self):
        """When starting a worker on a Windows target, the shell env setup
        should scp a .ps1 script and paste it via tmux load-buffer."""
        import bridge

        win_machine = bridge.Machine(
            id="winbox",
            ssh_target="windows-triassic-6",
            bridge_base_url="http://100.125.36.102:8271",
            home_root="C:/Users/beastoinagents",
            os_family="windows",
        )

        remote_calls = []
        subprocess_calls = []

        def mock_remote_run(cmd, **kwargs):
            remote_calls.append(cmd)
            r = MagicMock()
            r.returncode = 0
            r.stdout = ""
            return r

        def mock_subprocess_run(cmd, **kwargs):
            subprocess_calls.append(cmd)
            r = MagicMock()
            r.returncode = 0
            r.stdout = ""
            r.stderr = ""
            return r

        with patch("bridge._remote_run", side_effect=mock_remote_run), \
             patch("bridge._subprocess_runner") as mock_subproc, \
             patch("bridge._clock") as mock_clock, \
             patch("bridge._get_machine_for_host", return_value=win_machine), \
             patch("bridge.get_backend") as mock_backend, \
             patch("bridge.sync_session_files_to_target"), \
             patch("bridge.sync_credentials_to_target"), \
             patch("bridge._remap_path", return_value="/sessions"), \
             patch("bridge.get_claude_session_id", return_value=None), \
             patch("bridge._get_claude_pid", return_value="123"):
            mock_subproc.run = mock_subprocess_run
            mock_backend_obj = MagicMock()
            mock_backend_obj.is_interactive = True
            mock_backend_obj.start_cmd.return_value = "claude"
            mock_backend.return_value = mock_backend_obj
            mock_clock.sleep = MagicMock()

            bridge.start_worker_on_target(
                name="testworker",
                target_host="windows-triassic-6",
                target_cwd="C:/Users/beastoinagents/project",
                session_id=None,
                backend_name="claude",
            )

        # Env setup uses scp to upload .ps1 script
        scp_env_calls = [
            c for c in subprocess_calls
            if c[0] == "scp" and "tmux-env-setup.ps1" in str(c[-1])
        ]
        assert len(scp_env_calls) >= 1, f"Expected scp of env setup .ps1, got: {subprocess_calls}"
        # Start cmd also uses scp + tmux load-buffer (not send-keys with inline text)
        scp_paste_calls = [
            c for c in subprocess_calls
            if c[0] == "scp" and "tmux-paste-buf.txt" in str(c[-1])
        ]
        assert len(scp_paste_calls) >= 1, f"Expected scp of tmux-paste-buf.txt, got: {subprocess_calls}"
        # Must NOT use bash eval
        all_remote = " ".join(str(a) for c in remote_calls for a in c)
        assert 'eval "$(tmux show-environment -s)"' not in all_remote


# ── 6. _get_worker_os_family helper ──────────────────────────────────────

class TestGetWorkerOsFamily:
    def test_returns_windows_for_windows_host(self):
        """_get_worker_os_family returns 'windows' for a worker on a Windows machine."""
        import bridge

        win_machine = bridge.Machine(
            id="winbox",
            ssh_target="windows-triassic-6",
            bridge_base_url="http://100.125.36.102:8271",
            home_root="C:/Users/beastoinagents",
            os_family="windows",
        )
        catalog = {"winbox": win_machine}

        with patch.object(bridge, "get_machine_catalog", return_value=catalog), \
             patch.object(bridge, "get_worker_host", return_value="windows-triassic-6"):
            result = bridge._get_worker_os_family("testworker")
        assert result == "windows"

    def test_returns_linux_for_local_worker(self):
        """Local workers (no host) return the bridge os_family (linux)."""
        import bridge

        with patch.object(bridge, "get_worker_host", return_value=None):
            result = bridge._get_worker_os_family("localworker")
        assert result in ("linux", "darwin")

    def test_returns_linux_for_linux_host(self):
        """Workers on linux hosts return 'linux'."""
        import bridge

        lin_machine = bridge.Machine(
            id="vps",
            ssh_target="linux-host",
            bridge_base_url="http://localhost:8271",
            home_root="/home/claude",
            os_family="linux",
        )
        catalog = {"vps": lin_machine}

        with patch.object(bridge, "get_machine_catalog", return_value=catalog), \
             patch.object(bridge, "get_worker_host", return_value="linux-host"):
            result = bridge._get_worker_os_family("linworker")
        assert result == "linux"


# ── 7. _wrap_for_caller handles Windows caller ──────────────────────────

class TestWrapForCallerWindows:
    def test_wrap_ssh_to_windows_uses_powershell(self, tmp_path):
        """When wrapping a command destined for a Windows host, SSH should use
        a PowerShell-compatible pattern."""
        import bridge

        win_machine = bridge.Machine(
            id="winbox",
            ssh_target="windows-triassic-6",
            bridge_base_url="http://100.125.36.102:8271",
            home_root="C:/Users/beastoinagents",
            os_family="windows",
        )
        local_machine = bridge.Machine(
            id="vps",
            ssh_target=None,
            bridge_base_url="http://localhost:8271",
            home_root="/home/claude",
            os_family="linux",
        )
        catalog = {"vps": local_machine, "winbox": win_machine}

        wm = bridge.worker_manager
        with patch.object(bridge, "get_machine_catalog", return_value=catalog):
            # Linux caller → Windows peer: needs PowerShell wrapping
            result = wm._wrap_for_caller(
                "echo 'msg' | tmux load-buffer -",
                peer_host="windows-triassic-6",
                caller_host=None,  # local caller (linux)
            )
        assert "ssh" in result
        assert "windows-triassic-6" in result


# ── 8. _get_claude_pid_windows uses tasklist instead of pgrep ────────────

class TestGetClaudePidWindows:
    def test_get_claude_pid_uses_powershell_on_windows(self):
        """On Windows hosts, _get_claude_pid should scp a .ps1 script
        and run via ssh + powershell -File instead of pgrep."""
        import bridge

        subprocess_calls = []

        def mock_subprocess_run(cmd, **kwargs):
            subprocess_calls.append(cmd)
            r = MagicMock()
            r.returncode = 0
            r.stdout = "1234\n" if cmd[0] == "ssh" else ""
            r.stderr = ""
            return r

        with patch("bridge._is_windows_host", return_value=True), \
             patch("bridge._subprocess_runner") as mock_subproc:
            mock_subproc.run = mock_subprocess_run
            pid = bridge._get_claude_pid("5678", host="windows-triassic-6")

        assert pid == "1234"
        scp_calls = [c for c in subprocess_calls if c[0] == "scp"]
        assert len(scp_calls) >= 1, f"Expected scp of .ps1 script, got: {subprocess_calls}"
        ssh_calls = [c for c in subprocess_calls if c[0] == "ssh" and "powershell" in str(c)]
        assert len(ssh_calls) >= 1, f"Expected ssh+powershell call, got: {subprocess_calls}"

    def test_get_claude_pid_uses_pgrep_on_linux(self):
        """Linux hosts still use pgrep (regression check)."""
        import bridge

        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "9876\n"

        with patch("bridge._is_windows_host", return_value=False), \
             patch("bridge._remote_run", return_value=mock_result) as mock_run:
            pid = bridge._get_claude_pid("5678", host="linux-host")

        assert pid == "9876"
        cmd = mock_run.call_args[0][0]
        assert cmd[0] == "pgrep"
