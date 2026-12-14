"""Use the repository's standalone GX modules, never the live service."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
# The offline Y1212 scripts use sibling imports and add gx/src and llm to sys.path.
_path = sys.path[:]
try:
    sys.path.insert(0, str(ROOT / 'gx'))
    import y1212_match
    import universal_backend as calendar
    from y1212 import gx, rc
finally:
    sys.path[:] = _path
