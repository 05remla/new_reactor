from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, 
                             QPushButton, QListWidget, QLineEdit, 
                             QLabel, QCheckBox, QDialog, QDialogButtonBox, QListWidgetItem)
from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5 import uic
import json
import os
import re

PLUGIN_META = {
    "name": "Langgraph Swarm",
    "version": "1.0",
    "description": "Swarm implementation using the official langgraph-swarm Python package.",
    "author": "Antigravity"
}

def _get_active_agent_cfg(main_window):
    agent_name = ""
    if hasattr(main_window.ui, "agent_combo"):
        agent_name = main_window.ui.agent_combo.currentText().strip()
    if not agent_name:
        agent_name = main_window.config.get("default_chat_agent", "")
    agent_cfg = {}
    if hasattr(main_window, "config_manager") and agent_name:
        agent_cfg = main_window.config_manager.get_agent_config(agent_name) or {}
    return agent_name, agent_cfg

class AgentConfigDialog(QDialog):
    def __init__(self, agent_data, main_window, parent=None):
        super().__init__(parent)
        self.agent_data = agent_data
        self.main_window = main_window
        self.setWindowTitle(f"Configure Agent: {agent_data['name']}")
        self.resize(300, 400)
        self.setup_ui()
        
    def setup_ui(self):
        layout = QVBoxLayout()
        layout.addWidget(QLabel("Select tools for this agent:"))
        
        self.tools_list = QListWidget()
        layout.addWidget(self.tools_list)
        
        _, agent_cfg = _get_active_agent_cfg(self.main_window)
        da_cfg = agent_cfg.get("deepagents", {}) if agent_cfg else {}
        default_enabled_tools = da_cfg.get(
            "enabled_tools",
            self.main_window.config.get("da_enabled_tools", ["query_knowledge_base", "simple_web_search", "bulk_web_search", "simple_web_scraper", "context7"])
        )

        # Load available tools
        try:
            import toolz
            import inspect
            funcs = dict(inspect.getmembers(toolz, inspect.isfunction))
            available_tools = list(funcs.keys())
        except Exception:
            available_tools = list(default_enabled_tools)
            
        if "query_knowledge_base" not in available_tools:
            available_tools.append("query_knowledge_base")
            
        agent_tools = self.agent_data.get("tools", default_enabled_tools)
        
        for t in available_tools:
            item = QListWidgetItem(t)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            if t in agent_tools:
                item.setCheckState(Qt.Checked)
            else:
                item.setCheckState(Qt.Unchecked)
            self.tools_list.addItem(item)
            
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.setLayout(layout)
        
    def get_selected_tools(self):
        selected = []
        for i in range(self.tools_list.count()):
            item = self.tools_list.item(i)
            if item.checkState() == Qt.Checked:
                selected.append(item.text())
        return selected

class LGSwarmWidget(QWidget):
    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self.agents = [] 
        self.is_active = False
        
        self.setup_ui()
        
    def setup_ui(self):
        ui_path = os.path.join(getattr(self.main_window, 'app_dir', os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "ui_files", "plugins", "langgraph_swarm_plugin.ui")
        if not os.path.exists(ui_path):
            ui_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ui_files", "plugins", "langgraph_swarm_plugin.ui")

        if os.path.exists(ui_path):
            uic.loadUi(ui_path, self)
        else:
            self._setup_manual_ui()

        if hasattr(self, 'enable_checkbox'):
            self.enable_checkbox.setStyleSheet("font-weight: bold; color: #e67e22;")
            self.enable_checkbox.toggled.connect(self.on_enable_toggled)

        if hasattr(self, 'agent_list'):
            self.agent_list.currentRowChanged.connect(self.on_agent_selected)
            self.agent_list.itemDoubleClicked.connect(self.on_agent_double_clicked)

        if hasattr(self, 'prompt_list'):
            self.prompt_list.setMaximumHeight(100)
            self.prompt_list.clear()
            prompts_dir = getattr(self.main_window, 'prompts_dir', '')
            if os.path.exists(prompts_dir):
                for f in sorted(os.listdir(prompts_dir)):
                    if f.endswith(('.md', '.txt')):
                        self.prompt_list.addItem(f)

        if hasattr(self, 'add_btn'):
            self.add_btn.clicked.connect(self.add_or_update_agent)

        if hasattr(self, 'remove_btn'):
            self.remove_btn.clicked.connect(self.remove_agent)

        self.load_agents()

    def _setup_manual_ui(self):
        layout = QVBoxLayout()
        
        self.enable_checkbox = QCheckBox("Enable Official langgraph-swarm")
        layout.addWidget(self.enable_checkbox)
        
        layout.addWidget(QLabel("Available Agents in the Swarm:"))
        self.agent_list = QListWidget()
        layout.addWidget(self.agent_list)
        
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("Agent Name (e.g., Researcher)")
        layout.addWidget(self.name_input)
        
        self.prompt_list = QListWidget()
        layout.addWidget(self.prompt_list)
        
        btn_layout = QHBoxLayout()
        self.add_btn = QPushButton("Add / Update Agent")
        self.remove_btn = QPushButton("Remove Selected")
        
        btn_layout.addWidget(self.add_btn)
        btn_layout.addWidget(self.remove_btn)
        layout.addLayout(btn_layout)
        
        self.setLayout(layout)

    def save_agents(self):
        self.main_window.config["lgswarm_agents"] = self.agents
        if hasattr(self.main_window, '_save_config'):
            self.main_window._save_config()

    def load_agents(self):
        self.agents = self.main_window.config.get("lgswarm_agents", [])
        self.agent_list.clear()
        for a in self.agents:
            self.agent_list.addItem(f"{a['name']} - {a.get('filename', '')}")
        
    def add_or_update_agent(self):
        name = self.name_input.text().strip()
        item = self.prompt_list.currentItem()
        if not name or not item:
            return
            
        filename = item.text()
        try:
            with open(os.path.join(self.main_window.prompts_dir, filename), "r", encoding="utf-8") as f:
                prompt_text = f.read().strip()
        except Exception:
            return
            
        row = self.agent_list.currentRow()
        if row >= 0 and self.agents[row]["name"] == name:
            existing_tools = self.agents[row].get("tools")
            updated = {"name": name, "prompt": prompt_text, "filename": filename}
            if existing_tools is not None:
                updated["tools"] = existing_tools
            self.agents[row] = updated
            self.agent_list.item(row).setText(f"{name} - {filename}")
        else:
            self.agents.append({"name": name, "prompt": prompt_text, "filename": filename})
            self.agent_list.addItem(f"{name} - {filename}")
        self.save_agents()
            
    def remove_agent(self):
        row = self.agent_list.currentRow()
        if row >= 0:
            self.agent_list.takeItem(row)
            self.agents.pop(row)
            self.save_agents()
            
    def on_agent_selected(self, row):
        if row >= 0 and row < len(self.agents):
            self.name_input.setText(self.agents[row]["name"])
            filename = self.agents[row].get("filename", "")
            items = self.prompt_list.findItems(filename, Qt.MatchExactly)
            if items:
                self.prompt_list.setCurrentItem(items[0])
            
    def on_enable_toggled(self, checked):
        self.is_active = checked

    def on_agent_double_clicked(self, item):
        row = self.agent_list.row(item)
        if 0 <= row < len(self.agents):
            agent_data = self.agents[row]
            dialog = AgentConfigDialog(agent_data, self.main_window, self)
            if dialog.exec_():
                selected_tools = dialog.get_selected_tools()
                self.agents[row]["tools"] = selected_tools
                self.save_agents()


class LGLibSwarmThread(QThread):
    chunk_received = pyqtSignal(str)
    status_update = pyqtSignal(str, bool)
    finished = pyqtSignal(str)
    
    def __init__(self, main_window, agents, messages):
        super().__init__()
        self.mw = main_window
        self.agents = agents
        
        from langchain_core.messages import HumanMessage, AIMessage, SystemMessage
        self.lc_messages = []
        for m in messages:
            role = m.get("role", "user")
            content = m.get("content", "")
            raw_name = m.get("name")
            safe_name = re.sub(r'[^a-zA-Z0-9_-]', '_', str(raw_name))[:64] if raw_name else None
            if role == "user":
                self.lc_messages.append(HumanMessage(content=content, name=safe_name) if safe_name else HumanMessage(content=content))
            elif role == "system":
                self.lc_messages.append(SystemMessage(content=content, name=safe_name) if safe_name else SystemMessage(content=content))
            else:
                self.lc_messages.append(AIMessage(content=content, name=safe_name) if safe_name else AIMessage(content=content))
                
        self.cancel_flag = False
        self.full_response_text = ""

    def run(self):
        try:
            from langgraph_swarm import create_swarm, create_handoff_tool
            from langgraph.prebuilt import create_react_agent
            from langchain_openai import ChatOpenAI
            
            agent_name, agent_cfg = _get_active_agent_cfg(self.mw)
            model_name = (
                agent_cfg.get("model_name")
                or agent_cfg.get("model")
                or (self.mw.ui.model_combo.currentText().strip() if hasattr(self.mw.ui, "model_combo") else "")
                or self.mw.config.get("model", "llama3")
            )
            api_base = agent_cfg.get("provider_url") or self.mw.config.get("api_base", "")
            api_key = (
                agent_cfg.get("api_key")
                or self.mw.config.get("provider_keys", {}).get(api_base)
                or self.mw.config.get("api_key", "")
                or "sk-no-key"
            )
            inf = agent_cfg.get("inference_params", {})
            temperature = inf.get("temperature", self.mw.config.get("temperature", 0.7))

            if "gemini" in model_name.lower():
                from langchain_google_genai import ChatGoogleGenerativeAI
                google_key = (
                    self.mw.config.get("provider_keys", {}).get(api_base)
                    or self.mw.config.get("google_api_key")
                    or os.environ.get("GOOGLE_API_KEY", "")
                )
                llm = ChatGoogleGenerativeAI(
                    model=model_name,
                    google_api_key=google_key,
                    temperature=temperature,
                )
            else:
                llm = ChatOpenAI(
                    base_url=api_base,
                    api_key=api_key,
                    model=model_name,
                    temperature=temperature,
                )
            
            workers = []
            import inspect
            import toolz
            from langchain_core.tools import StructuredTool
            import requests

            sig = inspect.signature(create_react_agent)
            
            da_cfg = agent_cfg.get("deepagents", {}) if agent_cfg else {}
            global_enabled_tools_config = da_cfg.get(
                "enabled_tools",
                self.mw.config.get("da_enabled_tools", ["query_knowledge_base", "simple_web_search", "bulk_web_search", "simple_web_scraper", "context7"])
            )
            funcs = dict(inspect.getmembers(toolz, inspect.isfunction))
                    
            use_rag = False
            if hasattr(self.mw.ui, 'lightrag_checkbox'):
                use_rag = self.mw.ui.lightrag_checkbox.isChecked()
            elif hasattr(self.mw.ui, 'use_rag_checkbox'):
                use_rag = self.mw.ui.use_rag_checkbox.isChecked()
            else:
                use_rag = self.mw.config.get("use_rag", False)
                
            rag_tool = None
            if use_rag:
                def query_lightrag(query: str) -> str:
                    """Search the internal LightRAG knowledge base for context on the user's query."""
                    try:
                        if self.cancel_flag: return "Cancelled by user."
                        base_url = self.mw.config.get("lightrag_url", "").rstrip("/")
                        rag_api_key = self.mw.config.get("lightrag_api_key", "")
                        mode = (
                            self.mw.ui.retrieval_mode_combo.currentText()
                            if hasattr(self.mw.ui, 'retrieval_mode_combo')
                            else self.mw.config.get("lightrag_retrieval_mode", self.mw.config.get("retrieval_mode", "hybrid"))
                        )
                        rag_model_name = (
                            self.mw.ui.rag_model_combo.currentText().strip()
                            if hasattr(self.mw.ui, 'rag_model_combo')
                            else self.mw.config.get("rag_model", "")
                        )
                        
                        url = f"{base_url}/query"
                        payload = {"query": query, "mode": mode, "only_need_context": True, "model": rag_model_name}
                        headers = {"X-API-Key": rag_api_key} if rag_api_key else {}
                        resp = requests.post(url, json=payload, headers=headers, timeout=45)
                        resp.raise_for_status()
                        d = resp.json()
                        return d.get("response", d.get("context", str(d))) if isinstance(d, dict) else str(d)
                    except Exception as e:
                        return f"Error retrieving context: {str(e)}"

                rag_tool = StructuredTool.from_function(
                    func=query_lightrag,
                    name="query_knowledge_base",
                    description="Search the internal LightRAG knowledge base. Use this for specific factual lookup."
                )
            
            for a in self.agents:
                sys_msg = f"Your name is {a['name']}. {a['prompt']}"
                
                a_tools = []
                agent_enabled_tool_names = a.get("tools", global_enabled_tools_config)
                for tool_name in agent_enabled_tool_names:
                    if tool_name in funcs:
                        a_tools.append(funcs[tool_name])
                    elif tool_name == "query_knowledge_base" and rag_tool is not None:
                        a_tools.append(rag_tool)
                        
                for other_a in self.agents:
                    if other_a['name'] != a['name']:
                        a_tools.append(create_handoff_tool(agent_name=other_a['name'], description=f"Transfer control to {other_a['name']} if they are better suited for the task."))
                
                kwargs = {"tools": a_tools, "name": a['name']}
                if "model" in sig.parameters:
                    kwargs["model"] = llm
                    
                if "state_modifier" in sig.parameters:
                    kwargs["state_modifier"] = sys_msg
                elif "messages_modifier" in sig.parameters:
                    kwargs["messages_modifier"] = sys_msg
                elif "system_message" in sig.parameters:
                    kwargs["system_message"] = sys_msg
                elif "prompt" in sig.parameters:
                    kwargs["prompt"] = sys_msg
                    
                if "model" in kwargs:
                    worker = create_react_agent(**kwargs)
                else:
                    worker = create_react_agent(llm, **kwargs)
                    
                workers.append(worker)
                
            workflow = create_swarm(
                workers,
                default_active_agent=workers[0].name if workers else "agent"
            )
            
            app = workflow.compile()
            
            display_label = f"{agent_name} / {model_name}" if agent_name else model_name
            self.status_update.emit(f"🤖 langgraph-swarm library:   \n({display_label})<br>", True)
            
            for s in app.stream({"messages": self.lc_messages}, {"recursion_limit": 50}):
                if self.cancel_flag: break
                
                if "__end__" not in s:
                    for key, value in s.items():
                        if isinstance(value, dict):
                            msgs = value.get("messages", [])
                            if msgs:
                                for msg in msgs:
                                    if getattr(msg, "type", "") == "ai" and msg.content and isinstance(msg.content, str):
                                        text = msg.content.replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")
                                        if text.strip():
                                            self.status_update.emit(f"<br><span style='color:#3498db;'><b>[{key}]</b></span><br>{text}<br>", False)
                                            formatted_lines = "   \n".join(msg.content.splitlines())
                                            self.full_response_text += f"   \n**[{key}]**   \n{formatted_lines}   \n"
                                    elif getattr(msg, "type", "") == "tool" and msg.name and msg.name.startswith("transfer_to_"):
                                        dst = getattr(msg, "response_metadata", {}).get("__handoff_destination") or msg.name.replace("transfer_to_", "")
                                        self.status_update.emit(f"\n<span style='color:#e67e22;'><i>[{key} transferred control -> {dst}]</i></span><br>", False)
                                        self.full_response_text += f"   \n**[{key} transferred control -> {dst}]**   \n"
                                
            if self.cancel_flag:
                self.status_update.emit("<br><span style='color:#e74c3c;'><b>[Halted by user.]</b></span><br>", False)
                self.full_response_text += "   \n[Halted by user.]   \n"
            else:
                self.status_update.emit("<br><span style='color:#2ecc71;'><b>[Swarm decided task is FINISHED.]</b></span><br>", False)
                
            self.finished.emit(self.full_response_text.strip() + "   ")
            
        except Exception as e:
            if not self.cancel_flag:
                error_msg = f"<br>[Library Plugin Error: {str(e)}]<br>"
                self.status_update.emit(error_msg, False)
                self.finished.emit(error_msg)


def enable_plugin(main_window):
    if getattr(main_window, '_lgswarm_chat_installed', False):
        return
    main_window._lgswarm_chat_installed = True

    lgswarm_widget = LGSwarmWidget(main_window)
    if hasattr(main_window.ui, 'toolBoxPlugins'):
        main_window.ui.toolBoxPlugins.addItem(lgswarm_widget, "Langgraph Swarm")
    else:
        main_window.ui.tabs.addTab(lgswarm_widget, "Langgraph Swarm")
    main_window.lgswarm_widget = lgswarm_widget

    main_window._original_send_message_lgswarm = main_window.send_message
    
    def lgswarm_send_message():
        gc = main_window.lgswarm_widget
        
        if not gc.is_active or not gc.agents:
            return main_window._original_send_message_lgswarm()

        user_text = main_window.ui.input_box.toPlainText()
        if not user_text: return

        if user_text.strip().startswith("/") and hasattr(main_window, "execute_string_hook"):
            handled = main_window.execute_string_hook("on_slash_command", "", command=user_text.strip())
            if handled == "HANDLED":
                main_window.ui.input_box.clear()
                if hasattr(main_window, 'slash_popup'):
                    main_window.slash_popup.hide()
                return

        if user_text.strip() == "/continue":
            user_text = "Please continue where you left off."
        
        if not main_window.user_message_history or main_window.user_message_history[-1] != user_text:
            main_window.user_message_history.append(user_text)
        main_window.history_index = len(main_window.user_message_history)

        main_window.ui.input_box.clear()
        if hasattr(main_window, 'slash_popup'):
            main_window.slash_popup.hide()

        main_window.write_to_chat(f"🧑 YOU:   \n{user_text}", is_new_message=True)
        main_window.messages.append({"role": "user", "content": user_text, "name": "User"})
        main_window._update_context_len()
        main_window.toggle_input(False)

        main_window.generation_thread = LGLibSwarmThread(main_window, gc.agents, main_window.messages)
        main_window.generation_thread.status_update.connect(main_window.write_to_chat)
        main_window.generation_thread.chunk_received.connect(lambda t: main_window.write_to_chat(t, False))
        main_window.generation_thread.finished.connect(main_window._on_generation_finished)
        
        main_window.generation_thread.model = "Official Swarm"
        main_window.generation_thread.start()

    try:
        main_window.ui.send_btn.clicked.disconnect(main_window._original_send_message_lgswarm)
        main_window.ui.send_btn.clicked.connect(lgswarm_send_message)
    except TypeError:
        pass
    main_window.send_message = lgswarm_send_message


def disable_plugin(main_window):
    if not getattr(main_window, '_lgswarm_chat_installed', False):
        return

    if hasattr(main_window, 'lgswarm_widget'):
        if hasattr(main_window.ui, 'toolBoxPlugins'):
            idx = main_window.ui.toolBoxPlugins.indexOf(main_window.lgswarm_widget)
            if idx != -1:
                main_window.ui.toolBoxPlugins.removeItem(idx)
        else:
            idx = main_window.ui.tabs.indexOf(main_window.lgswarm_widget)
            if idx != -1:
                main_window.ui.tabs.removeTab(idx)
            
        main_window.lgswarm_widget.deleteLater()
        del main_window.lgswarm_widget

    try:
        main_window.ui.send_btn.clicked.disconnect(main_window.send_message)
        main_window.ui.send_btn.clicked.connect(main_window._original_send_message_lgswarm)
    except TypeError:
        pass
    main_window.send_message = main_window._original_send_message_lgswarm
    del main_window._original_send_message_lgswarm

    main_window._lgswarm_chat_installed = False
