import pytest
from langchain_openai import ChatOpenAI
from core_engine import setup_deep_agent


def _get_agent_tool_names(agent):
    tools_node = agent.nodes.get("tools")
    assert tools_node is not None, "Expected 'tools' node in compiled deep agent graph"
    bound = getattr(tools_node, "bound", None) or getattr(tools_node, "afunc", None) or tools_node
    tools_by_name = getattr(bound, "tools_by_name", None)
    if tools_by_name is None and hasattr(tools_node, "runnable"):
        tools_by_name = getattr(tools_node.runnable, "tools_by_name", {})
    assert tools_by_name is not None, f"Could not inspect tools_by_name on {tools_node}"
    return set(tools_by_name.keys())


def _make_dummy_llm():
    return ChatOpenAI(model="gpt-4o-mini", api_key="test-key", base_url="http://localhost:9999/v1")


def test_task_tool_excluded_when_disabled(tmp_path):
    llm = _make_dummy_llm()
    config = {
        "da_backend": "FilesystemBackend",
        "da_root_dir": str(tmp_path / "workspace"),
    }
    agent_cfg = {
        "deepagents": {
            "use_project_deepagents": True,
            "excluded_tools": ["task"],
            "enabled_subagents": [],
        }
    }
    agent = setup_deep_agent(llm, [], "Test prompt", config, agent_cfg=agent_cfg, app_dir=str(tmp_path))
    tool_names = _get_agent_tool_names(agent)
    assert "task" not in tool_names


def test_task_tool_present_when_not_excluded(tmp_path):
    llm = _make_dummy_llm()
    config = {
        "da_backend": "FilesystemBackend",
        "da_root_dir": str(tmp_path / "workspace"),
    }
    agent_cfg = {
        "deepagents": {
            "use_project_deepagents": True,
            "excluded_tools": [],
            "enabled_subagents": [],
        }
    }
    agent = setup_deep_agent(llm, [], "Test prompt", config, agent_cfg=agent_cfg, app_dir=str(tmp_path))
    tool_names = _get_agent_tool_names(agent)
    assert "task" in tool_names


def test_other_builtin_tools_excluded(tmp_path):
    llm = _make_dummy_llm()
    config = {
        "da_backend": "FilesystemBackend",
        "da_root_dir": str(tmp_path / "workspace"),
    }
    agent_cfg = {
        "deepagents": {
            "use_project_deepagents": True,
            "excluded_tools": ["task", "write_todos", "ls", "execute"],
            "enabled_subagents": [],
        }
    }
    agent = setup_deep_agent(llm, [], "Test prompt", config, agent_cfg=agent_cfg, app_dir=str(tmp_path))
    tool_names = _get_agent_tool_names(agent)
    assert "task" not in tool_names
    assert "write_todos" not in tool_names
    assert "ls" not in tool_names
    assert "execute" not in tool_names
    assert "read_file" in tool_names


def test_disable_general_purpose_with_no_subagents_does_not_crash(tmp_path):
    llm = _make_dummy_llm()
    config = {
        "da_backend": "FilesystemBackend",
        "da_root_dir": str(tmp_path / "workspace"),
    }
    agent_cfg = {
        "deepagents": {
            "use_project_deepagents": True,
            "disable_general_purpose": True,
            "excluded_tools": [],
            "enabled_subagents": [],
        }
    }
    agent = setup_deep_agent(llm, [], "Test prompt", config, agent_cfg=agent_cfg, app_dir=str(tmp_path))
    tool_names = _get_agent_tool_names(agent)
    assert "task" not in tool_names
