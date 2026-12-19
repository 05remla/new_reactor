"""Unit tests for plugins/ralph_plugin.py."""

import os
import sys
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from plugins import ralph_plugin


class _FakeApp:
    def __init__(self, workspace_dir):
        self.config = {"da_root_dir": workspace_dir}
        self.hooks = {}
        self.generation_thread = None
        self.history = ["old_msg_1", "old_msg_2"]
        self.session_file = None
        self.prompt = None
        self.chats = []

    def register_hook(self, event, cb, priority=50):
        self.hooks.setdefault(event, []).append((priority, cb))
        self.hooks[event].sort(key=lambda x: x[0])

    def unregister_hook(self, event, cb):
        self.hooks[event] = [(p, f) for p, f in self.hooks.get(event, []) if f != cb]

    def execute_string_hook(self, event, initial, **kwargs):
        val = initial
        for _, cb in self.hooks.get(event, []):
            val = cb(val, **kwargs)
        return val

    def write_to_chat(self, text, is_new_message=False):
        self.chats.append(text)

    def save_session(self):
        pass


def test_has_unchecked_todos(tmp_path):
    todo = tmp_path / "TODO.md"
    assert ralph_plugin._has_unchecked_todos(str(todo)) == (False, 0)

    todo.write_text("- [x] First task\n- [ ] Second task\n  - [ ] Subtask\n", encoding="utf-8")
    assert ralph_plugin._has_unchecked_todos(str(todo)) == (True, 2)

    todo.write_text("- [x] First task\n- [x] Second task\n", encoding="utf-8")
    assert ralph_plugin._has_unchecked_todos(str(todo)) == (True, 0)


def test_is_done_sentinel():
    assert ralph_plugin._is_done_sentinel("All finished <DONE>") is True
    assert ralph_plugin._is_done_sentinel("task_complete") is True
    assert ralph_plugin._is_done_sentinel("Still working on step 1") is False


def test_ensure_state_files_creates_todo_and_progress_and_preserves_existing(tmp_path):
    app = _FakeApp(str(tmp_path))
    statuses = []

    fake_resp = MagicMock()
    fake_resp.content = "<think>planning</think>\n# TODO\n- [ ] Build parser\n- [ ] Add unit tests"
    fake_llm = MagicMock()
    fake_llm.invoke.return_value = fake_resp

    with patch("core_engine.setup_llm", return_value=fake_llm):
        todo_created, prog_created = ralph_plugin._ensure_state_files(
            app,
            user_message="Build a parser and add unit tests",
            config={"da_root_dir": str(tmp_path)},
            status_update=lambda html, is_new=False: statuses.append(html),
        )

    assert todo_created is True
    assert prog_created is True

    todo_file = tmp_path / "TODO.md"
    prog_file = tmp_path / "progress.txt"
    assert todo_file.is_file()
    assert prog_file.is_file()
    todo_text = todo_file.read_text(encoding="utf-8")
    assert "- [ ] Build parser" in todo_text
    assert "<think>" not in todo_text
    assert "Ralph Loop Progress Log" in prog_file.read_text(encoding="utf-8")

    # Second call should NOT overwrite existing files
    todo_file.write_text("- [x] Custom existing task\n", encoding="utf-8")
    prog_file.write_text("existing progress\n", encoding="utf-8")
    todo_created2, prog_created2 = ralph_plugin._ensure_state_files(
        app, user_message="Different prompt", config={"da_root_dir": str(tmp_path)}
    )
    assert todo_created2 is False
    assert prog_created2 is False
    assert todo_file.read_text(encoding="utf-8") == "- [x] Custom existing task\n"
    assert prog_file.read_text(encoding="utf-8") == "existing progress\n"


def test_ensure_state_files_fallback_when_llm_unavailable(tmp_path):
    app = _FakeApp(str(tmp_path))
    with patch("core_engine.setup_llm", side_effect=RuntimeError("offline")):
        todo_created, prog_created = ralph_plugin._ensure_state_files(
            app,
            user_message="1. Create schema\n2. Write tests",
            config={"da_root_dir": str(tmp_path)},
        )

    assert todo_created is True
    assert prog_created is True
    todo_text = (tmp_path / "TODO.md").read_text(encoding="utf-8")
    assert "- [ ] Create schema" in todo_text
    assert "- [ ] Write tests" in todo_text


def test_outer_loop_halts_when_no_unchecked_todos(tmp_path):
    (tmp_path / "TODO.md").write_text("- [x] Only task\n", encoding="utf-8")
    app = _FakeApp(str(tmp_path))

    decision = ralph_plugin._evaluate_outer_loop(app, "Done with task.", iteration=1)
    assert decision["action"] == "halt"
    assert decision["reason"] == "todo_complete"


def test_outer_loop_continues_with_unchecked_todos_and_verify_hook(tmp_path):
    (tmp_path / "TODO.md").write_text("- [x] Done\n- [ ] Next task\n", encoding="utf-8")
    app = _FakeApp(str(tmp_path))

    decision = ralph_plugin._evaluate_outer_loop(app, "Finished step 1", iteration=1)
    assert decision["action"] == "continue"
    assert decision["unchecked_count"] == 1
    assert decision["verify_feedback"] == ""

    (tmp_path / "TODO.md").write_text("- [x] Done\n", encoding="utf-8")
    ralph_plugin.register_verification_hook(app, lambda cur, **kw: "FAIL: pytest failed")
    decision_fail = ralph_plugin._evaluate_outer_loop(app, "Marked done", iteration=2)
    assert decision_fail["action"] == "continue"
    assert decision_fail["reason"] == "verify_failed"
    assert "pytest failed" in decision_fail["verify_feedback"]


def test_cli_plugin_clears_context_and_sets_atomic_prompt(tmp_path):
    (tmp_path / "TODO.md").write_text("- [ ] Atomic task 1\n- [ ] Atomic task 2\n", encoding="utf-8")
    app = _FakeApp(str(tmp_path))
    app.session_file = str(tmp_path / "sess.json")

    ralph_plugin.enable_cli_plugin(app)

    sys_prompt = app.execute_string_hook("on_pre_generation_prompt", "Base prompt", user_message="Do tasks")
    assert "`/TODO.md`" in sys_prompt
    assert "`/progress.txt`" in sys_prompt
    assert str(tmp_path) not in sys_prompt
    assert "--------RALPH STATE FILE INFO------------" in sys_prompt
    assert "```/TODO.md\n- [ ] Atomic task 1\n- [ ] Atomic task 2\n```" in sys_prompt
    assert "```/progress.txt\n# Ralph Loop Progress Log" in sys_prompt
    assert "single highest-priority unchecked item" in sys_prompt
    assert (tmp_path / "progress.txt").is_file()

    # Simulate iteration 1 updating TODO.md and progress.txt on disk
    (tmp_path / "TODO.md").write_text("- [x] Atomic task 1\n- [ ] Atomic task 2\n", encoding="utf-8")
    (tmp_path / "progress.txt").write_text("# Ralph Loop Progress Log\nCompleted task 1\n", encoding="utf-8")

    sys_prompt_iter2 = app.execute_string_hook("on_pre_generation_prompt", "Base prompt", user_message="Iter 2")
    assert "```/TODO.md\n- [x] Atomic task 1\n- [ ] Atomic task 2\n```" in sys_prompt_iter2
    assert "Completed task 1" in sys_prompt_iter2

    for _, cb in app.hooks["on_generation_finished"]:
        cb("Completed task 1")

    assert app.history == []
    assert app.session_file != str(tmp_path / "sess.json")
    assert "`/TODO.md`" in app.prompt
    assert "`/progress.txt`" in app.prompt
    assert str(tmp_path) not in app.prompt
    assert "<DONE>" in app.prompt


def test_programmatic_state_update_yes_marks_todo_and_appends_progress(tmp_path):
    todo = tmp_path / "TODO.md"
    prog = tmp_path / "progress.txt"
    todo.write_text("# TODO\n- [ ] Task A\n- [ ] Task B\n", encoding="utf-8")
    prog.write_text("# Ralph Loop Progress Log\n", encoding="utf-8")

    resp_yes = MagicMock(content="YES")
    resp_entry = MagicMock(content="Implemented Task A successfully.")
    resp_clear = MagicMock(content="CLEAR")
    fake_llm = MagicMock()
    fake_llm.invoke.side_effect = [resp_yes, resp_entry, resp_clear]

    with patch("core_engine.setup_llm", return_value=fake_llm):
        res = ralph_plugin._handle_programmatic_state_update(
            str(todo), str(prog), "I finished Task A.", config={"da_root_dir": str(tmp_path)}
        )

    assert res["checked"] is True
    assert res["completed"] is True
    assert res["task"] == "Task A"
    assert res["keep_context"] is False
    assert "Implemented Task A successfully." in res["progress_entry"]

    # Check the prompts sent to the AI
    assert fake_llm.invoke.call_count == 3
    first_prompt = fake_llm.invoke.call_args_list[0].args[0][1].content
    second_prompt = fake_llm.invoke.call_args_list[1].args[0][1].content
    third_prompt = fake_llm.invoke.call_args_list[2].args[0][1].content
    assert "have you completed the task?" in first_prompt
    assert "what progress.txt entry do you want to make?" in second_prompt
    assert "Do you need your current context to complete your next task?" in third_prompt

    # Verify TODO.md and progress.txt were programmatically updated
    todo_text = todo.read_text(encoding="utf-8")
    assert "- [x] Task A" in todo_text
    assert "- [ ] Task B" in todo_text
    assert "Implemented Task A successfully." in prog.read_text(encoding="utf-8")


def test_programmatic_state_update_no_leaves_files_unchanged(tmp_path):
    todo = tmp_path / "TODO.md"
    prog = tmp_path / "progress.txt"
    todo.write_text("# TODO\n- [ ] Task A\n", encoding="utf-8")
    prog.write_text("# Ralph Loop Progress Log\n", encoding="utf-8")

    fake_llm = MagicMock()
    fake_llm.invoke.side_effect = [MagicMock(content="NO"), MagicMock(content="CLEAR")]

    with patch("core_engine.setup_llm", return_value=fake_llm):
        res = ralph_plugin._handle_programmatic_state_update(
            str(todo), str(prog), "Still working on Task A.", config={"da_root_dir": str(tmp_path)}
        )

    assert res["checked"] is True
    assert res["completed"] is False
    assert res["keep_context"] is False
    assert fake_llm.invoke.call_count == 2
    assert "- [ ] Task A" in todo.read_text(encoding="utf-8")
    assert prog.read_text(encoding="utf-8") == "# Ralph Loop Progress Log\n"


def test_decide_keep_context_respects_keep_clear_and_consecutive_cap():
    fake_llm = MagicMock()
    fake_llm.invoke.return_value = MagicMock(content="KEEP")

    with patch("core_engine.setup_llm", return_value=fake_llm):
        keep, reason = ralph_plugin._decide_keep_context(
            "Write summary to exploration_report.json",
            "Read /network_optimizer directory tree",
            consecutive_keeps=0,
            config={"ralph_max_consecutive_keeps": 1},
        )
        assert keep is True
        assert reason == "llm_keep"
        assert fake_llm.invoke.call_count == 1

        # Hard cap reached -> forces CLEAR without calling LLM again
        keep2, reason2 = ralph_plugin._decide_keep_context(
            "Another task",
            "Output",
            consecutive_keeps=1,
            config={"ralph_max_consecutive_keeps": 1},
        )
        assert keep2 is False
        assert reason2 == "max_keeps_reached"
        assert fake_llm.invoke.call_count == 1


def test_gui_iteration_preserves_chat_display_and_rotates_thread_id(tmp_path, qtbot):
    from PyQt5.QtWidgets import QHBoxLayout, QPlainTextEdit, QWidget

    (tmp_path / "TODO.md").write_text("- [ ] Task 1\n- [ ] Task 2\n", encoding="utf-8")
    (tmp_path / "progress.txt").write_text("# Progress\n", encoding="utf-8")

    root = QWidget()
    layout = QHBoxLayout(root)
    qtbot.addWidget(root)

    class _FakeUI:
        def __init__(self):
            self.centralwidget = root
            self.horizontalLayout_2 = layout
            self.input_box = QPlainTextEdit()

    class _FakeMainWindow(_FakeApp):
        def __init__(self, ws):
            super().__init__(ws)
            self.ui = _FakeUI()
            self.messages = [{"role": "user", "content": "old"}, {"role": "assistant", "content": "old"}]
            self.session_file = str(tmp_path / "main_session.json")
            self.clear_chat_called = False
            self.context_len_updated = False
            self.sent_session_files = []
            self.sent_messages_at_send = []

        def clear_chat(self, New=False):
            self.clear_chat_called = True

        def _update_context_len(self):
            self.context_len_updated = True

        def send_message(self):
            self.sent_session_files.append(self.session_file)
            self.sent_messages_at_send.append(list(self.messages))

    mw = _FakeMainWindow(str(tmp_path))
    ralph_plugin.enable_plugin(mw)
    mw.ui.ralph_checkbox.setChecked(True)

    scheduled = []
    fake_update = {"checked": True, "completed": False, "task": "Task 1", "progress_entry": ""}
    with patch("plugins.ralph_plugin._handle_programmatic_state_update", return_value=fake_update), \
         patch("PyQt5.QtCore.QTimer.singleShot", side_effect=lambda ms, fn: scheduled.append(fn)):
        for _, cb in mw.hooks["on_generation_finished"]:
            cb("Finished Task 1")
        qtbot.waitUntil(lambda: len(scheduled) == 1, timeout=3000)

    assert len(scheduled) == 1
    scheduled[0]()

    # Display must NOT be wiped via clear_chat
    assert mw.clear_chat_called is False
    # LLM messages must be cleared and context counter updated
    assert mw.sent_messages_at_send == [[]]
    assert mw.context_len_updated is True
    # Session file rotated during send_message for a fresh LangGraph thread_id, then restored
    assert len(mw.sent_session_files) == 1
    assert mw.sent_session_files[0] != str(tmp_path / "main_session.json")
    assert mw.sent_session_files[0].startswith("ralph_iter_2_")
    assert mw.session_file == str(tmp_path / "main_session.json")


def test_gui_config_toolbox_page_and_decision_agent_selector(tmp_path, qtbot):
    from PyQt5.QtWidgets import QHBoxLayout, QPlainTextEdit, QToolBox, QWidget

    root = QWidget()
    layout = QHBoxLayout(root)
    toolbox = QToolBox(root)
    qtbot.addWidget(root)

    class _FakeConfigManager:
        def list_agents(self):
            return ["Tron", "JudgeFast"]

        def get_agent_config(self, name):
            return {"name": name, "model_name": f"{name.lower()}-model"}

    class _FakeUI:
        def __init__(self):
            self.centralwidget = root
            self.horizontalLayout_2 = layout
            self.toolBoxPlugins = toolbox
            self.input_box = QPlainTextEdit()

    class _FakeMainWindow(_FakeApp):
        def __init__(self, ws):
            super().__init__(ws)
            self.ui = _FakeUI()
            self.config_manager = _FakeConfigManager()
            self.saved_count = 0

        def _save_config(self):
            self.saved_count += 1

    mw = _FakeMainWindow(str(tmp_path))
    ralph_plugin.enable_plugin(mw)

    assert toolbox.count() == 1
    assert toolbox.itemText(0) == "Ralph Loop"
    assert hasattr(mw, "_ralph_decision_agent_combo")

    # Select custom decision agent and verify persistence + resolution
    mw._ralph_decision_agent_combo.setCurrentText("JudgeFast")
    assert mw.config["ralph_decision_agent"] == "JudgeFast"
    assert mw.saved_count >= 1

    resolved = ralph_plugin._resolve_decision_agent_cfg(mw, fallback_agent_cfg={"name": "Tron"})
    assert resolved == {"name": "JudgeFast", "model_name": "judgefast-model"}

    # Clean disable removes the toolbox page and refs
    ralph_plugin.disable_plugin(mw)
    assert toolbox.count() == 0
    assert not hasattr(mw, "_ralph_page")
    assert not hasattr(mw, "_ralph_decision_agent_combo")
