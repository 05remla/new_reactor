import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import repl


def test_build_init_alias_defaults():
    args = SimpleNamespace(
        plugins=None,
        model=None,
        session=None,
        tmp=False,
        continue_session=False,
    )
    alias = repl.build_init_alias("/app", "$PWD/config.json", args)
    assert alias == "alias ai++=\"'/app/bin/python' '/app/repl.py' --cfg-file '$PWD/config.json'\""


def test_build_init_alias_forwards_plugins_and_flags():
    args = SimpleNamespace(
        plugins="autonomous_web_search,auto_deep_agent",
        model="gpt-4o",
        session="my session.json",
        tmp=True,
        continue_session=True,
    )
    alias = repl.build_init_alias("/app", "$PWD/config.json", args)
    assert "--plugins autonomous_web_search,auto_deep_agent" in alias
    assert "--model gpt-4o" in alias
    assert "--session 'my session.json'" in alias
    assert "--tmp" in alias
    assert "--continue" in alias
