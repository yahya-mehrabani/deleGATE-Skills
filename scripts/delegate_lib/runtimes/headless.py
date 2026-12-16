"""Direct CLI execution in its own process group."""
from __future__ import annotations

import subprocess
import threading
import time

from .. import procs
from ..util import redact, secret_values
from .base import Runtime, StartupError


class _Stream:
    """Drain a pipe, keep a bounded copy for parsing and write a redacted live log."""

    def __init__(self, pipe, log_path, limit):
        self.chunks, self.size, self.limit, self.dropped = [], 0, limit, 0
        self.secrets = secret_values()
        self.thread = threading.Thread(target=self._pump, args=(pipe, log_path), daemon=True)
        self.thread.start()

    def _pump(self, pipe, log_path):
        with open(log_path, "w", encoding="utf-8") as log:
            for raw in iter(lambda: pipe.readline(65536), b""):
                line = raw.decode("utf-8", errors="replace")
                # Keep the tail: final answers come last.
                self.chunks.append(line)
                self.size += len(line)
                while self.size > self.limit and len(self.chunks) > 1:
                    old = self.chunks.pop(0)
                    self.size -= len(old)
                    self.dropped += len(old)
                if log.tell() < self.limit:
                    log.write(redact(line, self.secrets))
                    log.flush()

    def text(self):
        body = "".join(self.chunks)[-self.limit :]
        if self.dropped:
            return f"[TRUNCATED by Delegate: {self.dropped} earlier characters omitted]\n" + body
        return body


class HeadlessRuntime(Runtime):
    id = "headless"

    def capabilities(self):
        return {"background": True, "cancel": "process group", "environment_allowlist": True, "live_status": "process"}

    def initialize(self, ctx):
        argv, stdin_text, extra = ctx.adapter.command(ctx.request)
        env = dict(ctx.env)
        env.update(extra)
        try:
            child = subprocess.Popen(argv, cwd=ctx.cwd, env=env, start_new_session=True,
                                     stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except (OSError, TypeError) as exc:
            raise StartupError(f"Could not start {ctx.adapter.display_name}: {exc}")
        ident = procs.identity(child.pid)
        ident.update(pgid=child.pid, cwd=str(ctx.cwd), executable=argv[0])
        ctx.record(process=ident)
        ctx.event("process_started", pid=child.pid)
        handle = {"child": child, "stdin": stdin_text,
                  "out": _Stream(child.stdout, ctx.log_dir / "stdout.log", ctx.limits["output_bytes"]),
                  "err": _Stream(child.stderr, ctx.log_dir / "stderr.log", ctx.limits["output_bytes"])}
        return handle

    def submit(self, ctx, handle):
        child, data = handle["child"], handle["stdin"]

        def feed():
            try:
                child.stdin.write(data.encode("utf-8"))
                child.stdin.close()
            except (BrokenPipeError, OSError, ValueError):
                pass  # the exit status will explain

        if data is not None:
            threading.Thread(target=feed, daemon=True).start()
        ctx.state("submitted")
        ctx.event("input_submitted")

    def status(self, ctx, handle):
        if handle["child"].poll() is not None:
            return "done"
        if handle["out"].size or handle["err"].size:
            ctx.state("running")  # output is the first evidence that the agent took the task
        return "working"

    def cancel(self, ctx, handle):
        child = handle["child"]
        ctx.state(cancellation="terminating")
        gone = procs.terminate_group(child.pid, ctx.grace, reap=child.poll)
        return "terminated" if gone else "unknown"

    def collect(self, ctx, handle):
        child = handle["child"]
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        leftovers = procs.group_members(child.pid)
        warnings = []
        if leftovers:
            stopped = procs.terminate_group(child.pid, min(ctx.grace, 3))
            warnings.append(f"{len(leftovers)} background process(es) outlived the agent and were "
                            f"{'stopped' if stopped else 'NOT confirmed stopped'}")
        deadline = time.monotonic() + 5
        for stream in (handle["out"], handle["err"]):
            stream.thread.join(max(0.1, deadline - time.monotonic()))
        return {"exit_code": child.returncode, "stdout": handle["out"].text(), "stderr": handle["err"].text(),
                "warnings": warnings}
