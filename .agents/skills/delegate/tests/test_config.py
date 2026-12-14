"""Configuration loading, validation, YAML fallback, security floors."""

import os

import pytest

from delegatelib import config as config_lib
from delegatelib.errors import ConfigError
from delegatelib.adapters import all_adapter_ids


def test_yaml_subset_parses_spec_config(tmp_path):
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
delegation:
  default_mode: auto
  require_plan_approval: auto
  require_confirmation_for_destructive_actions: true
security:
  environment_policy: allowlist
  repository_instructions: require_trust
  untrusted_agent_output: true
"""
    data = config_lib.yamlmini.parse(text)
    assert data["version"] == 1
    assert data["runtime"] == "auto"
    assert data["agents"]["allow"] == ["codex", "claude"]
    assert data["agents"]["config"]["codex"]["models"][0]["efforts"] == ["medium", "high", "extra_high"]
    assert data["agents"]["config"]["codex"]["task_profiles"]["implementation"]["model"] == "gpt-6"
    assert data["agents"]["config"]["claude"]["model"] == "claude-opus"
    assert data["execution"]["max_parallel"] == 3
    assert data["security"]["untrusted_agent_output"] is True
    # Comments and blank lines tolerated
    data2 = config_lib.yamlmini.parse("# comment\nversion: 1  # trailing\n")
    assert data2["version"] == 1


def test_yaml_subset_fallback_matches_pyyaml(tmp_path):
    pytest.importorskip("yaml")
    import yaml
    text = "a:\n  b:\n    - name: x\n      efforts: [low, high]\n    - name: y\n      efforts: []\nc: \"quoted: value\"\n"
    assert config_lib.yamlmini.parse(text) == yaml.safe_load(text)


def test_defaults_when_config_absent(repo):
    config = config_lib.load(repo)
    assert config["version"] == 1
    assert config["runtime"] == "auto"
    assert config["execution"]["max_parallel"] >= 1
    assert config["security"]["untrusted_agent_output"] is True
    assert config["nesting"]["enabled"] is False


def test_validate_rejects_unknown_agent(repo):
    config = config_lib.load(repo)
    config["agents"]["allow"] = ["not-an-agent"]
    with pytest.raises(ConfigError):
        config_lib.validate(config, known_agent_ids=all_adapter_ids())


def test_validate_rejects_bad_model_effort_combo(repo):
    config = config_lib.load(repo)
    config["agents"]["config"] = {
        "codex": {
            "models": [{"name": "m1", "efforts": ["low"]}],
            "task_profiles": {"implementation": {"model": "m1", "effort": "extra_high"}},
        }
    }
    with pytest.raises(ConfigError):
        config_lib.validate(config, known_agent_ids=all_adapter_ids())


def test_validate_rejects_duplicate_model(repo):
    config = config_lib.load(repo)
    config["agents"]["config"] = {
        "codex": {"models": [{"name": "m1", "efforts": ["low"]}, {"name": "m1", "efforts": ["low"]}]}
    }
    with pytest.raises(ConfigError):
        config_lib.validate(config, known_agent_ids=all_adapter_ids())


def test_validate_rejects_fixed_and_flexible_together(repo):
    config = config_lib.load(repo)
    config["agents"]["config"] = {
        "codex": {"model": "m", "effort": "high", "models": [{"name": "m", "efforts": ["high"]}]}
    }
    with pytest.raises(ConfigError):
        config_lib.validate(config, known_agent_ids=all_adapter_ids())


def test_validate_rejects_invalid_runtime_and_isolation(repo):
    config = config_lib.load(repo)
    config["runtime"] = "tmux"
    with pytest.raises(ConfigError):
        config_lib.validate(config, known_agent_ids=all_adapter_ids())
    config["runtime"] = "auto"
    config["execution"]["isolation"] = "sandbox"
    with pytest.raises(ConfigError):
        config_lib.validate(config, known_agent_ids=all_adapter_ids())


def test_repo_config_cannot_weaken_security_floor(repo):
    agents_dir = os.path.join(repo, ".agents")
    with open(os.path.join(agents_dir, "delegate.yaml"), "w") as handle:
        handle.write(
            "version: 1\nsecurity:\n  untrusted_agent_output: false\n"
        )
    with pytest.raises(ConfigError):
        config_lib.load(repo)
    with open(os.path.join(agents_dir, "delegate.yaml"), "w") as handle:
        handle.write("version: 1\nagents:\n  allow: [mock]\nsecurity:\n  environment_policy: inherit\n")
    with pytest.raises(ConfigError):
        config_lib.load(repo)


def test_repo_config_cannot_self_trust(repo):
    agents_dir = os.path.join(repo, ".agents")
    with open(os.path.join(agents_dir, "delegate.yaml"), "w") as handle:
        handle.write("version: 1\nsecurity:\n  repository_instructions: trusted\n")
    with pytest.raises(ConfigError):
        config_lib.load(repo)


def test_user_level_override_allowed(repo, tmp_path):
    user_file = tmp_path / "user.yaml"
    user_file.write_text("version: 1\nnesting:\n  enabled: true\n  max_depth: 3\n")
    config = config_lib.load(repo, user_path=str(user_file))
    assert config["nesting"]["enabled"] is True
    assert config["nesting"]["max_depth"] == 3


def test_credential_like_env_warning(repo):
    config = config_lib.load(repo)
    config["security"]["environment_allowlist"] = ["MY_API_KEY"]
    warnings = config_lib.validate(config, known_agent_ids=all_adapter_ids())
    assert any("MY_API_KEY" in w for w in warnings)


def test_custom_role_and_profile_override(repo):
    roles_dir = os.path.join(repo, ".agents", "delegate", "roles")
    profiles_dir = os.path.join(repo, ".agents", "delegate", "profiles")
    os.makedirs(roles_dir, exist_ok=True)
    os.makedirs(profiles_dir, exist_ok=True)
    with open(os.path.join(roles_dir, "implementer.md"), "w") as handle:
        handle.write("# custom implementer override\n")
    with open(os.path.join(profiles_dir, "research.md"), "w") as handle:
        handle.write("# custom research profile\n")
    from delegatelib import prompt as prompt_lib

    skill_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    text, provenance = prompt_lib.load_role_or_profile("role", "implementer", repo, skill_dir)
    assert provenance == "repository" and "custom implementer" in text
    text, provenance = prompt_lib.load_role_or_profile("profile", "research", repo, skill_dir)
    assert provenance == "repository"
    text, provenance = prompt_lib.load_role_or_profile("profile", "architecture", repo, skill_dir)
    assert provenance == "builtin" and "architecture" in text.lower()
    text, provenance = prompt_lib.load_role_or_profile("role", "nonexistent", repo, skill_dir)
    assert provenance == "missing"
