"""The Runtime Contract and the shared control loop.

available, capabilities   discover the runtime
initialize                create the process or pane (nothing submitted yet)
submit                    hand the task to the agent
status                    'working' | 'blocked' | 'done' | 'lost'
cancel                    stop the execution; report what was actually observed
collect                   output and end state
"""
from __future__ import annotations

import time


class StartupError(Exception):
    """Raised before any input reached an agent, so trying another runtime is safe."""

    def __init__(self, message: str, category: str = "startup_failure"):
        super().__init__(message)
        self.category = category


class Context:
    """Everything a runtime may touch. `state` and `event` persist through the store."""

    def __init__(self, **values):
        self.__dict__.update(values)


class Runtime:
    id = ""
    poll_seconds = 0.2

    def available(self):
        return True, ""

    def capabilities(self) -> dict:
        return {}

    def initialize(self, ctx):
        raise NotImplementedError

    def submit(self, ctx, handle) -> None:
        raise NotImplementedError

    def status(self, ctx, handle) -> str:
        raise NotImplementedError

    def cancel(self, ctx, handle) -> str:
        raise NotImplementedError

    def collect(self, ctx, handle) -> dict:
        raise NotImplementedError

    def run(self, ctx) -> dict:
        handle = self.initialize(ctx)
        deadline = time.monotonic() + ctx.timeout
        end, cancellation = "finished", None
        try:
            self.submit(ctx, handle)
            while True:
                state = self.status(ctx, handle)
                if state == "done":
                    break
                if state == "lost":
                    end = "lost"
                    break
                reason = "cancelled" if ctx.cancel_requested() else ("timeout" if time.monotonic() > deadline else None)
                if reason:
                    end = reason
                    ctx.event("timeout" if reason == "timeout" else "cancellation_requested")
                    cancellation = self.cancel(ctx, handle)
                    break
                time.sleep(self.poll_seconds)
        except StartupError:
            raise
        except BaseException:
            self.cancel(ctx, handle)
            raise
        outcome = self.collect(ctx, handle)
        outcome.setdefault("end", end)
        if end != "finished":
            outcome["end"] = end
        outcome["cancellation"] = cancellation
        return outcome
