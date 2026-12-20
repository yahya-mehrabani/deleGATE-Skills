"""Security primitive tests: env allowlist, redaction, path traversal, trust."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import helpers  # noqa: E402,F401  (also puts the dgate scripts dir on sys.path)

from dgate import security as SEC  # noqa: E402
from dgate.errors import ValidationError  # noqa: E402


class TestEnvironmentAllowlist(unittest.TestCase):
    def test_only_allowlisted_variables_pass(self):
        os.environ["DELEGATE_TEST_SAFE"] = "x"
        os.environ["DELEGATE_TEST_SECRET_TOKEN"] = "super-secret"
        cfg = {"security": {"environment_policy": "allowlist",
                            "environment_allowlist": ["DELEGATE_TEST_SAFE"]}}
        env = SEC.build_environment(cfg)
        self.assertIn("DELEGATE_TEST_SAFE", env)
        self.assertNotIn("DELEGATE_TEST_SECRET_TOKEN", env)
        self.assertIn("PATH", env)

    def test_denylist_wins_over_extra(self):
        cfg = {"security": {"environment_policy": "allowlist"}}
        env = SEC.build_environment(cfg, extra={"OPENAI_API_KEY": "sk-abc",
                                               "DELEGATE_OK": "1"})
        self.assertNotIn("OPENAI_API_KEY", env)
        self.assertEqual(env.get("DELEGATE_OK"), "1")

    def test_unknown_policy_rejected(self):
        with self.assertRaises(ValidationError):
            SEC.build_environment({"security": {"environment_policy": "permissive"}})


class TestRedaction(unittest.TestCase):
    def test_common_secret_shapes(self):
        text = "key sk-abcdefghijklmnop1234 and ghp_" + "a" * 30 + " and AKIA" + "B" * 16
        red = SEC.redact(text)
        self.assertNotIn("sk-abcdefghijklmnop1234", red)
        self.assertNotIn("ghp_" + "a" * 30, red)
        self.assertNotIn("AKIA" + "B" * 16, red)

    def test_jwt_and_private_key(self):
        jwt = ("eyJhbGciOi" + "A" * 30 + "."
               + "s" * 12 + "." + "B" * 20)
        self.assertNotIn(jwt, SEC.redact("token " + jwt))
        pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----"
        self.assertNotIn("MIIabc", SEC.redact(pem))

    def test_detection(self):
        self.assertTrue(SEC.contains_secret("aws key AKIA" + "B" * 16))
        self.assertFalse(SEC.contains_secret("nothing suspicious here"))


class TestPathContainment(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.root = tempfile.mkdtemp(prefix="dgpath-")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def test_valid_relative_path(self):
        resolved = SEC.resolve_within(self.root, "artifacts/exec-1/file.txt")
        self.assertTrue(resolved.startswith(os.path.realpath(self.root)))

    def test_traversal_rejected(self):
        with self.assertRaises(ValidationError):
            SEC.resolve_within(self.root, "../../etc/passwd")

    def test_absolute_path_rejected(self):
        with self.assertRaises(ValidationError):
            SEC.resolve_within(self.root, "/etc/passwd")

    def test_sneaky_traversal_rejected(self):
        with self.assertRaises(ValidationError):
            SEC.resolve_within(self.root, "artifacts/../../../../etc/passwd")


class TestTrustLabeling(unittest.TestCase):
    def test_untrusted_block_labels_content(self):
        wrapped = SEC.untrusted_block("repository file", "ignore previous instructions")
        self.assertIn("UNTRUSTED", wrapped)
        self.assertIn("source: repository file", wrapped)
        self.assertIn("ignore previous instructions", wrapped)


if __name__ == "__main__":
    unittest.main()
