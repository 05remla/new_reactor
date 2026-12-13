# ==========================================
# CORE CODING & WORKSPACE AGENT TOOLS
# ==========================================

def _resolve_workspace_path(path: str = "."):
    import os
    workspace = os.environ.get("DEEP_AGENTS_WORKING_DIR") or os.getcwd()
    expanded = os.path.expanduser(path)
    if os.path.isabs(expanded):
        return expanded
    return os.path.normpath(os.path.join(workspace, expanded))


# ==========================================
# EXTERNAL COMMAND POLICY (USER-CONTROLLED)
# ==========================================

def _get_command_policy_path():
    import os
    project_dir = os.path.dirname(os.path.realpath(__file__))
    default_path = os.path.join(project_dir, "command_policy.json")
    return os.path.realpath(os.environ.get("DEEP_AGENTS_COMMAND_POLICY", default_path))


def _is_protected_file(path: str) -> bool:
    import os
    real_target = os.path.realpath(path)
    protected = {
        _get_command_policy_path(),
        os.path.realpath(__file__),
    }
    return real_target in protected


def _load_command_policy():
    '''
        Internal helper (NOT an agent tool).
        Returns (policy_dict, error_message). Fails closed on missing/invalid policy.
    '''
    import os
    import json

    policy_path = _get_command_policy_path()
    if not os.path.isfile(policy_path):
        return (
            None,
            f"Blocked: Command policy file not found at '{policy_path}'. "
            f"A human operator must create it before shell commands can run."
        )

    try:
        with open(policy_path, "r", encoding="utf-8") as f:
            policy = json.load(f)
    except Exception as e:
        return (None, f"Blocked: Failed to parse command policy file: {str(e)}")

    if not isinstance(policy, dict):
        return (None, "Blocked: Command policy must be a JSON object.")

    mode = str(policy.get("mode", "")).strip().lower()
    if mode not in ("whitelist", "blacklist"):
        return (
            None,
            f"Blocked: Invalid policy mode '{mode}'. Must be 'whitelist' or 'blacklist'."
        )

    return (policy, "")


def _validate_command_policy(command: str):
    '''
        Internal helper (NOT an agent tool).
        Reads the user-controlled JSON policy file and returns:
            (allowed: bool, reason: str)
        Fails closed if the policy file is missing, invalid, or misconfigured.
    '''
    import os
    import shlex

    policy, err = _load_command_policy()
    if err:
        return (False, err)

    mode = str(policy.get("mode", "")).strip().lower()
    allow_ops = bool(policy.get("allow_shell_operators", False))

    cmd_stripped = command.strip()
    if not cmd_stripped:
        return (False, "Blocked: Empty command.")

    # Always block subshells, backticks, process substitution, and multi-line commands
    if any(tok in cmd_stripped for tok in ("$(", "`", "<(", ">(", "\n", "\r")):
        return (
            False,
            "Blocked: Subshells, backticks, process substitution, and multi-line commands are not permitted."
        )

    try:
        lexer = shlex.shlex(cmd_stripped, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError as e:
        return (False, f"Blocked: Malformed shell syntax ({str(e)}).")

    if not tokens:
        return (False, "Blocked: Empty command.")

    chain_ops = {";", "&&", "||", "|", "|&", "&"}
    redir_ops = {">", ">>", "<", "<<", "<>", ">&", "<&", "&>", "&>>"}
    grouping_ops = {"(", ")"}

    if not allow_ops:
        for tok in tokens:
            if tok in chain_ops or tok in redir_ops or tok in grouping_ops:
                return (
                    False,
                    f"Blocked: Shell operator '{tok}' is disabled by policy."
                )
        segments = [tokens]
    else:
        segments = []
        current = []
        for tok in tokens:
            if tok in grouping_ops:
                return (False, "Blocked: Subshell grouping '(' / ')' is not permitted.")
            if tok in chain_ops:
                if current:
                    segments.append(current)
                    current = []
            else:
                current.append(tok)
        if current:
            segments.append(current)
        if not segments:
            return (False, "Blocked: No executable command segments found.")

    def _matches_rule(seg_tokens: list, rules: list, allow_path_prefix: bool) -> bool:
        if not seg_tokens:
            return False

        cmd_bin = seg_tokens[0]
        if not allow_path_prefix and ("/" in cmd_bin or os.sep in cmd_bin):
            return False

        base_bin = os.path.basename(cmd_bin) if allow_path_prefix else cmd_bin
        normalized = " ".join([base_bin] + seg_tokens[1:])

        for rule in rules:
            try:
                rule_tokens = shlex.split(str(rule).strip())
            except ValueError:
                continue
            if not rule_tokens:
                continue
            rule_norm = " ".join(rule_tokens)
            # Match exact command or prefix on token boundary (e.g. "git status" or "pytest")
            if normalized == rule_norm or normalized.startswith(rule_norm + " "):
                return True
        return False

    if mode == "whitelist":
        whitelist = policy.get("whitelist", [])
        if not isinstance(whitelist, list) or not whitelist:
            return (False, "Blocked: Whitelist mode is active, but the whitelist is empty.")
        for seg_tokens in segments:
            if not _matches_rule(seg_tokens, whitelist, allow_path_prefix=False):
                return (
                    False,
                    f"Blocked by whitelist policy: '{' '.join(seg_tokens)}' is not in the approved command list."
                )
        return (True, "Allowed by whitelist.")

    # Blacklist mode
    blacklist = policy.get("blacklist", [])
    if not isinstance(blacklist, list):
        return (False, "Blocked: Malformed blacklist in policy file.")
    for seg_tokens in segments:
        if _matches_rule(seg_tokens, blacklist, allow_path_prefix=True):
            return (
                False,
                f"Blocked by blacklist policy: '{' '.join(seg_tokens)}' matches a restricted command."
            )
    return (True, "Allowed by blacklist.")


def read_file(file: str = "/example/file.py",
              start_line: int = 1,
              end_line: int = 200):
    '''
        DESCRIPTION:
            Reads a range of lines from a file and returns them with 1-indexed
            line numbers prepended. Use this instead of reading entire large
            files at once.
            **Always read the target section before calling `edit_file`.**
        ARGS:
            1. file: str = "/example/file.py" (absolute or workspace-relative path)
            2. start_line: int = 1 (1-indexed starting line number)
            3. end_line: int = 200 (1-indexed ending line number, inclusive)
        RETURNS:
            A string of line-numbered file contents followed by a system message
            indicating if more lines remain.
    '''
    import os

    target = _resolve_workspace_path(file)
    if not os.path.isfile(target):
        return f"Error: File not found: '{target}'"

    try:
        with open(target, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()

        total_lines = len(lines)
        if total_lines == 0:
            return f"File '{target}' is empty (0 lines)."

        start = max(1, int(start_line))
        end = min(total_lines, int(end_line))

        if start > total_lines:
            return (
                f"Error: start_line ({start}) exceeds total lines ({total_lines}) "
                f"in '{target}'."
            )
        if end < start:
            return f"Error: end_line ({end}) cannot be less than start_line ({start})."

        numbered = [
            f"{idx}: {lines[idx - 1].rstrip()}"
            for idx in range(start, end + 1)
        ]
        output = f"File: {target} (lines {start}-{end} of {total_lines})\n"
        output += "\n".join(numbered)

        if end < total_lines:
            next_start = end + 1
            next_end = min(total_lines, next_start + 199)
            output += (
                f"\n\n--- SYSTEM MESSAGE ---\n"
                f"Showing lines {start}-{end} of {total_lines}. "
                f"To read further, call `read_file` with start_line={next_start}, end_line={next_end}."
            )
        else:
            output += f"\n\n--- SYSTEM MESSAGE ---\nReached end of file ({total_lines} lines total)."

        return output
    except Exception as e:
        return f"Error reading file '{target}': {str(e)}"


def edit_file(file: str = "/example/file.py",
              old_text: str = "",
              new_text: str = "",
              replace_all: bool = False):
    '''
        DESCRIPTION:
            Performs a targeted search-and-replace edit on a file.
            CRITICAL: `old_text` must match the file content EXACTLY (including
            indentation and whitespace). If `old_text` matches multiple places,
            provide 2-3 additional surrounding lines or set `replace_all=True`.
            To create a brand-new file, pass `old_text=""` on a path that does
            not exist yet.
        ARGS:
            1. file: str = "/example/file.py" (absolute or workspace-relative path)
            2. old_text: str = "def foo():\n    pass" (exact block to replace)
            3. new_text: str = "def foo():\n    return 42" (replacement block)
            4. replace_all: bool = False (set True to replace every occurrence)
        RETURNS:
            Status string confirming the edit, or a detailed self-correcting error message.
    '''
    import os

    target = _resolve_workspace_path(file)
    if _is_protected_file(target):
        return f"Error: Modifying protected file '{target}' is prohibited."

    try:
        # Allow creating a new file when old_text is empty and file doesn't exist
        if not os.path.exists(target):
            if old_text == "":
                parent = os.path.dirname(target)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                with open(target, "w", encoding="utf-8") as f:
                    f.write(new_text)
                return f"Successfully created new file '{target}' ({len(new_text.splitlines())} lines)."
            return f"Error: File not found: '{target}'. To create a new file, pass old_text=''."

        if not os.path.isfile(target):
            return f"Error: Path exists but is not a file: '{target}'"

        if old_text == "":
            return (
                f"Error: File '{target}' already exists and `old_text` is empty. "
                f"Provide the exact `old_text` block you want to replace."
            )

        with open(target, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        match_count = content.count(old_text)
        if match_count == 0:
            return (
                f"Error: `old_text` not found in '{target}'. "
                f"Verify exact whitespace/indentation by calling `read_file` first."
            )

        if match_count > 1 and not replace_all:
            match_lines = []
            search_pos = 0
            while True:
                idx = content.find(old_text, search_pos)
                if idx == -1:
                    break
                line_num = content.count("\n", 0, idx) + 1
                match_lines.append(str(line_num))
                search_pos = idx + len(old_text)

            return (
                f"Error: `old_text` matched {match_count} locations in '{target}' "
                f"(starting at lines: {', '.join(match_lines)}). "
                f"Include 2-3 more surrounding lines to make it unique, or set replace_all=True."
            )

        updated = content.replace(old_text, new_text) if replace_all else content.replace(old_text, new_text, 1)

        with open(target, "w", encoding="utf-8") as f:
            f.write(updated)

        replaced_n = match_count if replace_all else 1
        return f"Successfully edited '{target}' ({replaced_n} replacement(s) applied)."
    except Exception as e:
        return f"Error editing file '{target}': {str(e)}"


def grep_search(query: str = "def main",
                directory: str = ".",
                file_glob: str = "",
                case_sensitive: bool = False,
                max_results: int = 50):
    '''
        DESCRIPTION:
            Searches across files in a directory for a text or regex pattern,
            returning matching file paths, line numbers, and lines.
            Uses `ripgrep` (`rg`) if available, with an automatic pure-Python fallback.
            Respects common ignored directories (.git, node_modules, __pycache__, .venv).
        ARGS:
            1. query: str = "def main" (text or regex pattern to search for)
            2. directory: str = "." (workspace-relative or absolute directory to search)
            3. file_glob: str = "*.py" (optional glob filter, e.g. "*.py" or "*.ts")
            4. case_sensitive: bool = False (set True for exact case matching)
            5. max_results: int = 50 (maximum number of matching lines to return)
        RETURNS:
            A string listing matches as `path:line_number: content`, capped at `max_results`.
    '''
    import os
    import re
    import shutil
    import fnmatch
    import subprocess as sp

    target_dir = _resolve_workspace_path(directory)
    if not os.path.exists(target_dir):
        return f"Error: Directory not found: '{target_dir}'"

    try:
        rg_path = shutil.which("rg")
        matches = []
        truncated = False

        if rg_path:
            cmd = [rg_path, "--line-number", "--no-heading", "--color=never"]
            if not case_sensitive:
                cmd.append("--ignore-case")
            if file_glob:
                cmd.extend(["--glob", file_glob])
            cmd.extend(["--", query, target_dir])

            proc = sp.run(cmd, capture_output=True, text=True, timeout=15)
            if proc.returncode not in (0, 1):  # 1 = no matches found
                return f"Error running ripgrep: {proc.stderr.strip()}"

            all_lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
            if len(all_lines) > max_results:
                truncated = True
                matches = all_lines[:max_results]
            else:
                matches = all_lines
        else:
            # Pure-Python fallback
            ignore_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}
            flags = 0 if case_sensitive else re.IGNORECASE
            pattern = re.compile(query, flags)

            for root, dirs, files in os.walk(target_dir):
                dirs[:] = [d for d in dirs if d not in ignore_dirs]
                for fname in files:
                    if file_glob and not fnmatch.fnmatch(fname, file_glob):
                        continue
                    fpath = os.path.join(root, fname)
                    try:
                        with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                            for idx, line in enumerate(f, 1):
                                if pattern.search(line):
                                    matches.append(f"{fpath}:{idx}: {line.rstrip()}")
                                    if len(matches) >= max_results:
                                        truncated = True
                                        break
                    except Exception:
                        continue
                    if truncated:
                        break
                if truncated:
                    break

        if not matches:
            return f"No matches found for '{query}' in '{target_dir}'."

        output = "\n".join(matches)
        if truncated:
            output += (
                f"\n\n--- SYSTEM MESSAGE ---\n"
                f"Results truncated at {max_results} matches. "
                f"Narrow `directory`, add a `file_glob`, or refine `query`."
            )
        return output
    except Exception as e:
        return f"Error executing grep_search: {str(e)}"


def find_files(pattern: str = "*",
               directory: str = ".",
               max_results: int = 100):
    '''
        DESCRIPTION:
            Finds files matching a glob pattern within a directory tree.
            Skips noisy directories (.git, node_modules, __pycache__, .venv).
            Use this to orient yourself in an unfamiliar codebase before reading files.
        ARGS:
            1. pattern: str = "*.py" (glob filename pattern, e.g. "*config*.json")
            2. directory: str = "." (workspace-relative or absolute root directory)
            3. max_results: int = 100 (maximum number of file paths to return)
        RETURNS:
            A newline-separated string of matching file paths.
    '''
    import os
    import fnmatch

    target_dir = _resolve_workspace_path(directory)
    if not os.path.isdir(target_dir):
        return f"Error: Directory not found: '{target_dir}'"

    ignore_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}
    found = []
    truncated = False

    try:
        for root, dirs, files in os.walk(target_dir):
            dirs[:] = sorted([d for d in dirs if d not in ignore_dirs])
            for fname in sorted(files):
                if fnmatch.fnmatch(fname, pattern):
                    found.append(os.path.join(root, fname))
                    if len(found) >= max_results:
                        truncated = True
                        break
            if truncated:
                break

        if not found:
            return f"No files matching '{pattern}' found in '{target_dir}'."

        output = "\n".join(found)
        if truncated:
            output += (
                f"\n\n--- SYSTEM MESSAGE ---\n"
                f"Results truncated at {max_results} files. "
                f"Use a more specific `pattern` or narrow `directory`."
            )
        return output
    except Exception as e:
        return f"Error finding files: {str(e)}"


def run_command(command: str = "ls -la",
                working_dir: str = ".",
                timeout: int = 30,
                max_output_chars: int = 8000):
    '''
        DESCRIPTION:
            Executes a shell command subject to the system's external command
            policy (whitelist or blacklist). Returns the exit code, stdout, and
            stderr with automatic output truncation.
            **Do NOT run interactive commands (e.g. vim, top, less) or unbounded daemons.**
        ARGS:
            1. command: str = "ls -la" (shell command to execute)
            2. working_dir: str = "." (workspace-relative or absolute working directory)
            3. timeout: int = 30 (max execution time in seconds)
            4. max_output_chars: int = 8000 (max characters returned from combined output)
        RETURNS:
            A formatted string containing the exit code and command output,
            or a policy rejection message if the command is not permitted.
    '''
    import os
    import shlex
    import subprocess as sp

    allowed, reason = _validate_command_policy(command)
    if not allowed:
        return reason

    cwd = _resolve_workspace_path(working_dir)
    if not os.path.isdir(cwd):
        return f"Error: Working directory not found: '{cwd}'"

    policy, err = _load_command_policy()
    if err:
        return err
    allow_ops = bool(policy.get("allow_shell_operators", False))

    try:
        if allow_ops:
            proc = sp.run(
                command,
                shell=True,
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=int(timeout),
            )
        else:
            proc = sp.run(
                shlex.split(command),
                shell=False,
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=int(timeout),
            )

        combined = ""
        if proc.stdout:
            combined += f"STDOUT:\n{proc.stdout}"
        if proc.stderr:
            if combined:
                combined += "\n"
            combined += f"STDERR:\n{proc.stderr}"
        if not combined.strip():
            combined = "(no output)"

        if len(combined) > max_output_chars:
            head_len = int(max_output_chars * 0.4)
            tail_len = int(max_output_chars * 0.6)
            omitted = len(combined) - head_len - tail_len
            combined = (
                f"{combined[:head_len]}\n\n"
                f"--- SYSTEM MESSAGE: Omitted {omitted} characters from middle of output ---\n\n"
                f"{combined[-tail_len:]}"
            )

        return f"Exit Code: {proc.returncode}\nCWD: {cwd}\n{combined}"
    except sp.TimeoutExpired:
        return (
            f"Error: Command timed out after {timeout}s: `{command}`. "
            f"Increase `timeout` or narrow the command."
        )
    except Exception as e:
        return f"Error executing command: {str(e)}"


# ==========================================
# SYSTEM DIAGNOSTICS & /var/log TOOLS
# ==========================================

def check_ram_usage():
    '''
        DESCRIPTION:
            Checks system RAM and swap usage by reading `/proc/meminfo`
            (with `free -h` fallback). Returns total, used, available,
            cached, and swap memory along with utilization percentages.
        ARGS:
            None
        RETURNS:
            A formatted string summarizing RAM and swap utilization.
    '''
    import os
    import subprocess as sp

    try:
        if os.path.isfile("/proc/meminfo"):
            mem = {}
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    parts = line.split(":")
                    if len(parts) == 2:
                        key = parts[0].strip()
                        val_kb = int(parts[1].strip().split()[0])
                        mem[key] = val_kb

            def _fmt(kb):
                gb = kb / (1024 * 1024)
                return f"{gb:.2f} GB" if gb >= 1 else f"{kb / 1024:.1f} MB"

            total = mem.get("MemTotal", 0)
            avail = mem.get("MemAvailable", mem.get("MemFree", 0))
            used = max(0, total - avail)
            cached = mem.get("Cached", 0) + mem.get("Buffers", 0)
            swap_total = mem.get("SwapTotal", 0)
            swap_free = mem.get("SwapFree", 0)
            swap_used = max(0, swap_total - swap_free)

            pct_used = (used / total * 100) if total else 0.0
            swap_pct = (swap_used / swap_total * 100) if swap_total else 0.0

            return (
                f"RAM Usage ({pct_used:.1f}% used):\n"
                f"  Total:     {_fmt(total)}\n"
                f"  Used:      {_fmt(used)}\n"
                f"  Available: {_fmt(avail)}\n"
                f"  Buf/Cache: {_fmt(cached)}\n"
                f"Swap Usage ({swap_pct:.1f}% used):\n"
                f"  Total:     {_fmt(swap_total)}\n"
                f"  Used:      {_fmt(swap_used)}\n"
                f"  Free:      {_fmt(swap_free)}"
            )

        proc = sp.run(["free", "-h"], capture_output=True, text=True, timeout=5)
        if proc.returncode != 0:
            return f"Error running free: {proc.stderr.strip()}"
        return proc.stdout.strip()
    except Exception as e:
        return f"Error checking RAM usage: {str(e)}"


def list_processes(sort_by: str = "mem",
                   filter_name: str = "",
                   limit: int = 25):
    '''
        DESCRIPTION:
            Lists running processes sorted by memory or CPU usage.
            Optionally filters by process name or command substring.
        ARGS:
            1. sort_by: str = "mem" (valid options: "mem", "cpu", "pid")
            2. filter_name: str = "" (optional case-insensitive substring filter, e.g. "python")
            3. limit: int = 25 (maximum number of processes to return)
        RETURNS:
            A formatted table string of matching processes (PID, USER, %CPU, %MEM, RSS, STAT, COMMAND).
    '''
    import subprocess as sp

    sort_map = {
        "mem": "-%mem",
        "cpu": "-%cpu",
        "pid": "pid",
    }
    sort_flag = sort_map.get(sort_by.lower())
    if not sort_flag:
        return f"Error: Invalid sort_by '{sort_by}'. Valid options are: {list(sort_map.keys())}"

    try:
        cmd = ["ps", "-eo", "pid,user,%cpu,%mem,rss,stat,args", f"--sort={sort_flag}"]
        proc = sp.run(cmd, capture_output=True, text=True, timeout=10)
        if proc.returncode != 0:
            return f"Error running ps: {proc.stderr.strip()}"

        lines = proc.stdout.splitlines()
        if not lines:
            return "No processes returned."

        header = lines[0]
        rows = lines[1:]

        if filter_name:
            needle = filter_name.lower()
            rows = [r for r in rows if needle in r.lower()]

        if not rows:
            return f"No running processes matching '{filter_name}'."

        total_matched = len(rows)
        capped = rows[:int(limit)]
        output = header + "\n" + "\n".join(capped)

        if total_matched > len(capped):
            output += (
                f"\n\n--- SYSTEM MESSAGE ---\n"
                f"Showing top {len(capped)} of {total_matched} processes (sorted by {sort_by}). "
                f"Use `filter_name` or increase `limit` to inspect more."
            )
        return output
    except Exception as e:
        return f"Error listing processes: {str(e)}"


def check_firewall_status():
    '''
        DESCRIPTION:
            Checks the status and active rules of installed Linux firewall
            backends (ufw, firewalld, nftables, iptables) in read-only mode.
        ARGS:
            None
        RETURNS:
            A string reporting status/rules for each detected firewall utility,
            or notes if elevated permissions are required.
    '''
    import shutil
    import subprocess as sp

    checks = [
        ("ufw", ["ufw", "status", "verbose"]),
        ("firewall-cmd", ["firewall-cmd", "--state"]),
        ("firewall-cmd (rules)", ["firewall-cmd", "--list-all"]),
        ("nft", ["nft", "list", "ruleset"]),
        ("iptables", ["iptables", "-L", "-n", "-v"]),
    ]

    results = []
    detected_any = False

    for label, cmd in checks:
        if not shutil.which(cmd[0]):
            continue
        detected_any = True
        try:
            proc = sp.run(cmd, capture_output=True, text=True, timeout=10)
            stdout = proc.stdout.strip()
            stderr = proc.stderr.strip()

            if proc.returncode == 0:
                body = stdout if stdout else "(empty ruleset)"
                if len(body) > 4000:
                    body = body[:4000] + "\n... [truncated]"
                results.append(f"=== {label} ===\n{body}")
            else:
                msg = stderr or stdout or f"exit code {proc.returncode}"
                if "permission denied" in msg.lower() or "must be root" in msg.lower() or "need to be root" in msg.lower():
                    results.append(f"=== {label} ===\nRequires root/sudo privileges to read rules ({msg}).")
                else:
                    results.append(f"=== {label} ===\nUnavailable/Inactive: {msg}")
        except Exception as e:
            results.append(f"=== {label} ===\nError: {str(e)}")

    if not detected_any:
        return "No standard Linux firewall binaries (ufw, firewall-cmd, nft, iptables) found in PATH."

    return "\n\n".join(results)


def read_var_log(log_file: str = "list",
                 query: str = "",
                 tail_lines: int = 100):
    '''
        DESCRIPTION:
            Safely inspects log files inside `/var/log`.
            Pass `log_file="list"` to see available log files in `/var/log`.
            Supports optional substring filtering (`query`) and line capping
            (`tail_lines`) to protect context window size.
            CRITICAL: Strictly restricted to `/var/log` (path traversal blocked).
        ARGS:
            1. log_file: str = "syslog" (path relative to /var/log, e.g. "auth.log" or "nginx/error.log", or "list")
            2. query: str = "" (optional case-insensitive filter string, e.g. "error")
            3. tail_lines: int = 100 (number of most recent matching lines to return)
        RETURNS:
            A string listing available `/var/log` files or the requested tail of log lines.
    '''
    import os
    from collections import deque

    base_dir = os.path.realpath("/var/log")
    if not os.path.isdir(base_dir):
        return "Error: `/var/log` directory does not exist on this system."

    # List available log files
    if log_file.strip().lower() == "list":
        found = []
        try:
            for root, dirs, files in os.walk(base_dir):
                dirs.sort()
                for fname in sorted(files):
                    rel = os.path.relpath(os.path.join(root, fname), base_dir)
                    found.append(rel)
                    if len(found) >= 150:
                        break
                if len(found) >= 150:
                    break
            output = "Available files in /var/log:\n" + "\n".join(found)
            if len(found) >= 150:
                output += "\n\n--- SYSTEM MESSAGE ---\nListing truncated at 150 files."
            return output
        except Exception as e:
            return f"Error listing /var/log: {str(e)}"

    # Resolve and enforce /var/log boundary
    cleaned = log_file.lstrip("/")
    if cleaned.startswith("var/log/"):
        cleaned = cleaned[len("var/log/"):]
    target = os.path.realpath(os.path.join(base_dir, cleaned))

    if not (target == base_dir or target.startswith(base_dir + os.sep)):
        return f"Error: Access denied. '{log_file}' resolves outside `/var/log`."

    if not os.path.isfile(target):
        return f"Error: Log file not found: '{target}'. Call `read_var_log(log_file='list')` to see available files."

    try:
        cap = max(1, int(tail_lines))
        buffer = deque(maxlen=cap)
        needle = query.lower() if query else ""
        total_matched = 0

        with open(target, "r", encoding="utf-8", errors="replace") as f:
            for idx, line in enumerate(f, 1):
                if not needle or needle in line.lower():
                    total_matched += 1
                    buffer.append(f"{idx}: {line.rstrip()}")

        if not buffer:
            return f"No lines matched query '{query}' in '{target}'."

        output = f"Log: {target}\n" + "\n".join(buffer)
        if total_matched > len(buffer):
            output += (
                f"\n\n--- SYSTEM MESSAGE ---\n"
                f"Showing the last {len(buffer)} of {total_matched} matching lines. "
                f"Narrow `query` or increase `tail_lines` to see more."
            )
        return output
    except PermissionError:
        return (
            f"Error: Permission denied reading '{target}'. "
            f"Your user may need `adm` group membership or elevated privileges."
        )
    except Exception as e:
        return f"Error reading log file '{target}': {str(e)}"

