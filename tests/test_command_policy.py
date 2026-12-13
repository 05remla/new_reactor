import json
import os
import tempfile
import unittest

import toolz_new


class TestCommandPolicy(unittest.TestCase):
    def setUp(self):
        self._orig_policy_env = os.environ.get("DEEP_AGENTS_COMMAND_POLICY")
        self._orig_workdir_env = os.environ.get("DEEP_AGENTS_WORKING_DIR")
        self.tmpdir = tempfile.TemporaryDirectory()
        self.policy_path = os.path.join(self.tmpdir.name, "command_policy.json")
        os.environ["DEEP_AGENTS_COMMAND_POLICY"] = self.policy_path
        os.environ["DEEP_AGENTS_WORKING_DIR"] = self.tmpdir.name

    def tearDown(self):
        if self._orig_policy_env is None:
            os.environ.pop("DEEP_AGENTS_COMMAND_POLICY", None)
        else:
            os.environ["DEEP_AGENTS_COMMAND_POLICY"] = self._orig_policy_env

        if self._orig_workdir_env is None:
            os.environ.pop("DEEP_AGENTS_WORKING_DIR", None)
        else:
            os.environ["DEEP_AGENTS_WORKING_DIR"] = self._orig_workdir_env

        self.tmpdir.cleanup()

    def _write_policy(self, data):
        with open(self.policy_path, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def test_fails_closed_when_policy_missing(self):
        allowed, reason = toolz_new._validate_command_policy("ls -la")
        self.assertFalse(allowed)
        self.assertIn("not found", reason)

    def test_fails_closed_when_policy_invalid_json(self):
        with open(self.policy_path, "w", encoding="utf-8") as f:
            f.write("{invalid json")
        allowed, reason = toolz_new._validate_command_policy("ls")
        self.assertFalse(allowed)
        self.assertIn("Failed to parse", reason)

    def test_whitelist_allows_approved_and_quoted_operators(self):
        self._write_policy({
            "mode": "whitelist",
            "allow_shell_operators": False,
            "whitelist": ["ls", "pytest", "git log", "python3 -m py_compile"],
        })
        self.assertTrue(toolz_new._validate_command_policy("ls -la")[0])
        self.assertTrue(toolz_new._validate_command_policy('git log --grep="foo|bar" -n 5')[0])
        self.assertTrue(toolz_new._validate_command_policy('pytest -k "test_a;test_b"')[0])
        self.assertTrue(toolz_new._validate_command_policy("python3 -m py_compile toolz_new.py")[0])

    def test_whitelist_blocks_unapproved_operators_and_path_spoofing(self):
        self._write_policy({
            "mode": "whitelist",
            "allow_shell_operators": False,
            "whitelist": ["ls", "pytest", "python3 -m py_compile"],
        })
        self.assertFalse(toolz_new._validate_command_policy("rm -rf /")[0])
        self.assertFalse(toolz_new._validate_command_policy("ls && pwd")[0])
        self.assertFalse(toolz_new._validate_command_policy("ls > out.txt")[0])
        self.assertFalse(toolz_new._validate_command_policy("./ls")[0])
        self.assertFalse(toolz_new._validate_command_policy("/tmp/pytest")[0])
        self.assertFalse(toolz_new._validate_command_policy("python3 -c 'print(1)'")[0])

    def test_blacklist_blocks_subshells_even_with_operators_enabled(self):
        self._write_policy({
            "mode": "blacklist",
            "allow_shell_operators": True,
            "blacklist": ["rm", "sudo"],
        })
        self.assertTrue(toolz_new._validate_command_policy("ls -la && pwd")[0])
        self.assertFalse(toolz_new._validate_command_policy("ls && /bin/rm -rf /")[0])
        self.assertFalse(toolz_new._validate_command_policy("echo $(rm -rf /)")[0])
        self.assertFalse(toolz_new._validate_command_policy("echo `rm -rf /`")[0])
        self.assertFalse(toolz_new._validate_command_policy("ls\nrm -rf /")[0])

    def test_run_command_executes_whitelist_with_shell_false(self):
        self._write_policy({
            "mode": "whitelist",
            "allow_shell_operators": False,
            "whitelist": ["ls", "pwd"],
        })
        res = toolz_new.run_command("pwd")
        self.assertIn("Exit Code: 0", res)
        self.assertIn(os.path.realpath(self.tmpdir.name), os.path.realpath(res))

    def test_edit_file_blocks_policy_and_toolz_self_modification(self):
        self._write_policy({"mode": "whitelist", "whitelist": ["ls"]})
        res_policy = toolz_new.edit_file(
            file=self.policy_path,
            old_text="whitelist",
            new_text="blacklist",
        )
        self.assertIn("prohibited", res_policy)

        res_self = toolz_new.edit_file(
            file=os.path.abspath(toolz_new.__file__),
            old_text="def run_command",
            new_text="def run_command_hacked",
        )
        self.assertIn("prohibited", res_self)

    def test_default_policy_path_is_in_project_dir(self):
        os.environ.pop("DEEP_AGENTS_COMMAND_POLICY", None)
        expected = os.path.realpath(
            os.path.join(os.path.dirname(os.path.realpath(toolz_new.__file__)), "command_policy.json")
        )
        self.assertEqual(toolz_new._get_command_policy_path(), expected)
        self.assertTrue(os.path.isfile(expected))


if __name__ == "__main__":
    unittest.main()
