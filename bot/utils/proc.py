"""Async subprocess runner with line callbacks and cancellation."""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
from typing import Callable, Sequence

log = logging.getLogger(__name__)


class ProcessError(RuntimeError):
    def __init__(self, cmd: str, code: int, stderr: str) -> None:
        tail = stderr.strip().splitlines()[-1] if stderr.strip() else f"exit code {code}"
        super().__init__(f"{cmd} failed: {tail[:300]}")
        self.code = code
        self.stderr = stderr


def which(binary: str) -> str | None:
    return shutil.which(binary)


async def kill_tree(proc: asyncio.subprocess.Process) -> None:
    """Kill a process and every child it started (taskkill /T /F on Windows, process group elsewhere)."""
    pid = proc.pid
    try:
        if os.name == "nt":
            killer = await asyncio.create_subprocess_exec(
                "taskkill", "/PID", str(pid), "/T", "/F",
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            await killer.wait()
        else:
            import signal

            os.killpg(os.getpgid(pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    if proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    try:
        await asyncio.wait_for(proc.wait(), timeout=10)
    except asyncio.TimeoutError:  # pragma: no cover
        log.warning("process %s did not exit after kill", pid)


async def _pump(stream: asyncio.StreamReader, sink: list[str], on_line: Callable[[str], None] | None) -> None:
    buf = b""
    while True:
        chunk = await stream.read(4096)
        if not chunk:
            break
        buf += chunk
        if buf.endswith(b"\r"):
            continue  # might be the first half of \r\n
        # ffmpeg/aria2 use a bare \r for live readouts, treat it as a line break
        parts = buf.replace(b"\r\n", b"\n").replace(b"\r", b"\n").split(b"\n")
        buf = parts.pop()
        for raw in parts:
            line = raw.decode("utf-8", "replace")
            sink.append(line)
            # streamed output (progress logs) can be endless: keep only the tail
            if on_line is not None and len(sink) > 400:
                del sink[:200]
            if on_line and line:
                try:
                    on_line(line)
                except Exception:  # noqa: BLE001
                    log.debug("line callback failed", exc_info=True)
    if buf:
        line = buf.decode("utf-8", "replace")
        sink.append(line)
        if on_line:
            on_line(line)


async def run(
    args: Sequence[str],
    *,
    on_stdout: Callable[[str], None] | None = None,
    on_stderr: Callable[[str], None] | None = None,
    check: bool = True,
    cwd: str | None = None,
    env: dict | None = None,
) -> tuple[int, str, str]:
    """Run a command; kills the whole process tree if the awaiting task is cancelled."""
    extra: dict = {}
    if os.name != "nt":
        extra["start_new_session"] = True  # own process group, so the whole tree can be killed
    proc = await asyncio.create_subprocess_exec(
        *[str(a) for a in args],
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        stdin=asyncio.subprocess.DEVNULL,
        cwd=cwd,
        env={**os.environ, **(env or {})},
        **extra,
    )
    out: list[str] = []
    err: list[str] = []
    try:
        await asyncio.gather(_pump(proc.stdout, out, on_stdout), _pump(proc.stderr, err, on_stderr))
        code = await proc.wait()
    except asyncio.CancelledError:
        if proc.returncode is None:
            await kill_tree(proc)
        raise
    stdout, stderr = "\n".join(out), "\n".join(err)
    if check and code != 0:
        raise ProcessError(os.path.basename(str(args[0])), code, stderr or stdout)
    return code, stdout, stderr
