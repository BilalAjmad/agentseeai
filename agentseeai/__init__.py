import sys

from . import _core as _mod

# `agentseeai` behaves as one module: the CLI, MCP server and API live in _core.
# __path__ is kept so `python -m agentseeai` can still find __main__.
_mod.__path__ = __path__
sys.modules[__name__] = _mod
