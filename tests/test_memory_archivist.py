import os
import sys
import tempfile
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "memory-tree"))

from memory_tree.background_archivist import ArchivistThread
from memory_tree.compiler import compile_memory


def test_archivist_thread_uses_agent_provider_key_and_url(mocker):
    mock_compile = mocker.patch("memory_tree.background_archivist.compile_memory", return_value="Updated Note.md")

    cfg = {
        "api_base": "http://other:8081/v1",
        "api_key": "global-key",
        "provider_keys": {
            "http://other:8081/v1": "other-key",
            "http://localhost:8081/v1": "local-key",
        },
    }
    mock_cfg_mgr = MagicMock()
    mock_cfg_mgr.get_agent_config.return_value = {
        "model_name": "ibm/granite-4-h-tiny",
        "provider_url": "http://localhost:8081/v1",
    }
    messages = [
        {"role": "user", "content": "My favorite color is blue."},
        {"role": "assistant", "content": "Noted!"},
    ]

    thread = ArchivistThread(messages, cfg, cfg_mgr=mock_cfg_mgr)
    finished = []
    thread.finished_compilation.connect(finished.append)
    thread.run()

    mock_compile.assert_called_once()
    _, kwargs = mock_compile.call_args
    assert kwargs["model_name"] == "ibm/granite-4-h-tiny"
    assert kwargs["api_base"] == "http://localhost:8081/v1"
    assert kwargs["api_key"] == "local-key"
    assert finished == ["Updated Note.md"]


def test_compile_memory_sets_timeout_on_chat_openai(mocker):
    mock_chat = mocker.patch("langchain_openai.ChatOpenAI")
    mock_agent = MagicMock()
    mock_agent.stream.return_value = []
    mocker.patch("memory_tree.compiler.create_react_agent", return_value=mock_agent)

    compile_memory(
        "User: hello\nAgent: hi",
        model_name="ibm/granite-4-h-tiny",
        api_base="http://localhost:8081/v1",
        api_key="sk-no-key",
    )

    _, kwargs = mock_chat.call_args
    assert kwargs["timeout"] == 180
    assert kwargs["base_url"] == "http://localhost:8081/v1"


def test_compile_memory_includes_existing_notes_in_prompt(mocker):
    mocker.patch("langchain_openai.ChatOpenAI")
    mocker.patch("memory_tree.compiler.list_notes", new=MagicMock(invoke=MagicMock(return_value="Existing notes:\n- User Preferences")))
    mock_agent = MagicMock()
    mock_agent.stream.return_value = []
    mocker.patch("memory_tree.compiler.create_react_agent", return_value=mock_agent)

    compile_memory(
        "User: remind me of my preferences\nAgent: You like Rust.",
        model_name="ibm/granite-4-h-tiny",
        api_base="http://localhost:8081/v1",
        api_key="sk-no-key",
    )

    mock_agent.stream.assert_called_once()
    payload = mock_agent.stream.call_args[0][0]
    user_prompt = payload["messages"][0][1]
    assert "Existing notes in the Memory Vault:" in user_prompt
    assert "User Preferences" in user_prompt

