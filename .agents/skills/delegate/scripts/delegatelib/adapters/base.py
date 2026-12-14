"""Shared base import surface for adapters.

The actual contract implementation lives in delegatelib.adapters.__init__
(BaseAdapter). Adapters import it from here to keep a stable import path.
"""

from ..adapters import BaseAdapter  # noqa: F401
