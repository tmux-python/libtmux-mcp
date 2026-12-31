"""Owned program tools through the public MCP client."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import importlib
import json
import logging
import os
import pathlib
import signal
import subprocess
import sys
import textwrap
import threading
import typing as t

import anyio
import libtmux
import pytest
from fastmcp import Client, FastMCP
from fastmcp.server.dependencies import get_context
from libtmux import Server, Session, exc
from libtmux.common import has_gte_version
from mcp.types import CancelledNotification, CancelledNotificationParams

from libtmux_mcp import _programs
from libtmux_mcp._utils import _run_tmux_command
from libtmux_mcp.middleware import ToolErrorResultMiddleware
from libtmux_mcp.server import build_mcp_server
from libtmux_mcp.tools import program_tools, register_tools

_CORE_OWNS_PROGRAMS = hasattr(Session, "run_program")

#: The installed libtmux owns programs, on any tmux.
needs_program_core = pytest.mark.skipif(
    not _CORE_OWNS_PROGRAMS, reason="needs a libtmux with owned programs"
)

#: The installed libtmux owns programs and the daemon can run one.
owns_programs = pytest.mark.skipif(
    not _CORE_OWNS_PROGRAMS or not has_gte_version("3.8"),
    reason="needs a libtmux with owned programs and tmux 3.8",
)


def _application() -> FastMCP:
    app = FastMCP("program-tools-test")
    app.add_middleware(ToolErrorResultMiddleware())
    register_tools(app)
    return app


def _core_program() -> t.Any:
    """Return ``libtmux.program``, which only a libtmux with owned programs has."""
    return importlib.import_module("libtmux.program")


def _session_panes(session: Session) -> list[str]:
    return _run_tmux_command(session, "list-panes", "-s", "-F", "#{pane_id}").stdout


def _server_panes(session: Session) -> list[str]:
    return _run_tmux_command(
        session.server, "list-panes", "-a", "-F", "#{session_id} #{pane_id}"
    ).stdout


#: Python source that keeps a test program alive until ``_run_held`` lets it go.
_HOLD = "open(os.environ['HOLD']).read(1)"


async def _run_held(
    client: Client[t.Any],
    session: Session,
    hold: pathlib.Path,
    expect: str,
    arguments: dict[str, t.Any],
) -> t.Any:
    """Run a program that stays until *expect* is on its screen, then let it exit.

    A retained pane can miss what a program writes just before it exits. The
    program blocks on the *hold* FIFO until a second request, served while
    ``run_program`` waits, has read *expect* from the owned pane.
    """
    if not hold.exists():
        os.mkfifo(hold, 0o600)
    descriptor = os.open(hold, os.O_RDWR | os.O_NONBLOCK)
    before = set(_server_panes(session))
    route = {"socket_name": session.server.socket_name}
    task = asyncio.create_task(
        client.call_tool(
            "run_program",
            {
                "session_id": session.session_id,
                **route,
                **arguments,
                "environment": {**arguments.get("environment", {}), "HOLD": str(hold)},
            },
            raise_on_error=False,
        )
    )
    try:
        async with asyncio.timeout(20):
            seen = False
            while not seen and not task.done():
                for owned in set(_server_panes(session)) - before:
                    screen = await client.call_tool(
                        "capture_pane",
                        {"pane_id": owned.split()[1], **route},
                        raise_on_error=False,
                    )
                    seen = not screen.is_error and expect in str(screen.data)
                await asyncio.sleep(0.02)
        os.write(descriptor, b"\n")
        return await task
    finally:
        os.close(descriptor)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task


def _touch(marker: pathlib.Path) -> list[str]:
    """Return an argv that leaves *marker* behind if it ever runs."""
    return [
        sys.executable,
        "-c",
        "import pathlib,sys; pathlib.Path(sys.argv[1]).touch()",
        str(marker),
    ]


@owns_programs
def test_program_run_returns_exit_output_and_preserves_parent(
    mcp_session: Session, tmp_path: pathlib.Path
) -> None:
    """One public call owns argv, environment, geometry and terminal cleanup."""
    unrelated = mcp_session.active_window.split()
    before = _server_panes(mcp_session)
    arguments = ["space value", "$HOME", "semi;", ""]
    source = (
        "import json,os,sys; "
        "print(json.dumps([sys.argv[1:], os.getcwd(), os.environ['PROGRAM_VALUE'], "
        "list(os.get_terminal_size())])); "
        "sys.stdout.write('unterminated final line'); sys.stdout.flush(); "
        f"{_HOLD}; raise SystemExit(7)"
    )

    async def exercise() -> None:
        async with Client(_application()) as client:
            listed = {tool.name for tool in await client.list_tools()}
            assert {"run_program", "list_program_runs", "cleanup_program"} <= listed
            result = await _run_held(
                client,
                mcp_session,
                tmp_path / "hold",
                "unterminated final line",
                {
                    "argv": [sys.executable, "-c", source, *arguments],
                    "start_directory": str(tmp_path),
                    "environment": {"PROGRAM_VALUE": "literal ; $HOME"},
                    "width": 90,
                    "height": 21,
                },
            )
            data = result.structured_content
            assert data is not None
            assert data["exit_status"] == 7 and data["exit_signal"] is None
            expected = json.dumps(
                [arguments, str(tmp_path), "literal ; $HOME", [90, 21]]
            )
            assert expected in data["screen_text"]
            assert data["screen_text"].endswith("unterminated final line")
            assert data["pane_removed"] and not data["screen_truncated"]
            assert data["history_complete"] is None
            owned = f"{mcp_session.session_id} {data['pane_id']}"
            assert owned not in before and owned not in _server_panes(mcp_session)
            records = await client.call_tool("list_program_runs", {})
            assert records.data.items == []

    asyncio.run(exercise())
    assert f"{mcp_session.session_id} {unrelated.pane_id}" in before
    assert _server_panes(mcp_session) == before


@owns_programs
def test_program_run_reports_a_signal(mcp_session: Session) -> None:
    """A program ended by a signal reports the signal and no exit status."""
    source = "import os,signal; os.kill(os.getpid(), signal.SIGTERM)"

    async def exercise() -> None:
        async with Client(_application()) as client:
            result = await client.call_tool(
                "run_program",
                {
                    "session_id": mcp_session.session_id,
                    "socket_name": mcp_session.server.socket_name,
                    "argv": [sys.executable, "-c", source],
                },
            )
            data = result.structured_content
            assert data is not None
            assert data["exit_status"] is None
            # tmux prints the number on Linux and the name where libc has one.
            assert data["exit_signal"].upper() in {str(int(signal.SIGTERM)), "TERM"}
            assert data["pane_removed"]

    asyncio.run(exercise())


@owns_programs
def test_program_run_observes_an_immediate_exit(mcp_session: Session) -> None:
    """A program that exits before any wait starts still reports its status."""
    before = _server_panes(mcp_session)

    async def exercise() -> None:
        async with Client(_application()) as client:
            result = await client.call_tool(
                "run_program",
                {
                    "session_id": mcp_session.session_id,
                    "socket_name": mcp_session.server.socket_name,
                    "argv": ["/bin/sh", "-c", "exit 7"],
                },
            )
            data = result.structured_content
            assert data is not None
            assert data["exit_status"] == 7 and data["exit_signal"] is None
            assert data["screen_text"] == ""

    asyncio.run(exercise())
    assert _server_panes(mcp_session) == before


@owns_programs
def test_program_run_accepts_a_lone_executable(
    mcp_session: Session, tmp_path: pathlib.Path
) -> None:
    """A one-element argv runs that file, with no arguments and no shell parsing."""
    executable = tmp_path / "lone $HOME;"
    executable.write_text("#!/bin/sh\nexit $(( $# + 40 ))\n")
    executable.chmod(0o755)

    async def exercise() -> None:
        async with Client(_application()) as client:
            result = await client.call_tool(
                "run_program",
                {
                    "session_id": mcp_session.session_id,
                    "socket_name": mcp_session.server.socket_name,
                    "argv": [str(executable)],
                },
                raise_on_error=False,
            )
            assert not result.is_error, result.content
            data = result.structured_content
            assert data is not None
            assert data["exit_status"] == 40

    asyncio.run(exercise())


@pytest.mark.parametrize(
    ("argv", "error_type"),
    [
        pytest.param([], "ValidationError", id="no-arguments"),
        pytest.param([""], "ValueError", marks=needs_program_core, id="empty-name"),
        pytest.param(
            ["", "argument"],
            "ValueError",
            marks=needs_program_core,
            id="empty-name-with-argument",
        ),
    ],
)
def test_program_run_rejects_an_empty_program(
    mcp_session: Session, argv: list[str], error_type: str
) -> None:
    """An empty argv or an empty program name is refused before anything starts.

    The tool schema refuses an empty list and libtmux refuses an empty name.
    The error type tells either refusal from a program that ran and failed.
    """
    before = _server_panes(mcp_session)

    async def exercise() -> None:
        async with Client(_application()) as client:
            result = await client.call_tool(
                "run_program",
                {
                    "session_id": mcp_session.session_id,
                    "socket_name": mcp_session.server.socket_name,
                    "argv": argv,
                },
                raise_on_error=False,
            )
            assert result.is_error
            meta = result.meta or {}
            assert meta["error_type"] == error_type
            assert "program_recovery_id" not in meta
            assert (await client.call_tool("list_program_runs", {})).data.items == []

    asyncio.run(exercise())
    assert _server_panes(mcp_session) == before


def test_program_run_refuses_without_a_program_core(
    mcp_session: Session, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A libtmux without owned programs starts nothing and says why.

    A released libtmux is this case as installed. A libtmux that owns programs
    has the two methods removed for the test, since two libtmux versions cannot
    be installed side by side.
    """
    monkeypatch.delattr(Session, "run_program", raising=False)
    monkeypatch.delattr(Server, "capabilities", raising=False)
    reason = f"installed libtmux {libtmux.__version__} does not provide owned programs"
    marker = tmp_path / "launched"
    before = _server_panes(mcp_session)
    pid, start_time, version = (
        _run_tmux_command(
            mcp_session.server,
            "display-message",
            "-p",
            "#{pid}|#{start_time}|#{version}",
        )
        .stdout[0]
        .split("|")
    )

    async def exercise() -> None:
        async with Client(_application()) as client:
            refused = await client.call_tool(
                "run_program",
                {
                    "session_id": mcp_session.session_id,
                    "socket_name": mcp_session.server.socket_name,
                    "argv": _touch(marker),
                },
                raise_on_error=False,
            )
            assert refused.is_error
            text = refused.content[0].text
            assert text.startswith(f"Unsupported feature program-owned: {reason}\n")
            assert "get_server_capabilities" in text
            meta = refused.meta or {}
            assert meta["expected"] is True
            assert "program_recovery_id" not in meta
            assert (await client.call_tool("list_program_runs", {})).data.items == []
            report = await client.call_tool(
                "get_server_capabilities",
                {"socket_name": mcp_session.server.socket_name},
            )
            assert report.structured_content == {
                "pid": int(pid),
                "start_time": int(start_time),
                "version": version,
                "features": [
                    {
                        "name": "program-owned",
                        "since": None,
                        "status": "unsupported",
                        "reason": reason,
                    }
                ],
            }

    asyncio.run(exercise())
    assert not marker.exists()
    assert _server_panes(mcp_session) == before


@pytest.mark.skipif(
    not _CORE_OWNS_PROGRAMS or has_gte_version("3.8"),
    reason="needs a libtmux with owned programs and tmux below 3.8",
)
def test_program_run_refuses_below_tmux_3_8(
    mcp_session: Session, tmp_path: pathlib.Path
) -> None:
    """A daemon below tmux 3.8 gets the unsupported result and no pane."""
    marker = tmp_path / "launched"
    before = _server_panes(mcp_session)

    async def exercise() -> None:
        async with Client(_application()) as client:
            refused = await client.call_tool(
                "run_program",
                {
                    "session_id": mcp_session.session_id,
                    "socket_name": mcp_session.server.socket_name,
                    "argv": _touch(marker),
                },
                raise_on_error=False,
            )
            assert refused.is_error
            text = refused.content[0].text
            assert text.startswith("Unsupported feature program-owned: ")
            assert "requires tmux 3.8 or newer" in text
            meta = refused.meta or {}
            assert meta["error_type"] == "VersionTooLow" and meta["expected"] is True
            assert "program_recovery_id" not in meta
            assert (await client.call_tool("list_program_runs", {})).data.items == []
            report = await client.call_tool(
                "get_server_capabilities",
                {"socket_name": mcp_session.server.socket_name},
            )
            data = report.structured_content
            assert data is not None
            (owned,) = (
                item for item in data["features"] if item["name"] == "program-owned"
            )
            assert owned == {
                "name": "program-owned",
                "since": "3.8",
                "status": "unsupported",
                "reason": f"requires tmux 3.8 or newer (daemon {data['version']})",
            }

    asyncio.run(exercise())
    assert not marker.exists()
    assert _server_panes(mcp_session) == before


def test_program_run_reports_a_version_refusal_as_unsupported(
    mcp_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ``VersionTooLow`` from libtmux becomes the unsupported result.

    Stubs stand in for libtmux here because a released libtmux has no owned
    programs to refuse with. ``test_program_run_refuses_below_tmux_3_8`` runs
    the real refusal where the installed libtmux and tmux allow it.
    """
    message = "An owned program requires tmux 3.8 or newer (daemon 3.7c)"

    def refuse(*args: t.Any, **kwargs: t.Any) -> t.NoReturn:
        raise exc.VersionTooLow(message)

    monkeypatch.setattr(Session, "run_program", refuse, raising=False)
    monkeypatch.setattr(Server, "capabilities", refuse, raising=False)

    async def exercise() -> None:
        async with Client(_application()) as client:
            refused = await client.call_tool(
                "run_program",
                {
                    "session_id": mcp_session.session_id,
                    "socket_name": mcp_session.server.socket_name,
                    "argv": ["true"],
                },
                raise_on_error=False,
            )
            assert refused.is_error
            text = refused.content[0].text
            assert text.startswith(f"Unsupported feature program-owned: {message}\n")
            assert "get_server_capabilities" in text
            meta = refused.meta or {}
            assert meta["error_type"] == "VersionTooLow" and meta["expected"] is True
            assert (await client.call_tool("list_program_runs", {})).data.items == []

    asyncio.run(exercise())


def test_program_tools_advertise_their_contract() -> None:
    """The wire schemas carry the argv bound and the nullable first release."""

    async def exercise() -> None:
        async with Client(_application()) as client:
            tools = {tool.name: tool for tool in await client.list_tools()}
            run = tools["run_program"]
            assert run.input_schema["required"] == ["session_id", "argv"]
            argv = run.input_schema["properties"]["argv"]
            assert (argv["minItems"], argv["maxItems"]) == (1, 256)
            assert "Unsupported feature" in (run.description or "")
            report = tools["get_server_capabilities"].output_schema
            assert report is not None
            since = report["properties"]["features"]["items"]["properties"]["since"]
            assert since["anyOf"] == [{"type": "string"}, {"type": "null"}]

    asyncio.run(exercise())


def test_read_only_selection_hides_program_execution() -> None:
    """``LIBTMUX_TOOLSETS=inspect`` lists the program reads and no execution."""
    code = textwrap.dedent(
        """
        import asyncio
        import json

        from fastmcp import Client

        from libtmux_mcp.server import build_mcp_server


        async def main():
            async with Client(build_mcp_server()) as client:
                names = {tool.name for tool in await client.list_tools()}
                refused = await client.call_tool(
                    "run_program",
                    {"session_id": "$0", "argv": ["true"]},
                    raise_on_error=False,
                )
                print(json.dumps([sorted(names), refused.content[0].text]))


        asyncio.run(main())
        """
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "LIBTMUX_TOOLSETS": "inspect"},
    )

    assert proc.returncode == 0, proc.stderr
    names, refusal = json.loads(proc.stdout)
    assert {"get_server_capabilities", "list_program_runs", "get_program_run"} <= set(
        names
    )
    assert not {"run_program", "cleanup_program"} & set(names)
    assert refusal == "Unknown tool: 'run_program'"


@pytest.mark.parametrize("malformed", [pytest.param(False, marks=owns_programs), True])
def test_program_audit_redacts_argv_before_validation(
    mcp_session: Session, caplog: pytest.LogCaptureFixture, malformed: bool
) -> None:
    """Public calls redact both accepted argv and rejected payload shapes."""
    secret = "PROGRAM_ARG_PAYLOAD_72be"
    environment_secret = "PROGRAM_ENV_PAYLOAD_d628"
    argv: t.Any = (
        {secret: "invalid list"}
        if malformed
        else [sys.executable, "-c", "raise SystemExit(7)", secret]
    )

    async def exercise() -> None:
        async with Client(build_mcp_server()) as client:
            result = await client.call_tool(
                "run_program",
                {
                    "session_id": mcp_session.session_id,
                    "socket_name": mcp_session.server.socket_name,
                    "argv": argv,
                    "environment": {"PROGRAM_VALUE": environment_secret},
                },
                raise_on_error=False,
            )
            assert result.is_error is malformed
            if not malformed:
                assert result.structured_content is not None
                assert result.structured_content["exit_status"] == 7

    with caplog.at_level(logging.INFO, logger="libtmux_mcp.audit"):
        asyncio.run(exercise())
    messages = [record.getMessage() for record in caplog.records]
    audit = [
        record.getMessage()
        for record in caplog.records
        if record.name == "libtmux_mcp.audit"
    ]
    assert any("tool=run_program" in message for message in audit)
    assert any("sha256_prefix" in message for message in audit)
    assert all(secret not in message for message in messages)
    assert all(environment_secret not in message for message in messages)


@owns_programs
def test_program_rejected_launch_recovers_after_verified_removal(
    mcp_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Native errors hide payloads and absent-pane cleanup survives lost observation."""
    program = _core_program()
    store = _programs._ProgramRuns()
    monkeypatch.setattr(program_tools, "_program_runs", store)
    native = program._Client.__init__
    argument = "PROGRAM_RECOVERY_ARG_ba71"
    environment = "PROGRAM_RECOVERY_ENV_c329"
    before = _session_panes(mcp_session)

    def reject_launch(client: t.Any, command: tuple[str, ...], *args: t.Any) -> None:
        changed = tuple(
            value.replace("respawn-pane ", "program-test-invalid-command ", 1)
            for value in command
        )
        native(client, changed, *args)

    def retain_owner(*args: t.Any, **kwargs: t.Any) -> None:
        msg = "Controlled initial removal failure"
        raise OSError(msg)

    async def exercise() -> None:
        async with Client(build_mcp_server()) as client:
            run_id = None
            try:
                with monkeypatch.context() as patch:
                    patch.setattr(program._Client, "__init__", reject_launch)
                    patch.setattr(program.Program, "_remove", retain_owner)
                    result = await client.call_tool(
                        "run_program",
                        {
                            "session_id": mcp_session.session_id,
                            "socket_name": mcp_session.server.socket_name,
                            "argv": [
                                sys.executable,
                                "-c",
                                "raise SystemExit(7)",
                                argument,
                            ],
                            "environment": {"PROGRAM_VALUE": environment},
                        },
                        raise_on_error=False,
                    )
                assert result.is_error
                run_id = (result.meta or {})["program_recovery_id"]
                detail = await client.call_tool("get_program_run", {"run_id": run_id})
                page = await client.call_tool("list_program_runs", {})
                evidence = repr((result, detail, page))
                assert argument not in evidence and environment not in evidence
                records = repr([record.__dict__ for record in caplog.records])
                assert argument not in records and environment not in records
                refused = await client.call_tool(
                    "cleanup_program", {"run_id": run_id}, raise_on_error=False
                )
                assert refused.is_error
                assert (refused.meta or {})["program_recovery_id"] == run_id
                cleanup_errors = (refused.meta or {})["program_cleanup_errors"]
                assert "submitted program lifetime is unknown" in cleanup_errors[-2]
                assert (
                    "program lifetime observation is unavailable" in cleanup_errors[-1]
                )
                owner = store._runs[run_id].owner
                assert owner is not None and owner.recovery.cleanup_pending
                pane_id = owner.recovery.pane_id
                assert pane_id is not None
                assert pane_id in _session_panes(mcp_session)
                _run_tmux_command(mcp_session, "kill-pane", "-t", pane_id)
                cleaned = await client.call_tool(
                    "cleanup_program", {"run_id": run_id}, raise_on_error=False
                )
                assert not cleaned.is_error
                assert cleaned.structured_content is not None
                assert not cleaned.structured_content["cleanup_pending"]
                assert (
                    await client.call_tool("list_program_runs", {})
                ).data.items == []
            finally:
                if run_id is not None and run_id in store._runs:
                    retained = store._runs[run_id]
                    assert retained.owner is not None
                    owner = retained.owner
                    panes = _session_panes(mcp_session)
                    pane_id = owner.recovery.pane_id
                    if pane_id is not None and pane_id in panes:
                        _run_tmux_command(mcp_session, "kill-pane", "-t", pane_id)
                    owner.cleanup(timeout=0.5)
                    assert not owner.recovery.cleanup_pending
                    store.retire(retained)

    with caplog.at_level(logging.DEBUG, logger="libtmux.program"):
        asyncio.run(exercise())
    assert _session_panes(mcp_session) == before


@needs_program_core
def test_program_capabilities_report_the_connected_daemon(mcp_session: Session) -> None:
    """Discovery relays libtmux's capability IDs and decisions unchanged."""
    expected = _programs._core_api(mcp_session.server, "capabilities")()

    async def exercise() -> None:
        async with Client(_application()) as client:
            result = await client.call_tool(
                "get_server_capabilities",
                {"socket_name": mcp_session.server.socket_name},
            )
            data = result.structured_content
            assert data is not None
            assert data["pid"] == expected.pid
            assert data["start_time"] == expected.start_time
            assert data["version"] == expected.version
            relayed = {item["name"]: item for item in data["features"]}
            assert list(relayed) == [item.name for item in expected.features]
            for name, since in (("program-owned", "3.8"), ("program-argv", "3.3a")):
                decision = expected.feature(name)
                assert relayed[name] == {
                    "name": name,
                    "since": since,
                    "status": decision.status,
                    "reason": decision.reason,
                }
            owned = relayed["program-owned"]["status"]
            assert (owned == "supported") is has_gte_version("3.8")

    asyncio.run(exercise())


@owns_programs
def test_program_tail_reports_byte_truncation(
    mcp_session: Session, tmp_path: pathlib.Path
) -> None:
    """The public result keeps a valid UTF-8 tail and explicitly reports loss."""
    source = f"import os; print('prefix' + 'é' * 20 + 'END', flush=True); {_HOLD}"

    async def exercise() -> None:
        async with Client(_application()) as client:
            result = await _run_held(
                client,
                mcp_session,
                tmp_path / "hold",
                "END",
                {"argv": [sys.executable, "-c", source], "output_bytes": 10},
            )
            data = result.structured_content
            assert data is not None
            assert data["screen_truncated"]
            assert data["screen_text"] == "éééEND"
            assert len(data["screen_text"].encode()) <= 10

    asyncio.run(exercise())


@owns_programs
def test_program_cleanup_retry_keeps_exit_and_capture(
    mcp_session: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """Inject a real buffer cleanup failure and recover through the MCP owner ID."""
    program = _core_program()
    discard = program.Program._discard_capture
    source = f"import os; print('kept', flush=True); {_HOLD}; raise SystemExit(7)"

    def fail_discard(owner: t.Any) -> None:
        if owner._capture_buffer is not None:
            msg = "Capture buffer cleanup is temporarily unavailable"
            raise OSError(msg)
        discard(owner)

    async def exercise() -> None:
        async with Client(_application()) as client:
            run_id = None
            cleanup_task = None
            admitted, release = asyncio.Event(), asyncio.Event()
            worker = _programs._run_in_worker

            async def queued(call: t.Callable[[threading.Event], t.Any]) -> t.Any:
                admitted.set()
                await release.wait()
                return await worker(call)

            try:
                with monkeypatch.context() as patch:
                    patch.setattr(program.Program, "_discard_capture", fail_discard)
                    result = await _run_held(
                        client,
                        mcp_session,
                        tmp_path / "hold",
                        "kept",
                        {"argv": [sys.executable, "-c", source]},
                    )
                assert result.is_error
                meta = result.meta or {}
                run_id = meta["program_recovery_id"]
                assert meta["program_cleanup_errors"]
                assert meta["program_observation"]["exit_status"] == 7
                assert meta["program_observation"]["screen_text"] == "kept"
                records = await client.call_tool("list_program_runs", {})
                assert len(records.data.items) == 1
                record = records.data.items[0]
                assert record.run_id == run_id
                assert record.pane_state == "removed"
                assert record.cleanup_pending
                detail = await client.call_tool("get_program_run", {"run_id": run_id})
                assert detail.structured_content is not None
                assert detail.structured_content["last_observation"]["exit_status"] == 7
                # Hold worker admission to expose duplicate queued cleanup requests.
                with monkeypatch.context() as patch:
                    patch.setattr(_programs, "_run_in_worker", queued)
                    cleanup_task = asyncio.create_task(
                        client.call_tool("cleanup_program", {"run_id": run_id})
                    )
                    await asyncio.wait_for(admitted.wait(), 1)
                    records = await client.call_tool("list_program_runs", {})
                    assert records.data.items[0].status == "cleanup_in_progress"
                    duplicate = await asyncio.wait_for(
                        client.call_tool(
                            "cleanup_program", {"run_id": run_id}, raise_on_error=False
                        ),
                        1,
                    )
                    assert duplicate.is_error
            finally:
                release.set()
                if cleanup_task is not None:
                    result = await cleanup_task
                    assert result.structured_content is not None
                    assert result.structured_content["cleanup_pending"] is False
                elif run_id is not None:
                    result = await client.call_tool(
                        "cleanup_program", {"run_id": run_id}
                    )
                    assert result.structured_content is not None
                    assert result.structured_content["cleanup_pending"] is False
            assert (await client.call_tool("list_program_runs", {})).data.items == []

    asyncio.run(exercise())


@needs_program_core
def test_program_rejected_parent_does_not_consume_capacity(
    mcp_session: Session,
) -> None:
    """An effect-free refusal leaves the bounded recovery table empty."""

    async def exercise() -> None:
        async with Client(_application()) as client:
            result = await client.call_tool(
                "run_program",
                {
                    "session_id": "$999999999",
                    "socket_name": mcp_session.server.socket_name,
                    "argv": [sys.executable, "-c", "raise SystemExit(7)"],
                },
                raise_on_error=False,
            )
            assert result.is_error
            assert "program_recovery_id" not in (result.meta or {})
            assert (await client.call_tool("list_program_runs", {})).data.items == []

    asyncio.run(exercise())


@owns_programs
def test_program_recovery_pages_survive_deleted_cursor(
    mcp_session: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """Retain real failed buffers; deletion between pages cannot repeat an owner."""
    program = _core_program()
    discard = program.Program._discard_capture

    def fail_discard(owner: t.Any) -> None:
        if owner._capture_buffer is not None:
            raise OSError("Capture cleanup unavailable: " + "é" * 4096)
        discard(owner)

    async def exercise() -> None:
        async with Client(_application()) as client:
            retained: list[str] = []
            try:
                with monkeypatch.context() as patch:
                    patch.setattr(program.Program, "_discard_capture", fail_discard)
                    source = f"import os; print('retained', flush=True); {_HOLD}"
                    for _ in range(3):
                        result = await _run_held(
                            client,
                            mcp_session,
                            tmp_path / "hold",
                            "retained",
                            {"argv": [sys.executable, "-c", source]},
                        )
                        retained.append((result.meta or {})["program_recovery_id"])
                first = (
                    await client.call_tool("list_program_runs", {"limit": 2})
                ).structured_content
                assert first is not None
                assert [item["run_id"] for item in first["items"]] == retained[:2]
                assert first["next_cursor"] is not None
                for item in first["items"]:
                    assert len(item["error_preview"].encode()) <= 256
                    assert "cleanup_errors" not in item
                    assert "last_observation" not in item
                for limit in (0, 17):
                    refused = await client.call_tool(
                        "list_program_runs", {"limit": limit}, raise_on_error=False
                    )
                    assert refused.is_error
                detail = await client.call_tool(
                    "get_program_run", {"run_id": retained[0]}
                )
                assert detail.structured_content is not None
                assert (
                    detail.structured_content["last_observation"]["screen_text"]
                    == "retained"
                )
                assert all(
                    len(error.encode()) <= 2048
                    for error in detail.structured_content["cleanup_errors"]
                )
                await client.call_tool("cleanup_program", {"run_id": retained[1]})
                retained.pop(1)
                second = (
                    await client.call_tool(
                        "list_program_runs",
                        {"limit": 2, "cursor": first["next_cursor"]},
                    )
                ).structured_content
                assert second is not None
                assert [item["run_id"] for item in second["items"]] == retained[1:]
                assert second["next_cursor"] is None
                current = (
                    await client.call_tool("list_program_runs", {})
                ).structured_content
                assert current is not None
                assert [item["run_id"] for item in current["items"]] == retained
            finally:
                for run_id in retained:
                    await client.call_tool("cleanup_program", {"run_id": run_id})
            empty = (await client.call_tool("list_program_runs", {})).structured_content
            assert empty == {"items": [], "next_cursor": None}

    asyncio.run(exercise())


@owns_programs
@pytest.mark.parametrize("backend", ["asyncio", "anyio"])
def test_program_cancellation_does_not_wait_for_unrelated_executor(
    mcp_session: Session, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    """Occupy the shared executor with a real worker and cancel a program request."""
    before = _session_panes(mcp_session)
    reserve = _programs._ProgramRuns.reserve
    execute = _programs._ProgramRuns.execute

    async def exercise() -> None:
        loop = asyncio.get_running_loop()
        occupied, reserved, joined = (asyncio.Event() for _ in range(3))
        release = threading.Event()

        def unrelated_work() -> None:
            loop.call_soon_threadsafe(occupied.set)
            release.wait()

        def observed_reserve(owner: _programs._ProgramRuns, *args: t.Any) -> t.Any:
            result = reserve(owner, *args)
            reserved.set()
            return result

        async def observed_execute(
            owner: _programs._ProgramRuns, *args: t.Any, **kwargs: t.Any
        ) -> t.Any:
            try:
                return await execute(owner, *args, **kwargs)
            finally:
                joined.set()

        monkeypatch.setattr(_programs._ProgramRuns, "reserve", observed_reserve)
        monkeypatch.setattr(_programs._ProgramRuns, "execute", observed_execute)
        async with Client(_application()) as client:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                loop.set_default_executor(executor)
                limiter = anyio.to_thread.current_default_thread_limiter()
                old_tokens = limiter.total_tokens
                limiter.total_tokens = 1
                blocker = (
                    loop.run_in_executor(None, unrelated_work)
                    if backend == "asyncio"
                    else asyncio.create_task(anyio.to_thread.run_sync(unrelated_work))
                )
                task = None
                try:
                    await asyncio.wait_for(occupied.wait(), 1)
                    task = asyncio.create_task(
                        client.call_tool(
                            "run_program",
                            {
                                "session_id": mcp_session.session_id,
                                "socket_name": mcp_session.server.socket_name,
                                "argv": [
                                    sys.executable,
                                    "-c",
                                    "import signal; signal.pause()",
                                ],
                            },
                        )
                    )
                    await asyncio.wait_for(reserved.wait(), 1)
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
                    await asyncio.wait_for(joined.wait(), 1)
                    assert not blocker.done()
                    assert (
                        await client.call_tool("list_program_runs", {})
                    ).data.items == []
                finally:
                    release.set()
                    await blocker
                    limiter.total_tokens = old_tokens
                    if task is not None:
                        task.cancel()
                        with contextlib.suppress(asyncio.CancelledError, Exception):
                            await task
                    if reserved.is_set():
                        await asyncio.wait_for(joined.wait(), 1)

    asyncio.run(exercise())
    assert _session_panes(mcp_session) == before


@owns_programs
def test_program_thread_start_failure_cannot_execute_later(
    mcp_session: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """Refuse a real thread start, then prove later work cannot drain a lost launch."""
    marker = tmp_path / "unexpected-launch"

    def unavailable(thread: threading.Thread) -> t.NoReturn:
        msg = "Native worker thread creation is unavailable"
        raise RuntimeError(msg)

    async def exercise() -> None:
        async with Client(_application()) as client:
            with monkeypatch.context() as patch:
                patch.setattr(threading.Thread, "start", unavailable)
                refused = await client.call_tool(
                    "run_program",
                    {
                        "session_id": mcp_session.session_id,
                        "socket_name": mcp_session.server.socket_name,
                        "argv": [
                            sys.executable,
                            "-c",
                            "import pathlib,sys; pathlib.Path(sys.argv[1]).touch()",
                            str(marker),
                        ],
                    },
                    raise_on_error=False,
                )
            assert refused.is_error
            assert (await client.call_tool("list_program_runs", {})).data.items == []
            await client.call_tool(
                "get_server_capabilities",
                {"socket_name": mcp_session.server.socket_name},
            )
            assert not marker.exists()
            assert (await client.call_tool("list_program_runs", {})).data.items == []

    asyncio.run(exercise())


@owns_programs
@pytest.mark.parametrize("boundary", ["running", "admission", "cleanup", "disconnect"])
def test_program_request_cancellation_settles_worker(
    mcp_session: Session,
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    boundary: str,
) -> None:
    """Native FIFO readiness and explicit admission/cleanup barriers expose races."""
    fifo = tmp_path / "ready"
    os.mkfifo(fifo, 0o600)
    descriptor = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    before = _session_panes(mcp_session)
    run = _programs._core_api(Session, "run_program")
    execute = _programs._ProgramRuns.execute

    async def exercise() -> None:
        loop = asyncio.get_running_loop()
        ready, entered, cleaned, joined = (asyncio.Event() for _ in range(4))
        admission, release_cleanup = threading.Event(), threading.Event()
        cancellation: list[threading.Event] = []
        request_ids: list[str | int] = []
        if boundary != "admission":
            admission.set()
        if boundary != "cleanup":
            release_cleanup.set()

        def readable() -> None:
            if os.read(descriptor, 64):
                ready.set()
                loop.remove_reader(descriptor)

        def controlled(owner: Session, *args: t.Any, **kwargs: t.Any) -> t.Any:
            if request_ids:
                return run(owner, *args, **kwargs)
            context = get_context().request_context
            assert context is not None
            assert context.request_id is not None
            request_ids.append(context.request_id)
            cancellation.append(kwargs["cancel_event"])
            loop.call_soon_threadsafe(entered.set)
            try:
                assert admission.wait(1), "Admission barrier was not released"
                return run(owner, *args, **kwargs)
            finally:
                loop.call_soon_threadsafe(cleaned.set)
                assert release_cleanup.wait(1), "Cleanup barrier was not released"

        async def observed(
            owner: _programs._ProgramRuns, *args: t.Any, **kwargs: t.Any
        ) -> t.Any:
            context = get_context().request_context
            assert context is not None
            try:
                return await execute(owner, *args, **kwargs)
            finally:
                if request_ids and context.request_id == request_ids[0]:
                    joined.set()

        monkeypatch.setattr(Session, "run_program", controlled)
        monkeypatch.setattr(_programs._ProgramRuns, "execute", observed)
        if boundary == "admission":
            monkeypatch.setattr(_programs, "_MAX_RUNS", 1)
        loop.add_reader(descriptor, readable)
        app = (
            "import os,signal; f=os.open(os.environ['READY_FIFO'],os.O_WRONLY); "
            "os.write(f,b'R'); os.close(f); signal.pause()"
        )
        async with contextlib.AsyncExitStack() as stack:
            client = await stack.enter_async_context(Client(_application()))
            task = asyncio.create_task(
                client.call_tool(
                    "run_program",
                    {
                        "session_id": mcp_session.session_id,
                        "socket_name": mcp_session.server.socket_name,
                        "argv": [sys.executable, "-c", app],
                        "environment": {"READY_FIFO": str(fifo)},
                    },
                )
            )
            try:
                async with asyncio.timeout(1):
                    await (entered if boundary == "admission" else ready).wait()
                    records = await client.call_tool("list_program_runs", {})
                assert len(records.data.items) == 1
                if boundary == "admission":
                    marker = tmp_path / "capacity-bypass"
                    refused = await client.call_tool(
                        "run_program",
                        {
                            "session_id": mcp_session.session_id,
                            "socket_name": mcp_session.server.socket_name,
                            "argv": [
                                sys.executable,
                                "-c",
                                "import pathlib,sys; pathlib.Path(sys.argv[1]).touch()",
                                str(marker),
                            ],
                        },
                        raise_on_error=False,
                    )
                    assert refused.is_error
                    assert "capacity is full" in refused.content[0].text
                    assert not marker.exists()
                if boundary == "disconnect":
                    async with asyncio.timeout(1):
                        await stack.aclose()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await task
                    client = await stack.enter_async_context(Client(_application()))
                else:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
                async with asyncio.timeout(1):
                    await client.call_tool("list_program_runs", {})
                assert cancellation[0].is_set()
                if boundary == "admission":
                    assert not ready.is_set()
                    admission.set()
                if boundary == "cleanup":
                    async with asyncio.timeout(1):
                        await cleaned.wait()
                    await client.session.send_notification(
                        CancelledNotification(
                            params=CancelledNotificationParams(
                                request_id=request_ids[0],
                                reason="Repeated cleanup cancellation",
                            )
                        )
                    )
                    async with asyncio.timeout(1):
                        await client.call_tool("list_program_runs", {})
                    assert not joined.is_set()
                    release_cleanup.set()
                async with asyncio.timeout(1):
                    await joined.wait()
                assert (
                    await client.call_tool("list_program_runs", {})
                ).data.items == []
            finally:
                admission.set()
                release_cleanup.set()
                for event in cancellation:
                    event.set()
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
                if entered.is_set():
                    async with asyncio.timeout(1):
                        await joined.wait()
                loop.remove_reader(descriptor)

    try:
        asyncio.run(exercise())
    finally:
        os.close(descriptor)
    assert _session_panes(mcp_session) == before


@owns_programs
def test_program_missing_receipt_keeps_unknown_owner(
    mcp_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lose a real creation receipt; the private server fixture owns final disposal."""
    program = _core_program()
    store = _programs._ProgramRuns()
    monkeypatch.setattr(program_tools, "_program_runs", store)
    native = program.Program._run
    before = _session_panes(mcp_session)

    def lose_receipt(
        owner: t.Any, args: tuple[str, ...], *rest: t.Any, **kwargs: t.Any
    ) -> bytes:
        result: bytes = native(owner, args, *rest, **kwargs)
        if args[0] == "if-shell" and any("new-window" in arg for arg in args):
            return b""
        return result

    async def exercise() -> None:
        async with Client(_application()) as client:
            with monkeypatch.context() as patch:
                patch.setattr(program.Program, "_run", lose_receipt)
                result = await client.call_tool(
                    "run_program",
                    {
                        "session_id": mcp_session.session_id,
                        "socket_name": mcp_session.server.socket_name,
                        "argv": [sys.executable, "-c", "raise SystemExit(7)"],
                    },
                    raise_on_error=False,
                )
            assert result.is_error
            run_id = (result.meta or {})["program_recovery_id"]
            (record,) = (await client.call_tool("list_program_runs", {})).data.items
            assert record.pane_state == "unverified"
            assert record.pane_id is None and record.cleanup_pending
            cleanup = await client.call_tool(
                "cleanup_program", {"run_id": run_id}, raise_on_error=False
            )
            assert cleanup.is_error
            assert (cleanup.meta or {})["program_recovery_id"] == run_id
            assert (
                len((await client.call_tool("list_program_runs", {})).data.items) == 1
            )

    asyncio.run(exercise())
    panes = _session_panes(mcp_session)
    assert set(before) < set(panes) and len(panes) == len(before) + 1
