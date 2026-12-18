"""Biostats tools for analysis steps run in a pack's own Python: `import caliper_biostats as cb`.

The code lives in caliper/packs/biostats; this shim only puts the Caliper checkout on the
path (the pack env has the libraries but not Caliper itself) and re-exports it.
"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from caliper.packs.biostats import *  # noqa: E402,F401,F403
from caliper.packs.biostats import trial_report  # noqa: E402,F401
