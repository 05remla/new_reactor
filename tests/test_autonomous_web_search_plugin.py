import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins"))

import toolz
import autonomous_web_search_plugin as plugin


def _restore_toolz():
    if hasattr(toolz, "_original_interactive_web_search"):
        toolz.interactive_web_search = toolz._original_interactive_web_search
        del toolz._original_interactive_web_search
    for attr in ("_auto_web_app_ref", "_auto_web_is_gui"):
        if hasattr(toolz, attr):
            delattr(toolz, attr)


def test_enable_cli_plugin_patches_interactive_web_search():
    _restore_toolz()
    original_fn = toolz.interactive_web_search
    repl_app = SimpleNamespace(
        config={"auto_web_search_agent": "reactor_worker"},
        config_manager=MagicMock(),
        write_to_chat=MagicMock(),
    )

    try:
        plugin.enable_cli_plugin(repl_app)
        assert repl_app._auto_web_search_installed is True
        assert toolz.interactive_web_search is not original_fn
        assert toolz.interactive_web_search.__name__ == "interactive_web_search"
        repl_app.write_to_chat.assert_called_once()
    finally:
        _restore_toolz()


def test_cli_mode_evaluates_and_scrapes_selected_indices():
    _restore_toolz()
    fake_worker_cfg = {"model_name": "test-worker"}
    config_mgr = MagicMock()
    config_mgr.get_agent_config.return_value = fake_worker_cfg

    repl_app = SimpleNamespace(
        config={},
        config_manager=config_mgr,
        write_to_chat=MagicMock(),
    )

    fake_results = [
        {"title": "Result 0", "href": "https://example.com/0", "body": "Snippet 0"},
        {"title": "Result 1", "href": "https://example.com/1", "body": "Snippet 1"},
    ]
    fake_llm = MagicMock()
    fake_llm.invoke.return_value = SimpleNamespace(content="Pick index 1.\n[1]")

    try:
        plugin.enable_cli_plugin(repl_app)

        with patch("ddgs.DDGS") as mock_ddgs, \
             patch("core_engine.setup_llm", return_value=fake_llm) as mock_setup_llm, \
             patch.object(toolz, "scrape_indexed_urls", return_value="SCRAPED_CONTENT") as mock_scrape:
            mock_ddgs.return_value.text.return_value = fake_results

            out = toolz.interactive_web_search("python testing", page=1, max_results=5)

            assert out == "SCRAPED_CONTENT"
            config_mgr.get_agent_config.assert_called_with("reactor_worker")
            mock_setup_llm.assert_called_once()
            fake_llm.invoke.assert_called_once()
            mock_scrape.assert_called_once_with([1])
            assert toolz.LAST_SEARCH_RESULTS == ["https://example.com/0", "https://example.com/1"]
    finally:
        _restore_toolz()


def test_cli_mode_retries_next_page_on_empty_indices():
    _restore_toolz()
    config_mgr = MagicMock()
    config_mgr.get_agent_config.return_value = {"model_name": "test-worker"}

    repl_app = SimpleNamespace(
        config={},
        config_manager=config_mgr,
        write_to_chat=MagicMock(),
    )

    fake_results = [
        {"title": "Result 0", "href": "https://example.com/0", "body": "Snippet 0"},
    ]
    fake_llm = MagicMock()
    fake_llm.invoke.side_effect = [
        SimpleNamespace(content="Nothing relevant.\n[]"),
        SimpleNamespace(content="Found it.\n[0]"),
    ]

    try:
        plugin.enable_cli_plugin(repl_app)

        with patch("ddgs.DDGS") as mock_ddgs, \
             patch("core_engine.setup_llm", return_value=fake_llm), \
             patch.object(toolz, "scrape_indexed_urls", return_value="PAGE_2_SCRAPE") as mock_scrape:
            mock_ddgs.return_value.text.return_value = fake_results

            out = toolz.interactive_web_search("rare query", page=1, max_results=5)

            assert out == "PAGE_2_SCRAPE"
            assert mock_ddgs.return_value.text.call_count == 2
            assert mock_ddgs.return_value.text.call_args_list[0].kwargs["page"] == 1
            assert mock_ddgs.return_value.text.call_args_list[1].kwargs["page"] == 2
            mock_scrape.assert_called_once_with([0])
    finally:
        _restore_toolz()


def test_gui_mode_unchecked_falls_back_to_original():
    _restore_toolz()
    real_original = toolz.interactive_web_search
    sentinel = MagicMock(return_value="ORIGINAL_SNIPPETS")
    toolz.interactive_web_search = sentinel

    gui_app = SimpleNamespace(
        ui=SimpleNamespace(auto_web_checkbox=SimpleNamespace(isChecked=lambda: False)),
        config={},
        config_manager=MagicMock(),
    )

    try:
        plugin._install_auto_web_search_hook(gui_app, is_gui=True)
        out = toolz.interactive_web_search("hello", page=2, max_results=7)
        assert out == "ORIGINAL_SNIPPETS"
        sentinel.assert_called_once_with("hello", 2, 7)
    finally:
        _restore_toolz()
        toolz.interactive_web_search = real_original


def test_gui_auto_web_checkbox_persists_state(qtbot):
    from PyQt5.QtWidgets import QWidget, QHBoxLayout
    _restore_toolz()

    central = QWidget()
    layout = QHBoxLayout(central)
    config_mgr = MagicMock()
    config_mgr.list_agents.return_value = ["reactor_worker"]
    chat_display = SimpleNamespace(page=lambda: MagicMock())
    tabs = MagicMock()

    gui_app = SimpleNamespace(
        ui=SimpleNamespace(
            centralwidget=central,
            horizontalLayout_2=layout,
            chat_display=chat_display,
            tabs=tabs,
        ),
        config={"auto_web_search_enabled": True},
        config_manager=config_mgr,
        write_to_chat=MagicMock(),
        _save_config=MagicMock(),
    )

    try:
        plugin.enable_plugin(gui_app)
        assert gui_app.ui.auto_web_checkbox.isChecked() is True

        gui_app.ui.auto_web_checkbox.setChecked(False)
        assert gui_app.config["auto_web_search_enabled"] is False
        gui_app._save_config.assert_called()

        gui_app.ui.auto_web_checkbox.setChecked(True)
        assert gui_app.config["auto_web_search_enabled"] is True

        # Disabling the plugin must not overwrite the saved preference
        plugin.disable_plugin(gui_app)
        assert gui_app.config["auto_web_search_enabled"] is True
        assert not hasattr(gui_app.ui, "auto_web_checkbox")
    finally:
        _restore_toolz()
