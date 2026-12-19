"""
autonomous_web_search_plugin.py

A plugin that intercepts the `interactive_web_search` tool call. When invoked, it:
1. Conducts a web search and gathers results.
2. Spawns a secondary LLM agent to evaluate the results against the original query.
3. Streams the secondary agent's thought process into the GUI (or invokes directly in CLI).
4. Extracts chosen index links, automatically scrapes them, and returns the final text.
"""
from langchain_core.messages import HumanMessage, SystemMessage
import json
import re
import uuid

PLUGIN_META = {
    "name": "Auto Web Search",
    "version": "1.0",
    "description": "Intercepts web search tool calls to autonomously evaluate and scrape the best links.",
    "author": "ITReactor"
}

DEFAULT_EVALUATOR_PROMPT = (
    "You are an AI Web Search Evaluator. The user's main agent has executed a search query. "
    "Review the original query and the provided search results. "
    "Select the most relevant results to read. "
    "Output your reasoning, and then on a new line at the very end of your response, output a Python list of the integer indices you chose. "
    "For example: [0, 2]. "
    "If there are no relevant results, return an empty list. "
    "For example: []."
)


def _extract_text(content):
    if isinstance(content, list):
        return "".join(
            item.get("text", "") if isinstance(item, dict) else str(item)
            for item in content
        )
    return str(content or "")


def _install_auto_web_search_hook(app, is_gui: bool = True):
    import toolz

    if not hasattr(toolz, '_original_interactive_web_search'):
        toolz._original_interactive_web_search = toolz.interactive_web_search

    toolz._auto_web_app_ref = app
    toolz._auto_web_is_gui = is_gui

    def auto_web_search_hook(query: str, page: int = 1, max_results: int = 10):
        '''
        DESCRIPTION:
            Search the web and autonomously scrape the most relevant links based on the query.
            (You DO NOT need to call `scrape_indexed_urls`. This tool evaluates and scrapes the best URLs autonomously, returning the final text directly to you.)
        
        ARGS:
            1. query: str = "your search query"
            2. page: int = 1
            3. max_results: int = 10
            
        RETURNS:
            A string containing the combined scraped data for all autonomously selected links.
        '''
        active_app = getattr(toolz, '_auto_web_app_ref', None)
        gui_mode = getattr(toolz, '_auto_web_is_gui', False)

        if gui_mode:
            if not active_app or not getattr(active_app.ui, 'auto_web_checkbox', None) or not active_app.ui.auto_web_checkbox.isChecked():
                return toolz._original_interactive_web_search(query, page, max_results)
        elif not active_app:
            return toolz._original_interactive_web_search(query, page, max_results)

        try:
            config_mgr = getattr(active_app, 'config_manager', None)
            if not config_mgr:
                return toolz._original_interactive_web_search(query, page, max_results)

            if gui_mode and hasattr(active_app, '_auto_web_agent_combo'):
                agent_name = active_app._auto_web_agent_combo.currentText()
            else:
                agent_name = active_app.config.get("auto_web_search_agent", "reactor_worker")

            worker_cfg = config_mgr.get_agent_config(agent_name)
            if not worker_cfg:
                return toolz._original_interactive_web_search(query, page, max_results)

            import core_engine
            llm = core_engine.setup_llm(active_app.config, agent_cfg=worker_cfg, overrides={"temperature": 0.5})

            if gui_mode and hasattr(active_app, '_auto_web_prompt_edit'):
                system_prompt = active_app._auto_web_prompt_edit.toPlainText().strip()
            else:
                system_prompt = active_app.config.get("auto_web_search_prompt", DEFAULT_EVALUATOR_PROMPT)

            current_page = page
            max_empty_retries = 5
            indices = []
            response_text = ""

            for attempt in range(max_empty_retries + 1):
                try:
                    results = toolz._ddgs_text_search(query, page=current_page, max_results=max_results)
                    toolz.LAST_SEARCH_RESULTS = [res['href'] for res in results]
                    toolz.LAST_SEARCH_METADATA = results
                except Exception as e:
                    return (
                        f"Error executing web search (possible timeout/rate-limit): {str(e)}. "
                        "Please try calling `interactive_web_search` again (or slightly rephrase your query) "
                        "— transient search errors often succeed on retry."
                    )

                if not results:
                    return (
                        "No web search results found. Please try calling `interactive_web_search` again "
                        "with a broader or slightly rephrased query."
                    )

                formatted_results = f"Search Results for '{query}' (page={current_page}):\n\n"
                for i, res in enumerate(results):
                    formatted_results += f"[{i}] {res.get('title', 'No Title')} - {res.get('href', '')}\n"
                    formatted_results += f"    {res.get('body', '')}\n\n"

                messages = [
                    SystemMessage(content=system_prompt),
                    HumanMessage(content=f"Original Agent Query: {query}\n\n{formatted_results}")
                ]

                if gui_mode and hasattr(active_app, '_auto_web_js_runner'):
                    plan_id = f"auto_web_{uuid.uuid4().hex}"
                    summary_label = (
                        f"🌐 Auto Web Search: Evaluating links for '{query}'..."
                        if attempt == 0
                        else f"🌐 Auto Web Search: Retry #{attempt} (page={current_page}) for '{query}'..."
                    )
                    js_inject = f"""
                    var div = document.createElement('div');
                    div.style.marginBottom = '15px';
                    div.innerHTML = "<details id='{plan_id}' open style='background-color:#fff3e0; padding:10px; border-left:4px solid #e67e22; color:#d35400; margin-top:5px; border-radius: 4px;'><summary style='cursor:pointer; font-weight:bold; outline:none;'>{summary_label}</summary><div id='{plan_id}_content' style='margin-top:10px;'></div></details>";
                    document.body.appendChild(div);
                    // write_to_chat streams into body.lastElementChild; give the main agent a fresh
                    // target so its reply doesn't end up inside this collapsible evaluation block.
                    var after = document.createElement('div');
                    document.body.appendChild(after);
                    window.scrollTo(0, document.body.scrollHeight);
                    """
                    active_app._auto_web_js_runner.run_js.emit(js_inject)

                    response_text = ""
                    try:
                        for chunk in llm.stream(messages, config={"callbacks": []}):
                            if chunk.content:
                                content_str = _extract_text(chunk.content)
                                response_text += content_str
                                safe_chunk = content_str.replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>").replace("'", "\\'")
                                js = f"""
                                var isScrolledToBottom = (window.innerHeight + window.scrollY) >= (document.body.offsetHeight - 50);
                                var content = document.getElementById('{plan_id}_content');
                                if(content) {{
                                    content.innerHTML += '{safe_chunk}';
                                    if (isScrolledToBottom) {{
                                        window.scrollTo(0, document.body.scrollHeight);
                                    }}
                                }}
                                """
                                active_app._auto_web_js_runner.run_js.emit(js)
                    except Exception as e:
                        return f"Error: Autonomous Evaluator LLM ({agent_name}) timed out or failed: {str(e)}"

                    js_collapse = f"var d = document.getElementById('{plan_id}'); if(d) {{ d.removeAttribute('open'); d.querySelector('summary').innerText = '🌐 Auto Web Search: Extracted Knowledge (Click to view evaluation)'; }}"
                    active_app._auto_web_js_runner.run_js.emit(js_collapse)
                else:
                    if hasattr(active_app, 'write_to_chat'):
                        status_msg = (
                            f"[Auto Web Search] Evaluating links for '{query}'..."
                            if attempt == 0
                            else f"[Auto Web Search] Retry #{attempt} (page={current_page}) for '{query}'..."
                        )
                        active_app.write_to_chat(status_msg)
                    try:
                        resp = llm.invoke(messages, config={"callbacks": []})
                        response_text = _extract_text(getattr(resp, "content", resp))
                    except Exception as e:
                        return f"Error: Autonomous Evaluator LLM ({agent_name}) timed out or failed: {str(e)}"

                matches = re.findall(r'\[\s*(?:\d+(?:\s*,\s*\d+)*)?\s*\]', response_text)
                indices = None
                if matches:
                    try:
                        indices = json.loads(matches[-1])
                    except Exception:
                        indices = None

                if indices is not None and len(indices) == 0:
                    current_page += 1
                    continue
                break

            if not indices:
                return "Error: Autonomous evaluator did not select any valid indices to scrape. Raw text: " + response_text

            scraped_data = toolz.scrape_indexed_urls(indices)
            return scraped_data

        except Exception as e:
            return f"Auto Web Search Plugin Error: {str(e)}"

    auto_web_search_hook.__name__ = "interactive_web_search"
    toolz.interactive_web_search = auto_web_search_hook


def enable_plugin(main_window):
    if getattr(main_window, '_auto_web_search_installed', False):
        return
    main_window._auto_web_search_installed = True

    from PyQt5.QtWidgets import QCheckBox, QWidget, QVBoxLayout, QComboBox, QPlainTextEdit, QLabel
    from PyQt5.QtCore import QObject, pyqtSignal

    class JSRunner(QObject):
        run_js = pyqtSignal(str)

        def __init__(self, page):
            super().__init__()
            self.page = page
            self.run_js.connect(self.execute_js)

        def execute_js(self, js):
            self.page.runJavaScript(js)

    # 1. UI INJECTION
    checkbox = QCheckBox("Auto Web", main_window.ui.centralwidget)
    checkbox.setStyleSheet("color: #e67e22; font-weight: bold;")
    checkbox.setChecked(bool(main_window.config.get("auto_web_search_enabled", False)))
    main_window.ui.auto_web_checkbox = checkbox
    main_window.ui.horizontalLayout_2.insertWidget(1, checkbox)

    # 1.5. Dynamic UI Tab for Config
    tab_widget = QWidget()
    layout = QVBoxLayout(tab_widget)

    agent_label = QLabel("Agent Profile to use for Web Search Evaluation:")
    agent_combo = QComboBox()
    configs = main_window.config_manager.list_agents()
    agent_combo.addItems(configs)
    if "reactor_worker" in configs:
        agent_combo.setCurrentText("reactor_worker")

    layout.addWidget(agent_label)
    layout.addWidget(agent_combo)

    prompt_label = QLabel("System Prompt:")
    prompt_edit = QPlainTextEdit()
    prompt_edit.setPlainText(DEFAULT_EVALUATOR_PROMPT)
    layout.addWidget(prompt_label)
    layout.addWidget(prompt_edit)

    if hasattr(main_window.ui, 'toolBoxPlugins'):
        main_window.ui.toolBoxPlugins.addItem(tab_widget, "Auto Web Search")
    else:
        main_window.ui.tabs.addTab(tab_widget, "Auto Web Search")

    main_window._auto_web_tab_widget = tab_widget
    main_window._auto_web_agent_combo = agent_combo
    main_window._auto_web_prompt_edit = prompt_edit
    main_window._auto_web_js_runner = JSRunner(main_window.ui.chat_display.page())

    _install_auto_web_search_hook(main_window, is_gui=True)

    def on_toggle(state):
        enabled = bool(state)
        main_window.config["auto_web_search_enabled"] = enabled
        if hasattr(main_window, "_save_config"):
            main_window._save_config()
        if enabled:
            main_window.write_to_chat(
                "<br><span style='color:#e67e22;'><b>[Auto Web Enabled: Web search tool will autonomously evaluate and scrape results.]</b></span><br>",
                is_new_message=False
            )
        else:
            main_window.write_to_chat(
                "<br><span style='color:#e67e22;'><b>[Auto Web Disabled.]</b></span><br>",
                is_new_message=False
            )

    main_window.ui.auto_web_checkbox.stateChanged.connect(on_toggle)


def disable_plugin(main_window):
    if not getattr(main_window, '_auto_web_search_installed', False):
        return

    import toolz
    if hasattr(toolz, '_original_interactive_web_search'):
        toolz.interactive_web_search = toolz._original_interactive_web_search

    if hasattr(main_window, '_auto_web_js_runner'):
        del main_window._auto_web_js_runner

    if hasattr(main_window.ui, 'auto_web_checkbox'):
        main_window.ui.auto_web_checkbox.blockSignals(True)
        main_window.ui.auto_web_checkbox.setChecked(False)
        main_window.ui.horizontalLayout_2.removeWidget(main_window.ui.auto_web_checkbox)
        main_window.ui.auto_web_checkbox.deleteLater()
        del main_window.ui.auto_web_checkbox

    if hasattr(main_window, '_auto_web_tab_widget'):
        if hasattr(main_window.ui, 'toolBoxPlugins'):
            idx = main_window.ui.toolBoxPlugins.indexOf(main_window._auto_web_tab_widget)
            if idx != -1:
                main_window.ui.toolBoxPlugins.removeItem(idx)
        else:
            idx = main_window.ui.tabs.indexOf(main_window._auto_web_tab_widget)
            if idx != -1:
                main_window.ui.tabs.removeTab(idx)
        main_window._auto_web_tab_widget.deleteLater()
        del main_window._auto_web_tab_widget
        del main_window._auto_web_agent_combo
        del main_window._auto_web_prompt_edit

    main_window._auto_web_search_installed = False


def enable_cli_plugin(repl_app):
    if getattr(repl_app, '_auto_web_search_installed', False):
        return

    repl_app._auto_web_search_installed = True
    _install_auto_web_search_hook(repl_app, is_gui=False)
    repl_app.write_to_chat("[Auto Web Search Enabled for CLI]")
