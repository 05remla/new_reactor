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
    import json
    global LAST_SEARCH_RESULTS
    try:
        from ddgs import DDGS
        results = list(DDGS().text(query, safesearch="off", page=page, max_results=max_results))
        LAST_SEARCH_RESULTS = [res.get('href', '') for res in results if res.get('href')]
        
        output = f"Search Results for '{query}':\n\n"
        for i, res in enumerate(results):
            output += f"[{i}] {res.get('title', 'No Title')} - {res.get('href', '')}\n"
            output += f"    {res.get('body', '')}\n\n"
            
        output += "SYSTEM INSTRUCTION: To read the full content of any of these pages, you MUST now call the `scrape_indexed_urls` tool and provide a list of index numbers (e.g., [0, 1])."
        return output
    except Exception as e:
        return f"Error executing web search: {str(e)}"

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
    global LAST_SEARCH_RESULTS
    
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
                    output_data[f"[{idx}] {url}"] = scraped_dict.get('html', 'No content retrieved.')
                except Exception:
                    output_data[f"[{idx}] {url}"] = scraped
            else:
                output_data[f"[{idx}]"] = "Error: Index out of bounds."
        except Exception as e:
            output_data[str(idx)] = f"Error processing index: {str(e)}"
            
    return json.dumps(output_data, indent=2, ensure_ascii=False)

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
        from ddgs import DDGS
        results = list(DDGS().text(
            query, safesearch="off", max_results=max_results))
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


def context7(library: str = "requests",
             query: str = "How is this used"):
    '''
        DESCRIPTION:
             Context7 pulls up-to-date, version-specific documentation
            and code examples straight from the source — and places them
            directly into your prompt.
            **USE THIS FOR PYTHON DOCUMENTATION**

        ARGS:
            1. library: str = "requests" (python library in question)
            2. query: str = "how is this used" (query regarding usage to focus return)

        RETURNS:
            JSON string representing a dict containing data from context7 API:
            {"title": "...", "description": "...", "documentation": "..."}.
    '''
    import requests
    import json

    try:
        API_KEY = ""
        headers = {"Authorization": f"Bearer {API_KEY}"}

        query_str = '+'.join(query.split()) if isinstance(query, str) else '+'.join(query)
        URL = f"https://context7.com/api/v2/libs/search?libraryName={library}&query={query_str}"
        data = requests.get(URL)
        data.raise_for_status()

        results = data.json().get('results', [])
        if not results:
            return json.dumps({'error': f"No library results found for '{library}'."})

        data2 = results[0]
        ret = {'title': data2.get('title', ''),
               'description': data2.get('description', '')}

        URL = f"https://context7.com/api/v2/context?libraryId={data2['id']}&query={query_str}&type=txt"
        data = requests.get(URL)
        data.raise_for_status()
        ret['documentation'] = data.content.decode('utf-8', errors='replace')
        return json.dumps(ret, ensure_ascii=False)
    except Exception as e:
        return json.dumps({'error': f"Context7 API error: {str(e)}"})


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
