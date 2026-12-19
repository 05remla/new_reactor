"""
ralph_plugin.py

Autonomous 'Ralph Loop' plugin for Foundry Qt and Foundry CLI.
Each iteration starts with a fresh/clean LLM context window (while keeping
the GUI chat display intact), initializes TODO.md and progress.txt from the
user's instructions if missing, enforces atomic single-task progress, supports
an extensible `ralph_verify_step` hook, and performs an outer-loop check for
remaining `- [ ]` items or `<DONE>` / `TASK_COMPLETE` sentinels.
"""

from datetime import datetime
import os
import re
import sys
import uuid

# Optional metadata for plugin manager UI
PLUGIN_META = {
    "name": "Ralph Loop",
    "version": "2.2",
    "description": "Fresh-context autonomous loop driven by TODO.md, progress.txt, configurable judge agent, and verification hooks.",
    "author": "ITReactor",
}

CURRENT_AGENT = "(Current chat agent)"

_UNCHECKED_TODO_RE = re.compile(r"^\s*[-*]\s*\[\s\]", re.MULTILINE)
_DONE_SENTINEL_RE = re.compile(r"<\s*DONE\s*>|TASK_COMPLETE", re.IGNORECASE)
_THINK_TAG_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_BULLET_PREFIX_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s*(?:\[\s*[xX ]?\s*\]\s*)?")


def _get_workspace_dir(app):
    """Resolve the active agent workspace directory."""
    env_dir = os.environ.get("DEEP_AGENTS_WORKING_DIR")
    if env_dir and os.path.isdir(env_dir):
        return env_dir

    cfg = getattr(app, "config", {}) or {}
    da_root = cfg.get("da_root_dir")
    if da_root and os.path.isdir(da_root):
        return da_root

    app_dir = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    default_ws = os.path.join(app_dir, "workspace")
    if os.path.isdir(default_ws):
        return default_ws

    return os.getcwd()


def _get_state_paths(app):
    """Return (workspace_dir, todo_path, progress_path) for persistent Ralph state."""
    workspace_dir = _get_workspace_dir(app)
    cfg = getattr(app, "config", {}) or {}
    todo_rel = cfg.get("ralph_todo_file", "TODO.md")
    progress_rel = cfg.get("ralph_progress_file", "progress.txt")
    todo_path = todo_rel if os.path.isabs(todo_rel) else os.path.join(workspace_dir, todo_rel)
    progress_path = progress_rel if os.path.isabs(progress_rel) else os.path.join(workspace_dir, progress_rel)
    return workspace_dir, todo_path, progress_path


def _to_agent_workspace_path(path, workspace_dir):
    """Format a state file path relative to the agent's workspace (e.g. '/TODO.md')."""
    try:
        rel = os.path.relpath(path, workspace_dir)
    except ValueError:
        rel = os.path.basename(path)
    if rel.startswith(".."):
        rel = os.path.basename(path)
    rel = rel.replace("\\", "/").lstrip("/")
    return f"/{rel}"


def _has_unchecked_todos(todo_path):
    """Return (todo_exists, unchecked_count) for TODO.md."""
    if not os.path.isfile(todo_path):
        return False, 0
    try:
        with open(todo_path, "r", encoding="utf-8") as f:
            content = f.read()
        matches = _UNCHECKED_TODO_RE.findall(content)
        return True, len(matches)
    except OSError:
        return True, 0


def _is_done_sentinel(full_response):
    """Return True if the model output contains <DONE> or TASK_COMPLETE."""
    if not full_response:
        return False
    return bool(_DONE_SENTINEL_RE.search(full_response))


def _fallback_todo_content(user_message):
    """Build a deterministic TODO.md checklist directly from the user's prompt."""
    clean_prompt = (user_message or "").strip()
    if not clean_prompt:
        return "# TODO\n\n- [ ] Clarify the objective and break down the required steps\n"

    raw_lines = [line.strip() for line in clean_prompt.splitlines() if line.strip()]
    items = []
    if len(raw_lines) > 1:
        for line in raw_lines:
            cleaned = _BULLET_PREFIX_RE.sub("", line).strip()
            if cleaned:
                items.append(f"- [ ] {cleaned}")

    if not items:
        items = [f"- [ ] {clean_prompt}"]

    return "# TODO\n\n## Objective\n" + clean_prompt + "\n\n## Tasks\n" + "\n".join(items) + "\n"


def _extract_llm_text(resp):
    """Extract clean text from a LangChain LLM response, stripping reasoning tags and code fences."""
    content = getattr(resp, "content", resp)
    if isinstance(content, list):
        content = "".join(
            item.get("text", "") if isinstance(item, dict) else str(item) for item in content
        )
    text = _THINK_TAG_RE.sub("", str(content or "")).strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:markdown|md|text)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()
    return text


def _get_first_unchecked_todo(todo_path):
    """Return (line_index, task_text) for the first unchecked '- [ ]' item, or (None, None)."""
    if not todo_path or not os.path.isfile(todo_path):
        return None, None
    try:
        with open(todo_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return None, None

    for idx, line in enumerate(lines):
        if _UNCHECKED_TODO_RE.match(line):
            task_text = _UNCHECKED_TODO_RE.sub("", line, count=1).strip()
            return idx, task_text
    return None, None


def _mark_first_unchecked_todo_done(todo_path):
    """Programmatically mark the first '- [ ]' item in TODO.md as '- [x]'. Returns task text or None."""
    if not todo_path or not os.path.isfile(todo_path):
        return None
    try:
        with open(todo_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return None

    for idx, line in enumerate(lines):
        if _UNCHECKED_TODO_RE.match(line):
            task_text = _UNCHECKED_TODO_RE.sub("", line, count=1).strip()
            lines[idx] = re.sub(r"\[\s\]", "[x]", line, count=1)
            with open(todo_path, "w", encoding="utf-8") as f:
                f.writelines(lines)
            return task_text
    return None


def _append_progress_entry(progress_path, entry_text):
    """Programmatically append a single-line timestamped entry to progress.txt."""
    clean_entry = " ".join(str(entry_text or "").splitlines()).strip()
    if not clean_entry:
        return ""
    parent = os.path.dirname(progress_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    formatted = f"- [{stamp}] {clean_entry}"
    needs_newline = False
    if os.path.isfile(progress_path) and os.path.getsize(progress_path) > 0:
        try:
            with open(progress_path, "rb") as f:
                f.seek(-1, os.SEEK_END)
                needs_newline = f.read(1) != b"\n"
        except OSError:
            needs_newline = False
    with open(progress_path, "a", encoding="utf-8") as f:
        if needs_newline:
            f.write("\n")
        f.write(formatted + "\n")
    return formatted


def _decide_keep_context(next_task, full_response, consecutive_keeps=0, config=None, agent_cfg=None):
    """
    Guarded context-keep gate.
    Defaults strongly to CLEAR and enforces `ralph_max_consecutive_keeps` (default 1)
    so the agent cannot hoard context across iterations.
    Returns (keep_context: bool, reason: str).
    """
    if not next_task:
        return False, "no_next_task"

    max_keeps = int((config or {}).get("ralph_max_consecutive_keeps", 1))
    if max_keeps <= 0 or consecutive_keeps >= max_keeps:
        return False, "max_keeps_reached"

    if not config:
        return False, "no_config"

    try:
        import core_engine
        from langchain_core.messages import HumanMessage, SystemMessage

        llm = core_engine.setup_llm(config, agent_cfg=agent_cfg)
        response_excerpt = (full_response or "").strip()[-4000:]

        gate_sys = (
            "You decide whether an autonomous agent should CLEAR its context window (default) or KEEP it "
            "for the next task. Default to CLEAR. Answer KEEP ONLY if the next task directly requires "
            "unpersisted data gathered in this turn that was NOT written to disk. "
            "Answer strictly with KEEP or CLEAR and nothing else."
        )
        gate_user = (
            f"Just-completed turn output:\n{response_excerpt}\n\n"
            f"Next unchecked task from TODO.md:\n{next_task}\n\n"
            "Since this is the start of a new iteration, we plan to clear your context. "
            "Do you need your current context to complete your next task? Answer ONLY KEEP or CLEAR."
        )
        resp = llm.invoke(
            [SystemMessage(content=gate_sys), HumanMessage(content=gate_user)],
            config={"callbacks": []},
        )
        answer = _extract_llm_text(resp).upper()
        should_keep = bool(re.search(r"\bKEEP\b", answer)) and not answer.startswith("CLEAR")
        return should_keep, ("llm_keep" if should_keep else "llm_clear")
    except Exception as e:
        print(f"[Ralph Loop] Context-keep check failed, defaulting to CLEAR: {e}", file=sys.stderr)
        return False, "error_default_clear"


def _handle_programmatic_state_update(
    todo_path,
    progress_path,
    full_response,
    config=None,
    agent_cfg=None,
    consecutive_keeps=0,
):
    """
    Hard-coded post-iteration gate:
    1. Ask the AI: "have you completed the task?"
    2. If YES, programmatically mark the active '- [ ]' item as '- [x]' in TODO.md.
    3. Ask the AI: "what progress.txt entry do you want to make?"
    4. Programmatically append that 1-line note to progress.txt.
    5. If another '- [ ]' task remains, run the guarded KEEP/CLEAR context check.
    """
    _, task_text = _get_first_unchecked_todo(todo_path)
    if task_text is None:
        return {
            "checked": False,
            "completed": False,
            "task": None,
            "progress_entry": "",
            "keep_context": False,
            "keep_reason": "no_next_task",
        }

    if not config:
        return {
            "checked": False,
            "completed": False,
            "task": task_text,
            "progress_entry": "",
            "keep_context": False,
            "keep_reason": "no_config",
        }

    try:
        import core_engine
        from langchain_core.messages import HumanMessage, SystemMessage

        llm = core_engine.setup_llm(config, agent_cfg=agent_cfg)
        response_excerpt = (full_response or "").strip()[-4000:]

        # 1. Ask: "have you completed the task?"
        check_sys = (
            "You are evaluating your own just-completed autonomous iteration. "
            "Answer strictly with YES or NO and nothing else."
        )
        check_user = (
            f"Active task from TODO.md:\n{task_text}\n\n"
            f"Your output from this iteration:\n{response_excerpt}\n\n"
            "have you completed the task?"
        )
        check_resp = llm.invoke(
            [SystemMessage(content=check_sys), HumanMessage(content=check_user)],
            config={"callbacks": []},
        )
        answer = _extract_llm_text(check_resp).upper()
        is_completed = bool(re.search(r"\bYES\b", answer)) and not answer.startswith("NO")

        completed_task = task_text
        formatted_entry = ""
        if is_completed:
            # 2. Programmatically mark the task '- [x]' in TODO.md
            completed_task = _mark_first_unchecked_todo_done(todo_path) or task_text

            # 3. Ask: "what progress.txt entry do you want to make?"
            prog_sys = (
                "Write a concise single-line progress log entry summarizing what was completed. "
                "Output ONLY that single line with no quotes, bullets, or extra commentary."
            )
            prog_user = (
                f"Completed task:\n{completed_task}\n\n"
                f"Your output from this iteration:\n{response_excerpt}\n\n"
                "what progress.txt entry do you want to make?"
            )
            prog_resp = llm.invoke(
                [SystemMessage(content=prog_sys), HumanMessage(content=prog_user)],
                config={"callbacks": []},
            )
            entry_text = " ".join(_extract_llm_text(prog_resp).splitlines()).strip().lstrip("-* ").strip()
            if not entry_text:
                entry_text = f"Completed: {completed_task}"

            # 4. Programmatically append to progress.txt
            formatted_entry = _append_progress_entry(progress_path, entry_text)

        # 5. Guarded context-keep check for the next unchecked task (if any)
        _, next_task = _get_first_unchecked_todo(todo_path)
        keep_context, keep_reason = _decide_keep_context(
            next_task,
            full_response,
            consecutive_keeps=consecutive_keeps,
            config=config,
            agent_cfg=agent_cfg,
        )

        return {
            "checked": True,
            "completed": is_completed,
            "task": completed_task,
            "progress_entry": formatted_entry,
            "keep_context": keep_context,
            "keep_reason": keep_reason,
        }
    except Exception as e:
        print(f"[Ralph Loop] Programmatic state update failed: {e}", file=sys.stderr)
        return {
            "checked": False,
            "completed": False,
            "task": task_text,
            "progress_entry": "",
            "keep_context": False,
            "keep_reason": "error_default_clear",
            "error": str(e),
        }


def _generate_todo_content(user_message, config=None, agent_cfg=None):
    """
    Generate an atomic TODO.md checklist from the user's instructions using a side LLM call,
    falling back deterministically to `_fallback_todo_content` on any failure.
    """
    clean_prompt = (user_message or "").strip()
    if not clean_prompt or clean_prompt.startswith("[Ralph Loop") or not config:
        return _fallback_todo_content(clean_prompt)

    try:
        import core_engine
        from langchain_core.messages import HumanMessage, SystemMessage

        llm = core_engine.setup_llm(config, agent_cfg=agent_cfg)
        planner_sys = (
            "You are a technical task planner. Convert the user's instructions into a concise, "
            "prioritized Markdown checklist for an autonomous coding agent that clears its context window "
            "between tasks. Each item MUST be a single small, atomic, verifiable task using `- [ ] <task>` "
            "syntax, ordered highest priority first. CRITICAL RULE: Every task MUST be self-contained from "
            "a fresh context and produce a durable artifact on disk (e.g., code edit, report file, or test). "
            "NEVER split a read/analyze step and its corresponding write/output step into separate tasks "
            "(combine 'read X and write summary to Y' into ONE task). "
            "Output ONLY the Markdown document starting with `# TODO`."
        )
        planner_user = f"User instructions:\n\n{clean_prompt}"
        resp = llm.invoke(
            [SystemMessage(content=planner_sys), HumanMessage(content=planner_user)],
            config={"callbacks": []},
        )
        content = _extract_llm_text(resp)
        if _UNCHECKED_TODO_RE.search(content):
            return content + "\n"
    except Exception as e:
        print(f"[Ralph Loop] Side LLM TODO.md generation failed, using fallback: {e}", file=sys.stderr)

    return _fallback_todo_content(clean_prompt)


def _resolve_decision_agent_cfg(app, fallback_agent_cfg=None):
    """
    Resolve the agent config configured in `config['ralph_decision_agent']` for
    Ralph's measured decisions (task completion, progress entry, context KEEP/CLEAR,
    and initial TODO.md planning). Falls back to `fallback_agent_cfg` (active chat agent).
    """
    cfg = getattr(app, "config", {}) or {}
    selected = (cfg.get("ralph_decision_agent") or CURRENT_AGENT).strip()
    if selected and selected != CURRENT_AGENT and hasattr(app, "config_manager"):
        try:
            agent_cfg = app.config_manager.get_agent_config(selected)
            if agent_cfg:
                return agent_cfg
        except Exception as e:
            print(f"[Ralph Loop] Failed to load decision agent '{selected}': {e}", file=sys.stderr)
    return fallback_agent_cfg


def _ensure_state_files(app, user_message="", agent_cfg=None, config=None, status_update=None):
    """
    Create TODO.md (built from user_message) and progress.txt on initialization
    if they do not already exist (or if TODO.md is empty).
    Returns (todo_created, progress_created).
    """
    _, todo_path, progress_path = _get_state_paths(app)
    todo_created = False
    progress_created = False

    def _notify(html):
        if callable(status_update):
            try:
                status_update(html, False)
            except Exception:
                pass

    # 1. Create progress.txt if missing
    if not os.path.isfile(progress_path):
        parent = os.path.dirname(progress_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(progress_path, "w", encoding="utf-8") as f:
            f.write(f"# Ralph Loop Progress Log\nInitialized: {stamp}\n")
        progress_created = True

    # 2. Create TODO.md if missing or empty
    todo_missing_or_empty = True
    if os.path.isfile(todo_path):
        try:
            with open(todo_path, "r", encoding="utf-8") as f:
                todo_missing_or_empty = not f.read().strip()
        except OSError:
            todo_missing_or_empty = True

    if todo_missing_or_empty:
        parent = os.path.dirname(todo_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        _notify(
            "<span style='color:#ef8bce;'><i>[Ralph Loop: Initializing TODO.md from instructions...]</i></span><br>"
        )
        effective_cfg = config if config is not None else getattr(app, "config", None)
        decision_agent_cfg = _resolve_decision_agent_cfg(app, fallback_agent_cfg=agent_cfg)
        todo_content = _generate_todo_content(user_message, config=effective_cfg, agent_cfg=decision_agent_cfg)
        with open(todo_path, "w", encoding="utf-8") as f:
            f.write(todo_content)
        todo_created = True

    if todo_created or progress_created:
        created_names = []
        if todo_created:
            created_names.append(os.path.basename(todo_path))
        if progress_created:
            created_names.append(os.path.basename(progress_path))
        _notify(
            f"<span style='color:#ef8bce;'><i>[Ralph Loop: Created {', '.join(created_names)}]</i></span><br>"
        )

    return todo_created, progress_created


def _read_file_safe(path):
    """Read a text file if it exists, returning its content without trailing whitespace."""
    if not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().rstrip()
    except OSError:
        return ""


def _build_ralph_state_block(todo_path, progress_path, todo_ref, progress_ref):
    """Re-read TODO.md and progress.txt from disk and format them for the system prompt."""
    todo_content = _read_file_safe(todo_path)
    progress_content = _read_file_safe(progress_path)
    return (
        "\n--------RALPH STATE FILE INFO------------\n"
        f"```{todo_ref}\n{todo_content}\n```\n\n"
        f"```{progress_ref}\n{progress_content}\n```\n"
    )


def _build_ralph_system_instructions(todo_ref, progress_ref, todo_path="", progress_path=""):
    """Persistent system-level protocol + live state file contents injected on every iteration."""
    instructions = (
        "\n\n--- RALPH LOOP AUTONOMOUS PROTOCOL ---\n"
        f"Persistent state files (relative to workspace): `{todo_ref}` and `{progress_ref}`.\n"
        "You MUST follow this 3-step discipline on every turn:\n"
        f"1. Review State: Review the current `{todo_ref}` and `{progress_ref}` contents provided below "
        "(no need to spend tool calls reading them first).\n"
        "2. Pick One Atomic Task: Select ONLY the single highest-priority unchecked item (`- [ ]`). "
        "Do NOT attempt multiple tasks in one pass.\n"
        f"3. Execute & Terminate: Complete the selected task and terminate your turn. "
        f"Do NOT manually edit `{todo_ref}` or `{progress_ref}` — the Ralph Loop runner will automatically "
        "ask whether you completed the task and update both files.\n"
        f"If no `- [ ]` items remain in `{todo_ref}`, output `<DONE>`.\n"
    )
    return instructions + _build_ralph_state_block(todo_path, progress_path, todo_ref, progress_ref)


def _build_ralph_iteration_prompt(
    iteration, todo_ref, progress_ref, verify_feedback="", keep_context=False
):
    """Build the prompt for a single atomic Ralph Loop iteration."""
    ctx_label = "Keeping Context" if keep_context else "Fresh Context"
    parts = [f"[Ralph Loop — Iteration #{iteration} ({ctx_label})]"]
    if verify_feedback:
        parts.append(
            f"PREVIOUS VERIFICATION CHECK FAILED:\n{verify_feedback}\n"
            "Resolve this verification failure before marking any task complete."
        )
    parts.append(
        f"1. Review State: Use the current `{todo_ref}` and `{progress_ref}` contents already provided "
        "in `RALPH STATE FILE INFO` in your system prompt.\n"
        "2. Pick One Atomic Task: Select ONLY the single highest-priority unchecked item (`- [ ]`). "
        "Do not work on multiple items in one pass.\n"
        f"3. Execute & Terminate: Complete the selected task and terminate your turn. "
        f"Do NOT manually edit `{todo_ref}` or `{progress_ref}` — the runner will update them automatically.\n"
        f"If no `- [ ]` items remain in `{todo_ref}`, output `<DONE>`."
    )
    return "\n\n".join(parts)


def _run_verification_hook(app, full_response, workspace_dir, todo_path, progress_path, iteration):
    """
    Fire the extensible `ralph_verify_step` string hook.
    Registered callbacks receive `"PASS"` (or prior result) and return `"PASS"` or `"FAIL: <reason>"`.
    """
    if not hasattr(app, "execute_string_hook"):
        return True, ""

    result = app.execute_string_hook(
        "ralph_verify_step",
        "PASS",
        full_response=full_response,
        workspace_dir=workspace_dir,
        todo_path=todo_path,
        progress_path=progress_path,
        iteration=iteration,
    )
    result_str = (result or "PASS").strip()
    if result_str.upper().startswith("FAIL"):
        reason = result_str[4:].lstrip(": ").strip() or "Verification hook returned FAIL."
        return False, reason
    return True, ""


def _evaluate_outer_loop(app, full_response, iteration, verify_result=None):
    """
    Shared outer-loop check for GUI and CLI.
    Returns a dict: {"action": "halt"|"continue", "reason": str, ...}.
    """
    if getattr(app, "generation_thread", None) and getattr(app.generation_thread, "cancel_flag", False):
        return {"action": "halt", "reason": "cancel"}

    if _is_done_sentinel(full_response):
        return {"action": "halt", "reason": "sentinel"}

    workspace_dir, todo_path, progress_path = _get_state_paths(app)
    if verify_result is not None:
        passed, verify_feedback = verify_result
    else:
        passed, verify_feedback = _run_verification_hook(
            app, full_response, workspace_dir, todo_path, progress_path, iteration
        )

    todo_exists, unchecked_count = _has_unchecked_todos(todo_path)
    if passed and todo_exists and unchecked_count == 0:
        return {"action": "halt", "reason": "todo_complete", "todo_path": todo_path}

    max_iters = int((getattr(app, "config", {}) or {}).get("ralph_max_iterations", 0) or 0)
    if max_iters > 0 and iteration >= max_iters:
        return {"action": "halt", "reason": "max_iterations", "max_iterations": max_iters}

    return {
        "action": "continue",
        "reason": "verify_failed" if not passed else "pending_todos",
        "verify_feedback": verify_feedback if not passed else "",
        "todo_exists": todo_exists,
        "unchecked_count": unchecked_count,
        "todo_path": todo_path,
        "progress_path": progress_path,
        "todo_ref": _to_agent_workspace_path(todo_path, workspace_dir),
        "progress_ref": _to_agent_workspace_path(progress_path, workspace_dir),
    }


def register_verification_hook(app, callback, priority=50):
    """Convenience helper for extensions registering a `ralph_verify_step` callback."""
    app.register_hook("ralph_verify_step", callback, priority=priority)


def enable_plugin(main_window):
    """Initialize and inject the Ralph Loop plugin into the MainWindow instance."""
    from PyQt5.QtWidgets import (
        QCheckBox,
        QComboBox,
        QFormLayout,
        QLabel,
        QLineEdit,
        QSpinBox,
        QVBoxLayout,
        QWidget,
    )
    from PyQt5.QtCore import QThread, QTimer, pyqtSignal

    if getattr(main_window, "_ralph_installed", False):
        return

    main_window._ralph_installed = True
    main_window._ralph_active = False
    main_window._ralph_iteration = 0
    main_window._ralph_consecutive_keeps = 0

    class _RalphStateUpdateWorker(QThread):
        done = pyqtSignal(dict)

        def __init__(self, todo_path, progress_path, full_response, config, agent_cfg, consecutive_keeps):
            super().__init__()
            self._todo_path = todo_path
            self._progress_path = progress_path
            self._full_response = full_response
            self._config = config
            self._agent_cfg = agent_cfg
            self._consecutive_keeps = consecutive_keeps

        def run(self):
            res = _handle_programmatic_state_update(
                self._todo_path,
                self._progress_path,
                self._full_response,
                config=self._config,
                agent_cfg=self._agent_cfg,
                consecutive_keeps=self._consecutive_keeps,
            )
            self.done.emit(res)

    # ==========================================
    # 1. UI INJECTION
    # ==========================================
    ralph_checkbox = QCheckBox("Ralph Loop", main_window.ui.centralwidget)
    ralph_checkbox.setStyleSheet("color: #ef8bce; font-weight: bold;")

    main_window.ui.ralph_checkbox = ralph_checkbox
    main_window.ui.horizontalLayout_2.insertWidget(1, ralph_checkbox)

    # --- Plugins ToolBox Configuration Page ---
    cfg = getattr(main_window, "config", None)
    if isinstance(cfg, dict) and (hasattr(main_window.ui, "toolBoxPlugins") or hasattr(main_window.ui, "tabs")):
        page = QWidget()
        page_layout = QVBoxLayout(page)

        page_layout.addWidget(
            QLabel("Decision Agent (task completion, progress log, context keep/clear, & TODO planning):")
        )
        decision_agent_combo = QComboBox()
        decision_agent_combo.addItem(CURRENT_AGENT)
        if hasattr(main_window, "config_manager"):
            try:
                decision_agent_combo.addItems(main_window.config_manager.list_agents())
            except Exception as e:
                print(f"[Ralph Loop] list_agents failed: {e}", file=sys.stderr)

        saved_agent = cfg.get("ralph_decision_agent", CURRENT_AGENT)
        if decision_agent_combo.findText(saved_agent) >= 0:
            decision_agent_combo.setCurrentText(saved_agent)
        page_layout.addWidget(decision_agent_combo)

        form = QFormLayout()

        max_keeps_spin = QSpinBox()
        max_keeps_spin.setRange(0, 10)
        max_keeps_spin.setSpecialValueText("0 (Always clear)")
        max_keeps_spin.setValue(int(cfg.get("ralph_max_consecutive_keeps", 1)))
        form.addRow("Max Consecutive Context Keeps:", max_keeps_spin)

        max_iters_spin = QSpinBox()
        max_iters_spin.setRange(0, 500)
        max_iters_spin.setSpecialValueText("0 (Unlimited)")
        max_iters_spin.setValue(int(cfg.get("ralph_max_iterations", 0)))
        form.addRow("Max Iterations:", max_iters_spin)

        todo_file_edit = QLineEdit(str(cfg.get("ralph_todo_file", "TODO.md")))
        form.addRow("TODO File:", todo_file_edit)

        progress_file_edit = QLineEdit(str(cfg.get("ralph_progress_file", "progress.txt")))
        form.addRow("Progress File:", progress_file_edit)

        page_layout.addLayout(form)
        page_layout.addStretch()

        def _persist_cfg(key, value):
            main_window.config[key] = value
            if hasattr(main_window, "_save_config"):
                main_window._save_config()

        decision_agent_combo.currentTextChanged.connect(
            lambda name: _persist_cfg("ralph_decision_agent", name)
        )
        max_keeps_spin.valueChanged.connect(
            lambda val: _persist_cfg("ralph_max_consecutive_keeps", int(val))
        )
        max_iters_spin.valueChanged.connect(
            lambda val: _persist_cfg("ralph_max_iterations", int(val))
        )
        todo_file_edit.textChanged.connect(
            lambda txt: _persist_cfg("ralph_todo_file", txt.strip() or "TODO.md")
        )
        progress_file_edit.textChanged.connect(
            lambda txt: _persist_cfg("ralph_progress_file", txt.strip() or "progress.txt")
        )

        if hasattr(main_window.ui, "toolBoxPlugins"):
            main_window.ui.toolBoxPlugins.addItem(page, "Ralph Loop")
        else:
            main_window.ui.tabs.addTab(page, "Ralph Loop")
        main_window._ralph_page = page
        main_window._ralph_decision_agent_combo = decision_agent_combo

    # ==========================================
    # 2. LOGIC INJECTION (Hooks)
    # ==========================================
    def ralph_pre_prompt_hook(sys_prompt, **kwargs):
        if not getattr(main_window, "_ralph_active", False):
            return sys_prompt

        user_msg = kwargs.get("user_message") or ""
        if not user_msg and getattr(main_window, "messages", None):
            user_msg = main_window.messages[-1].get("content", "")

        _ensure_state_files(
            main_window,
            user_message=user_msg,
            agent_cfg=kwargs.get("agent_cfg"),
            config=kwargs.get("config"),
            status_update=kwargs.get("status_update"),
        )
        workspace_dir, todo_path, progress_path = _get_state_paths(main_window)
        return sys_prompt + _build_ralph_system_instructions(
            _to_agent_workspace_path(todo_path, workspace_dir),
            _to_agent_workspace_path(progress_path, workspace_dir),
            todo_path=todo_path,
            progress_path=progress_path,
        )

    def _finalize_gui_iteration(full_response, verify_result, keep_context=False):
        if not hasattr(main_window.ui, "ralph_checkbox") or not main_window.ui.ralph_checkbox.isChecked():
            return

        decision = _evaluate_outer_loop(
            main_window, full_response, main_window._ralph_iteration, verify_result=verify_result
        )

        if decision["action"] == "halt":
            reason = decision["reason"]
            if reason == "cancel":
                msg = "[Ralph Loop: Halted by user stop request.]"
            elif reason == "sentinel":
                msg = "[Ralph Loop: Completion sentinel detected. Autonomous loop halted.]"
            elif reason == "todo_complete":
                msg = "[Ralph Loop: All items in TODO.md are checked off. Autonomous loop halted.]"
            else:
                msg = f"[Ralph Loop: Max iterations ({decision.get('max_iterations')}) reached. Halted.]"

            main_window.write_to_chat(
                f"<br><span style='color:#ef8bce;'><b>{msg}</b></span><br><br>",
                is_new_message=False,
            )
            main_window.ui.ralph_checkbox.setChecked(False)
            return

        if decision["reason"] == "verify_failed":
            main_window.write_to_chat(
                f"<br><span style='color:#FFA500;'><b>[Ralph Verification Failed]: {decision['verify_feedback']}</b></span><br>",
                is_new_message=False,
            )

        remaining_note = (
            f" ({decision['unchecked_count']} unchecked item(s) remaining in TODO.md)"
            if decision["todo_exists"]
            else ""
        )
        next_iter = main_window._ralph_iteration + 1
        ctx_action_note = (
            "Keeping context for dependent next task"
            if keep_context
            else "Starting fresh context"
        )
        main_window.write_to_chat(
            f"<br><span style='color:#ef8bce;'><i>[Ralph Loop active{remaining_note}: "
            f"{ctx_action_note} for iteration #{next_iter} in 2 seconds...]</i></span><br><br>",
            is_new_message=False,
        )

        def trigger_next():
            if not hasattr(main_window.ui, "ralph_checkbox") or not main_window.ui.ralph_checkbox.isChecked():
                return

            ralph_prompt = _build_ralph_iteration_prompt(
                next_iter,
                decision["todo_ref"],
                decision["progress_ref"],
                verify_feedback=decision["verify_feedback"],
                keep_context=keep_context,
            )

            if keep_context:
                main_window._ralph_consecutive_keeps = getattr(main_window, "_ralph_consecutive_keeps", 0) + 1
                main_window.write_to_chat(
                    f"<hr style='border:0; border-top:1px dashed #ef8bce;'>"
                    f"<span style='color:#ef8bce;'><b>[Ralph Loop: Iteration #{next_iter} — Keeping Context]</b></span><br><br>",
                    is_new_message=False,
                )
                main_window.ui.input_box.setPlainText(ralph_prompt)
                main_window.send_message()
            else:
                # Start with a fresh/clean LLM context window & new LangGraph thread_id
                # while preserving the visual chat display and active session file.
                main_window._ralph_consecutive_keeps = 0
                main_window.messages = []
                if hasattr(main_window, "_update_context_len"):
                    main_window._update_context_len()

                main_window.write_to_chat(
                    f"<hr style='border:0; border-top:1px dashed #ef8bce;'>"
                    f"<span style='color:#ef8bce;'><b>[Ralph Loop: Iteration #{next_iter} — Fresh Context]</b></span><br><br>",
                    is_new_message=False,
                )
                orig_session_file = getattr(main_window, "session_file", None)
                main_window.session_file = f"ralph_iter_{next_iter}_{uuid.uuid4().hex[:8]}.json"
                try:
                    main_window.ui.input_box.setPlainText(ralph_prompt)
                    main_window.send_message()
                finally:
                    main_window.session_file = orig_session_file

        QTimer.singleShot(2000, trigger_next)

    def ralph_finished_hook(full_response):
        if not main_window.ui.ralph_checkbox.isChecked():
            return

        main_window._ralph_iteration = getattr(main_window, "_ralph_iteration", 0) + 1

        # Fast-path halts before running state-update side LLM calls
        if (
            getattr(main_window, "generation_thread", None)
            and getattr(main_window.generation_thread, "cancel_flag", False)
        ) or _is_done_sentinel(full_response):
            _finalize_gui_iteration(full_response, verify_result=(True, ""))
            return

        workspace_dir, todo_path, progress_path = _get_state_paths(main_window)
        passed, verify_feedback = _run_verification_hook(
            main_window, full_response, workspace_dir, todo_path, progress_path, main_window._ralph_iteration
        )

        # Only run programmatic task-completion gate if verification passed and an unchecked task exists
        _, active_task = _get_first_unchecked_todo(todo_path)
        if not passed or active_task is None:
            _finalize_gui_iteration(full_response, verify_result=(passed, verify_feedback))
            return

        active_agent_cfg = None
        if hasattr(main_window.ui, "agent_combo") and hasattr(main_window, "config_manager"):
            agent_name = main_window.ui.agent_combo.currentText().strip()
            active_agent_cfg = main_window.config_manager.get_agent_config(agent_name)
        decision_agent_cfg = _resolve_decision_agent_cfg(main_window, fallback_agent_cfg=active_agent_cfg)

        main_window.write_to_chat(
            "<br><span style='color:#ef8bce;'><i>[Ralph Loop: Checking task completion &amp; updating state files...]</i></span><br>",
            is_new_message=False,
        )

        worker = _RalphStateUpdateWorker(
            todo_path,
            progress_path,
            full_response,
            getattr(main_window, "config", None),
            decision_agent_cfg,
            getattr(main_window, "_ralph_consecutive_keeps", 0),
        )
        main_window._ralph_state_worker = worker

        def on_state_updated(res):
            if res.get("completed"):
                main_window.write_to_chat(
                    f"<span style='color:#2ecc71;'><b>[Ralph State Updated]:</b> Marked "
                    f"<code>- [x] {res.get('task', '')}</code> in TODO.md &amp; logged to progress.txt: "
                    f"<i>{res.get('progress_entry', '')}</i></span><br>",
                    is_new_message=False,
                )
            elif res.get("checked"):
                main_window.write_to_chat(
                    f"<span style='color:#ef8bce;'><i>[Ralph State]: Task not yet complete — keeping "
                    f"<code>- [ ] {res.get('task', '')}</code> unchecked.</i></span><br>",
                    is_new_message=False,
                )
            _finalize_gui_iteration(
                full_response,
                verify_result=(passed, verify_feedback),
                keep_context=bool(res.get("keep_context", False)),
            )

        worker.done.connect(on_state_updated)
        worker.start()

    main_window.register_hook("on_pre_generation_prompt", ralph_pre_prompt_hook, priority=85)
    main_window.register_hook("on_generation_finished", ralph_finished_hook, priority=90)
    main_window._ralph_pre_prompt_hook = ralph_pre_prompt_hook
    main_window._ralph_finished_hook = ralph_finished_hook

    # ==========================================
    # 3. UI FEEDBACK SIGNALS
    # ==========================================
    def on_ralph_toggled(state):
        main_window._ralph_active = bool(state)
        main_window._ralph_consecutive_keeps = 0
        if state:
            main_window._ralph_iteration = 0
            main_window.write_to_chat(
                "<br><span style='color:#ef8bce;'><b>[Ralph Loop Enabled: Fresh context per iteration, "
                "atomic TODO.md/progress.txt workflow, stops on &lt;DONE&gt; or empty TODO.md.]</b></span><br>",
                is_new_message=False,
            )
        else:
            main_window.write_to_chat(
                "<br><span style='color:#ef8bce;'><b>[Ralph Loop Disabled.]</b></span><br>",
                is_new_message=False,
            )

    main_window.ui.ralph_checkbox.stateChanged.connect(on_ralph_toggled)


def disable_plugin(main_window):
    """Safely remove the plugin UI and restore original application state."""
    if not getattr(main_window, "_ralph_installed", False):
        return

    if hasattr(main_window, "_ralph_pre_prompt_hook"):
        main_window.unregister_hook("on_pre_generation_prompt", main_window._ralph_pre_prompt_hook)
        del main_window._ralph_pre_prompt_hook

    if hasattr(main_window, "_ralph_finished_hook"):
        main_window.unregister_hook("on_generation_finished", main_window._ralph_finished_hook)
        del main_window._ralph_finished_hook

    if hasattr(main_window.ui, "ralph_checkbox"):
        main_window.ui.ralph_checkbox.setChecked(False)
        main_window.ui.horizontalLayout_2.removeWidget(main_window.ui.ralph_checkbox)
        main_window.ui.ralph_checkbox.deleteLater()
        del main_window.ui.ralph_checkbox

    if hasattr(main_window, "_ralph_page"):
        page = main_window._ralph_page
        if hasattr(main_window.ui, "toolBoxPlugins"):
            idx = main_window.ui.toolBoxPlugins.indexOf(page)
            if idx >= 0:
                main_window.ui.toolBoxPlugins.removeItem(idx)
        elif hasattr(main_window.ui, "tabs"):
            idx = main_window.ui.tabs.indexOf(page)
            if idx >= 0:
                main_window.ui.tabs.removeTab(idx)
        page.deleteLater()
        del main_window._ralph_page

    if hasattr(main_window, "_ralph_decision_agent_combo"):
        del main_window._ralph_decision_agent_combo

    if hasattr(main_window, "_ralph_state_worker"):
        del main_window._ralph_state_worker

    main_window._ralph_active = False
    main_window._ralph_iteration = 0
    main_window._ralph_consecutive_keeps = 0
    main_window._ralph_installed = False


def enable_cli_plugin(repl_app):
    """Initialize Ralph Loop hooks for Foundry CLI (ReplApp)."""
    if getattr(repl_app, "_ralph_installed", False):
        return
    repl_app._ralph_installed = True
    repl_app._ralph_iteration = 0
    repl_app._ralph_consecutive_keeps = 0

    def ralph_pre_prompt_hook(sys_prompt, **kwargs):
        _ensure_state_files(
            repl_app,
            user_message=kwargs.get("user_message") or "",
            agent_cfg=kwargs.get("agent_cfg"),
            config=kwargs.get("config"),
            status_update=kwargs.get("status_update"),
        )
        workspace_dir, todo_path, progress_path = _get_state_paths(repl_app)
        return sys_prompt + _build_ralph_system_instructions(
            _to_agent_workspace_path(todo_path, workspace_dir),
            _to_agent_workspace_path(progress_path, workspace_dir),
            todo_path=todo_path,
            progress_path=progress_path,
        )

    def ralph_finished_hook(full_response):
        repl_app._ralph_iteration = getattr(repl_app, "_ralph_iteration", 0) + 1

        verify_result = None
        keep_context = False
        if not (
            (
                getattr(repl_app, "generation_thread", None)
                and getattr(repl_app.generation_thread, "cancel_flag", False)
            )
            or _is_done_sentinel(full_response)
        ):
            workspace_dir, todo_path, progress_path = _get_state_paths(repl_app)
            passed, verify_feedback = _run_verification_hook(
                repl_app, full_response, workspace_dir, todo_path, progress_path, repl_app._ralph_iteration
            )
            verify_result = (passed, verify_feedback)

            _, active_task = _get_first_unchecked_todo(todo_path)
            if passed and active_task is not None:
                active_agent_cfg = None
                if hasattr(repl_app, "config_manager"):
                    agent_name = (getattr(repl_app, "config", {}) or {}).get("default_chat_agent", "Tron")
                    active_agent_cfg = repl_app.config_manager.get_agent_config(agent_name)
                decision_agent_cfg = _resolve_decision_agent_cfg(repl_app, fallback_agent_cfg=active_agent_cfg)
                res = _handle_programmatic_state_update(
                    todo_path,
                    progress_path,
                    full_response,
                    config=getattr(repl_app, "config", None),
                    agent_cfg=decision_agent_cfg,
                    consecutive_keeps=getattr(repl_app, "_ralph_consecutive_keeps", 0),
                )
                keep_context = bool(res.get("keep_context", False))
                if res.get("completed"):
                    repl_app.write_to_chat(
                        f"   \n[Ralph State Updated]: Marked '- [x] {res.get('task', '')}' in TODO.md "
                        f"& logged to progress.txt: {res.get('progress_entry', '')}   \n"
                    )
                elif res.get("checked"):
                    repl_app.write_to_chat(
                        f"   \n[Ralph State]: Task not yet complete — keeping '- [ ] {res.get('task', '')}' unchecked.   \n"
                    )

        decision = _evaluate_outer_loop(
            repl_app, full_response, repl_app._ralph_iteration, verify_result=verify_result
        )

        if decision["action"] == "halt":
            reason = decision["reason"]
            if reason == "sentinel":
                repl_app.write_to_chat("   \n[Ralph Loop: Completion sentinel detected. Autonomous loop halted.]   \n")
            elif reason == "todo_complete":
                repl_app.write_to_chat("   \n[Ralph Loop: All items in TODO.md are checked off. Autonomous loop halted.]   \n")
            elif reason == "max_iterations":
                repl_app.write_to_chat(
                    f"   \n[Ralph Loop: Max iterations ({decision.get('max_iterations')}) reached. Halted.]   \n"
                )
            return

        if decision["reason"] == "verify_failed":
            repl_app.write_to_chat(f"   \n[Ralph Verification Failed]: {decision['verify_feedback']}   \n")

        next_iter = repl_app._ralph_iteration + 1
        if keep_context:
            repl_app._ralph_consecutive_keeps = getattr(repl_app, "_ralph_consecutive_keeps", 0) + 1
            repl_app.write_to_chat(
                f"   \n[Ralph Loop active: Keeping context for dependent iteration #{next_iter}...]   \n"
            )
        else:
            repl_app._ralph_consecutive_keeps = 0
            repl_app.write_to_chat(
                f"   \n[Ralph Loop active: Resetting context for iteration #{next_iter}...]   \n"
            )

            # Save previous iteration session if configured, then clear history & rotate thread_id
            if getattr(repl_app, "session_file", None):
                repl_app.save_session()
                base, ext = os.path.splitext(repl_app.session_file)
                base = re.sub(r"_ralph_\d+$", "", base)
                repl_app.session_file = f"{base}_ralph_{next_iter}{ext or '.json'}"
            else:
                import tempfile
                repl_app.session_file = os.path.join(
                    tempfile.gettempdir(), f"ralph_cli_{uuid.uuid4().hex[:8]}.json"
                )

            if hasattr(repl_app, "history") and isinstance(repl_app.history, list):
                repl_app.history.clear()

        repl_app.prompt = _build_ralph_iteration_prompt(
            next_iter,
            decision["todo_ref"],
            decision["progress_ref"],
            verify_feedback=decision["verify_feedback"],
            keep_context=keep_context,
        )
        # Rebuild system prompt & agent so updated TODO.md / progress.txt are re-read into the prompt
        if hasattr(repl_app, "setup_agent"):
            repl_app.setup_agent(repl_app.prompt)

    repl_app.register_hook("on_pre_generation_prompt", ralph_pre_prompt_hook, priority=85)
    repl_app.register_hook("on_generation_finished", ralph_finished_hook, priority=90)
