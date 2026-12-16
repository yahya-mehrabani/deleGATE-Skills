"""Runtime modules implement one contract; see base.py."""
from .headless import HeadlessRuntime
from .herdr import HerdrRuntime

RUNTIMES = {"headless": HeadlessRuntime, "herdr": HerdrRuntime}
