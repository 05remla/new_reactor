# Ralph Loop Plugin Walkthrough   
   
## Purpose   
Establishes an autonomous, fresh-context iteration loop driven by persistent `TODO.md` and `progress.txt` state files. Each iteration clears prior conversation history and starts a new LangGraph `thread_id`, instructs the agent to complete one atomic `- [ ]` task, runs an extensible verification hook (`ralph_verify_step`), and checks whether any `- [ ]` items remain or a `<DONE>` / `TASK_COMPLETE` sentinel was emitted before spawning the next clean iteration.   
   
## Files Changed   
| File | Change |   
| :--- | :--- |   
| `core_engine.py` | Passed `user_message` and `status_update` kwargs to `on_pre_generation_prompt`. |   
| `plugins/ralph_plugin.py` | Upgraded to v2.1: fresh-context resets that preserve the GUI chat display, auto-initialization of `TODO.md` (built from user instructions) and `progress.txt`, `ralph_verify_step` hook, and outer-loop checks for GUI and CLI. |   
| `tests/test_ralph_plugin.py` | Added 8 unit tests covering `TODO.md`/`progress.txt` auto-creation, LLM fallback, sentinels, verification hook failure handling, CLI resets, and GUI display preservation. |   
| `CHANGELOG.md` | Documented Ralph Loop v2.1 changes. |   
   
## Flow   
```mermaid
flowchart TD
    A["Iteration finishes (on_generation_finished)"] --> B{"User cancelled or <DONE> / TASK_COMPLETE?"}
    B -- Yes --> Z["Halt Ralph Loop"]
    B -- No --> C["Fire hook: ralph_verify_step"]
    C --> D{"Passed AND TODO.md has 0 '- [ ]'?"}
    D -- Yes --> Z
    D -- No --> E["Reset context: clear_chat(New=True) / clear history + rotate session_file"]
    E --> F["Build atomic prompt (Read TODO.md & progress.txt -> 1 task -> Verify -> Update)"]
    F --> G["Trigger next clean iteration"]
```   
   
## Hooks Used   
| Hook | Priority | What it does |   
| :--- | :--- | :--- |   
| `on_pre_generation_prompt` | 85 | Appends persistent `TODO.md` and `progress.txt` 4-step protocol when Ralph Loop is active. |   
| `on_generation_finished` | 90 | Runs outer-loop evaluation, fires `ralph_verify_step`, resets context, and schedules the next iteration. |   
| `ralph_verify_step` (extensible) | 50 (consumer) | String hook (`"PASS"` or `"FAIL: <reason>"`) invoked before checking completion; allows future plugins to run tests/linters/builds. |   
   
## UI & Config   
- Toolbar checkbox: `Ralph Loop` in `horizontalLayout_2`.   
- Plugins ToolBox page (`toolBoxPlugins` -> `"Ralph Loop"`):   
  - **Decision Agent** selector (`ralph_decision_agent`, default `"(Current chat agent)"`) — chooses which agent handles task completion checks, `progress.txt` entries, `KEEP`/`CLEAR` context decisions, and initial `TODO.md` planning.   
  - **Max Consecutive Context Keeps** (`ralph_max_consecutive_keeps`, default `1`).   
  - **Max Iterations** (`ralph_max_iterations`, default `0` = unlimited).   
  - **TODO File** (`ralph_todo_file`, default `"TODO.md"`) and **Progress File** (`ralph_progress_file`, default `"progress.txt"`).   
   
## Verification   
- `python3 -m py_compile plugins/ralph_plugin.py` passed.   
- All 5 test functions in `tests/test_ralph_plugin.py` passed.   
