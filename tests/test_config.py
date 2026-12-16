"""Configuration loading, layering, and validation tests."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from helpers import DelegateTestCase, write_config  # noqa: E402

from dgate import config as CONFIG  # noqa: E402
from dgate import yamlmini  # noqa: E402
from dgate.errors import ValidationError  # noqa: E402


class TestYamlMini(unittest.TestCase):
    def test_full_example_config(self):
        text = """\
version: 1

runtime: auto

agents:
  allow:
    - codex
    - claude
  config:
    codex:
      models:
        - name: gpt-6
          efforts: [medium, high, extra_high]
        - name: gpt-6-mini
          efforts: [low, medium, high]
      task_profiles:
        implementation:
          model: gpt-6
          effort: high
    claude:
      model: claude-opus
      effort: high

execution:
  max_parallel: 3
  isolation: worktree
  timeout_seconds: 1800
"""
        cfg = yamlmini.loads(text)
        self.assertEqual(cfg["version"], 1)
        self.assertEqual(cfg["runtime"], "auto")
        self.assertEqual(cfg["agents"]["allow"], ["codex", "claude"])
        codex = cfg["agents"]["config"]["codex"]
        self.assertEqual(codex["models"][0]["efforts"], ["medium", "high", "extra_high"])
        self.assertEqual(codex["task_profiles"]["implementation"]["effort"], "high")
        self.assertEqual(cfg["execution"]["max_parallel"], 3)

    def test_comments_and_inline_lists(self):
        cfg = yamlmini.loads("# comment\nkey: [a, b]  # trailing\nother: 'quoted # not comment'\n")
        self.assertEqual(cfg["key"], ["a", "b"])
        self.assertEqual(cfg["other"], "quoted # not comment")

    def test_scalars(self):
        cfg = yamlmini.loads("a: true\nb: false\nc: 42\nd: 3.5\ne: null\nf: ~\ng: text\n")
        self.assertEqual(cfg["a"], True)
        self.assertEqual(cfg["c"], 42)
        self.assertEqual(cfg["d"], 3.5)
        self.assertIsNone(cfg["e"])
        self.assertIsNone(cfg["f"])
        self.assertEqual(cfg["g"], "text")

    def test_rejects_anchors(self):
        with self.assertRaises(ValidationError):
            yamlmini.loads("a: &anchor value\nb: *anchor\n")

    def test_duplicate_keys_rejected(self):
        with self.assertRaises(ValidationError):
            yamlmini.loads("a: 1\na: 2\n")


class TestConfigValidation(DelegateTestCase):
    def test_defaults_when_absent(self):
        cfg, diag = CONFIG.load_config(self.repo)
        self.assertEqual(diag["errors"], [])
        self.assertEqual(cfg["runtime"], "auto")
        self.assertIsNone(cfg["agents"]["allow"])
        self.assertEqual(cfg["execution"]["max_parallel"], 3)

    def test_json_config_valid(self):
        write_config(self.repo, runtime="headless")
        cfg, diag = CONFIG.load_config(self.repo)
        self.assertEqual(diag["errors"], [])
        self.assertEqual(cfg["runtime"], "headless")

    def test_invalid_runtime(self):
        write_config(self.repo, runtime="teleport")
        cfg, diag = CONFIG.load_config(self.repo)
        self.assertIsNone(cfg)
        self.assertTrue(any("runtime" in e for e in diag["errors"]))

    def test_invalid_isolation(self):
        write_config(self.repo, execution={"isolation": "chroot", "max_parallel": 2,
                                           "timeout_seconds": 60})
        cfg, diag = CONFIG.load_config(self.repo)
        self.assertTrue(any("isolation" in e for e in diag["errors"]))

    def test_unsupported_agent(self):
        write_config(self.repo, agents={"allow": ["codex", "skynet"]})
        cfg, diag = CONFIG.load_config(self.repo)
        self.assertTrue(any("skynet" in e for e in diag["errors"]))

    def test_incompatible_model_effort_pair(self):
        write_config(self.repo, agents={"config": {"codex": {
            "models": [{"name": "gpt-6", "efforts": ["medium", "high"]}],
            "task_profiles": {"implementation": {"model": "gpt-6", "effort": "extra_high"}},
        }}})
        cfg, diag = CONFIG.load_config(self.repo)
        self.assertTrue(any("not permitted" in e for e in diag["errors"]))

    def test_unknown_model_in_flexible_list(self):
        write_config(self.repo, agents={"config": {"codex": {
            "models": [{"name": "gpt-6", "efforts": ["medium"]}],
            "task_profiles": {"code_review": {"model": "gpt-9", "effort": "medium"}},
        }}})
        cfg, diag = CONFIG.load_config(self.repo)
        self.assertTrue(any("not in the flexible allowlist" in e for e in diag["errors"]))

    def test_unknown_effort_rejected(self):
        write_config(self.repo, agents={"config": {"codex": {
            "models": [{"name": "m", "efforts": ["maximum"]}],
        }}})
        cfg, diag = CONFIG.load_config(self.repo)
        self.assertTrue(any("not a canonical effort" in e for e in diag["errors"]))

    def test_fixed_and_flexible_conflict(self):
        write_config(self.repo, agents={"config": {"codex": {
            "model": "gpt-6",
            "models": [{"name": "gpt-6", "efforts": ["medium"]}],
        }}})
        cfg, diag = CONFIG.load_config(self.repo)
        self.assertTrue(any("cannot combine" in e for e in diag["errors"]))

    def test_invalid_concurrency(self):
        write_config(self.repo, execution={"max_parallel": 0})
        cfg, diag = CONFIG.load_config(self.repo)
        self.assertTrue(any("max_parallel" in e for e in diag["errors"]))

    def test_repo_config_cannot_weaken_security(self):
        # User-level config mandates repository_instructions=allow is impossible;
        # repo tries to disable untrusted_agent_output -> clamped to True.
        user_dir = os.path.join(os.path.expanduser("~"), ".delegate")
        os.makedirs(user_dir, exist_ok=True)
        user_path = os.path.join(user_dir, "config.yaml")
        original = None
        if os.path.isfile(user_path):
            with open(user_path) as fh:
                original = fh.read()
        try:
            with open(user_path, "w") as fh:
                fh.write("security:\n  repository_instructions: require_trust\n")
            write_config(self.repo, security={
                "untrusted_agent_output": False,
                "environment_policy": "permissive",
            })
            cfg, diag = CONFIG.load_config(self.repo)
            self.assertTrue(cfg["security"]["untrusted_agent_output"])
            self.assertEqual(cfg["security"]["environment_policy"], "allowlist")
        finally:
            if original is not None:
                with open(user_path, "w") as fh:
                    fh.write(original)
            else:
                os.remove(user_path)

    def test_schema_version_mismatch(self):
        write_config(self.repo, version=99)
        cfg, diag = CONFIG.load_config(self.repo)
        self.assertTrue(any("version" in e for e in diag["errors"]))


if __name__ == "__main__":
    unittest.main()
