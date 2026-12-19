import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins"))

import auto_deep_agent_plugin as plugin


def test_auto_deep_agent_quick_checkbox_persists_and_controls_hook(qtbot):
    from PyQt5.QtWidgets import QWidget, QHBoxLayout, QTabWidget

    central = QWidget()
    layout = QHBoxLayout(central)
    config_mgr = MagicMock()
    config_mgr.list_agents.return_value = ["default"]

    gui_app = SimpleNamespace(
        ui=SimpleNamespace(
            centralwidget=central,
            horizontalLayout_2=layout,
            tabs=QTabWidget(),
        ),
        config={"auto_deep_agent_enabled": False},
        config_manager=config_mgr,
        write_to_chat=MagicMock(),
        _save_config=MagicMock(),
        register_hook=MagicMock(),
        unregister_hook=MagicMock(),
    )

    plugin.enable_plugin(gui_app)
    assert hasattr(gui_app.ui, "auto_deep_agent_checkbox")
    assert gui_app.ui.auto_deep_agent_checkbox.isChecked() is False

    # When unchecked, the hook short-circuits and returns `current` without calling the LLM
    fake_llm = MagicMock()
    res = gui_app._auto_deep_agent_hook("UNDECIDED", user_message="hi", llm=fake_llm)
    assert res == "UNDECIDED"
    fake_llm.invoke.assert_not_called()

    # Toggling ON persists to config and calls _save_config
    gui_app.ui.auto_deep_agent_checkbox.setChecked(True)
    assert gui_app.config["auto_deep_agent_enabled"] is True
    gui_app._save_config.assert_called()

    # When checked, the hook invokes the classifier LLM
    fake_llm.invoke.return_value = SimpleNamespace(content="YES")
    res = gui_app._auto_deep_agent_hook("UNDECIDED", user_message="search files", llm=fake_llm)
    assert res == "YES"
    fake_llm.invoke.assert_called_once()

    # Disabling the plugin removes the checkbox without clobbering the saved preference
    plugin.disable_plugin(gui_app)
    assert gui_app.config["auto_deep_agent_enabled"] is True
    assert not hasattr(gui_app.ui, "auto_deep_agent_checkbox")
