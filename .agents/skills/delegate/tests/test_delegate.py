from __future__ import annotations

import json
import os
import io
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SKILL_ROOT = Path(__file__).resolve().parents[1]
LIB_ROOT = SKILL_ROOT / "scripts"
sys.path.insert(0, str(LIB_ROOT))

from delegate_lib.adapters.registry import discover_agents
from delegate_lib.config import DEFAULT_CONFIG, _validate_shape, load_config, validate_model_effort
from delegate_lib.cli import main as delegate_main
from delegate_lib.errors import (ApprovalRequired, AuthorizationError, ConfigurationError,
                                 DuplicateExecution, SecurityError, StateError, TransitionError,
                                 RuntimeUnavailable)
from delegate_lib.models import Artifact, Result, Verification
from delegate_lib.orchestrator import build_plan, execute_run, _topological_order, adjudicate_task, _select_agent_model_effort
from delegate_lib.prompts import compose_prompt
from delegate_lib.adapters.base import Invocation, ParsedOutput
from delegate_lib.process import ProcessManager
from delegate_lib.recovery import RecoveryManager
from delegate_lib.runtimes.herdr import HerdrRuntime
from delegate_lib.runtimes.selector import select_runtime
from delegate_lib.security import build_environment, redact_text, safe_artifact_path
from delegate_lib.state import JSONStateStore
from delegate_lib.verification import Verifier
from delegate_lib.worktree import WorktreeManager


class DelegateTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="delegate-test-")
        self.root = Path(self.temp.name)
        (self.root / ".agents").mkdir()
        self.store = JSONStateStore(self.root)
        self.config = json.loads(json.dumps(DEFAULT_CONFIG))
        self.config["delegation"]["require_plan_approval"] = "never"
        self.config["agents"]["allow"] = ["codex"]
        self.config["_trusted_agent_allow"] = ["codex"]
        self.config["_repo_agent_allow"] = None
        self.config["_trusted_agent_config"] = {"codex": {}}
        self.config["security"]["environment_allowlist"] = ["PATH", "HOME", "LANG"]

    def tearDown(self):
        self.temp.cleanup()

    def create_run_task(self, *, mode="single", modifies=False, dependencies=None, verification=None, agents=None, task_id="task1"):
        run = self.store.create_run("Test request", self.config)
        run_id = run["state"]["run_id"]
        if mode != "single":
            self.store.update_run(run_id, {"mode": mode})
        task = self.store.add_task(run_id, {
            "task_id": task_id,
            "description": "Complete a bounded test task",
            "objective": "Produce a verifiable result",
            "dependencies": dependencies or [],
            "roles": ["implementer", "tester"],
            "profiles": ["implementation", "testing"],
            **({"agents": agents} if agents is not None else {}),
            "acceptance_criteria": ["Result is traceable"],
            "modifies_repository": modifies,
            "verification": verification or {"commands": []},
        })
        return run_id, task

    def make_mock_codex(self, folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        exe = folder / "codex"
        exe.write_text("""#!/bin/sh
if [ "$1" = "--version" ]; then
  echo 'codex 0.99.0-test'
elif [ "$1" = "--help" ]; then
  printf 'Commands:\n  exec Execute a prompt\n'
elif [ "$1" = "exec" ] && [ "$2" = "--help" ]; then
  printf 'Usage: codex exec [PROMPT]\nPrompt can be read from standard input with -\nOptions: --json --model <MODEL> --reasoning-effort <LEVEL> (low medium high xhigh) --sandbox <MODE> workspace-write\n'
elif [ "$1" = "exec" ] && [ "$2" = "-" ]; then
  cat >/dev/null
  printf '{"summary":"mock accepted"}\n'
else
  echo 'unsupported mock invocation' >&2
  exit 2
fi
""", encoding="utf-8")
        exe.chmod(0o755)
        return exe


class ConfigAndSecurityTests(DelegateTestCase):
    def test_defaults_are_valid(self):
        self.assertEqual(_validate_shape(self.config), [])

    def test_invalid_runtime_rejected(self):
        candidate = json.loads(json.dumps(self.config))
        candidate["runtime"] = "fallback-to-whatever"
        self.assertIn("runtime must be one of auto, headless, herdr", _validate_shape(candidate))

    def test_environment_is_allowlisted(self):
        env = build_environment(self.config, {"PATH": "/bin", "OPENAI_API_KEY": "secret", "HOME": "/home/test"})
        self.assertEqual(env, {"PATH": "/bin", "HOME": "/home/test"})

    def test_credential_redaction(self):
        value = redact_text("api_key=abc123 password:topsecret bearer abcd1234xyz9876543210")
        self.assertNotIn("abc123", value)
        self.assertNotIn("topsecret", value)
        self.assertNotIn("abcd1234xyz9876543210", value)

    def test_artifact_path_traversal_rejected(self):
        with self.assertRaises(SecurityError):
            safe_artifact_path("../../outside.txt", self.root)

    def test_model_effort_requires_observed_support(self):
        valid, reasons = validate_model_effort("codex", self.config, "gpt-x", "high", {})
        self.assertFalse(valid)
        self.assertTrue(any("model-selection capability is unknown" in item for item in reasons))

    def test_repository_configuration_cannot_expand_environment_allowlist(self):
        repo_cfg = self.root / ".agents" / "delegate.yaml"
        repo_cfg.write_text("version: 1\nsecurity:\n  environment_allowlist: [PATH, HOME, AWS_SECRET_ACCESS_KEY]\n  herdr_opt_in: true\n", encoding="utf-8")
        user_cfg = self.root / "user.yaml"
        user_cfg.write_text("version: 1\nsecurity:\n  environment_allowlist: [PATH, HOME]\n", encoding="utf-8")
        loaded, _ = load_config(self.root, user_config_path=user_cfg)
        self.assertEqual(set(loaded["security"]["environment_allowlist"]), {"PATH", "HOME"})
        self.assertFalse(loaded["security"]["herdr_opt_in"])

    def test_repository_configuration_cannot_weaken_approval_or_execution_budgets(self):
        repo_cfg = self.root / ".agents" / "delegate.yaml"
        repo_cfg.write_text("""version: 1
execution:
  max_parallel: 30
  timeout_seconds: 0
  max_run_seconds: 0
  max_output_bytes: 99999999
  max_artifact_bytes: 99999999
  isolation: shared
  termination_grace_seconds: 0
  per_agent_parallel:
    codex: 10
delegation:
  require_plan_approval: never
  require_confirmation_for_destructive_actions: false
  redundant_count: 10
context:
  max_summary_chars: 999999
  max_transfer_chars: 999999
  retain_transcripts: true
security:
  redact_patterns: []
""", encoding="utf-8")
        user_cfg = self.root / "user.yaml"
        user_cfg.write_text("""version: 1
execution:
  max_parallel: 2
  timeout_seconds: 900
  max_run_seconds: 3600
  max_output_bytes: 50000
  max_artifact_bytes: 500000
  isolation: worktree
  termination_grace_seconds: 7
  per_agent_parallel:
    codex: 1
delegation:
  require_plan_approval: always
  require_confirmation_for_destructive_actions: true
  redundant_count: 3
context:
  max_summary_chars: 1000
  max_transfer_chars: 3000
  retain_transcripts: false
security:
  redact_patterns: ['(?i)private-marker=[^\\s]+']
""", encoding="utf-8")
        loaded, _ = load_config(self.root, user_config_path=user_cfg)
        self.assertEqual(loaded["execution"]["max_parallel"], 2)
        self.assertEqual(loaded["execution"]["timeout_seconds"], 900)
        self.assertEqual(loaded["execution"]["max_run_seconds"], 3600)
        self.assertEqual(loaded["execution"]["max_output_bytes"], 50000)
        self.assertEqual(loaded["execution"]["max_artifact_bytes"], 500000)
        self.assertEqual(loaded["execution"]["isolation"], "worktree")
        self.assertEqual(loaded["execution"]["termination_grace_seconds"], 7)
        self.assertEqual(loaded["execution"]["per_agent_parallel"]["codex"], 1)
        self.assertEqual(loaded["delegation"]["require_plan_approval"], "always")
        self.assertTrue(loaded["delegation"]["require_confirmation_for_destructive_actions"])
        self.assertEqual(loaded["delegation"]["redundant_count"], 3)
        self.assertEqual(loaded["context"]["max_summary_chars"], 1000)
        self.assertEqual(loaded["context"]["max_transfer_chars"], 3000)
        self.assertFalse(loaded["context"]["retain_transcripts"])
        self.assertTrue(loaded["security"]["redact_patterns"])

    def test_nested_delegation_configuration_is_rejected(self):
        candidate = json.loads(json.dumps(self.config))
        candidate["recursion"]["enabled"] = True
        self.assertTrue(any("recursion.enabled cannot be true" in item for item in _validate_shape(candidate)))

    def test_agent_discovery_does_not_authorize_installation(self):
        fake_bin = self.root / "bin"
        self.make_mock_codex(fake_bin)
        with mock.patch.dict(os.environ, {"PATH": f"{fake_bin}:{os.environ.get('PATH', '')}"}):
            config = json.loads(json.dumps(self.config))
            config.pop("_trusted_agent_allow", None)
            config["agents"].pop("allow", None)
            items = discover_agents(config)
        codex = next(item for item in items if item["id"] == "codex")
        self.assertTrue(codex["installed"])
        self.assertTrue(codex["supported"])
        self.assertFalse(codex["authorized"])
        self.assertFalse(codex["eligible"])


class StateAndContractTests(DelegateTestCase):
    def test_run_task_execution_event_persistence(self):
        run_id, task = self.create_run_task()
        execution = self.store.create_execution(run_id, task["task_id"], {
            "agent": "codex", "runtime": "headless", "role": "implementer", "profile": "implementation"
        }, "task1:codex:1:attempt-1")
        self.assertTrue(self.store.run_dir(run_id).joinpath("manifest.json").exists())
        self.assertTrue(self.store.run_dir(run_id).joinpath("events.jsonl").exists())
        self.assertEqual(execution["status"], "created")
        with self.assertRaises(DuplicateExecution):
            self.store.create_execution(run_id, task["task_id"], {
                "agent": "codex", "runtime": "headless", "role": "implementer", "profile": "implementation"
            }, "task1:codex:1:attempt-1")

    def test_child_run_creation_is_rejected_until_safeguards_exist(self):
        with self.assertRaises(ConfigurationError):
            self.store.create_run("child", self.config, parent_run_id="run-parent")

    def test_invalid_state_transition_rejected(self):
        run_id, task = self.create_run_task()
        with self.assertRaises(TransitionError):
            self.store.update_task(run_id, task["task_id"], {}, status="completed")

    def test_unique_execution_ids_per_attempt(self):
        run_id, task = self.create_run_task()
        first = self.store.create_execution(run_id, task["task_id"], {
            "agent": "codex", "runtime": "headless", "role": "implementer", "profile": "implementation"
        }, "attempt-1")
        second = self.store.create_execution(run_id, task["task_id"], {
            "agent": "codex", "runtime": "headless", "role": "implementer", "profile": "implementation"
        }, "attempt-2")
        self.assertNotEqual(first["execution_id"], second["execution_id"])

    def test_process_timeout_preserves_partial_output_and_final_state(self):
        class FixtureAdapter:
            adapter_version = "test"
            cli_version = "test"
            def parse_output(self, stdout, stderr, exit_code, config):
                return ParsedOutput("completed", stdout, stdout, stderr)

        run_id, task = self.create_run_task()
        execution = self.store.create_execution(run_id, task["task_id"], {
            "agent": "codex", "runtime": "headless", "role": "implementer", "profile": "implementation"
        }, "timeout-fixture")
        self.config["execution"]["termination_grace_seconds"] = 0.2
        invocation = Invocation(
            argv=[sys.executable, "-c", "import time; print('partial-output', flush=True); time.sleep(5)"],
            prompt="", cwd=self.root, environment={"PATH": os.environ.get("PATH", "")}, timeout_seconds=1,
        )
        result = ProcessManager(self.config, self.store).run(run_id, execution, invocation, FixtureAdapter(), task)
        persisted = self.store.get_execution(run_id, execution["execution_id"])
        self.assertEqual(result["status"], "timed_out")
        self.assertEqual(persisted["status"], "timed_out")
        self.assertEqual(persisted["process_state"], "terminated")
        self.assertIn("partial-output", result["stdout"])

    def test_run_cancel_marks_unsubmitted_tasks_and_run_cancelled(self):
        run_id, task = self.create_run_task()
        self.store.add_task(run_id, {
            "task_id": "task2", "description": "Another queued task", "objective": "Remain unstarted",
            "dependencies": [], "roles": ["implementer"], "profiles": ["implementation"],
            "acceptance_criteria": ["not started"], "modifies_repository": False,
            "verification": {"commands": []},
        })
        result = self.store.request_cancel(run_id)
        self.assertEqual(result["requested"], 0)
        self.assertTrue(self.store.run_cancel_requested(run_id))
        self.assertEqual(self.store.get_run(run_id)["status"], "cancelled")
        self.assertTrue(all(item["status"] == "cancelled" for item in self.store.list_tasks(run_id)))
        self.assertEqual(self.store._read_json(self.store.run_dir(run_id) / "processes" / "cancel-run.json")["status"], "terminated")

    def test_run_cancel_prevents_unsubmitted_process_start(self):
        class FixtureAdapter:
            adapter_version = "test"
            cli_version = "test"
            def parse_output(self, stdout, stderr, exit_code, config):
                return ParsedOutput("completed", stdout, stdout, stderr)

        run_id, task = self.create_run_task()
        execution = self.store.create_execution(run_id, task["task_id"], {
            "agent": "codex", "runtime": "headless", "role": "implementer", "profile": "implementation"
        }, "run-cancel-before-start")
        marker = self.root / "must-not-exist"
        self.store.request_cancel(run_id)
        invocation = Invocation(
            argv=["/bin/sh", "-c", f"touch {marker}"], prompt="do not run", cwd=self.root,
            environment={"PATH": os.environ.get("PATH", "")}, timeout_seconds=5,
        )
        result = ProcessManager(self.config, self.store).run(run_id, execution, invocation, FixtureAdapter(), task)
        self.assertEqual(result["status"], "cancelled")
        self.assertFalse(marker.exists())
        self.assertEqual(self.store.get_execution(run_id, execution["execution_id"])["status"], "cancelled")

    def test_process_run_level_cancellation_records_observed_termination(self):
        class FixtureAdapter:
            adapter_version = "test"
            cli_version = "test"
            def parse_output(self, stdout, stderr, exit_code, config):
                return ParsedOutput("completed", stdout, stdout, stderr)

        run_id, task = self.create_run_task()
        execution = self.store.create_execution(run_id, task["task_id"], {
            "agent": "codex", "runtime": "headless", "role": "implementer", "profile": "implementation"
        }, "run-cancel-active")
        self.config["execution"]["termination_grace_seconds"] = 1
        invocation = Invocation(
            argv=[sys.executable, "-c", "import time; print('run-active', flush=True); time.sleep(5)"],
            prompt="", cwd=self.root, environment={"PATH": os.environ.get("PATH", "")}, timeout_seconds=10,
        )
        requester = threading.Thread(target=lambda: (time.sleep(0.25), self.store.request_cancel(run_id)))
        requester.start()
        result = ProcessManager(self.config, self.store).run(run_id, execution, invocation, FixtureAdapter(), task)
        requester.join(timeout=2)
        persisted = self.store.get_execution(run_id, execution["execution_id"])
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(persisted["status"], "cancelled")
        self.assertEqual(persisted["cancellation"]["status"], "terminated")

    def test_process_cancellation_records_observed_termination(self):
        class FixtureAdapter:
            adapter_version = "test"
            cli_version = "test"
            def parse_output(self, stdout, stderr, exit_code, config):
                return ParsedOutput("completed", stdout, stdout, stderr)

        run_id, task = self.create_run_task()
        execution = self.store.create_execution(run_id, task["task_id"], {
            "agent": "codex", "runtime": "headless", "role": "implementer", "profile": "implementation"
        }, "cancel-fixture")
        self.config["execution"]["termination_grace_seconds"] = 1
        invocation = Invocation(
            argv=[sys.executable, "-c", "import time; print('running', flush=True); time.sleep(5)"],
            prompt="", cwd=self.root, environment={"PATH": os.environ.get("PATH", "")}, timeout_seconds=10,
        )
        requester = threading.Thread(target=lambda: (time.sleep(0.25), self.store.request_cancel(run_id, execution["execution_id"])))
        requester.start()
        result = ProcessManager(self.config, self.store).run(run_id, execution, invocation, FixtureAdapter(), task)
        requester.join(timeout=2)
        persisted = self.store.get_execution(run_id, execution["execution_id"])
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(persisted["status"], "cancelled")
        self.assertEqual(persisted["cancellation"]["status"], "terminated")

    def test_concurrent_event_appends_are_valid_jsonl(self):
        run_id, _ = self.create_run_task()
        workers = [threading.Thread(target=lambda n=n: [self.store.append_event(run_id, "test.concurrent", {"index": n, "item": i}) for i in range(20)]) for n in range(5)]
        for worker in workers: worker.start()
        for worker in workers: worker.join()
        events = self.store.read_events(run_id)
        self.assertEqual(sum(event["event_type"] == "test.concurrent" for event in events), 100)

    def test_result_traceability_required(self):
        run_id, task = self.create_run_task()
        execution = self.store.create_execution(run_id, task["task_id"], {
            "agent": "codex", "runtime": "headless", "role": "implementer", "profile": "implementation"
        }, "trace-test")
        with self.assertRaises(StateError):
            self.store.write_result(run_id, task["task_id"], execution["execution_id"], {"run_id": "wrong"})

    def test_state_store_rejects_incomplete_or_mismatched_result_contracts(self):
        run_id, task = self.create_run_task()
        execution = self.store.create_execution(run_id, task["task_id"], {
            "agent": "codex", "runtime": "headless", "role": "implementer", "profile": "implementation"
        }, "invalid-result")
        incomplete = {"schema_version": "1.0", "run_id": run_id, "task_id": task["task_id"], "execution_id": execution["execution_id"]}
        with self.assertRaises(StateError):
            self.store.write_result(run_id, task["task_id"], execution["execution_id"], incomplete)
        mismatched_artifact = {
            "schema_version": "1.0", "artifact_id": "artifact-1", "run_id": run_id,
            "task_id": task["task_id"], "execution_id": "exec-not-this-one", "type": "log",
            "path": "artifacts/log.txt", "created_at": "2026-01-01T00:00:00Z",
            "source": "agent", "trust": "untrusted",
        }
        invalid = {
            "schema_version": "1.0", "run_id": run_id, "task_id": task["task_id"],
            "execution_id": execution["execution_id"], "agent": "codex", "runtime": "headless",
            "role": "implementer", "profile": "implementation", "status": "completed",
            "summary": "reported complete", "artifacts": [mismatched_artifact], "evidence": [],
            "requires_human_review": True,
        }
        with self.assertRaises(StateError):
            self.store.write_result(run_id, task["task_id"], execution["execution_id"], invalid)

    def test_artifact_contract_rejects_path_traversal_and_unknown_type(self):
        common = {"artifact_id": "a", "run_id": "r", "task_id": "t", "execution_id": "e", "path": "artifacts/log.txt", "created_at": "now", "source": "agent", "trust": "untrusted"}
        with self.assertRaises(StateError):
            Artifact(**{**common, "type": "log", "path": "../../outside"}).to_dict()
        with self.assertRaises(StateError):
            Artifact(**{**common, "type": "mystery"}).to_dict()

    def test_state_store_validates_verification_evidence_contract(self):
        run_id, task = self.create_run_task()
        execution = self.store.create_execution(run_id, task["task_id"], {
            "agent": "codex", "runtime": "headless", "role": "tester", "profile": "testing"
        }, "invalid-verification")
        invalid = {"schema_version": "1.0", "run_id": run_id, "task_id": task["task_id"],
                   "execution_id": execution["execution_id"], "status": "passed", "evidence": [{"type": "test"}]}
        with self.assertRaises(StateError):
            self.store.write_verification(run_id, task["task_id"], execution["execution_id"], invalid)

    def test_result_and_verification_contracts_validate(self):
        result = Result("run1", "task1", "exec1", "codex", "headless", "tester", "testing", "completed", "done").to_dict()
        verification = Verification("run1", "task1", "exec1", "inconclusive", []).to_dict()
        self.assertEqual(result["schema_version"], "1.0")
        self.assertEqual(verification["status"], "inconclusive")
        with self.assertRaises(StateError):
            Artifact("a", "r", "t", "e", "file", "../bad", "now", "agent", "untrusted").validate() if False else Result("r", "t", "e", "a", "headless", "reviewer", "review", "maybe", "x").to_dict()


class AdapterAndRuntimeTests(DelegateTestCase):
    def test_fake_codex_cli_help_drives_capability_descriptor(self):
        from delegate_lib.adapters.cli import CodexAdapter
        fake_bin = self.root / "bin"
        self.make_mock_codex(fake_bin)
        with mock.patch.dict(os.environ, {"PATH": f"{fake_bin}:{os.environ.get('PATH', '')}"}):
            capability = CodexAdapter({"allow": ["codex"]}).discover()
        self.assertTrue(capability.installed)
        self.assertTrue(capability.supported)
        self.assertEqual(capability.execution["model_selection"], "supported")
        self.assertEqual(capability.execution["effort_selection"], "supported")
        self.assertEqual(capability.efforts["values"], ["high", "low", "medium", "xhigh"])

    def test_model_effort_rejects_unadvertised_effort(self):
        from delegate_lib.adapters.cli import CodexAdapter
        fake_bin = self.root / "bin"
        self.make_mock_codex(fake_bin)
        with mock.patch.dict(os.environ, {"PATH": f"{fake_bin}:{os.environ.get('PATH', '')}"}):
            adapter = CodexAdapter({"allow": ["codex"]})
            capability = adapter.discover()
            with self.assertRaises(ConfigurationError):
                adapter.build_invocation("prompt", {"requested_effort": "ultra"}, self.config, self.root)
        # The adapter rejects values not advertised by the installed CLI help.
        valid, _ = validate_model_effort("codex", {**self.config, "agents": {"config": {"codex": {"models": [{"name": "x", "efforts": ["high"]}]}}}}, "x", "ultra", capability.execution)
        self.assertFalse(valid)

    def test_strict_runtime_never_falls_back_to_headless(self):
        with self.assertRaises(RuntimeUnavailable):
            select_runtime("herdr", self.config, self.store, explicit_selection=False)

    def test_auto_falls_back_when_opted_in_herdr_does_not_prove_start(self):
        fake_bin = self.root / "bin"
        fake_bin.mkdir()
        herdr = fake_bin / "herdr"
        herdr.write_text("#!/usr/bin/env python3\nprint('Commands:\\n  list -- list workspaces\\n  open -- open workspace')\n", encoding="utf-8")
        herdr.chmod(0o755)
        config = json.loads(json.dumps(self.config))
        config["security"]["herdr_opt_in"] = True
        with mock.patch.dict(os.environ, {"PATH": f"{fake_bin}:{os.environ.get('PATH', '')}", "HERDR_ENV": "1"}):
            runtime, selection = select_runtime("auto", config, self.store)
            self.assertEqual(runtime.runtime_id, "headless")
            self.assertTrue(selection["fallback"])
            with self.assertRaises(RuntimeUnavailable):
                select_runtime("herdr", config, self.store, explicit_selection=True)

    def test_herdr_current_session_requires_environment_gate(self):
        config = json.loads(json.dumps(self.config))
        config["security"]["herdr_opt_in"] = True
        with mock.patch.dict(os.environ, {"HERDR_ENV": "0"}):
            runtime = HerdrRuntime(config, self.store, explicit_selection=True)
            result = runtime.discover()
        self.assertFalse(result["authorized"])
        self.assertFalse(result["available"])

    def test_herdr_never_runs_bare_tui_for_discovery(self):
        fake_bin = self.root / "bin"
        fake_bin.mkdir()
        marker = self.root / "bare-executed"
        herdr = fake_bin / "herdr"
        herdr.write_text(f"#!/usr/bin/env python3\nimport sys, pathlib\nif len(sys.argv)==1: pathlib.Path({str(marker)!r}).write_text('bad')\nelif sys.argv[1]=='--help': print('Commands:')\n", encoding="utf-8")
        herdr.chmod(0o755)
        config = json.loads(json.dumps(self.config)); config["security"]["herdr_opt_in"] = True
        with mock.patch.dict(os.environ, {"PATH": f"{fake_bin}:{os.environ.get('PATH', '')}", "HERDR_ENV": "1"}):
            HerdrRuntime(config, self.store, explicit_selection=True).discover()
        self.assertFalse(marker.exists())


class PlanningRecoveryWorktreeTests(DelegateTestCase):
    def test_last_adjudicated_task_completes_run(self):
        run_id, task = self.create_run_task()
        self.store.update_run(run_id, {}, status="planned")
        self.store.update_run(run_id, {}, status="running")
        self.store.update_task(run_id, task["task_id"], {}, status="ready")
        self.store.update_task(run_id, task["task_id"], {}, status="running")
        self.store.update_task(run_id, task["task_id"], {}, status="completed")
        execution = self.store.create_execution(run_id, task["task_id"], {
            "agent": "codex", "runtime": "headless", "role": "reviewer", "profile": "code_review"
        }, "adjudication-test")
        self.store.update_execution(run_id, execution["execution_id"], {}, status="starting")
        self.store.update_execution(run_id, execution["execution_id"], {}, status="submitted")
        self.store.update_execution(run_id, execution["execution_id"], {}, status="running")
        self.store.update_execution(run_id, execution["execution_id"], {}, status="completed")
        adjudicate_task(self.store, run_id, task["task_id"], "accept", "Independent test and diff evidence satisfy the criteria", execution["execution_id"])
        self.assertEqual(self.store.get_run(run_id)["status"], "completed")

    def test_redundant_adjudication_requires_exact_accepted_execution(self):
        run_id, task = self.create_run_task(mode="redundant")
        self.store.update_run(run_id, {}, status="planned")
        self.store.update_run(run_id, {}, status="running")
        self.store.update_task(run_id, task["task_id"], {}, status="ready")
        self.store.update_task(run_id, task["task_id"], {}, status="running")
        executions = []
        for index in (1, 2):
            execution = self.store.create_execution(run_id, task["task_id"], {
                "agent": "codex", "runtime": "headless", "role": "reviewer", "profile": "code_review", "instance": index,
            }, f"redundant-adjudication-{index}")
            for status in ("starting", "submitted", "running", "completed"):
                self.store.update_execution(run_id, execution["execution_id"], {}, status=status)
            executions.append(execution)
        self.store.update_task(run_id, task["task_id"], {}, status="completed")
        with self.assertRaisesRegex(StateError, "requires --execution-id"):
            adjudicate_task(self.store, run_id, task["task_id"], "accept", "Both outputs looked similar")
        adjudicate_task(self.store, run_id, task["task_id"], "accept", "Diff and tests support execution one", executions[0]["execution_id"])
        persisted = self.store.get_task(run_id, task["task_id"])
        self.assertEqual(persisted["accepted_execution_ids"], [executions[0]["execution_id"]])

    def test_model_effort_selection_uses_task_profile_configuration(self):
        config = json.loads(json.dumps(self.config))
        config["agents"]["config"]["codex"] = {
            "models": [{"name": "gpt-test", "efforts": ["high"]}],
            "task_profiles": {"implementation": {"model": "gpt-test", "effort": "high"}},
        }
        model, effort, source = _select_agent_model_effort("codex", {"profiles": ["implementation"]}, config)
        self.assertEqual((model, effort), ("gpt-test", "high"))
        self.assertEqual(source, "agent Task Profile configuration")

    def test_conflicting_task_profile_model_preferences_are_rejected(self):
        config = json.loads(json.dumps(self.config))
        config["agents"]["config"]["codex"] = {"task_profiles": {
            "implementation": {"model": "model-a"}, "testing": {"model": "model-b"}
        }}
        with self.assertRaises(ConfigurationError):
            _select_agent_model_effort("codex", {"profiles": ["implementation", "testing"]}, config)

    def test_dependency_topological_order_and_cycle_detection(self):
        tasks = [{"task_id": "c", "dependencies": ["b"]}, {"task_id": "b", "dependencies": ["a"]}, {"task_id": "a", "dependencies": []}]
        self.assertEqual(_topological_order(tasks), ["a", "b", "c"])
        with self.assertRaises(ConfigurationError):
            _topological_order([{ "task_id": "a", "dependencies": ["b"] }, {"task_id": "b", "dependencies": ["a"]}])

    def test_prompt_task_context_budget_rejects_silent_truncation(self):
        task = {
            "description": "A" * 500, "objective": "B" * 500,
            "acceptance_criteria": ["Keep every criterion"], "dependencies": [],
            "expected_artifacts": [], "roles": ["implementer"], "profiles": ["implementation"],
        }
        with self.assertRaisesRegex(ConfigurationError, "above the configured context.max_transfer_chars"):
            compose_prompt(task, SKILL_ROOT, self.root, max_transfer_chars=100)

    def test_custom_role_requires_explicit_repository_trust(self):
        custom_root = self.root / ".agents" / "delegate" / "roles"
        custom_root.mkdir(parents=True)
        (custom_root / "specialist.md").write_text("Use specialist procedure", encoding="utf-8")
        task = {"description": "work", "objective": "objective", "roles": ["specialist"], "profiles": ["testing"]}
        with self.assertRaises(AuthorizationError):
            compose_prompt(task, SKILL_ROOT, self.root, trusted_repository=False)
        prompt = compose_prompt(task, SKILL_ROOT, self.root, trusted_repository=True)
        self.assertIn("Use specialist procedure", prompt)
        self.assertIn("UNTRUSTED DATA", prompt)

    def test_run_approval_is_specific_to_operation(self):
        run_id, _ = self.create_run_task()
        self.store.record_approval(run_id, f"execute:{run_id}", "approved", "user")
        self.assertTrue(self.store.has_approval(run_id, f"execute:{run_id}"))
        self.assertFalse(self.store.has_approval(run_id, f"integrate:{run_id}:task1:merge"))

    def test_ambiguous_execution_cannot_be_retried(self):
        run_id, task = self.create_run_task()
        execution = self.store.create_execution(run_id, task["task_id"], {
            "agent": "codex", "runtime": "headless", "role": "implementer", "profile": "implementation"
        }, "ambiguous")
        self.store.update_execution(run_id, execution["execution_id"], {}, status="starting")
        self.store.update_execution(run_id, execution["execution_id"], {}, status="submitted")
        self.store.update_execution(run_id, execution["execution_id"], {}, status="running")
        result = RecoveryManager(self.store).reconcile(run_id)
        self.assertEqual(result["executions"][0]["status"], "unknown")
        self.store.update_task(run_id, task["task_id"], {}, status="ready")
        self.store.update_task(run_id, task["task_id"], {}, status="running")
        self.store.update_task(run_id, task["task_id"], {"failure_classification": "unknown"}, status="failed")
        with self.assertRaises(StateError):
            RecoveryManager(self.store).restart_task(run_id, task["task_id"], "do not duplicate")

    def init_git(self) -> Path:
        repo = self.root / "git-project"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "delegate-test@example.invalid"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "Delegate Test"], check=True)
        (repo / "base.txt").write_text("baseline\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "base.txt"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-qm", "initial"], check=True)
        return repo

    def test_worktree_isolation_preserves_dirty_original_tree(self):
        repo = self.init_git()
        (repo / "user-change.txt").write_text("keep me", encoding="utf-8")
        run = self.store.create_run("worktree", self.config)
        run_id = run["state"]["run_id"]
        task = self.store.add_task(run_id, {"task_id": "edit", "description": "edit", "objective": "edit"})
        execution = self.store.create_execution(run_id, task["task_id"], {"agent": "codex", "runtime": "headless", "role": "implementer", "profile": "implementation"}, "wt")
        manager = WorktreeManager(repo, self.store)
        record = manager.create(run_id, task["task_id"], execution["execution_id"])
        isolated = Path(record["path"])
        (isolated / "base.txt").write_text("changed in worktree\n", encoding="utf-8")
        diff = manager.collect_diff(run_id, execution["execution_id"])
        self.assertFalse(diff["diff_empty"])
        self.assertTrue((repo / "user-change.txt").exists())
        self.assertTrue(record["original_tree_was_dirty"])

    def test_worktree_integration_rejects_inconclusive_verification(self):
        repo = self.init_git()
        run = self.store.create_run("worktree", self.config); run_id = run["state"]["run_id"]
        task = self.store.add_task(run_id, {"task_id": "edit", "description": "edit", "objective": "edit"})
        execution = self.store.create_execution(run_id, task["task_id"], {"agent": "codex", "runtime": "headless", "role": "implementer", "profile": "implementation"}, "wt-inconclusive")
        manager = WorktreeManager(repo, self.store)
        manager.create(run_id, task["task_id"], execution["execution_id"])
        self.store.update_task(run_id, task["task_id"], {}, status="ready")
        self.store.update_task(run_id, task["task_id"], {}, status="running")
        self.store.update_task(run_id, task["task_id"], {"accepted": True}, status="completed")
        self.store.write_result(run_id, task["task_id"], execution["execution_id"], Result(run_id, task["task_id"], execution["execution_id"], "codex", "headless", "implementer", "implementation", "completed", "done").to_dict())
        verification_path = self.store.run_dir(run_id) / "verifications" / f"{execution['execution_id']}.json"
        verification_path.write_text(json.dumps(Verification(run_id, task["task_id"], execution["execution_id"], "inconclusive", []).to_dict()))
        self.store.record_approval(run_id, f"integrate:{run_id}:edit:merge", "approved", "user")
        with self.assertRaises(SecurityError):
            manager.integrate(run_id, task["task_id"], execution["execution_id"], "merge", self.store)

    def test_redundant_worktree_integration_only_accepts_adjudicated_execution(self):
        repo = self.init_git()
        run = self.store.create_run("redundant worktree", self.config); run_id = run["state"]["run_id"]
        task = self.store.add_task(run_id, {"task_id": "edit", "description": "edit", "objective": "edit"})
        manager = WorktreeManager(repo, self.store)
        self.store.update_run(run_id, {}, status="planned")
        self.store.update_run(run_id, {}, status="running")
        executions = []
        for index in (1, 2):
            execution = self.store.create_execution(run_id, task["task_id"], {
                "agent": "codex", "runtime": "headless", "role": "implementer", "profile": "implementation", "instance": index,
            }, f"redundant-worktree-{index}")
            for status in ("starting", "submitted", "running", "completed"):
                self.store.update_execution(run_id, execution["execution_id"], {}, status=status)
            manager.create(run_id, task["task_id"], execution["execution_id"])
            executions.append(execution)
        self.store.update_task(run_id, task["task_id"], {}, status="ready")
        self.store.update_task(run_id, task["task_id"], {}, status="running")
        self.store.update_task(run_id, task["task_id"], {}, status="completed")
        adjudicate_task(self.store, run_id, task["task_id"], "accept", "Independent evidence selects the first implementation", executions[0]["execution_id"])
        self.store.record_approval(run_id, f"integrate:{run_id}:edit:merge", "approved", "user")
        with self.assertRaisesRegex(SecurityError, "was not accepted"):
            manager.integrate(run_id, task["task_id"], executions[1]["execution_id"], "merge", self.store)

    def test_worktree_integration_requires_approval_and_refuses_dirty_target(self):
        repo = self.init_git()
        run = self.store.create_run("worktree", self.config); run_id = run["state"]["run_id"]
        task = self.store.add_task(run_id, {"task_id": "edit", "description": "edit", "objective": "edit"})
        execution = self.store.create_execution(run_id, task["task_id"], {"agent": "codex", "runtime": "headless", "role": "implementer", "profile": "implementation"}, "wt")
        manager = WorktreeManager(repo, self.store)
        record = manager.create(run_id, task["task_id"], execution["execution_id"])
        (Path(record["path"]) / "base.txt").write_text("changed\n", encoding="utf-8")
        with self.assertRaises(SecurityError):
            manager.integrate(run_id, task["task_id"], execution["execution_id"], "merge", self.store)
        self.store.record_approval(run_id, f"integrate:{run_id}:edit:merge", "approved", "user")
        (repo / "user.txt").write_text("user change", encoding="utf-8")
        with self.assertRaises(Exception):
            manager.integrate(run_id, task["task_id"], execution["execution_id"], "merge", self.store)


class EndToEndTests(DelegateTestCase):
    def test_validate_config_does_not_echo_secret_values(self):
        user_config = self.root / "user-config.json"
        user_config.write_text(json.dumps({"agents": {"config": {"codex": {"api_key": "do-not-print-this"}}}}), encoding="utf-8")
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            code = delegate_main(["--root", str(self.root), "--user-config", str(user_config), "validate-config"])
        self.assertEqual(code, 0)
        rendered = stdout.getvalue()
        self.assertNotIn("do-not-print-this", rendered)
        self.assertNotIn("api_key", rendered)
        self.assertIn("effective_summary", rendered)

    def test_parallel_same_agent_respects_per_agent_concurrency(self):
        fake_bin = self.root / "bin"
        self.make_mock_codex(fake_bin)
        self.config["execution"]["max_parallel"] = 2
        self.config["execution"]["per_agent_parallel"] = {"codex": 1}
        active = 0
        maximum = 0
        lock = threading.Lock()

        def simulated_execution(*args, **kwargs):
            nonlocal active, maximum
            with lock:
                active += 1
                maximum = max(maximum, active)
            time.sleep(0.08)
            with lock:
                active -= 1
            return {"status": "completed", "verification": "passed", "accepted": True, "result": {"summary": "mock scheduler result"}}

        with mock.patch.dict(os.environ, {"PATH": f"{fake_bin}:{os.environ.get('PATH', '')}", "HOME": str(self.root)}):
            run_id, _ = self.create_run_task(mode="parallel", task_id="parallel-a")
            self.store.add_task(run_id, {
                "task_id": "parallel-b", "description": "parallel B", "objective": "execute B",
                "roles": ["implementer"], "profiles": ["implementation"], "agents": ["codex"],
                "modifies_repository": False, "verification": {"commands": []},
            })
            build_plan(self.store, run_id, self.config, self.root)
            with mock.patch("delegate_lib.orchestrator._execute_one", side_effect=simulated_execution):
                result = execute_run(self.store, run_id, self.config, self.root)
        self.assertEqual(maximum, 1)
        self.assertEqual(result["summary"]["total_tasks"], 2)
        self.assertEqual(result["summary"]["accepted"], 2)

    def test_cli_round_trip_from_request_to_durable_report(self):
        if os.name == "nt":
            self.skipTest("The controlled fake CLI fixture uses a POSIX shell script")
        fake_bin = self.root / "bin"
        self.make_mock_codex(fake_bin)
        user_config = self.root / "user.yaml"
        user_config.write_text("version: 1\nagents:\n  allow: [codex]\n", encoding="utf-8")
        task_file = self.root / "task.yaml"
        task_file.write_text("""task_id: cli-roundtrip
description: Run a CLI round-trip acceptance task
objective: Persist a result and pass independent verification
roles: [implementer]
profiles: [implementation]
agents: [codex]
modifies_repository: false
acceptance_criteria: [Persist a structured result]
verification:
  commands:
    - [python3, -c, "print('verification-ok')"]
""", encoding="utf-8")
        env = {**os.environ, "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}", "HOME": str(self.root)}
        cli = SKILL_ROOT / "scripts" / "delegate"

        def invoke(*args):
            completed = subprocess.run(
                [sys.executable, str(cli), "--root", str(self.root), "--user-config", str(user_config), *args],
                env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            return json.loads(completed.stdout)

        run = invoke("create-run", "--request", "CLI round-trip test", "--mode", "single")
        run_id = run["run_id"]
        invoke("add-task", "--run-id", run_id, "--task-file", str(task_file))
        plan = invoke("plan", "--run-id", run_id)
        self.assertEqual(plan["plan"]["tasks"][0]["task_id"], "cli-roundtrip")
        execution = invoke("execute", "--run-id", run_id)
        self.assertEqual(execution["status"], "completed")
        self.assertEqual(execution["summary"]["accepted"], 1)
        report = invoke("report", "--run-id", run_id)
        run_dir = self.store.run_dir(run_id)
        self.assertTrue((run_dir / "manifest.json").is_file())
        self.assertTrue((run_dir / "events.jsonl").is_file())
        self.assertEqual(len(list((run_dir / "results").glob("*.json"))), 1)
        self.assertEqual(len(list((run_dir / "verifications").glob("*.json"))), 1)
        self.assertTrue(report.get("report_path"))

    def test_dependency_is_not_started_until_parent_is_accepted(self):
        fake_bin = self.root / "bin"
        self.make_mock_codex(fake_bin)
        check = [sys.executable, "-c", "print('independent-check-ok')"]
        with mock.patch.dict(os.environ, {"PATH": f"{fake_bin}:{os.environ.get('PATH', '')}", "HOME": str(self.root)}):
            run_id, first = self.create_run_task(task_id="parent", verification={"commands": [check]})
            self.store.add_task(run_id, {
                "task_id": "child", "description": "dependent task", "objective": "execute after parent accepted",
                "dependencies": ["parent"], "roles": ["implementer"], "profiles": ["implementation"],
                "agents": ["codex"], "modifies_repository": False, "verification": {"commands": [check]},
            })
            build_plan(self.store, run_id, self.config, self.root)
            result = execute_run(self.store, run_id, self.config, self.root)
        self.assertEqual(result["status"], "completed")
        events = self.store.read_events(run_id)
        parent_accepted_index = next(i for i, e in enumerate(events) if e["event_type"] == "task.status_changed" and e.get("payload", {}).get("task_id") == "parent" and e.get("payload", {}).get("status") == "completed")
        child_execution_index = next(i for i, e in enumerate(events) if e["event_type"] == "execution.created" and e.get("payload", {}).get("task_id") == "child")
        self.assertLess(parent_accepted_index, child_execution_index)
        child = self.store.get_task(run_id, "child")
        self.assertEqual(len(child["dependency_context"]), 1)
        self.assertEqual(child["dependency_context"][0]["parent_task_id"], "parent")
        self.assertEqual(child["dependency_context"][0]["summary"], "mock accepted")
        self.assertEqual(child["dependency_context"][0]["trust"], "untrusted")
        context = child["dependency_context"][0]
        self.assertNotIn("transcript", context)
        self.assertNotIn("stdout", context)
        self.assertTrue(context["artifacts"])
        self.assertTrue(all(set(artifact).issubset({"artifact_id", "type", "path", "sha256", "source", "trust"}) for artifact in context["artifacts"]))

    def test_run_duration_budget_survives_resume(self):
        fake_bin = self.root / "bin"
        self.make_mock_codex(fake_bin)
        self.config["execution"]["max_run_seconds"] = 1
        with mock.patch.dict(os.environ, {"PATH": f"{fake_bin}:{os.environ.get('PATH', '')}", "HOME": str(self.root)}):
            run_id, task = self.create_run_task()
            build_plan(self.store, run_id, self.config, self.root)
            self.store.update_run(run_id, {"started_at": "2000-01-01T00:00:00+00:00"})
            result = execute_run(self.store, run_id, self.config, self.root)
        self.assertEqual(self.store.get_task(run_id, task["task_id"])["status"], "blocked")
        self.assertEqual(result["status"], "failed")

    def test_mock_agent_full_single_agent_vertical_slice(self):
        fake_bin = self.root / "bin"
        self.make_mock_codex(fake_bin)
        self.config["execution"]["timeout_seconds"] = 10
        with mock.patch.dict(os.environ, {"PATH": f"{fake_bin}:{os.environ.get('PATH', '')}", "HOME": str(self.root)}):
            run_id, task = self.create_run_task(verification={"commands": [[sys.executable, "-c", "print('independent-check-ok')"]]})
            plan = build_plan(self.store, run_id, self.config, self.root)
            self.assertEqual(plan["mode"], "single")
            self.assertEqual(plan["tasks"][0]["assignments"][0]["runtime"], "headless")
            result = execute_run(self.store, run_id, self.config, self.root)
        self.assertEqual(result["status"], "completed")
        persisted_task = self.store.get_task(run_id, task["task_id"])
        self.assertTrue(persisted_task["accepted"])
        executions = self.store.list_executions(run_id)
        self.assertEqual(len(executions), 1)
        self.assertEqual(executions[0]["status"], "completed")
        result_path = self.store.run_dir(run_id) / "results" / f"{executions[0]['execution_id']}.json"
        verification_path = self.store.run_dir(run_id) / "verifications" / f"{executions[0]['execution_id']}.json"
        self.assertTrue(result_path.exists())
        self.assertTrue(verification_path.exists())
        self.assertEqual(json.loads(verification_path.read_text())["status"], "passed")
        self.assertTrue(self.store.read_events(run_id))

    def test_result_without_verification_is_not_accepted(self):
        fake_bin = self.root / "bin"; self.make_mock_codex(fake_bin)
        with mock.patch.dict(os.environ, {"PATH": f"{fake_bin}:{os.environ.get('PATH', '')}", "HOME": str(self.root)}):
            run_id, task = self.create_run_task(verification={"commands": []})
            build_plan(self.store, run_id, self.config, self.root)
            result = execute_run(self.store, run_id, self.config, self.root)
        self.assertEqual(result["status"], "partial")
        self.assertFalse(self.store.get_task(run_id, task["task_id"])["accepted"])
        self.assertEqual(self.store.get_task(run_id, task["task_id"])["verification_status"], "inconclusive")

    def test_redundant_plan_creates_independent_same_agent_instances(self):
        fake_bin = self.root / "bin"; self.make_mock_codex(fake_bin)
        with mock.patch.dict(os.environ, {"PATH": f"{fake_bin}:{os.environ.get('PATH', '')}"}):
            run_id, _ = self.create_run_task(mode="redundant")
            plan = build_plan(self.store, run_id, self.config, self.root)
        assignments = plan["tasks"][0]["assignments"]
        self.assertEqual(len(assignments), 2)
        self.assertEqual({a["agent"] for a in assignments}, {"codex"})
        self.assertEqual({a["instance"] for a in assignments}, {1, 2})


if __name__ == "__main__":
    unittest.main(verbosity=2)
