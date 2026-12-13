import os
import sys
import threading
from unittest.mock import MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from plugins.context_compressor_plugin import plugin_compressor_hook


def test_context_compressor_uses_provider_key_for_agent_url(mocker):
    done_event = threading.Event()
    captured = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        captured["headers"] = headers
        captured["timeout"] = timeout
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {
            "choices": [{"message": {"content": "Compressed summary"}}]
        }
        return resp

    mocker.patch("plugins.context_compressor_plugin.requests.post", side_effect=fake_post)

    main_window = MagicMock()
    main_window.config = {
        "api_base": "http://100.115.235.43:8081/v1",
        "api_key": "wrong-google-key",
        "provider_keys": {
            "http://100.106.117.77:8888/v1": "ecaf599c811a5da12b4d67a281eab22fb3a98c03200f4baf158d1b4fd749a8bf",
        },
        "context_compressor_agent": "NeoAnimus",
        "context_keep_last_n": 1,
        "context_compress_threshold": 2,
    }
    main_window.config_manager.get_agent_config.return_value = {
        "model_name": "gemma-4-26B-A4B-it-Q4_0.gguf",
        "provider_url": "http://100.106.117.77:8888/v1",
    }
    main_window.messages = [
        {"role": "user", "content": "msg 1"},
        {"role": "assistant", "content": "msg 2"},
        {"role": "user", "content": "msg 3"},
    ]
    main_window.context_compressed_signal.emit.side_effect = done_event.set

    plugin_compressor_hook(main_window, force=True)
    assert done_event.wait(timeout=5)

    assert captured["url"] == "http://100.106.117.77:8888/v1/chat/completions"
    assert captured["headers"] == {
        "Authorization": "Bearer ecaf599c811a5da12b4d67a281eab22fb3a98c03200f4baf158d1b4fd749a8bf"
    }
    assert captured["timeout"] == 120
    assert main_window.messages[0]["role"] == "system"
    assert "Compressed summary" in main_window.messages[0]["content"]
    assert len(main_window.messages) == 2
