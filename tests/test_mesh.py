"""Tests for mesh gRPC integration in bridge dispatch and /workers endpoint."""

import json
import os
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture(autouse=True)
def _bridge_env(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fake:token")
    monkeypatch.setenv("ADMIN_CHAT_ID", "")
    monkeypatch.setenv("NODE_NAME", "test")
    monkeypatch.setenv("MACHINES_CONFIG_FILE", str(tmp_path / "machines.json"))
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setenv("BRIDGE_SESSIONS_DIR", str(sessions))
    monkeypatch.setenv("TEAM_DIR", str(tmp_path / "team"))
    (tmp_path / "machines.json").write_text("{}")
    import bridge

    saved = {
        "SESSIONS_DIR": bridge.SESSIONS_DIR,
        "WORKER_REGISTRY_FILE": bridge.WORKER_REGISTRY_FILE,
        "NODE_DIR": bridge.NODE_DIR,
        "BRIDGE_MESH_ENABLED": bridge.BRIDGE_MESH_ENABLED,
    }
    bridge.SESSIONS_DIR = sessions
    bridge.WORKER_REGISTRY_FILE = sessions / "workers.json"
    bridge.NODE_DIR = sessions.parent
    yield
    for k, v in saved.items():
        setattr(bridge, k, v)
    bridge.worker_manager.invalidate_sessions_cache()


def test_mesh_send_calls_binary(monkeypatch, tmp_path):
    """mesh_send() calls the beast binary with correct args."""
    import claudecode

    monkeypatch.setattr(claudecode, "BRIDGE_MESH_ENABLED", True)
    monkeypatch.setattr(claudecode, "BRIDGE_MESH_SECRET", "testsecret")

    fake_binary = tmp_path / "beast-test"
    fake_binary.write_text("#!/bin/sh\necho ok")
    fake_binary.chmod(0o755)
    monkeypatch.setattr(claudecode, "BRIDGE_MESH_BINARY", str(fake_binary))

    captured_args = {}

    def mock_run(args, **kwargs):
        captured_args["args"] = args
        captured_args["env"] = kwargs.get("env", {})
        result = MagicMock()
        result.returncode = 0
        result.stdout = json.dumps({"result": "DELIVERED", "message_id": "abc123"})
        return result

    monkeypatch.setattr(claudecode._subprocess_runner, "run", mock_run)
    ok = claudecode.mesh_send("riku", "hello from lee", sender="lee")
    assert ok is True
    assert captured_args["args"] == [
        str(fake_binary), "mesh", "send", "riku", "hello from lee",
        "--from", "lee", "--output-json",
    ]
    assert captured_args["env"]["MESH_SECRET"] == "testsecret"


def test_mesh_send_returns_false_on_failure(monkeypatch, tmp_path):
    """mesh_send() returns False when binary exits non-zero."""
    import claudecode

    fake_binary = tmp_path / "beast-test"
    fake_binary.write_text("#!/bin/sh\nexit 1")
    fake_binary.chmod(0o755)
    monkeypatch.setattr(claudecode, "BRIDGE_MESH_BINARY", str(fake_binary))
    monkeypatch.setattr(claudecode, "BRIDGE_MESH_SECRET", "")

    def mock_run(args, **kwargs):
        result = MagicMock()
        result.returncode = 1
        result.stdout = ""
        return result

    monkeypatch.setattr(claudecode._subprocess_runner, "run", mock_run)
    ok = claudecode.mesh_send("nobody", "test")
    assert ok is False


def test_mesh_send_queued_triggers_fallback(monkeypatch, tmp_path):
    """QUEUED result returns False so the bridge falls back to SSH delivery."""
    import claudecode

    fake_binary = tmp_path / "beast-test"
    fake_binary.write_text("#!/bin/sh\necho ok")
    fake_binary.chmod(0o755)
    monkeypatch.setattr(claudecode, "BRIDGE_MESH_BINARY", str(fake_binary))
    monkeypatch.setattr(claudecode, "BRIDGE_MESH_SECRET", "")

    def mock_run(args, **kwargs):
        result = MagicMock()
        result.returncode = 0
        result.stdout = json.dumps({"result": "QUEUED", "message_id": "def456"})
        return result

    monkeypatch.setattr(claudecode._subprocess_runner, "run", mock_run)
    ok = claudecode.mesh_send("busy-worker", "test")
    assert ok is False


def test_claude_backend_uses_mesh_for_remote(monkeypatch):
    """ClaudeBackend.send() tries mesh first for remote workers."""
    import bridge
    import claudecode

    monkeypatch.setattr(claudecode, "BRIDGE_MESH_ENABLED", True)

    mesh_called = {"count": 0}
    def mock_mesh_send(worker, text, sender="bridge"):
        mesh_called["count"] += 1
        return True

    monkeypatch.setattr(claudecode, "mesh_send", mock_mesh_send)
    monkeypatch.setattr(bridge, "get_worker_host", lambda n: "beastoin-agents-f1-mac-mini")

    backend = claudecode.ClaudeBackend()
    ok = backend.send("ace", "claude-prod-ace", "hello", "http://localhost:8271", Path("/tmp"))
    assert ok is True
    assert mesh_called["count"] == 1


def test_claude_backend_falls_back_on_mesh_failure(monkeypatch):
    """ClaudeBackend.send() falls back to SSH when mesh fails."""
    import bridge
    import claudecode

    monkeypatch.setattr(claudecode, "BRIDGE_MESH_ENABLED", True)
    monkeypatch.setattr(claudecode, "mesh_send", lambda w, t, sender="bridge": False)
    monkeypatch.setattr(bridge, "get_worker_host", lambda n: "beastoin-agents-f1-mac-mini")
    monkeypatch.setattr(claudecode, "tmux_exists", lambda n, host=None, timeout=3: True)

    send_called = {"count": 0}
    def mock_tmux_send(name, text, host=None, literal=False):
        send_called["count"] += 1
        return True

    monkeypatch.setattr(claudecode, "tmux_send_message", mock_tmux_send)

    # Mock capture-pane for literal check
    mock_result = MagicMock()
    mock_result.returncode = 1
    mock_result.stdout = ""
    monkeypatch.setattr(claudecode, "_remote_run", lambda *a, **kw: mock_result)

    backend = claudecode.ClaudeBackend()
    ok = backend.send("ace", "claude-prod-ace", "hello", "http://localhost:8271", Path("/tmp"))
    assert ok is True
    assert send_called["count"] == 1


def test_claude_backend_skips_mesh_for_local(monkeypatch):
    """ClaudeBackend.send() does NOT use mesh for local workers (no host)."""
    import bridge
    import claudecode

    monkeypatch.setattr(claudecode, "BRIDGE_MESH_ENABLED", True)

    mesh_called = {"count": 0}
    def mock_mesh_send(worker, text, sender="bridge"):
        mesh_called["count"] += 1
        return True

    monkeypatch.setattr(claudecode, "mesh_send", mock_mesh_send)
    monkeypatch.setattr(bridge, "get_worker_host", lambda n: None)
    monkeypatch.setattr(claudecode, "tmux_exists", lambda n, host=None, timeout=3: True)

    send_called = {"count": 0}
    def mock_tmux_send(name, text, host=None, literal=False):
        send_called["count"] += 1
        return True

    monkeypatch.setattr(claudecode, "tmux_send_message", mock_tmux_send)

    mock_result = MagicMock()
    mock_result.returncode = 1
    mock_result.stdout = ""
    monkeypatch.setattr(claudecode, "_remote_run", lambda *a, **kw: mock_result)

    backend = claudecode.ClaudeBackend()
    ok = backend.send("lee", "claude-prod-lee", "hello", "http://localhost:8271", Path("/tmp"))
    assert ok is True
    assert mesh_called["count"] == 0
    assert send_called["count"] == 1


def test_workers_endpoint_returns_mesh_protocol(monkeypatch):
    """get_workers() returns mesh send_example when BRIDGE_MESH_ENABLED=1."""
    import bridge

    monkeypatch.setattr(bridge, "BRIDGE_MESH_ENABLED", True)

    wm = bridge.WorkerManager(Path("/tmp/sessions"), "claude-prod-")
    registry = {
        "riku": {"tmux": "claude-prod-riku", "backend": "claude"},
    }
    monkeypatch.setattr(wm, "get_registered_sessions", lambda: registry)
    monkeypatch.setattr(wm, "_sync_paths", lambda: None)
    monkeypatch.setattr(bridge, "get_worker_host", lambda n: None)
    monkeypatch.setattr(bridge.claudecode, "get_worker_backend", lambda n, s: "claude")
    monkeypatch.setattr(bridge.claudecode, "get_backend", lambda n: bridge.claudecode.ClaudeBackend())

    workers = wm.get_workers(caller_from="lee")
    assert len(workers) == 1
    w = workers[0]
    assert w["protocol"] == "mesh"
    assert "beast-mesh mesh send riku" in w["send_example"]
    assert "--from YOUR_NAME" in w["send_example"]
