"""Asynchronous, single-child supervision for the notebook chart demo.

The controller has no Jupyter dependency.  Its callback runs on the event-loop
thread, so notebook users may update widgets directly from that callback.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
import json
import logging
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
from typing import Callable, TextIO

from . import snapshot


_LOG = logging.getLogger(__name__)
_ACTIVE = frozenset(("starting", "running", "stopping"))
_MAX_READY_BYTES = 64 * 1024


@dataclass(frozen=True)
class LaunchStatus:
    """A point-in-time, immutable description of the current launch."""

    state: str = "idle"
    pid: int | None = None
    snapshot_path: str | None = None
    log_path: str | None = None
    exit_code: int | None = None
    message: str = ""
    token: str | None = None


@dataclass
class _Session:
    token: str
    process: subprocess.Popen
    ready_path: Path
    log: TextIO
    dataset_id: str
    dataset_generation: int
    startup_deadline: float
    done: asyncio.Future
    ready: bool = False
    stop_reason: str | None = None
    stop_deadline: float | None = None
    killed: bool = False
    watcher: asyncio.Task | None = None


def _read_ready(path: Path) -> object:
    """Read a bounded artifact; a partial or stale write is not readiness."""
    try:
        with path.open("rb") as stream:
            data = stream.read(_MAX_READY_BYTES + 1)
        if len(data) > _MAX_READY_BYTES:
            return None
        return json.loads(data)
    except (OSError, ValueError, UnicodeDecodeError):
        return None


class Launcher:
    """Own at most one viewer and publish lifecycle changes on the event loop.

    Await ``launch(path)``, ``stop()`` and ``dispose()`` directly, or schedule
    them with ``asyncio.create_task`` from a widget callback.  The snapshot is
    validated before a process is started; logs and the snapshot survive exit.
    ``child_script`` and the timing options also allow isolated helper children
    to exercise the same supervision path without a native GUI.
    """

    def __init__(
        self,
        on_status: Callable[[LaunchStatus], None] | None = None,
        *,
        child_script: str | os.PathLike | None = None,
        startup_timeout: float = 15.0,
        stop_timeout: float = 5.0,
        poll_interval: float = 0.1,
    ) -> None:
        if startup_timeout <= 0 or stop_timeout <= 0 or poll_interval <= 0:
            raise ValueError("launcher timeouts and poll interval must be positive")
        self._on_status = on_status
        self._child_script = Path(child_script or Path(__file__).with_name("child_chart.py")).resolve()
        self._startup_timeout = startup_timeout
        self._stop_timeout = stop_timeout
        self._poll_interval = poll_interval
        self._status = LaunchStatus()
        self._session: _Session | None = None
        self._lock = asyncio.Lock()
        self._disposed = False

    @property
    def status(self) -> LaunchStatus:
        return self._status

    def _set_status(self, token: str, **changes: object) -> None:
        # Every asynchronous notification is bound to the launch that made it.
        if self._status.token != token:
            return
        self._status = replace(self._status, **changes)
        if self._on_status is not None:
            try:
                self._on_status(self._status)
            except Exception:
                _LOG.exception("Notebook chart status callback failed")

    async def launch(self, snapshot_path: str | os.PathLike) -> LaunchStatus:
        """Validate and start a viewer, or return the already-active session.

        Cancelling the caller does not abandon an in-flight process creation:
        the controller retains ownership, and ``dispose`` can still stop it.
        """
        return await asyncio.shield(self._launch(snapshot_path))

    async def _launch(self, snapshot_path: str | os.PathLike) -> LaunchStatus:
        async with self._lock:
            if self._disposed:
                raise RuntimeError("launcher has been disposed")
            if self._status.state in _ACTIVE:
                return self._status

            token = secrets.token_urlsafe(24)
            path = Path(snapshot_path).expanduser().resolve()
            self._status = LaunchStatus(token=token, snapshot_path=str(path))
            self._set_status(token, state="starting", message="Validating snapshot")
            log: TextIO | None = None
            ready_path: Path | None = None
            try:
                document = await asyncio.to_thread(snapshot.load_snapshot, path)
                dataset_id = document["dataset_id"]
                dataset_generation = document["dataset_generation"]
                # Separate files avoid an unread PIPE, and retain logs for diagnosis.
                log_fd, log_name = tempfile.mkstemp(prefix="notebook-chart-", suffix=".log")
                log = os.fdopen(log_fd, "w", encoding="utf-8")
                self._set_status(token, log_path=log_name, message="Starting viewer")
                ready_fd, ready_name = tempfile.mkstemp(prefix="notebook-chart-ready-", suffix=".json")
                os.close(ready_fd)
                ready_path = Path(ready_name)
                ready_path.unlink()
                args = [
                    str(Path(sys.executable).resolve()), str(self._child_script),
                    "--snapshot", str(path), "--ready-file", str(ready_path),
                    f"--token={token}",
                ]
                process = await asyncio.to_thread(
                    subprocess.Popen, args, shell=False, stdin=subprocess.DEVNULL,
                    stdout=log, stderr=subprocess.STDOUT,
                )
            except Exception as exc:
                if ready_path is not None:
                    ready_path.unlink(missing_ok=True)
                if log is not None:
                    log.close()
                self._set_status(token, state="failed", message=f"Could not launch viewer: {exc}")
                return self._status

            loop = asyncio.get_running_loop()
            session = _Session(
                token=token, process=process, ready_path=ready_path, log=log,
                dataset_id=dataset_id, dataset_generation=dataset_generation,
                startup_deadline=loop.time() + self._startup_timeout,
                done=loop.create_future(),
            )
            self._session = session
            self._set_status(token, pid=process.pid, message="Waiting for a rendered frame")
            session.watcher = asyncio.create_task(self._watch(session))
            return self._status

    def _handle_ready(self, session: _Session, payload: object) -> None:
        if (self._session is not session or self._status.token != session.token
                or session.ready or session.stop_reason is not None
                or not isinstance(payload, dict)):
            return
        if (payload.get("token") != session.token
                or payload.get("dataset_id") != session.dataset_id
                or type(payload.get("dataset_generation")) is not int
                or payload["dataset_generation"] != session.dataset_generation):
            return
        session.ready = True
        self._set_status(session.token, state="running", message="Viewer rendered a frame")

    def _request_stop(self, session: _Session, reason: str) -> None:
        if session.stop_reason is not None:
            return
        session.stop_reason = reason
        session.stop_deadline = asyncio.get_running_loop().time() + self._stop_timeout
        message = "Startup timed out; stopping viewer" if reason == "timeout" else "Stopping viewer"
        self._set_status(session.token, state="stopping", message=message)
        if session.process.poll() is None:
            try:
                session.process.terminate()
            except ProcessLookupError:
                pass
            except OSError as exc:
                # A child can exit between poll and terminate on Windows.
                if session.process.poll() is None:
                    _LOG.warning("Could not terminate viewer; will escalate: %s", exc)

    async def _watch(self, session: _Session) -> None:
        loop = asyncio.get_running_loop()
        try:
            while True:
                code = session.process.poll()
                if not session.ready and session.stop_reason is None:
                    payload = await asyncio.to_thread(_read_ready, session.ready_path)
                    self._handle_ready(session, payload)
                if code is not None:
                    if session.stop_reason == "timeout":
                        state, message = "failed", "Viewer did not render before the startup timeout"
                    elif session.stop_reason is not None:
                        state, message = "exited", "Viewer stopped"
                    elif not session.ready:
                        state, message = "failed", "Viewer exited before rendering; inspect the log"
                    elif code != 0:
                        state, message = "failed", "Viewer exited with an error; inspect the log"
                    else:
                        state, message = "exited", "Viewer closed"
                    self._set_status(session.token, state=state, exit_code=code, message=message)
                    break
                now = loop.time()
                if session.stop_reason is None and not session.ready and now >= session.startup_deadline:
                    self._request_stop(session, "timeout")
                elif (session.stop_deadline is not None and not session.killed
                      and now >= session.stop_deadline):
                    session.killed = True
                    try:
                        session.process.kill()
                    except ProcessLookupError:
                        pass
                    except OSError as exc:
                        if session.process.poll() is None:
                            _LOG.warning("Could not kill viewer: %s", exc)
                await asyncio.sleep(self._poll_interval)
        finally:
            try:
                session.ready_path.unlink(missing_ok=True)
            except OSError:
                _LOG.exception("Could not remove viewer readiness artifact")
            try:
                session.log.close()
            finally:
                if not session.done.done():
                    session.done.set_result(None)

    async def stop(self) -> LaunchStatus:
        """Request termination, escalate if needed, and asynchronously reap."""
        async with self._lock:
            session = self._session
            if session is None or session.done.done():
                return self._status
            self._request_stop(session, "stop")
        await asyncio.shield(session.done)
        return self._status

    async def dispose(self) -> LaunchStatus:
        """Permanently close this controller and stop/reap its owned child."""
        async with self._lock:
            self._disposed = True
            session = self._session
            if session is None or session.done.done():
                return self._status
            self._request_stop(session, "stop")
        await asyncio.shield(session.done)
        return self._status
