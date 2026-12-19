import logging
from pathlib import Path, PurePosixPath

logger = logging.getLogger(__name__)

VIRTUAL_WORKSPACE_ROOT = "/workspace"


def apply_deepagents_patches():
    """
    Applies runtime monkey-patches to the DeepAgents framework so that:
    1. `FilesystemBackend(virtual_mode=True)` uses `/workspace` as the canonical
       virtual root (matching the `bwrap` bind-mount in `toolz.py`), while still
       accepting bare `/...` paths as backward-compatible aliases and preventing
       path duplication when models pass host-absolute paths inside `root_dir`.
    2. Path traversal (`..`, `~`) and symlink escapes outside `root_dir` are
       strictly blocked.
    """
    try:
        from deepagents.backends.filesystem import FilesystemBackend
    except ImportError:
        # DeepAgents is not installed or available, skip patching
        return

    if getattr(FilesystemBackend, "_foundry_workspace_patched", False):
        return

    # Store the original methods
    original_resolve_path = FilesystemBackend._resolve_path
    original_to_virtual_path = FilesystemBackend._to_virtual_path

    def patched_resolve_path(self, key: str) -> Path:
        if self.virtual_mode:
            raw = str(key or "").replace("\\", "/")
            posix_parts = PurePosixPath(raw).parts
            if ".." in posix_parts or raw == "~" or raw.startswith("~/"):
                raise ValueError("Path traversal not allowed")

            # 1. If the caller passed a host-absolute path already inside self.cwd,
            #    accept it directly to avoid duplicating the root_dir prefix.
            path_obj = Path(key)
            if path_obj.is_absolute():
                resolved_path = path_obj.resolve()
                try:
                    resolved_path.relative_to(self.cwd)
                    return resolved_path
                except ValueError:
                    pass

            # 2. Strip canonical `/workspace` prefix (exact match or subpath)
            if raw == VIRTUAL_WORKSPACE_ROOT or raw == VIRTUAL_WORKSPACE_ROOT + "/":
                rel = ""
            elif raw.startswith(VIRTUAL_WORKSPACE_ROOT + "/"):
                rel = raw[len(VIRTUAL_WORKSPACE_ROOT) + 1 :]
            elif raw.startswith("/"):
                # Backward-compatible alias for bare `/...` paths (e.g. `/TODO.md`).
                # If it shares a non-root host prefix with self.cwd, strip that prefix
                # to gracefully handle hallucinated host project roots.
                cwd_parts = self.cwd.parts
                path_parts = Path(key).resolve().parts
                i = 0
                while i < len(cwd_parts) and i < len(path_parts) and cwd_parts[i] == path_parts[i]:
                    i += 1
                if i > 1 and i < len(path_parts):
                    rel = str(Path(*path_parts[i:]))
                elif i > 1:
                    rel = ""
                else:
                    rel = raw.lstrip("/")
            else:
                rel = raw

            full = (self.cwd / rel).resolve()
            try:
                full.relative_to(self.cwd)
            except ValueError:
                raise ValueError(f"Path:{full} outside root directory: {self.cwd}") from None
            return full

        # Call the original method for non-virtual mode
        return original_resolve_path(self, key)

    def patched_to_virtual_path(self, path: Path) -> str:
        rel = path.resolve().relative_to(self.cwd).as_posix()
        if rel == ".":
            return VIRTUAL_WORKSPACE_ROOT
        return f"{VIRTUAL_WORKSPACE_ROOT}/{rel}"

    # Apply the patches in memory
    FilesystemBackend._resolve_path = patched_resolve_path
    FilesystemBackend._to_virtual_path = patched_to_virtual_path
    FilesystemBackend._foundry_original_resolve_path = original_resolve_path
    FilesystemBackend._foundry_original_to_virtual_path = original_to_virtual_path
    FilesystemBackend._foundry_workspace_patched = True
    logger.info(
        "DeepAgents filesystem '/workspace' virtual root monkey-patch applied successfully."
    )
