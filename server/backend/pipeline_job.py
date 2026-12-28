"""Bounded, single-owner collection of transient operator pipeline output."""
from __future__ import annotations

import subprocess
import threading
from collections import deque

MAX_LOG_CHUNKS = 256
MAX_LOG_CHARS = 4096


class PipelineJob:
    """Drain stdout independently of HTTP subscribers.

    A disconnected or unauthorized subscriber must not consume the pipe,
    strand a running worker, or take output away from another subscriber.
    The bounded ring is deliberately process-local and never persisted.
    """

    def __init__(self, proc: subprocess.Popen[str]):
        self.proc = proc
        self._lock = threading.Lock()
        self._lines: deque[tuple[int, str]] = deque(maxlen=MAX_LOG_CHUNKS)
        self._next = 0
        self._finished = False
        self._returncode: int | None = None
        threading.Thread(target=self._collect, daemon=True).start()

    def _collect(self) -> None:
        try:
            if self.proc.stdout is not None:
                while True:
                    line = self.proc.stdout.readline(MAX_LOG_CHARS)
                    if not line:
                        break
                    with self._lock:
                        self._lines.append((self._next, line.rstrip("\r\n")))
                        self._next += 1
            code = self.proc.wait()
            if isinstance(code, int):
                with self._lock:
                    self._returncode = code
        except (OSError, ValueError):
            # The status route independently queries the real process.
            # Closing a damaged stream is not evidence of successful exit.
            pass
        finally:
            with self._lock:
                self._finished = True

    def snapshot(self, cursor: int) -> tuple[int, list[str], bool, int | None]:
        with self._lock:
            lines = []
            if self._lines and cursor < self._lines[0][0]:
                lines.append("[Earlier pipeline output omitted from bounded log]")
            lines.extend(line for seq, line in self._lines if seq >= cursor)
            return self._next, lines, self._finished, self._returncode
