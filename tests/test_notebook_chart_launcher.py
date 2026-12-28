"""Exercise the notebook controller against real, small helper processes."""

import asyncio
from pathlib import Path
import textwrap
import threading

import pytest

from notebook_chart_demo import launcher as launch_module
from notebook_chart_demo.launcher import Launcher


IDENTITY = {"dataset_id": "fixture", "dataset_generation": 3}


def helper(tmp_path, mode):
    # Spaces exercise argument-list and absolute-path handling on every platform.
    script = tmp_path / f"helper {mode}.py"
    script.write_text(textwrap.dedent(f"""
        import argparse
        import json
        import os
        import sys
        import time

        parser = argparse.ArgumentParser()
        parser.add_argument('--snapshot', required=True)
        parser.add_argument('--ready-file', required=True)
        parser.add_argument('--token', required=True)
        args = parser.parse_args()
        assert os.path.isabs(args.snapshot) and os.path.isfile(args.snapshot)
        assert os.path.isabs(args.ready_file)
        mode = {mode!r}
        if mode == 'fail':
            print('diagnostic from helper', flush=True)
            sys.exit(7)
        if mode == 'noisy':
            print('x' * 200000, flush=True)
        if mode in ('ready', 'noisy', 'stale', 'stale-then-ready', 'wrong-identity', 'close'):
            payload = {{'token': args.token, 'dataset_id': 'fixture', 'dataset_generation': 3}}
            if mode in ('stale', 'stale-then-ready'):
                payload['token'] = 'old-launch'
            if mode == 'wrong-identity':
                payload['dataset_generation'] = 2
            with open(args.ready_file, 'w', encoding='utf-8') as out:
                json.dump(payload, out)
            if mode == 'stale-then-ready':
                time.sleep(0.25)
                payload['token'] = args.token
                with open(args.ready_file, 'w', encoding='utf-8') as out:
                    json.dump(payload, out)
            if mode == 'close':
                time.sleep(0.1)
                sys.exit(0)
        while True:
            time.sleep(0.05)
    """), encoding="utf-8")
    return script


@pytest.fixture
def input_snapshot(tmp_path, monkeypatch):
    path = tmp_path / "snapshot with spaces.json"
    path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(launch_module.tempfile, "tempdir", str(tmp_path))
    seen = []

    def load(path_arg):
        seen.append(path_arg)
        return IDENTITY.copy()

    monkeypatch.setattr(launch_module.snapshot, "load_snapshot", load)
    return path, seen


def controller(script, callback=None, *, startup_timeout=2, stop_timeout=0.15):
    return Launcher(callback, child_script=script, startup_timeout=startup_timeout,
                    stop_timeout=stop_timeout, poll_interval=0.01)


async def until(predicate, timeout=4):
    end = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() >= end:
            raise AssertionError("timed out waiting for launcher state")
        await asyncio.sleep(0.01)


def test_ready_duplicate_launch_and_stop(tmp_path, input_snapshot):
    path, seen = input_snapshot
    events = []
    child = helper(tmp_path, "noisy")

    async def run():
        host = controller(child, events.append)
        first, second = await asyncio.gather(host.launch(path), host.launch(path))
        assert first.pid == second.pid and first.token == second.token
        assert first.snapshot_path == str(path.resolve())
        assert seen == [path.resolve()]
        assert first.pid is not None and Path(first.log_path).is_absolute()
        await until(lambda: host.status.state == "running")
        session = host._session
        ready_path = session.ready_path
        assert ready_path.exists()
        result, again = await asyncio.gather(host.stop(), host.stop())
        assert result.state == again.state == "exited"
        assert result.exit_code is not None and session.process.poll() is not None
        assert not ready_path.exists()
        assert session.log.closed and path.exists()
        assert Path(result.log_path).stat().st_size > 100_000
        assert await host.stop() == host.status
        assert {event.state for event in events} >= {"starting", "running", "stopping", "exited"}
        await host.dispose()

    asyncio.run(run())


def test_exported_snapshot_is_validated_before_real_child(tmp_path, monkeypatch):
    from notebook_chart_demo.fixtures import make_snapshot
    from notebook_chart_demo.snapshot import export_snapshot

    monkeypatch.setattr(launch_module.tempfile, "tempdir", str(tmp_path))
    path = export_snapshot(make_snapshot(dataset_id="fixture", dataset_generation=3), tmp_path)

    async def run():
        host = controller(helper(tmp_path, "ready"))
        await host.launch(path)
        await until(lambda: host.status.state in ("running", "failed"))
        assert host.status.state == "running", host.status.message
        await host.dispose()
        assert path.exists()

    asyncio.run(run())


def test_dash_prefixed_token_is_accepted_by_child(tmp_path, input_snapshot, monkeypatch):
    path, _ = input_snapshot
    monkeypatch.setattr(launch_module.secrets, "token_urlsafe", lambda _: "-leading-dash")

    async def run():
        host = controller(helper(tmp_path, "ready"))
        try:
            result = await host.launch(path)
            assert result.token == "-leading-dash"
            await until(lambda: host.status.state in ("running", "failed"))
            assert host.status.state == "running", (
                host.status.message, Path(result.log_path).read_text(encoding="utf-8")
            )
        finally:
            await host.dispose()

    asyncio.run(run())


def test_failed_child_reports_log_and_can_relaunch(tmp_path, input_snapshot):
    path, _ = input_snapshot

    async def run():
        host = controller(helper(tmp_path, "fail"))
        first = await host.launch(path)
        await until(lambda: host.status.state == "failed")
        assert host.status.exit_code == 7
        assert "before rendering" in host.status.message
        assert "diagnostic from helper" in Path(first.log_path).read_text(encoding="utf-8")
        assert not host._session.ready_path.exists()
        host._child_script = helper(tmp_path, "ready")
        second = await host.launch(path)
        assert second.token != first.token
        await until(lambda: host.status.state == "running")
        await host.dispose()

    asyncio.run(run())


def test_stale_token_cannot_mark_ready_but_current_token_can(tmp_path, input_snapshot):
    path, _ = input_snapshot

    async def run():
        events = []
        host = controller(helper(tmp_path, "stale-then-ready"), events.append)
        await host.launch(path)
        await until(lambda: host._session.ready_path.exists())
        await asyncio.sleep(0.08)
        assert host.status.state == "starting"
        await until(lambda: host.status.state == "running")
        assert [event.state for event in events].count("running") == 1
        await host.stop()

    asyncio.run(run())


@pytest.mark.parametrize("mode", ["wrong-identity", "stale"])
def test_timeout_invalid_readiness_reaps_and_retains_diagnostics(tmp_path, input_snapshot, mode):
    path, _ = input_snapshot

    async def run():
        host = controller(helper(tmp_path, mode), startup_timeout=0.4)
        result = await host.launch(path)
        await until(lambda: host.status.state == "failed")
        assert "timeout" in host.status.message
        assert host.status.exit_code is not None
        assert host._session.process.poll() is not None
        assert not host._session.ready_path.exists()
        assert host._session.log.closed
        assert Path(result.log_path).exists() and path.exists()
        await host.dispose()

    asyncio.run(run())


def test_stop_during_startup_and_dispose_are_idempotent(tmp_path, input_snapshot):
    path, _ = input_snapshot

    async def run():
        host = controller(helper(tmp_path, "wait"))
        await host.launch(path)
        session = host._session
        assert host.status.state == "starting"
        await asyncio.gather(host.stop(), host.stop())
        assert session.process.poll() is not None
        assert session.log.closed and not session.ready_path.exists()
        await host.dispose()
        await host.dispose()
        with pytest.raises(RuntimeError, match="disposed"):
            await host.launch(path)

    asyncio.run(run())


def test_normal_close_and_controller_replacement(tmp_path, input_snapshot):
    path, _ = input_snapshot

    async def run():
        closed = controller(helper(tmp_path, "close"))
        await closed.launch(path)
        await until(lambda: closed.status.state == "exited")
        assert closed.status.exit_code == 0
        assert closed._session.process.poll() == 0
        assert not closed._session.ready_path.exists()
        await closed.dispose()

        old = controller(helper(tmp_path, "ready"))
        await old.launch(path)
        await until(lambda: old.status.state == "running")
        old_session = old._session
        await old.dispose()  # notebook cell rerun disposes before replacing it
        assert old_session.process.poll() is not None
        new = controller(helper(tmp_path, "ready"))
        await new.launch(path)
        await until(lambda: new.status.state == "running")
        assert new.status.pid != old.status.pid
        await new.dispose()

    asyncio.run(run())


def test_stop_escalates_to_kill_and_reaps(tmp_path, input_snapshot, monkeypatch):
    path, _ = input_snapshot

    async def run():
        host = controller(helper(tmp_path, "ready"), stop_timeout=0.08)
        await host.launch(path)
        await until(lambda: host.status.state == "running")
        session = host._session
        # Windows terminate is forceful, so make terminate a no-op on all
        # platforms to exercise the real process's kill-and-reap path.
        monkeypatch.setattr(session.process, "terminate", lambda: None)
        await host.stop()
        assert session.killed and session.process.poll() is not None
        assert host.status.state == "exited" and host.status.exit_code is not None
        assert not session.ready_path.exists() and session.log.closed

    asyncio.run(run())


def test_old_notifications_cannot_overwrite_a_new_session(tmp_path, input_snapshot):
    path, _ = input_snapshot

    async def run():
        host = controller(helper(tmp_path, "ready"))
        await host.launch(path)
        await until(lambda: host.status.state == "running")
        old = host._session
        await host.stop()
        await host.launch(path)
        await until(lambda: host.status.state == "running")
        current = host.status
        host._handle_ready(old, {"token": old.token, **IDENTITY})
        host._set_status(old.token, state="failed", exit_code=99, message="old exit")
        assert host.status == current
        await host.dispose()

    asyncio.run(run())


def test_malformed_snapshot_fails_before_process_creation(tmp_path, monkeypatch):
    path = tmp_path / "malformed snapshot.json"
    path.write_text('{"format":', encoding="utf-8")

    def no_spawn(*args, **kwargs):
        pytest.fail("malformed snapshots must not start a child")

    monkeypatch.setattr(launch_module.subprocess, "Popen", no_spawn)

    async def run():
        host = controller(helper(tmp_path, "ready"))
        result = await host.launch(path)
        assert result.state == "failed" and result.pid is None
        assert result.message and result.log_path is None and path.exists()
        await host.dispose()

    asyncio.run(run())


def test_invalid_snapshot_never_spawns(tmp_path, input_snapshot, monkeypatch):
    path, _ = input_snapshot

    def reject(_):
        raise ValueError("bad references")

    def no_spawn(*args, **kwargs):
        pytest.fail("invalid snapshots must not start a child")

    monkeypatch.setattr(launch_module.snapshot, "load_snapshot", reject)
    monkeypatch.setattr(launch_module.subprocess, "Popen", no_spawn)

    async def run():
        host = controller(helper(tmp_path, "ready"))
        result = await host.launch(path)
        assert result.state == "failed" and "bad references" in result.message
        assert result.pid is None and result.log_path is None
        assert path.exists()
        await host.dispose()

    asyncio.run(run())


def test_validation_does_not_block_event_loop(tmp_path, input_snapshot, monkeypatch):
    path, _ = input_snapshot
    entered = threading.Event()
    release = threading.Event()

    def slow_load(_):
        entered.set()
        if not release.wait(3):
            raise RuntimeError("test failed to release validation")
        return IDENTITY.copy()

    monkeypatch.setattr(launch_module.snapshot, "load_snapshot", slow_load)

    async def run():
        host = controller(helper(tmp_path, "ready"))
        launch = asyncio.create_task(host.launch(path))
        try:
            await until(entered.is_set)
            assert not launch.done()
        finally:
            release.set()
        await launch
        await host.dispose()

    asyncio.run(run())


def test_spawn_cancellation_keeps_child_owned(tmp_path, input_snapshot, monkeypatch):
    path, _ = input_snapshot
    entered, release = threading.Event(), threading.Event()
    popen = launch_module.subprocess.Popen

    def slow_spawn(*args, **kwargs):
        entered.set()
        if not release.wait(3):
            raise RuntimeError("test failed to release process creation")
        return popen(*args, **kwargs)

    monkeypatch.setattr(launch_module.subprocess, "Popen", slow_spawn)

    async def run():
        host = controller(helper(tmp_path, "ready"))
        launch = asyncio.create_task(host.launch(path))
        try:
            await until(entered.is_set)
            assert not launch.done()  # event loop is still running
            launch.cancel()
            with pytest.raises(asyncio.CancelledError):
                await launch
            disposal = asyncio.create_task(host.dispose())
        finally:
            release.set()
        await disposal
        assert host._session.process.poll() is not None
        assert host._session.log.closed and not host._session.ready_path.exists()

    asyncio.run(run())
