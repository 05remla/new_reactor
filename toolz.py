'''
 [ ] make your own tool tool
 [ ] do agents need all those memory tools
 [ ] documentation
 [ ] code refactoring and cleanup
 [ ] add journalctl tool
 [ ] add /var/log tool
 [ ] system diagnostics
     [ ] checking RAM usage
     [ ] processes
     [ ] firewalls
'''
# Temporary cache for interactive web searching
LAST_SEARCH_RESULTS = []
LAST_SEARCH_METADATA = []

# Default search engine backends passed to DDGS().text(..., backend=...).
# Available ddgs text backends:
#   bing, brave, duckduckgo, google, grokipedia, mojeek, startpage, wikipedia, yahoo, yandex
# Special values: "auto" (shuffles all backends) or "all".
# Note: "mojeek" is excluded by default because its /go/v1/... redirect links are session-bound
# and frequently return 404 when fetched later by the headless browser scraper.
# To change the default backends, edit DEFAULT_SEARCH_BACKENDS below (comma-separated string)
# or pass `backend=...` directly to `_ddgs_text_search`.
DEFAULT_SEARCH_BACKENDS = "duckduckgo,google,yahoo"


def _normalize_search_url(url: str) -> str:
    """Normalize search result / scrape URLs into valid http(s) URLs, or return '' if invalid."""
    if not isinstance(url, str):
        return ""
    url = url.strip()
    if not url:
        return ""
    if url.startswith("/go/v1/"):
        url = f"https://www.mojeek.com{url}"
    elif url.startswith("//"):
        url = f"https:{url}"
    from urllib.parse import urlparse
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    return url


def _ddgs_text_search(
    query: str,
    page: int = 1,
    max_results: int = 10,
    backend: str = DEFAULT_SEARCH_BACKENDS,
) -> list[dict]:
    """Run a DDGS text search and return results with normalized http(s) hrefs."""
    from ddgs import DDGS
    raw_results = list(
        DDGS().text(
            query,
            safesearch="off",
            page=page,
            max_results=max_results,
            backend=backend,
        )
    )
    results = []
    for res in raw_results:
        norm_href = _normalize_search_url(res.get('href', ''))
        if norm_href:
            res_copy = dict(res)
            res_copy['href'] = norm_href
            results.append(res_copy)
    return results


def _is_error_or_404_page(text: str) -> bool:
    """Return True if scraped page text looks empty, an error, or a 404/not-found page."""
    if not isinstance(text, str):
        return True
    stripped = text.strip()
    if not stripped:
        return True
    lower = stripped.lower()
    if lower.startswith("error") or lower.startswith("invalid url"):
        return True
    if "emotionsdemo" in lower and "404" in lower:
        return True
    if len(stripped) < 600 and "404" in lower and any(
        marker in lower
        for marker in (
            "page not found",
            "can't seem to find the page",
            "cannot find the page",
            "page you are looking for",
            "not found",
        )
    ):
        return True
    return False


def interactive_web_search(query: str, page: int = 1, max_results: int = 10):
    '''
        DESCRIPTION:
            Search the web and return a numbered list of results.
            The results are cached internally. You MUST follow up by
            calling `scrape_indexed_urls` with the indices of the pages
            you want to read. 
            **If you call interactive_web_search back to back you lose 
            the ability to retrieve data for the previous search 
            because scrape_indexed_urls needs to be called immidiatly 
            after interactive_web_search.**
            **If you need to search further because you haven't found 
            the desired results, incramentally add 1 to the page
            arg to return the next results from page N** 

        ARGS:
            1. query: str = "your search query"
            2. page: int = 1
            3. max_results: int = 10

        RETURNS:
            A string listing the enumerated search results and instructions on how to read them.
    '''
    global LAST_SEARCH_RESULTS, LAST_SEARCH_METADATA
    try:
        results = _ddgs_text_search(query, page=page, max_results=max_results)
        LAST_SEARCH_RESULTS = [res['href'] for res in results]
        LAST_SEARCH_METADATA = results
        
        output = f"Search Results for '{query}':\n\n"
        for i, res in enumerate(results):
            output += f"[{i}] {res.get('title', 'No Title')} - {res.get('href', '')}\n"
            output += f"    {res.get('body', '')}\n\n"
            
        output += "SYSTEM INSTRUCTION: To read the full content of any of these pages, you MUST now call the `scrape_indexed_urls` tool and provide a list of index numbers (e.g., [0, 1])."
        return output
    except Exception as e:
        return (
            f"Error executing web search: {str(e)}. "
            "Please try calling `interactive_web_search` again (or slightly rephrase your query) "
            "— transient search errors often succeed on retry."
        )


def get_date_and_time():
    '''
        DESCRIPTION:
            retrieves current date and time

        ARGS:
            None

        RETURNS:
            A string of the current date and time
    '''
    from datetime import datetime
    return(datetime.ctime(datetime.now()))


def scrape_indexed_urls(indices: list):
    '''
        DESCRIPTION:
            Takes a list of integer indices (e.g. [0, 2]) corresponding to the results
            from your last `interactive_web_search` call. It scrapes the HTML of those
            URLs and returns the text data.

        ARGS:
            1. indices: list = [0, 1]

        RETURNS:
            A string containing the combined scraped data for all requested indices.
    '''
    import json
    global LAST_SEARCH_RESULTS, LAST_SEARCH_METADATA
    
    if not LAST_SEARCH_RESULTS:
        return "Error: No search results found in cache. You must run `interactive_web_search` first."
        
    output_data = {}
    for idx in indices:
        try:
            idx = int(idx)
            if 0 <= idx < len(LAST_SEARCH_RESULTS):
                url = LAST_SEARCH_RESULTS[idx]
                if 'youtube.com' in url:
                    output_data[url] = "Skipped YouTube URL (cannot be text-scraped effectively)."
                    continue
                scraped = simple_web_scraper(url, max_data=5000)
                try:
                    scraped_dict = json.loads(scraped)
                    content = scraped_dict.get('html', 'No content retrieved.')
                except Exception:
                    content = scraped

                meta = (
                    LAST_SEARCH_METADATA[idx]
                    if idx < len(LAST_SEARCH_METADATA)
                    else None
                )
                snippet_block = ""
                if isinstance(meta, dict):
                    title = (meta.get('title') or '').strip()
                    body = (meta.get('body') or '').strip()
                    if title or body:
                        snippet_block = f"Title: {title}\nSnippet: {body}"

                if _is_error_or_404_page(content):
                    if snippet_block:
                        output_data[f"[{idx}] {url}"] = (
                            f"[Scrape failed or returned 404/error page; using search snippet]\n{snippet_block}"
                        )
                    else:
                        output_data[f"[{idx}] {url}"] = content
                else:
                    if snippet_block:
                        output_data[f"[{idx}] {url}"] = (
                            f"[Search Snippet]\n{snippet_block}\n\n[Scraped Content]\n{content}"
                        )
                    else:
                        output_data[f"[{idx}] {url}"] = content
            else:
                output_data[f"[{idx}]"] = "Error: Index out of bounds."
        except Exception as e:
            output_data[str(idx)] = f"Error processing index: {str(e)}"
            
    return json.dumps(output_data, indent=2, ensure_ascii=False)


def simple_web_search(query: str = 'query here',
                      max_results: int = 10,
                      urls_only: bool = False):
    '''
        DESCRIPTION:
             conduct a simple web search using duckduckgo search engine.
            Its recommended that this tool be called prior to calling
            `simple_web_scraper` tool, to survey the information space before
            attempting to extract data/information.

        ARGS:
            1. query: str = "breaking news"
            2. max_results: int = 10
            3. urls_only: bool = False

        RETURNS:
            JSON string representing a list of dictionaries.
            each dict represent one result in the form of:
            'title': title, 'href': url, 'body': result synopsis
            [{"title": "...", "href": "...", "body": "..."}]
    '''
    import json
    try:
        results = _ddgs_text_search(query, page=1, max_results=max_results)
        return json.dumps(results, ensure_ascii=False)
    except Exception as e:
        return json.dumps([{'title': 'Error', 'href': '', 'body': f'Error executing web search: {str(e)}'}])


def simple_web_scraper(url: str = 'http://www.google.com',
                       max_data: int = 3000):
    '''
        DESCRIPTION:
            scrape a URL and return its HTML body. Commonly called
            following a `simple_web_search` tool call to extract more/all
            applicable  data.

        ARGS:
            1. url: str = "http://www.google.com"
            2. max_data = 3000 (no more than 3000 characters in this case)

        RETURNS:
            JSON string representing a dict containing data of scraped URL with keys:
            {"title": "...", "html": "...", "href": "..."}.
    '''
    import json
    normalized_url = _normalize_search_url(url)
    if not normalized_url:
        return json.dumps({'title': 'Error', 'href': url, 'html': f'Invalid URL (expected http:// or https://): {url}'})
    url = normalized_url

    browser = None
    try:
        from automata_browser import auto_browser
        browser = auto_browser.web_manager.Browser()
        browser.createBrowserInstance(headless=True)
        # double call is a workaround
        # nil = browser.retrieve(url)
        data = browser.retrieve(url)
        data['html'] = data.get('html', '')[:max_data]
        return json.dumps(data, ensure_ascii=False)
    except Exception as e:
        return json.dumps({'title': 'Error', 'href': url, 'html': f'{str(e)}'})
    finally:
        if browser is not None:
            try:
                browser.quit()
            except Exception:
                pass


def bulk_web_search(subject: str = '$YOUR QUERY HERE',
                    max_scrapes: int = 4,
                    max_data: int = 3000,
                    debug: bool = False):
    '''
        DESCRIPTION:
             Conduct research given a subject/query, using the internet.
            This tool is the best option for all scenarios requiring more
            fidelity then a simple web search/scrape.

        ARGS:
            1. query: str = "what is the copilotkit?"
            2. max_scrapes: int = 4
            3. max_data = 3000 (no more than 3000 characters of html in this case)

        RETURNS:
            JSON string representing a dict of URL keys whose values are the HTML body of
            the associated URL/key.
    '''
    import json
    html_dict = simple_web_search(subject, max_results=max_scrapes, urls_only=True)
    if isinstance(html_dict, str):
        try:
            html_dict = json.loads(html_dict)
        except Exception:
            html_dict = []

    data = {}
    for item in html_dict:
        url = item.get('href', '')
        if not url: continue
        if 'youtube.com' in url:
            print(f'skipping {url}...')
            continue
        if debug:
            print(url)
        try:
            html = simple_web_scraper(url, max_data)
            if isinstance(html, str):
                html = json.loads(html)
            data[url] = html.get('html', '')
        except Exception as e:
            data[url] = f"Error: {e}"

    return json.dumps(data, ensure_ascii=False)


def file_contents_search(file: str = '/example/file.txt',
                     query: str = 'query here'):
    '''
        DESCRIPTION:
             searches a file for [query] and returns a list of line
            numbers and its matching content if present.

        ARGS:
            1. file: str = '/example/file.txt'
            2. query: str = 'green'

        RETURNS:
            Python list of results in the form of strings as line number and
            coorisponding contents
            ['21. he saw the green lizard', '98. the greenest salad']
    '''
    indx = 0
    ret = []
    try:
        with open(file, encoding="utf-8") as File:
            for line in File.readlines():
                indx += 1
                if query in line:
                    ret.append(f"line {indx}: {line}")
    except Exception as e:
        return [f"Error accessing file: {str(e)}"]

    return(ret)


def py_syntax_checker(file: str = "/example/file.py"):
    '''
        DESCRIPTION:
             Have py_compile check the syntax of $file. With full error tracing,
            this tool makes checking/debugging python syntax easy.

        ARGS:
            1. file: str = "/file/example.py"

        RETURNS:
             Python trace if errors were encountered, otherwise a descriptor to the
            compiled file.
    '''
    import py_compile
    import os
    
    if os.path.isfile(file):
        return(py_compile.compile(file))
    else:
        return(f"{file}: not found")


def write_to_scratchpad(note: str = "Add milk to grocery list."):
    '''
        DESCRIPTION:
             Writes or appends a note to your short-term scratchpad.
             Use this to track plans, intermediate thoughts, and task states.

        ARGS:
            1. note: str = "User wants me to find 3 things."
             
        RETURNS:
             Status string
    '''
    import os
    import json

    workspace = os.environ.get("DEEP_AGENTS_WORKING_DIR")
    path = os.path.join(workspace, 'scratchpad.json')

    try:
        data = []
        if os.path.exists(path):
            with open(path, 'r') as f:
                data = json.load(f)
        if not isinstance(data, list): data = []
        data.append(note)
        with open(path, 'w') as f:
            json.dump(data, f, indent=4)
        return f"Successfully added note to scratchpad."
    except Exception as e:
        return f"Error writing to scratchpad: {e}"


def clear_scratchpad():
    '''
        DESCRIPTION:
             Clears all notes from the scratchpad. Use this when a task is finished.
             
        RETURNS:
             Status string
    '''
    import os

    workspace = os.environ.get("DEEP_AGENTS_WORKING_DIR")
    path = os.path.join(workspace, 'scratchpad.json')

    try:
        if os.path.exists(path):
            os.remove(path)
        return "Scratchpad cleared."
    except Exception as e:
        return f"Error clearing scratchpad: {e}"


def _load_active_config():
    from config_manager import ConfigManager
    return ConfigManager().config


def store_long_term_memory(namespace: str = "user", key: str = "theme", value: str = "dark"):
    '''
        DESCRIPTION:
             Stores a fact or preference in long-term memory. This memory persists across sessions.

        ARGS:
            1. namespace: str = "user_preferences" (the category)
               **valid namespaces are: ["user_preferences"]**
            2. key: str = "theme" (the specific item)
            3. value: str = "dark" (the value to remember)
             
        RETURNS:
             Status string
    '''
    import os
    import json

    valid_namespaces = ['user','system','project','task_state','session_context']
    if not namespace.lower() in valid_namespaces:
        return(f'{namespace}: not a valid namespace\nvalid namespaces are {valid_namespaces}')

    config = _load_active_config()
    use_semantic = config.get("use_semantic_ltm", False)

    if use_semantic:
        try:
            import semantic_memory
            return semantic_memory.store_memory(namespace, key, value, config)
        except Exception as e:
            return f"Error storing semantic memory: {e}"

    # Classic flat JSON memory store
    workspace = os.environ.get("DEEP_AGENTS_WORKING_DIR")
    path = os.path.join(workspace, 'memory_store.json')

    try:
        data = {}
        if os.path.exists(path):
            with open(path, 'r') as f:
                data = json.load(f)
                
        if namespace not in data:
            data[namespace] = {}
            
        data[namespace][key] = value
        
        with open(path, 'w') as f:
            json.dump(data, f, indent=4)
        return f"Stored {key}='{value}' in namespace '{namespace}'"
    except Exception as e:
        return f"Error storing memory: {e}"


def get_long_term_memory(namespace: str = "user", key: str = "theme"):
    '''
        DESCRIPTION:
             Retrieves a specific stored fact from long-term memory.

        ARGS:
            1. namespace: str = "user_preferences"
            2. key: str = "theme"
             
        RETURNS:
             The value stored, or an error/not found message.
    '''
    import os
    import json

    config = _load_active_config()
    use_semantic = config.get("use_semantic_ltm", False)

    if use_semantic:
        try:
            import semantic_memory
            threshold = config.get("semantic_ltm_threshold", 0.55)
            matches = semantic_memory.search_memories(namespace, key, config, limit=3, threshold=threshold)
            if not matches:
                return f"No semantically similar memories found in namespace '{namespace}' for query '{key}'."
            
            results = []
            for m in matches:
                results.append(f"[{m['key']}] (similarity: {m['score']:.2f}): {m['value']}")
            return "\n".join(results)
        except Exception as e:
            return f"Error searching semantic memory: {e}"

    # Classic flat JSON memory store
    workspace = os.environ.get("DEEP_AGENTS_WORKING_DIR")
    path = os.path.join(workspace, 'memory_store.json')

    try:
        if not os.path.exists(path):
            return "Memory store is empty."
            
        with open(path, 'r') as f:
            data = json.load(f)
            
        if namespace in data and key in data[namespace]:
            return str(data[namespace][key])
        else:
            return f"Key '{key}' not found in namespace '{namespace}'."
    except Exception as e:
        return f"Error reading memory: {e}"


def list_memory_namespaces():
    '''
        DESCRIPTION:
             Lists all available namespaces and keys in long-term memory. Use this to survey what memories exist.
             
        RETURNS:
             A JSON string representing the structure of stored memory.
    '''
    import os
    import json

    config = _load_active_config()
    use_semantic = config.get("use_semantic_ltm", False)

    if use_semantic:
        try:
            import semantic_memory
            structure = semantic_memory.list_namespaces()
            return json.dumps(structure)
        except Exception as e:
            return f"Error reading semantic memory namespaces: {e}"

    # Classic flat JSON memory store
    workspace = os.environ.get("DEEP_AGENTS_WORKING_DIR")
    path = os.path.join(workspace, 'memory_store.json')

    try:
        if not os.path.exists(path):
            return "Memory store is empty."
            
        with open(path, 'r') as f:
            data = json.load(f)
            
        # Return keys without values to just give the structure
        structure = {ns: list(keys.keys()) for ns, keys in data.items()}
        return json.dumps(structure)
    except Exception as e:
        return f"Error reading memory namespaces: {e}"


def analyze_journal_logs(query: str = "", journalctl_args: list[str] = None, start_chunk: int = 1, max_chunks: int = 5, **kwargs):
    '''
        DESCRIPTION: 
             A tool that queries systemd journal logs (`journalctl`) and returns paginated output.
             You can search for specific keywords or regex patterns using `query`, and/or provide
             explicit `journalctl_args` to filter by service (-u), time (--since), priority (-p), or boot (-b).
             If no arguments are provided, it defaults to the current boot's most recent logs.

        ARGS:
            1. query: str = "" (Optional keyword, phrase, or regex pattern to search for in log messages, e.g. "oom", "failed to start", "segfault", or "nginx")
            2. journalctl_args: list[str] | str = None (Optional list or string of journalctl flags, e.g. ['-b', '-u', 'docker', '-p', 'err'] or "-b --since '1 hour ago'")
            3. start_chunk: int = 1 (The chunk number to start reading from, 1-indexed)
            4. max_chunks: int = 5 (The maximum number of chunks to return in this call, 500 lines per chunk)

        RETURNS:
             A formatted string of log lines for the requested chunks, followed by pagination info.

        EXAMPLES:
            - Find recent errors/failures across the current boot:
              analyze_journal_logs(query="error|fail|panic", journalctl_args=['-b', '-p', 'err'])
            - Check logs for a specific service in the last 2 hours:
              analyze_journal_logs(journalctl_args=['-u', 'tailscaled', '--since=-2 hours'])
            - Search for out of memory (OOM) killer events:
              analyze_journal_logs(query="oom-killer|out of memory")
            - Check the last 100 log lines from the current boot:
              analyze_journal_logs(journalctl_args=['-b', '-n', '100'])
    '''
    import subprocess as sp
    import shlex
    import re

    if journalctl_args is None and 'v__args' in kwargs:
        journalctl_args = kwargs.get('v__args')

    cmd_args = ['journalctl', '--no-pager']

    parsed_args = []
    if journalctl_args:
        if isinstance(journalctl_args, list):
            parsed_args = [str(a) for a in journalctl_args]
        elif isinstance(journalctl_args, str):
            try:
                parsed_args = shlex.split(journalctl_args)
            except Exception:
                parsed_args = journalctl_args.split()

    # If no flags provided at all, apply sensible defaults (current boot, last 300 lines)
    if not parsed_args:
        parsed_args = ['-b', '-n', '300']
    else:
        # If user did not specify boot, time or line limit, ensure we don't query entire disk history
        has_time_limit = any(
            arg in ('-b', '--boot', '-n', '--lines', '-r', '--reverse') or
            arg.startswith(('--since', '--until', '-b=', '-n='))
            for arg in parsed_args
        )
        if not has_time_limit:
            # Add -b (current boot) to avoid pulling years of historical logs
            parsed_args.insert(0, '-b')

    # Remove -o json if passed by agent, replacing with -o short-iso for human/LLM readability
    cleaned_args = []
    i = 0
    while i < len(parsed_args):
        arg = parsed_args[i]
        if arg in ('-o', '--output') and i + 1 < len(parsed_args) and parsed_args[i + 1] in ('json', 'json-pretty'):
            cleaned_args.extend(['-o', 'short-iso'])
            i += 2
        elif arg.startswith(('-o=json', '--output=json')):
            cleaned_args.append('-o=short-iso')
            i += 1
        else:
            cleaned_args.append(arg)
            i += 1

    cmd_args.extend(cleaned_args)

    # Check if a grep filter was already explicitly specified in journalctl_args
    has_grep = any(arg in ('-g', '--grep') or arg.startswith(('-g=', '--grep=')) for arg in cmd_args)

    search_pattern = ""
    clean_query = str(query).strip() if query else ""
    if clean_query and not has_grep:
        # Strip common natural language prefixes like "check for", "find any", "search for"
        stripped = re.sub(r'^(please\s+)?(check\s+for|find\s+(any\s+)?|search\s+for|look\s+for|show\s+(me\s+)?|get\s+(the\s+)?)\s+', '', clean_query, flags=re.IGNORECASE).strip()
        if stripped:
            search_pattern = stripped
        else:
            search_pattern = clean_query

    # Try running with -g if search_pattern exists
    attempt_args = list(cmd_args)
    if search_pattern and not has_grep:
        attempt_args.extend(['--case-sensitive=false', '-g', search_pattern])

    try:
        proc = sp.run(attempt_args, capture_output=True, text=True)
        # If -g was added but returned exit code 1 (-- No entries --), check if fallback without -g has logs
        if proc.returncode != 0 and search_pattern and not has_grep:
            fallback_proc = sp.run(cmd_args, capture_output=True, text=True)
            if fallback_proc.returncode == 0 and fallback_proc.stdout.strip():
                # Raw logs exist, but pattern didn't match. Filter in Python or provide helpful note.
                output = fallback_proc.stdout.strip()
                raw_lines = output.splitlines()
                keywords = [re.escape(w) for w in re.split(r'\s+|\|', search_pattern) if len(w) > 2]
                if keywords:
                    kw_regex = re.compile('|'.join(keywords), re.IGNORECASE)
                    matched_lines = [line for line in raw_lines if kw_regex.search(line)]
                    if matched_lines:
                        output = f"[Note: Found {len(matched_lines)} lines containing keywords from '{search_pattern}']:\n" + "\n".join(matched_lines)
                    else:
                        output = f"[Note: No log lines directly matched query '{search_pattern}'. Displaying raw logs for {' '.join(cleaned_args)}]:\n" + output
            else:
                return f"No journalctl logs found matching pattern '{search_pattern}' with arguments: {' '.join(cleaned_args)}."
        elif proc.returncode != 0:
            err = proc.stderr.strip() or proc.stdout.strip()
            if "No entries" in err or "-- No entries --" in err or not err:
                return f"journalctl returned no logs for: {' '.join(attempt_args[1:])}"
            return f"Command failed: {err}"
        else:
            output = proc.stdout.strip()
    except Exception as e:
        return f"Error executing journalctl: {str(e)}"

    if not output:
        return f"journalctl returned no logs for: {' '.join(attempt_args[1:])}"

    lines = output.splitlines()
    chunk_size = 500  # Chunk size
    chunks = [lines[j:j + chunk_size] for j in range(0, len(lines), chunk_size)]
    total_chunks = len(chunks)

    if start_chunk < 1:
        start_chunk = 1
    if start_chunk > total_chunks:
        return f"start_chunk ({start_chunk}) exceeds total available chunks ({total_chunks})."

    end_chunk = min(start_chunk - 1 + max_chunks, total_chunks)
    chunks_to_process = chunks[start_chunk - 1 : end_chunk]

    result = []
    for idx, chunk in enumerate(chunks_to_process, start_chunk):
        result.append(f"--- Chunk {idx} (Lines {len(chunk)}) ---\n" + "\n".join(chunk))

    if end_chunk < total_chunks:
        result.append(f"\n--- SYSTEM MESSAGE ---\nReturned chunks {start_chunk} to {end_chunk} out of {total_chunks}. To read the next pages, call analyze_journal_logs again with start_chunk={end_chunk + 1}.")
    else:
        result.append(f"\n--- SYSTEM MESSAGE ---\nFinished returning all {total_chunks} chunks.")

    return "\n\n".join(result)


# ==========================================
# OBSIDIAN-STYLE MEMORY VAULT TOOLS
# ==========================================
def _ensure_memory_tree_path():
    import sys
    import os
    memory_tree_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "memory-tree")
    if memory_tree_path not in sys.path:
        sys.path.append(memory_tree_path)

def read_note(title: str = "example"):
    '''
        DESCRIPTION:
             Long-term, wiki-style memory. Reads the content of a specific note from the memory vault. Use this to retrieve full details of a topic.
        ARGS:
            1. title: str = "User_Preferences"
        RETURNS:
             The markdown content of the note.
    '''
    _ensure_memory_tree_path()
    from memory_tree.tools import read_note as _read_note
    return _read_note.invoke({"title": title})

def write_note(title: str = "example", content: str = "Content goes here"):
    '''
        DESCRIPTION:
             Long-term, wiki-style memory. Creates a new note or overwrites an existing note in the memory vault.
        ARGS:
            1. title: str = "Project_Alpha"
            2. content: str = "# Project Alpha\\nDetails..."
        RETURNS:
             Status string.
    '''
    _ensure_memory_tree_path()
    from memory_tree.tools import write_note as _write_note
    return _write_note.invoke({"title": title, "content": content})

def append_to_note(title: str = "example", content: str = "Appended details"):
    '''
        DESCRIPTION:
             Long-term, wiki-style memory. Appends new content to the end of an existing note. If the note doesn't exist, it will be created.
        ARGS:
            1. title: str = "Project_Alpha"
            2. content: str = "Additional details..."
        RETURNS:
             Status string.
    '''
    _ensure_memory_tree_path()
    from memory_tree.tools import append_to_note as _append_to_note
    return _append_to_note.invoke({"title": title, "content": content})

def search_vault(query: str = "keyword"):
    '''
        DESCRIPTION:
             Long-term, wiki-style memory. Searches across all notes in the vault for the given query and returns snippets of matching notes.
        ARGS:
            1. query: str = "python"
        RETURNS:
             A string containing matched snippets.
    '''
    _ensure_memory_tree_path()
    from memory_tree.tools import search_vault as _search_vault
    return _search_vault.invoke({"query": query})

def list_notes():
    '''
        DESCRIPTION:
             Long-term, wiki-style memory. Returns a list of all existing notes in the memory vault.
        RETURNS:
             A string listing note titles.
    '''
    _ensure_memory_tree_path()
    from memory_tree.tools import list_notes as _list_notes
    return _list_notes.invoke({})


# ==========================================
# CORE CODING & WORKSPACE AGENT TOOLS
# ==========================================
def _get_workspace_root() -> str:
    import os
    da_root = os.environ.get("DEEP_AGENTS_WORKING_DIR")
    if not da_root:
        try:
            da_root = _load_active_config().get("da_root_dir")
        except Exception:
            da_root = None
    return os.path.realpath(da_root or os.getcwd())


def _is_virtual_mode_enabled() -> bool:
    import os
    env_virtual = os.environ.get("DEEP_AGENTS_VIRTUAL")
    if env_virtual is not None:
        return env_virtual.strip().lower() in ("1", "true", "yes", "on")
    try:
        return bool(_load_active_config().get("da_virtual", True))
    except Exception:
        return True


SANDBOX_WORKSPACE_MOUNT = "/workspace"


def _resolve_workspace_path(path: str = "."):
    import os
    workspace = _get_workspace_root()
    raw = (path or ".").replace("\\", "/")

    if _is_virtual_mode_enabled():
        if raw == "~" or raw.startswith("~/"):
            raise ValueError(
                f"Blocked: Path '{path}' escapes virtual workspace '{SANDBOX_WORKSPACE_MOUNT}'."
            )

        if raw == SANDBOX_WORKSPACE_MOUNT or raw == SANDBOX_WORKSPACE_MOUNT + "/":
            candidate = workspace
        elif raw.startswith(SANDBOX_WORKSPACE_MOUNT + "/"):
            candidate = os.path.join(workspace, raw[len(SANDBOX_WORKSPACE_MOUNT) + 1 :])
        elif os.path.isabs(raw):
            real_expanded = os.path.realpath(raw)
            if os.path.commonpath([workspace, real_expanded]) == workspace:
                return real_expanded
            # Backward-compatible alias: leading '/' maps inside workspace root
            candidate = os.path.join(workspace, raw.lstrip("/"))
        else:
            candidate = os.path.join(workspace, raw)

        resolved = os.path.realpath(candidate)
        if os.path.commonpath([workspace, resolved]) != workspace:
            raise ValueError(
                f"Blocked: Path '{path}' escapes virtual workspace '{SANDBOX_WORKSPACE_MOUNT}'."
            )
        return resolved

    expanded = os.path.expanduser(path or ".")
    if os.path.isabs(expanded):
        return os.path.realpath(expanded)
    return os.path.normpath(os.path.join(workspace, expanded))


def _to_sandbox_cwd(workspace: str, cwd: str) -> str:
    import os
    real_ws = os.path.realpath(workspace)
    real_cwd = os.path.realpath(cwd)
    rel = os.path.relpath(real_cwd, real_ws)
    if rel == ".":
        return SANDBOX_WORKSPACE_MOUNT
    return os.path.join(SANDBOX_WORKSPACE_MOUNT, rel)


def _to_virtual_cwd(workspace: str, cwd: str) -> str:
    import os
    real_ws = os.path.realpath(workspace)
    real_cwd = os.path.realpath(cwd)
    rel = os.path.relpath(real_cwd, real_ws)
    if rel == ".":
        return SANDBOX_WORKSPACE_MOUNT
    return SANDBOX_WORKSPACE_MOUNT + "/" + rel.replace(os.sep, "/")


def _sanitize_sandbox_output(text: str, workspace: str | None = None) -> str:
    import os
    if not text:
        return text
    if workspace:
        real_ws = os.path.realpath(workspace)
        text = text.replace(real_ws + os.sep, SANDBOX_WORKSPACE_MOUNT + "/")
        text = text.replace(real_ws, SANDBOX_WORKSPACE_MOUNT)
    return text


def _build_sanitized_env(home_dir: str = SANDBOX_WORKSPACE_MOUNT) -> dict:
    import os
    safe_keys = ("PATH", "LANG", "LC_ALL", "TERM", "PYTHONIOENCODING")
    env = {k: os.environ[k] for k in safe_keys if k in os.environ}
    env["HOME"] = home_dir
    env["TMPDIR"] = "/tmp"
    return env


def _build_bwrap_command(inner_cmd: list, workspace: str, cwd: str, allow_network: bool = False) -> list:
    import os
    import shutil
    import sys

    bwrap_bin = shutil.which("bwrap")
    if not bwrap_bin:
        raise FileNotFoundError(
            "Blocked: Virtual filesystem mode is enabled, but 'bwrap' (bubblewrap) is not installed."
        )

    cmd = [
        bwrap_bin,
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--unshare-cgroup-try",
        "--new-session",
        "--cap-drop", "ALL",
        "--die-with-parent",
    ]
    if not allow_network:
        cmd.append("--unshare-net")

    for ro_dir in ("/usr", "/bin", "/lib", "/lib64", "/sbin", "/etc/alternatives"):
        if os.path.exists(ro_dir):
            cmd.extend(["--ro-bind", ro_dir, ro_dir])

    # Expose active Python virtualenv runtime read-only without exposing app root configs
    if sys.prefix != sys.base_prefix:
        for venv_sub in ("bin", "lib", "include", "pyvenv.cfg"):
            sub_path = os.path.join(sys.prefix, venv_sub)
            if os.path.exists(sub_path):
                cmd.extend(["--ro-bind", sub_path, sub_path])

    sandbox_cwd = _to_sandbox_cwd(workspace, cwd)
    cmd.extend([
        "--dev", "/dev",
        "--tmpfs", "/tmp",
        "--bind", workspace, SANDBOX_WORKSPACE_MOUNT,
        "--chdir", sandbox_cwd,
        "--",
    ])
    cmd.extend(inner_cmd)
    return cmd


def _prepare_virtual_command(command: str, workspace: str, cwd: str, allow_ops: bool = False):
    '''
        Internal helper (NOT an agent tool).
        When virtual_mode is enabled, validates that path-like arguments in
        `command` stay within `workspace` (blocking `~`, `..` escapes, and
        escaping symlinks) and translates agent-facing virtual `/` paths to the
        internal `bwrap` workspace mount (`SANDBOX_WORKSPACE_MOUNT`), matching
        DeepAgents' `FilesystemBackend(virtual_mode=True)` where `/` is `da_root_dir`.

        Returns:
            (True, inner_cmd_list) on success, or (False, error_message) if blocked.
    '''
    import os
    import shlex

    real_workspace = os.path.realpath(workspace)
    real_cwd = os.path.realpath(cwd)

    try:
        lexer = shlex.shlex(command.strip(), posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError as e:
        return (False, f"Blocked: Malformed shell syntax ({str(e)}).")

    chain_ops = {";", "&&", "||", "|", "|&", "&"}
    redir_ops = {">", ">>", "<", "<<", "<>", ">&", "<&", "&>", "&>>"}

    def _map_virtual_path(candidate: str):
        if not candidate or candidate == "/dev/null":
            return (True, candidate)

        if candidate == "~" or candidate.startswith("~"):
            return (
                False,
                f"Blocked: Path argument '{candidate}' escapes virtual workspace '{SANDBOX_WORKSPACE_MOUNT}'."
            )

        if candidate.startswith("/"):
            if candidate == SANDBOX_WORKSPACE_MOUNT or candidate == SANDBOX_WORKSPACE_MOUNT + "/":
                rel_inside = ""
            elif candidate.startswith(SANDBOX_WORKSPACE_MOUNT + "/"):
                rel_inside = candidate[len(SANDBOX_WORKSPACE_MOUNT) + 1 :]
            else:
                rel_inside = candidate.lstrip("/")
            host_joined = os.path.join(real_workspace, rel_inside)
            host_real = os.path.realpath(host_joined)
            if os.path.commonpath([real_workspace, host_real]) != real_workspace:
                return (
                    False,
                    f"Blocked: Path argument '{candidate}' escapes virtual workspace '{SANDBOX_WORKSPACE_MOUNT}'."
                )
            rel_clean = os.path.relpath(host_real, real_workspace)
            if rel_clean == ".":
                return (True, SANDBOX_WORKSPACE_MOUNT)
            return (True, os.path.join(SANDBOX_WORKSPACE_MOUNT, rel_clean))

        parts = candidate.replace("\\", "/").split("/")
        joined = os.path.join(real_cwd, candidate)
        if ".." in parts or os.path.islink(joined) or os.path.exists(joined):
            real_target = os.path.realpath(joined)
            if os.path.commonpath([real_workspace, real_target]) != real_workspace:
                return (
                    False,
                    f"Blocked: Path argument '{candidate}' escapes virtual workspace '{SANDBOX_WORKSPACE_MOUNT}'."
                )
        return (True, candidate)

    rewritten_tokens = []
    expect_cmd = True
    for tok in tokens:
        if tok in chain_ops:
            expect_cmd = True
            rewritten_tokens.append((tok, True))
            continue
        if tok in redir_ops:
            rewritten_tokens.append((tok, True))
            continue
        if expect_cmd:
            expect_cmd = False
            rewritten_tokens.append((tok, False))
            continue

        if tok.startswith("-"):
            if "=" in tok:
                flag_prefix, candidate = tok.split("=", 1)
                ok, mapped = _map_virtual_path(candidate)
                if not ok:
                    return (False, mapped)
                rewritten_tokens.append((f"{flag_prefix}={mapped}", False))
                continue

            # Inspect attached short-flag path values like -f/etc/passwd, -C/tmp, -I../secret, -f~/foo
            path_start = -1
            for marker in ("/", "~", ".."):
                idx = tok.find(marker, 1)
                if idx != -1 and (path_start == -1 or idx < path_start):
                    path_start = idx
            if path_start == -1:
                rewritten_tokens.append((tok, False))
                continue

            flag_prefix = tok[:path_start]
            candidate = tok[path_start:]
            ok, mapped = _map_virtual_path(candidate)
            if not ok:
                return (False, mapped)
            rewritten_tokens.append((f"{flag_prefix}{mapped}", False))
            continue

        ok, mapped = _map_virtual_path(tok)
        if not ok:
            return (False, mapped)
        rewritten_tokens.append((mapped, False))

    if allow_ops:
        shell_str = " ".join(
            tok if is_op else shlex.quote(tok)
            for tok, is_op in rewritten_tokens
        )
        return (True, ["/bin/sh", "-c", shell_str])
    return (True, [tok for tok, _ in rewritten_tokens])


# ==========================================
# EXTERNAL COMMAND POLICY (USER-CONTROLLED)
# ==========================================
def _get_command_policy_path():
    import os
    env_policy = os.environ.get("DEEP_AGENTS_COMMAND_POLICY")
    if env_policy:
        return os.path.realpath(env_policy)

    da_root_dir = os.environ.get("DEEP_AGENTS_WORKING_DIR")
    if not da_root_dir:
        try:
            da_root_dir = _load_active_config().get("da_root_dir")
        except Exception:
            da_root_dir = None

    if da_root_dir:
        project_dir = os.path.dirname(os.path.normpath(da_root_dir))
    else:
        project_dir = os.path.dirname(os.path.realpath(__file__))

    return os.path.realpath(os.path.join(project_dir, "command_policy.json"))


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

    try:
        target_dir = _resolve_workspace_path(directory)
    except ValueError as e:
        return str(e)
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

    try:
        target_dir = _resolve_workspace_path(directory)
    except ValueError as e:
        return str(e)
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
            **Do NOT use compound commands or operators (|, ||, &, &&, $()).**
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

    try:
        cwd = _resolve_workspace_path(working_dir)
    except ValueError as e:
        return str(e)
    if not os.path.isdir(cwd):
        return f"Error: Working directory not found: '{cwd}'"

    policy, err = _load_command_policy()
    if err:
        return err
    allow_ops = bool(policy.get("allow_shell_operators", False))
    allow_network = bool(policy.get("allow_network", False))
    virtual_mode = _is_virtual_mode_enabled()
    display_cwd = cwd

    try:
        if virtual_mode:
            workspace = _get_workspace_root()
            paths_ok, inner_or_reason = _prepare_virtual_command(
                command,
                workspace=workspace,
                cwd=cwd,
                allow_ops=allow_ops,
            )
            if not paths_ok:
                return inner_or_reason
            display_cwd = _to_virtual_cwd(workspace, cwd)
            bwrap_cmd = _build_bwrap_command(
                inner_or_reason,
                workspace=workspace,
                cwd=cwd,
                allow_network=allow_network,
            )
            proc = sp.run(
                bwrap_cmd,
                shell=False,
                cwd=cwd,
                env=_build_sanitized_env(),
                capture_output=True,
                text=True,
                timeout=int(timeout),
            )
        elif allow_ops:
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

        stdout_text = _sanitize_sandbox_output(proc.stdout, workspace) if virtual_mode else proc.stdout
        stderr_text = _sanitize_sandbox_output(proc.stderr, workspace) if virtual_mode else proc.stderr

        combined = ""
        if stdout_text:
            combined += f"STDOUT:\n{stdout_text}"
        if stderr_text:
            if combined:
                combined += "\n"
            combined += f"STDERR:\n{stderr_text}"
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

        return f"Exit Code: {proc.returncode}\nCWD: {display_cwd}\n{combined}"
    except sp.TimeoutExpired:
        return (
            f"Error: Command timed out after {timeout}s: `{command}`. "
            f"Increase `timeout` or narrow the command."
        )
    except Exception as e:
        return f"Error executing command: {str(e)}"
