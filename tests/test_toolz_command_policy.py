import json
import os
from unittest.mock import MagicMock, patch

import pytest
import toolz


def test_command_policy_path_env_override(monkeypatch, tmp_path):
    custom_policy = tmp_path / "custom_policy.json"
    monkeypatch.setenv("DEEP_AGENTS_COMMAND_POLICY", str(custom_policy))
    monkeypatch.setenv("DEEP_AGENTS_WORKING_DIR", str(tmp_path / "proj" / "agent_space"))

    assert toolz._get_command_policy_path() == os.path.realpath(str(custom_policy))


def test_command_policy_path_uses_parent_of_deep_agents_working_dir(monkeypatch, tmp_path):
    monkeypatch.delenv("DEEP_AGENTS_COMMAND_POLICY", raising=False)
    project_dir = tmp_path / "my_project"
    agent_space = project_dir / "agent_space"
    monkeypatch.setenv("DEEP_AGENTS_WORKING_DIR", str(agent_space))

    expected = os.path.realpath(str(project_dir / "command_policy.json"))
    assert toolz._get_command_policy_path() == expected


def test_command_policy_path_uses_parent_of_config_da_root_dir(monkeypatch, tmp_path):
    monkeypatch.delenv("DEEP_AGENTS_COMMAND_POLICY", raising=False)
    monkeypatch.delenv("DEEP_AGENTS_WORKING_DIR", raising=False)
    project_dir = tmp_path / "cfg_project"
    agent_space = project_dir / "agent_space"

    with patch("toolz._load_active_config", return_value={"da_root_dir": str(agent_space)}):
        expected = os.path.realpath(str(project_dir / "command_policy.json"))
        assert toolz._get_command_policy_path() == expected


def test_command_policy_path_falls_back_to_app_dir(monkeypatch):
    monkeypatch.delenv("DEEP_AGENTS_COMMAND_POLICY", raising=False)
    monkeypatch.delenv("DEEP_AGENTS_WORKING_DIR", raising=False)

    with patch("toolz._load_active_config", return_value={}):
        expected = os.path.realpath(
            os.path.join(os.path.dirname(os.path.realpath(toolz.__file__)), "command_policy.json")
        )
        assert toolz._get_command_policy_path() == expected


def test_resolve_workspace_path_virtual_mode_blocks_escape(monkeypatch, tmp_path):
    workspace = tmp_path / "agent_space"
    workspace.mkdir()
    (workspace / "sub").mkdir()
    monkeypatch.setenv("DEEP_AGENTS_WORKING_DIR", str(workspace))
    monkeypatch.setenv("DEEP_AGENTS_VIRTUAL", "1")

    assert toolz._resolve_workspace_path("sub") == os.path.realpath(str(workspace / "sub"))
    assert toolz._resolve_workspace_path("/sub") == os.path.realpath(str(workspace / "sub"))
    assert toolz._resolve_workspace_path("/workspace") == os.path.realpath(str(workspace))
    assert toolz._resolve_workspace_path("/workspace/sub") == os.path.realpath(str(workspace / "sub"))

    with pytest.raises(ValueError, match="escapes virtual workspace"):
        toolz._resolve_workspace_path("..")
    with pytest.raises(ValueError, match="escapes virtual workspace"):
        toolz._resolve_workspace_path("/workspace/../outside")
    with pytest.raises(ValueError, match="escapes virtual workspace"):
        toolz._resolve_workspace_path("~/secret")


def test_resolve_workspace_path_virtual_mode_blocks_symlink_escape(monkeypatch, tmp_path):
    workspace = tmp_path / "agent_space"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link_path = workspace / "escape_link"
    os.symlink(str(outside), str(link_path))

    monkeypatch.setenv("DEEP_AGENTS_WORKING_DIR", str(workspace))
    monkeypatch.setenv("DEEP_AGENTS_VIRTUAL", "1")

    with pytest.raises(ValueError, match="escapes virtual workspace"):
        toolz._resolve_workspace_path("escape_link")


def test_resolve_workspace_path_non_virtual_allows_absolute(monkeypatch, tmp_path):
    workspace = tmp_path / "agent_space"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    monkeypatch.setenv("DEEP_AGENTS_WORKING_DIR", str(workspace))
    monkeypatch.setenv("DEEP_AGENTS_VIRTUAL", "0")

    assert toolz._resolve_workspace_path(str(outside)) == os.path.realpath(str(outside))


def test_build_sanitized_env_strips_secrets(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    monkeypatch.setenv("GOOGLE_API_KEY", "AIza-secret")
    monkeypatch.setenv("DEEP_AGENTS_COMMAND_POLICY", "/secret/policy.json")
    monkeypatch.setenv("USER", "leo")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")

    env = toolz._build_sanitized_env()
    assert "OPENAI_API_KEY" not in env
    assert "GOOGLE_API_KEY" not in env
    assert "DEEP_AGENTS_COMMAND_POLICY" not in env
    assert "USER" not in env
    assert env["HOME"] == toolz.SANDBOX_WORKSPACE_MOUNT
    assert env["TMPDIR"] == "/tmp"
    assert env["PATH"] == "/usr/bin:/bin"


def test_build_bwrap_command_binds_workspace_and_fails_without_bwrap(tmp_path):
    workspace = str(tmp_path)
    sub = tmp_path / "sub"
    sub.mkdir()
    with patch("shutil.which", return_value="/usr/bin/bwrap"):
        cmd = toolz._build_bwrap_command(["ls", "-la"], workspace=workspace, cwd=str(sub))
    assert cmd[0] == "/usr/bin/bwrap"
    assert "--unshare-net" in cmd
    assert "--unshare-cgroup-try" in cmd
    assert "--new-session" in cmd
    assert "--cap-drop" in cmd
    assert "ALL" in cmd
    bind_idx = cmd.index("--bind")
    assert cmd[bind_idx + 1 : bind_idx + 3] == [workspace, toolz.SANDBOX_WORKSPACE_MOUNT]
    chdir_idx = cmd.index("--chdir")
    assert cmd[chdir_idx + 1] == f"{toolz.SANDBOX_WORKSPACE_MOUNT}/sub"
    assert cmd[-2:] == ["ls", "-la"]

    with patch("shutil.which", return_value="/usr/bin/bwrap"):
        cmd_net = toolz._build_bwrap_command(["ls"], workspace=workspace, cwd=workspace, allow_network=True)
    assert "--unshare-net" not in cmd_net

    with patch("shutil.which", return_value=None):
        with pytest.raises(FileNotFoundError, match="bwrap"):
            toolz._build_bwrap_command(["ls"], workspace=workspace, cwd=workspace)


def test_run_command_uses_bwrap_in_virtual_mode(monkeypatch, tmp_path):
    workspace = tmp_path / "agent_space"
    workspace.mkdir()
    (workspace / "sub").mkdir()
    policy_path = tmp_path / "command_policy.json"
    policy_path.write_text(json.dumps({"mode": "whitelist", "whitelist": ["ls", "pwd"]}), encoding="utf-8")

    monkeypatch.setenv("DEEP_AGENTS_WORKING_DIR", str(workspace))
    monkeypatch.setenv("DEEP_AGENTS_COMMAND_POLICY", str(policy_path))
    monkeypatch.setenv("DEEP_AGENTS_VIRTUAL", "1")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")

    mock_proc = MagicMock(
        returncode=0,
        stdout=f"{toolz.SANDBOX_WORKSPACE_MOUNT}\n",
        stderr=f"note: {toolz.SANDBOX_WORKSPACE_MOUNT}/sub\n",
    )
    with patch("shutil.which", return_value="/usr/bin/bwrap"), patch("subprocess.run", return_value=mock_proc) as mock_run:
        res = toolz.run_command("pwd")

    assert toolz.SANDBOX_WORKSPACE_MOUNT == "/workspace"
    assert "Exit Code: 0" in res
    assert "CWD: /workspace\n" in res
    assert "STDOUT:\n/workspace\n" in res
    assert "STDERR:\nnote: /workspace/sub\n" in res
    assert str(workspace) not in res
    called_cmd = mock_run.call_args.args[0]
    assert called_cmd[0] == "/usr/bin/bwrap"
    assert called_cmd[-1:] == ["pwd"]
    called_env = mock_run.call_args.kwargs["env"]
    assert "OPENAI_API_KEY" not in called_env
    assert called_env["HOME"] == toolz.SANDBOX_WORKSPACE_MOUNT

    with patch("shutil.which", return_value="/usr/bin/bwrap"), patch("subprocess.run", return_value=mock_proc):
        res_sub = toolz.run_command("pwd", working_dir="/workspace/sub")
    assert "CWD: /workspace/sub\n" in res_sub

    with patch("shutil.which", return_value="/usr/bin/bwrap"), patch("subprocess.run", return_value=mock_proc):
        res_sub_alias = toolz.run_command("pwd", working_dir="/sub")
    assert "CWD: /workspace/sub\n" in res_sub_alias


def test_run_command_blocks_working_dir_escape_in_virtual_mode(monkeypatch, tmp_path):
    workspace = tmp_path / "agent_space"
    workspace.mkdir()
    policy_path = tmp_path / "command_policy.json"
    policy_path.write_text(json.dumps({"mode": "whitelist", "whitelist": ["ls"]}), encoding="utf-8")

    monkeypatch.setenv("DEEP_AGENTS_WORKING_DIR", str(workspace))
    monkeypatch.setenv("DEEP_AGENTS_COMMAND_POLICY", str(policy_path))
    monkeypatch.setenv("DEEP_AGENTS_VIRTUAL", "1")

    res = toolz.run_command("ls", working_dir="..")
    assert "escapes virtual workspace" in res


def test_bwrap_command_does_not_mount_proc(tmp_path):
    workspace = str(tmp_path)
    with patch("shutil.which", return_value="/usr/bin/bwrap"):
        cmd = toolz._build_bwrap_command(["ls"], workspace=workspace, cwd=workspace)
    assert "--proc" not in cmd
    assert "/proc" not in cmd


def test_run_command_blocks_proc_and_host_path_args_in_virtual_mode(monkeypatch, tmp_path):
    workspace = tmp_path / "agent_space"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("topsecret", encoding="utf-8")
    os.symlink(str(outside), str(workspace / "escape_link"))

    policy_path = tmp_path / "command_policy.json"
    policy_path.write_text(
        json.dumps({"mode": "whitelist", "whitelist": ["ls", "cat", "git log"]}),
        encoding="utf-8",
    )

    monkeypatch.setenv("DEEP_AGENTS_WORKING_DIR", str(workspace))
    monkeypatch.setenv("DEEP_AGENTS_COMMAND_POLICY", str(policy_path))
    monkeypatch.setenv("DEEP_AGENTS_VIRTUAL", "1")

    for blocked_cmd in (
        "cat ../../config.json",
        "ls /../etc",
        "ls /workspace/../etc",
        "ls -I../secret",
        "ls -f~/foo",
        "ls ~/secret",
        "cat escape_link/secret.txt",
        "cat /escape_link/secret.txt",
        "cat /workspace/escape_link/secret.txt",
    ):
        res = toolz.run_command(blocked_cmd)
        assert res.startswith("Blocked:"), f"Expected '{blocked_cmd}' to be blocked, got: {res}"

    mock_proc = MagicMock(returncode=0, stdout="ok\n", stderr="")
    with patch("shutil.which", return_value="/usr/bin/bwrap"), patch("subprocess.run", return_value=mock_proc) as mock_run:
        assert "Exit Code: 0" in toolz.run_command("ls /")
        assert mock_run.call_args.args[0][-2:] == ["ls", "/workspace"]

        assert "Exit Code: 0" in toolz.run_command("ls /workspace")
        assert mock_run.call_args.args[0][-2:] == ["ls", "/workspace"]

        assert "Exit Code: 0" in toolz.run_command("cat /workspace/TODO.md")
        assert mock_run.call_args.args[0][-2:] == ["cat", "/workspace/TODO.md"]

        assert "Exit Code: 0" in toolz.run_command("ls /proc")
        assert mock_run.call_args.args[0][-2:] == ["ls", "/workspace/proc"]

        assert "Exit Code: 0" in toolz.run_command("cat --file=/TODO.md")
        assert mock_run.call_args.args[0][-2:] == ["cat", "--file=/workspace/TODO.md"]

        assert "Exit Code: 0" in toolz.run_command("cat -f/etc/passwd")
        assert mock_run.call_args.args[0][-2:] == ["cat", "-f/workspace/etc/passwd"]

        assert "Exit Code: 0" in toolz.run_command('git log --grep="foo/bar"')
        assert mock_run.call_args.args[0][-1] == "--grep=foo/bar"


def test_da_patch_filesystem_backend_workspace_root_and_aliases(tmp_path):
    import da_patch
    from deepagents.backends.filesystem import FilesystemBackend

    da_patch.apply_deepagents_patches()
    # Idempotency check
    da_patch.apply_deepagents_patches()

    workspace = tmp_path / "agent_space"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret", encoding="utf-8")
    os.symlink(str(outside), str(workspace / "escape_link"))

    backend = FilesystemBackend(root_dir=str(workspace), virtual_mode=True)

    # Write via canonical /workspace path
    wres = backend.write("/workspace/hello.py", "x = 1\n")
    assert wres.error is None
    assert (workspace / "hello.py").read_text(encoding="utf-8") == "x = 1\n"

    # Read via both /workspace/... and legacy /... alias
    assert "x = 1" in backend.read("/workspace/hello.py")
    assert "x = 1" in backend.read("/hello.py")

    # Edit via /workspace/...
    eres = backend.edit("/workspace/hello.py", "x = 1", "x = 2")
    assert eres.error is None
    assert "x = 2" in backend.read("/workspace/hello.py")

    # ls_info, glob_info, grep_raw all return canonical /workspace/... paths
    ls_paths = [item["path"] for item in backend.ls_info("/workspace")]
    assert "/workspace/hello.py" in ls_paths
    assert [item["path"] for item in backend.ls_info("/")] == ls_paths

    glob_paths = [item["path"] for item in backend.glob_info("*.py", path="/")]
    assert glob_paths == ["/workspace/hello.py"]
    assert [item["path"] for item in backend.glob_info("*.py", path="/workspace")] == ["/workspace/hello.py"]

    grep_matches = backend.grep_raw("x = 2", path="/workspace")
    assert isinstance(grep_matches, list)
    assert any(m["path"] == "/workspace/hello.py" for m in grep_matches)

    # Nested workspace/ directory inside workspace stays unambiguous
    w_nested = backend.write("/workspace/workspace/nested.txt", "nested\n")
    assert w_nested.error is None
    assert (workspace / "workspace" / "nested.txt").exists()
    assert any(m["path"] == "/workspace/workspace/nested.txt" for m in backend.glob_info("*.txt", path="/workspace"))

    # Traversal and symlink escapes are blocked
    with pytest.raises(ValueError):
        backend.read("/workspace/../outside/secret.txt")
    with pytest.raises(ValueError):
        backend.read("~/secret.txt")
    with pytest.raises(ValueError):
        backend.read("/workspace/escape_link/secret.txt")
