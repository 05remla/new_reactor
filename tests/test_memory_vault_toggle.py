import subprocess
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core_engine


def test_get_tools_respects_use_memory_vault():
    cfg_enabled = {
        "use_memory_vault": True,
        "da_enabled_tools": ["read_note", "write_note", "search_vault", "write_to_scratchpad"],
    }
    cfg_disabled = {
        "use_memory_vault": False,
        "da_enabled_tools": ["read_note", "write_note", "search_vault", "write_to_scratchpad"],
    }

    tools_on = [getattr(t, "__name__", "") for t in core_engine.get_tools(cfg_enabled)]
    tools_off = [getattr(t, "__name__", "") for t in core_engine.get_tools(cfg_disabled)]

    assert "read_note" in tools_on
    assert "write_note" in tools_on
    assert "search_vault" in tools_on
    assert "write_to_scratchpad" in tools_on

    assert "read_note" not in tools_off
    assert "write_note" not in tools_off
    assert "search_vault" not in tools_off
    assert "write_to_scratchpad" in tools_off


def test_build_system_prompt_respects_use_memory_vault():
    prompt_on = core_engine.build_system_prompt(
        base_prompt="You are a test agent.",
        config={"use_memory_vault": True, "da_enabled_tools": []},
        debug_mode=True,
    )
    prompt_off = core_engine.build_system_prompt(
        base_prompt="You are a test agent.",
        config={"use_memory_vault": False, "da_enabled_tools": []},
        debug_mode=True,
    )

    assert "=== MEMORY VAULT CONTEXT ===" in prompt_on
    assert "=== MEMORY VAULT CONTEXT ===" not in prompt_off


def test_repl_help_exposes_vault_flags():
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    res = subprocess.run(
        [sys.executable, os.path.join(repo_root, "repl.py"), "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "--no-vault" in res.stdout
    assert "--vault" in res.stdout
