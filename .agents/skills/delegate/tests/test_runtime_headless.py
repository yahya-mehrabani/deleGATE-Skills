"""Headless runtime: process lifecycle, timeout, cancellation, identity."""

import os
import sys
import time

import pytest

from delegatelib import config as config_lib
from delegatelib.runtimes.headless import HeadlessRuntime, process_is_alive, terminate_tree

MOCK = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                    "scripts", "mock_agent.py")


def make_runtime():
    return HeadlessRuntime()


def start_simple(cmd, cwd):
    import subprocess

    popen = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             start_new_session=True)
    return popen


def test_process_identity_check(tmp_path):

    popen = start_simple([sys.executable, "-c", "import time; time.sleep(2)"], str(tmp_path))
    from delegatelib.runtimes.headless import _proc_start_time

    alive, reason = process_is_alive(popen.pid, expected_start=_proc_start_time(popen.pid))
    assert alive, reason
    popen.kill()
    popen.wait()
    alive, reason = process_is_alive(popen.pid)
    assert not alive


def test_pid_reuse_guard(tmp_path):
    popen = start_simple([sys.executable, "-c", "print('x')"], str(tmp_path))
    popen.wait()
    # A wrong expected start time must be treated as identity mismatch if pid
    # exists again; when pid is gone the basic check reports not-found either way.
    alive, reason = process_is_alive(popen.pid, expected_start=999999999)
    assert not alive or "reuse" in reason


def test_start_and_collect(tmp_path):
    runtime = make_runtime()
    handle, meta = runtime.start(
        get_adapter("mock"), "@mock: write hello.txt = hi there", model="m", effort=None,
        cwd=str(tmp_path), env_policy=config_lib.DEFAULTS["security"], log_dir=str(tmp_path / "logs"),
    )
    assert meta["pid"] > 0
    deadline = time.time() + 30
    while handle.popen.poll() is None and time.time() < deadline:
        time.sleep(0.05)
    assert handle.popen.poll() == 0
    stdout, stderr = runtime.collect(handle)
    assert '"status": "completed"' in stdout
    assert (tmp_path / "hello.txt").read_text().strip() == "hi there"


def get_adapter(agent_id):
    from delegatelib.adapters import get_adapter as g

    return g(agent_id)


def test_timeout_termination(tmp_path):
    runtime = make_runtime()
    handle, meta = runtime.start(
        get_adapter("mock"), "@mock: hang 30", model=None, effort=None,
        cwd=str(tmp_path), env_policy=config_lib.DEFAULTS["security"], log_dir=str(tmp_path / "logs"),
    )
    assert handle.popen.poll() is None
    outcome = terminate_tree(handle.popen.pid, grace_seconds=2)
    assert outcome["terminated"] is True
    assert handle.popen.poll() is not None


def test_environment_allowlist(tmp_path):
    from delegatelib import redact as redact_lib

    os.environ["DELEGATE_TEST_SECRET_TOKEN"] = "supersecret"
    try:
        env = redact_lib.build_child_env({"environment_policy": "allowlist"})
        assert "DELEGATE_TEST_SECRET_TOKEN" not in env
        env2 = redact_lib.build_child_env({"environment_policy": "allowlist"},
                                          extra_allow=["DELEGATE_TEST_SECRET_TOKEN"])
        assert "DELEGATE_TEST_SECRET_TOKEN" in env2  # explicit authorization wins
    finally:
        del os.environ["DELEGATE_TEST_SECRET_TOKEN"]


def test_runtime_registry():
    from delegatelib.runtimes import RuntimeRegistry, select_runtime

    assert RuntimeRegistry.get("headless") is not None
    assert RuntimeRegistry.get("herdr") is not None
    config = config_lib.DEFAULTS.copy()
    runtime_id, reason = select_runtime(config, "auto", {"execution": {"headless": True}})
    assert runtime_id == "headless"
    with pytest.raises(Exception):
        select_runtime(config, "herdr", {"execution": {"headless": True}})  # not opted in
    with pytest.raises(Exception):
        select_runtime(config, "headless", {"execution": {"headless": False}})


def test_auto_never_selects_herdr():
    from delegatelib.runtimes import select_runtime

    config = {"runtimes": {"herdr": {"enabled": True}}}
    runtime_id, _ = select_runtime(config, "auto", {"execution": {"headless": True}})
    assert runtime_id == "headless"
