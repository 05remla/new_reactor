# Virtual Workspace & Bubblewrap (`bwrap`) Alignment Guide

This guide documents how Foundry Qt / Foundry CLI aligns DeepAgents' virtual filesystem (`FilesystemBackend(virtual_mode=True)`) with Bubblewrap (`bwrap`) sandboxing in `run_command`, why the two previously diverged, and how to implement or migrate between **Approach A (currently implemented)** and **Approach B (`CompositeBackend` routing)**.

---

## 1. Background: Why `/` Diverged Between `read_file` and `run_command`

Previously:
- DeepAgents' `FilesystemBackend(virtual_mode=True)` presented `da_root_dir` to the LLM as `/` (e.g., `/keyboard_walking_password_generator.py`).
- Inside `bwrap`, Linux cannot cleanly bind-mount `da_root_dir` directly onto `/` because `/` must contain `/usr`, `/bin`, `/lib`, `/dev`, and `/tmp` for binaries to run.
- As a workaround, `toolz.py` mounted `da_root_dir` at `/_da_sandbox_root` and attempted to fake `/` by rewriting top-level CLI tokens in `_prepare_virtual_command`.
- **Failure mode**: Top-level shell tokens (like `find /`) were rewritten to `/_da_sandbox_root`, while paths embedded inside inline scripts or code (like `python3 -c "open('/keyboard_walking_password_generator.py')"`) were **not** rewritten and hit the real `bwrap` root `/`, raising `FileNotFoundError`.

### Why Not Run the Entire App Inside `bwrap` on Startup?
- **Breaks isolation**: Foundry Qt needs network access (LLM APIs, web search), `config.json`, API keys, SQLite checkpoints, and plugins. Running the whole app inside `bwrap` would let every spawned shell inherit those secrets and network access.
- **GUI fragility**: PyQt5 requires X11/Wayland sockets, `XDG_RUNTIME_DIR`, D-Bus, `/dev/dri`, fonts, themes, and clipboard access.
- **No dynamic workspace switching**: A `bwrap` mount namespace is fixed at process launch, so switching `da_root_dir` at runtime would require restarting the app.
- **Still doesn't fix `/`**: `/` inside `bwrap` still needs `/usr`, `/bin`, `/lib`, etc.

---

## 2. Approach A: Unified `/workspace` Virtual Root (Implemented)

Approach A keeps `FilesystemBackend(virtual_mode=True)` as the single backend and aligns both DeepAgents and `bwrap` on a **real, literal mountpoint**: `/workspace`.

### Architecture

```mermaid
flowchart LR
    LLM["LLM Tool Calls"] --> DA["DeepAgents Tools\n(read_file, edit_file, ls, glob, grep)"]
    LLM --> RC["toolz.run_command()"]

    DA --> Patch["da_patch.py\n_resolve_path & _to_virtual_path"]
    RC --> Bwrap["bwrap --bind <da_root_dir> /workspace\n--chdir /workspace"]

    Patch <-->|"Canonical: /workspace/...\nAlias: /..."| Host[("<da_root_dir> on Host")]
    Bwrap <-->|"Literal mount: /workspace/..."| Host
```

### Key Changes Implemented

1. **[`da_patch.py`](../../da_patch.py)** (`VIRTUAL_WORKSPACE_ROOT = "/workspace"`):
   - Patches `FilesystemBackend._to_virtual_path()` so `ls`, `glob`, and `grep` always return canonical `/workspace/...` paths (and `/workspace` for the root directory).
   - Patches `FilesystemBackend._resolve_path()` (idempotently, guarded by `_foundry_workspace_patched`) when `virtual_mode=True`:
     - Blocks `..` path components and `~` / `~/...` traversal (`ValueError`).
     - Accepts host-absolute paths that already reside inside `self.cwd` (preventing path duplication).
     - Strips a single leading `/workspace` (or `/workspace/`) prefix so `/workspace/foo.py` resolves to `<da_root_dir>/foo.py` and `/workspace/workspace/nested.txt` resolves unambiguously to `<da_root_dir>/workspace/nested.txt`.
     - Still accepts bare `/foo.py` as a backward-compatible alias (e.g., for Ralph Loop's `/TODO.md` and `/progress.txt`).
     - Verifies `resolved.relative_to(self.cwd)` to block symlink escapes.
   - Leaves `virtual_mode=False` untouched.

2. **[`toolz.py`](../../toolz.py)** (`SANDBOX_WORKSPACE_MOUNT = "/workspace"`):
   - Mounts `da_root_dir` at `/workspace` inside `bwrap` (`--bind <workspace> /workspace --chdir /workspace[/<subpath>]`).
   - Reports `CWD: /workspace` (or `/workspace/<subpath>`) in `run_command` output.
   - `_sanitize_sandbox_output(text, workspace)` leaves `/workspace` intact and only redacts accidental host `da_root_dir` paths.
   - `_resolve_workspace_path()` and `_prepare_virtual_command()` accept `/workspace/...` natively, map legacy bare `/...` CLI tokens to `/workspace/...`, and block `~`, `..`, and symlink escapes.

3. **Tests**:
   - [`tests/test_toolz_command_policy.py`](../../tests/test_toolz_command_policy.py) verifies both `toolz.py` and `da_patch.py` (`test_da_patch_filesystem_backend_workspace_root_and_aliases`).

### Pros & Cons of Approach A
- **Pros**:
  - Zero changes required to `config.json`, `da_backend`, `core_engine.py`, or Ralph Loop prompts.
  - Works identically whether a path is passed to `read_file('/workspace/foo.py')`, `ls /workspace`, or embedded inside `python3 -c "open('/workspace/foo.py')"`.
  - Backward-compatible with legacy `/TODO.md` / `/progress.txt` references.
- **Cons**:
  - Relies on an in-memory monkey patch in `da_patch.py` (must be re-verified when upgrading `deepagents` if private methods `_resolve_path` / `_to_virtual_path` change).

---

## 3. Approach B: Native DeepAgents `CompositeBackend` Routing (Future Guide)

If you later want to **eliminate the monkey patch in `da_patch.py`** or introduce **multiple virtual mountpoints** (e.g., `/workspace/` for project files, `/memories/` for persistent memory store, `/scratch/` for ephemeral state), you can switch to DeepAgents' built-in `CompositeBackend`.

### How `CompositeBackend` Works Internally
In `deepagents/backends/composite.py`:
- `CompositeBackend(default=..., routes={"/workspace/": workspace_backend})` intercepts every tool call (`ls_info`, `read`, `write`, `edit`, `glob_info`, `grep_raw`):
  - **On input**: `_route_for_path()` matches `/workspace` or `/workspace/...`, strips the `/workspace/` prefix, and forwards `/` or `/...` to `workspace_backend` (`FilesystemBackend(root_dir=da_root_dir, virtual_mode=True)`).
  - **On output**: `_remap_file_info_path()` and `_remap_grep_path()` automatically prepend `/workspace` back onto every returned path.

### Step-by-Step Implementation Blueprint for Approach B

1. **Choose a `default` backend** for paths outside `/workspace/`:
   - *Option B1 (Strict)*: Use `StateBackend()` as `default` (ephemeral in-memory state for scratch files outside `/workspace/`). Note: any prompt referencing bare `/TODO.md` or `/progress.txt` **must** be updated to `/workspace/TODO.md` and `/workspace/progress.txt`, otherwise it will read/write ephemeral state instead of disk!
   - *Option B2 (Read-only/Deny)*: Provide a tiny `BackendProtocol` `default` that returns a clear error telling the agent `"All project files live under /workspace/..."`.
   - *Option B3 (Alias fallback)*: Pass the same `FilesystemBackend(root_dir=da_root_dir, virtual_mode=True)` as both `default` and `routes["/workspace/"]` — note that `ls("/")` will then list both `/workspace/` and root entries, so Option B1 or B2 is cleaner.

2. **Wire it in [`core_engine.py`](../../core_engine.py)** inside `setup_deep_agent()`:
   ```python
   from deepagents.backends.composite import CompositeBackend
   from deepagents.backends.filesystem import FilesystemBackend
   from deepagents.backends.state import StateBackend

   if da_backend_str == "CompositeBackend" or (da_backend_str == "FilesystemBackend" and da_virtual):
       ws_backend = FilesystemBackend(root_dir=da_root_dir, virtual_mode=True)
       backend = CompositeBackend(
           default=StateBackend(),  # or a deny-outside-workspace backend
           routes={"/workspace/": ws_backend},
       )
   ```

3. **Update prompts & Ralph Loop state paths**:
   - Ensure Ralph Loop (`TODO.md`, `progress.txt`) and system prompts reference `/workspace/TODO.md` and `/workspace/progress.txt` instead of `/TODO.md` and `/progress.txt`.

4. **Retire or scope down [`da_patch.py`](../../da_patch.py)**:
   - Remove `_to_virtual_path` patching (handled natively by `CompositeBackend`).
   - Only keep host-path deduplication in `_resolve_path` if models still hallucinate full host paths like `/home/.../agent_space/file.py`.

5. **Keep [`toolz.py`](../../toolz.py) as-is**:
   - Because `toolz.py` already mounts `da_root_dir` at `SANDBOX_WORKSPACE_MOUNT = "/workspace"`, `run_command` is already 100% compatible with Approach B with no changes needed!

---

## 4. Future Evolution: Persistent Per-Session `bwrap` Worker (Optional)

Both Approach A and Approach B spawn a fresh `bwrap` process per `run_command` call (stateless, strong isolation). If you ever need **persistent shell state** across tool calls (e.g., `cd`, exported env vars, persistent `/tmp` artifacts, background test servers) without putting the Qt GUI inside `bwrap`:

1. Launch **one lightweight worker process** inside `bwrap --bind <da_root_dir> /workspace` per active workspace session.
2. Communicate with the worker over stdin/stdout JSON-RPC (or a Unix domain socket).
3. Route `run_command` (and optionally a `SandboxBackendProtocol` implementation for DeepAgents' native `execute` tool) through that worker.
4. Kill and respawn the worker whenever the user switches workspaces or resets the session.

---

## 5. Verification Checklist

Run the command policy and virtual-root test suite:
```bash
/home/leo/.pyvirtenvs/new_reactor/bin/python -m pytest tests/test_toolz_command_policy.py -v
```

Verify end-to-end parity in a live agent session:
1. `read_file("/workspace/<file>")` and `ls("/workspace")` return `/workspace/...` paths.
2. `run_command("pwd")` reports `CWD: /workspace` and `STDOUT: /workspace`.
3. `run_command("python3 -c \"import ast; ast.parse(open('/workspace/<file>').read()); print('OK')\"")` succeeds and reads the exact file edited by `edit_file`.
4. Traversal attempts (`../`, `/workspace/../etc`, `~/`, and escaping symlinks) are blocked in both `FilesystemBackend` and `run_command`.
