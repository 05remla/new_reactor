# LangGraph Swarm Plugin Walkthrough   
   
**Description**: Distributes execution across an un-hierarchical mesh of agents using the official `langgraph-swarm` package.   
   
## Design Decisions & Implementation   
- **Equitable Routing**: Handoffs occur purely peer-to-peer. The UI permits dynamic enablement of `transfer_to_<agent>` functions per-agent.   
- **Interchangeable Workers**: Modular configuration so swapping a worker's tools alters standard flow behavior.   
- **New `MainWindow` Agent Compatibility**: Resolves the active agent profile selected in `main_window.ui.agent_combo` via `config_manager.get_agent_config()` to determine `model_name`, `provider_url`, `api_key` (including `provider_keys`), `temperature`, and default enabled tools (`deepagents.enabled_tools`), with graceful fallbacks to `config.json`.   
- **LightRAG & Persistence**: Reads RAG state from `lightrag_checkbox` / `config.json` (`use_rag`, `lightrag_retrieval_mode`, `rag_model`), loads `ui_files/plugins/langgraph_swarm_plugin.ui` via `uic.loadUi()`, and persists configured swarm agents to `config["lgswarm_agents"]`.   
   
## Code Breakdown   
- `LGSwarmWidget(QWidget)` / `AgentConfigDialog(QDialog)`: Manages the sub-agent inventory, persists `lgswarm_agents` in `config.json`, and assigns per-agent tools.   
- `LGLibSwarmThread(QThread)`: Compiles the ReAct Agents into a Swarm workflow using the active agent's model and provider settings and parses recursive network traversals for GUI update signals.   
   
## Usage   
- Best used for highly specialized agents that need self-guided lateral communication protocols.   
- Configure agent networks on the "Langgraph Swarm" page in the Plugins toolbox and provide a starting prompt in the input box.   
