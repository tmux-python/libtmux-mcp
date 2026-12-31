"""MCP tools for tmux server operations."""

from __future__ import annotations

import contextlib
import dataclasses
import logging
import os
import pathlib
import socket
import threading
import typing as t

from fastmcp import Context
from fastmcp.exceptions import ToolError
from mcp.types import InputRequiredResult

from libtmux_mcp._history import _prepare_spawn_environment
from libtmux_mcp._programs import (
    PROGRAM_FEATURE,
    _core_api,
    _core_gap,
    _program_runs,
)
from libtmux_mcp._tmux_proc import _run_tmux_bounded
from libtmux_mcp._utils import (
    ANNOTATIONS_AMBIENT_UNKNOWN,
    TAG_SELF_BOUNDED,
    TOOLSET_EXECUTE,
    TOOLSET_INSPECT,
    TOOLSET_TEARDOWN,
    ExpectedToolError,
    _apply_filters,
    _ask_before_teardown,
    _caller_is_on_server,
    _get_caller_identity,
    _get_server,
    _invalidate_server,
    _new_server,
    _prepare_start_directory,
    _run_tmux_command,
    _serialize_session,
    _tmux_argv,
    _tmux_identity,
    handle_tool_errors,
    handle_tool_errors_async,
)
from libtmux_mcp.models import (
    LibraryFeatureInfo,
    ServerCapabilityInfo,
    ServerInfo,
    SessionInfo,
)

logger = logging.getLogger(__name__)

if t.TYPE_CHECKING:
    from fastmcp import FastMCP
    from libtmux import Server


@handle_tool_errors
def list_sessions(
    socket_name: str | None = None,
    filters: dict[str, str] | str | None = None,
) -> list[SessionInfo]:
    """List tmux sessions (terminal workspaces) on a tmux server.

    Use for tmux multiplexer sessions — 'this session', 'my workspace',
    'the dev session' — not login sessions or HTTP sessions. The starting
    point for discovery — call this before targeting specific sessions,
    windows, or panes.

    Parameters
    ----------
    socket_name : str, optional
        tmux socket name. Defaults to LIBTMUX_SOCKET env var.
    filters : dict or str, optional
        Django-style filters as a dict (e.g. ``{"session_name__contains": "dev"}``)
        or as a JSON string. Some MCP clients require the string form.

    Returns
    -------
    list[SessionInfo]
        List of session objects.
    """
    server = _get_server(socket_name=socket_name)
    sessions = server.sessions
    return _apply_filters(sessions, filters, _serialize_session)


@handle_tool_errors
def create_session(
    session_name: str | None = None,
    window_name: str | None = None,
    start_directory: str | None = None,
    x: int | None = None,
    y: int | None = None,
    environment: dict[str, str] | str | None = None,
    socket_name: str | None = None,
    *,
    suppress_persistent_history: bool = False,
) -> SessionInfo:
    """Create a new tmux session.

    Check list_sessions first to avoid name conflicts. A new session
    starts with one window and one pane. Values in ``environment`` are stored
    in the tmux session environment, so future panes inherit them too.

    Parameters
    ----------
    session_name : str, optional
        Name for the new session.
    window_name : str, optional
        Name for the initial window.
    start_directory : str, optional
        Existing directory to start in. ``~`` expands; a relative path
        resolves against the MCP server process's directory.
    x : int, optional
        Width of the initial window.
    y : int, optional
        Height of the initial window.
    environment : dict or str, optional
        Environment variables to store in the session environment. Accepts
        either a dict of env vars or a JSON-serialized string of the same —
        the latter is the cursor-composer-1 workaround described in
        :func:`libtmux_mcp._utils._coerce_dict_arg`. Each item appears in the
        tmux client argv as one ``-eKEY=VALUE`` element and may be visible to
        host process inspection during launch. tmux retains the values in
        tmux session state, where ``show-environment`` can reveal them. They reach
        the initial and future child environments unless a later spawn
        overrides them. MCP audit redaction does not hide these surfaces. Pass
        credential references, not literal credentials.
    socket_name : str, optional
        tmux socket name. Defaults to LIBTMUX_SOCKET env var.
    suppress_persistent_history : bool
        Whether to suppress persistent history for the spawned shell. Defaults
        to False for MCP and direct Python calls. This per-call option does not
        inherit LIBTMUX_SUPPRESS_HISTORY. Startup files may override these
        controls.

    Returns
    -------
    SessionInfo
        The created session.
    """
    spawn_environment = _prepare_spawn_environment(
        environment,
        suppress_persistent_history=suppress_persistent_history,
    )
    server = _get_server(socket_name=socket_name)
    kwargs: dict[str, t.Any] = {}
    if session_name is not None:
        kwargs["session_name"] = session_name
    if window_name is not None:
        kwargs["window_name"] = window_name
    prepared_start_directory = _prepare_start_directory(start_directory)
    if prepared_start_directory is not None:
        kwargs["start_directory"] = prepared_start_directory
    if x is not None:
        kwargs["x"] = x
    if y is not None:
        kwargs["y"] = y
    if spawn_environment is not None:
        kwargs["environment"] = spawn_environment
    session = server.new_session(**kwargs)
    return _serialize_session(session)


@handle_tool_errors_async
async def kill_server(
    socket_name: str | None = None,
    ctx: Context | None = None,
) -> str | InputRequiredResult:
    """Kill the tmux server and all its sessions.

    Destroys ALL sessions, windows, and panes on this server. Use kill_session
    to remove a single session instead. Self-kill protection prevents killing
    the server running this MCP process.

    Parameters
    ----------
    socket_name : str, optional
        tmux socket name. Defaults to LIBTMUX_SOCKET env var.

    Returns
    -------
    str
        Confirmation message.
    """
    server = _get_server(socket_name=socket_name)

    caller = _get_caller_identity()
    if _caller_is_on_server(server, caller):
        msg = (
            "Refusing to kill the tmux server while this MCP server is running "
            "inside it. Use a manual tmux command if intended."
        )
        raise ExpectedToolError(msg)

    label = server.socket_name or server.socket_path or "default"
    question = await _ask_before_teardown(
        ctx,
        f"Kill the tmux server on socket {label!r} and all "
        f"{len(server.sessions)} of its sessions?",
        declined="Server not killed (the user declined).",
        identity=lambda: _tmux_identity(server),
    )
    if question is not None:
        return question
    server.kill()
    _invalidate_server(socket_name=socket_name)
    return "Server killed successfully"


@handle_tool_errors
def get_server_info(socket_name: str | None = None) -> ServerInfo:
    """Get information about the tmux server.

    Use to verify the tmux server is running before other operations.
    For session-level details, use list_sessions instead.

    Parameters
    ----------
    socket_name : str, optional
        tmux socket name. Defaults to LIBTMUX_SOCKET env var.

    Returns
    -------
    ServerInfo
        Server information.
    """
    server = _get_server(socket_name=socket_name)
    alive = server.is_alive()
    version: str | None = None
    try:
        result = _run_tmux_command(server, "display-message", "-p", "#{version}")
        version = result.stdout[0] if result.stdout else None
    except Exception as err:
        # Best-effort — tmux ancient versions lack ``#{version}``,
        # permissions may deny display-message, etc. Mirrors the same
        # logging style used by ``_probe_server_by_path`` so operators
        # see a uniform signal when custom sockets fail to report
        # metadata.
        logger.debug("get_server_info: version query raised %s", err)
    return ServerInfo(
        is_alive=alive,
        socket_name=server.socket_name,
        socket_path=str(server.socket_path) if server.socket_path else None,
        session_count=len(server.sessions) if alive else 0,
        version=version,
    )


@handle_tool_errors_async
async def get_server_capabilities(
    socket_name: str | None = None, socket_path: str | None = None
) -> ServerCapabilityInfo:
    """Read fresh daemon identity and library feature decisions before choosing a tool.

    This does not start a daemon. Each feature has libtmux's capability ID, the
    first tmux release it works on, a supported, unsupported or unknown status
    and a reason. run_program needs the program-owned feature. An installed
    libtmux without owned programs publishes no decisions: the report then
    lists that one feature as unsupported and names the libtmux version.
    Unknown versions remain unknown; client binary versions do not substitute
    for the connected daemon. Decisions are advisory: each operation checks its
    own requirements. Toolset policy still determines which tools are enabled.
    A failed native-client cleanup remains discoverable through
    list_program_runs and cleanup_program.

    Parameters
    ----------
    socket_name : str, optional
        Socket name; defaults to LIBTMUX_SOCKET.
    socket_path : str, optional
        Socket path; defaults to LIBTMUX_SOCKET_PATH and takes precedence.

    Returns
    -------
    ServerCapabilityInfo
        Observed daemon identity, version, feature states and reasons.
    """
    server = _new_server(socket_name, socket_path)
    gap = _core_gap()
    if gap is not None:
        return await _capabilities_without_core(server, gap)

    def work(cancel: threading.Event) -> ServerCapabilityInfo:
        report = _core_api(server, "capabilities")(timeout=5, cancel_event=cancel)
        return ServerCapabilityInfo(
            pid=report.pid,
            start_time=report.start_time,
            version=report.version,
            features=[
                LibraryFeatureInfo(**dataclasses.asdict(item))
                for item in report.features
            ],
        )

    return await _program_runs.execute(work, "capabilities", server)


async def _capabilities_without_core(server: Server, gap: str) -> ServerCapabilityInfo:
    """Report the daemon and the one feature the program tools cannot get."""
    argv = _tmux_argv(
        server, "display-message", "-p", "#{pid}|#{start_time}|#{version}"
    )
    try:
        returncode, stdout, _stderr = await _run_tmux_bounded(argv, timeout=5)
    except TimeoutError as error:
        msg = "Capability probe timed out"
        raise ExpectedToolError(msg) from error
    fields = stdout.decode("utf-8", "replace").strip().split("|")
    if (
        returncode != 0
        or len(fields) != 3
        or not fields[0].isdigit()
        or not fields[1].isdigit()
    ):
        msg = "Cannot read connected daemon capabilities"
        raise ExpectedToolError(msg)
    return ServerCapabilityInfo(
        pid=int(fields[0]),
        start_time=int(fields[1]),
        version=fields[2],
        features=[
            LibraryFeatureInfo(
                name=PROGRAM_FEATURE, since=None, status="unsupported", reason=gap
            )
        ],
    )


def _is_tmux_socket_live(path: pathlib.Path) -> bool:
    """Return True if a tmux socket has a listener accepting connections.

    Uses a UNIX-domain ``connect()`` with a short timeout rather than
    shelling out to ``tmux``. ``$TMUX_TMPDIR/tmux-$UID/`` routinely
    accumulates thousands of stale socket inodes from past servers —
    probing each one with ``tmux -L <name> ls`` would make
    :func:`list_servers` O(sockets * tmux-spawn-cost), easily tens of
    seconds on well-aged machines. Socket connect is kernel-fast (sub
    millisecond) and returns ``ECONNREFUSED`` immediately for dead
    inodes.
    """
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(0.1)
    try:
        s.connect(str(path))
    except (OSError, TimeoutError):
        return False
    else:
        return True
    finally:
        with contextlib.suppress(OSError):
            s.close()


def _probe_server_by_path(socket_path: pathlib.Path) -> ServerInfo | None:
    """Return a :class:`ServerInfo` for a live socket at ``socket_path``.

    Mirrors :func:`get_server_info`'s serialization but keys the Server
    by ``socket_path`` (-S) rather than socket name (-L) so callers can
    probe arbitrary ``tmux -S /path/...`` daemons that live outside
    ``$TMUX_TMPDIR``. Returns ``None`` when the path is not a socket,
    has no listener, or the server cannot be queried. Probe failures
    are logged at debug level so operators can surface "why isn't my
    custom socket appearing?" via verbose logging.
    """
    try:
        if not socket_path.is_socket():
            return None
    except OSError as err:
        logger.debug("probe %s: is_socket raised %s", socket_path, err)
        return None
    if not _is_tmux_socket_live(socket_path):
        return None
    server = _get_server(socket_path=str(socket_path))
    try:
        alive = server.is_alive()
    except Exception as err:
        logger.debug("probe %s: is_alive raised %s", socket_path, err)
        return None
    version: str | None = None
    try:
        result = _run_tmux_command(server, "display-message", "-p", "#{version}")
        version = result.stdout[0] if result.stdout else None
    except Exception as err:
        logger.debug("probe %s: version query raised %s", socket_path, err)
    return ServerInfo(
        is_alive=alive,
        socket_name=server.socket_name,
        socket_path=str(socket_path),
        session_count=len(server.sessions) if alive else 0,
        version=version,
    )


#: Tools that intentionally do NOT accept ``socket_name`` because they
#: either discover sockets themselves or coordinate nested tools whose
#: arguments carry their own targeting, or operate on process-local program
#: records bound to their original socket. Read by
#: ``test_registered_tools_accept_socket_name`` to enforce the
#: agent-facing contract advertised in
#: :data:`libtmux_mcp.server._BASE_INSTRUCTIONS`. When you add a new
#: discovery-style tool, append it here AND update the prose in
#: ``_BASE_INSTRUCTIONS`` so the two stay in lockstep.
SOCKET_NAME_EXEMPT: frozenset[str] = frozenset(
    {
        "call_read_tools_batch",
        "list_servers",
        "list_program_runs",
        "get_program_run",
        "cleanup_program",
    }
)


@handle_tool_errors
def list_servers(
    extra_socket_paths: list[str] | None = None,
) -> list[ServerInfo]:
    """Discover live tmux servers under the current user's ``$TMUX_TMPDIR``.

    Scans ``${TMUX_TMPDIR:-/tmp}/tmux-<uid>/`` for socket files — the
    canonical location where tmux creates per-server sockets (see
    tmux.c's ``expand_paths`` + ``TMUX_SOCK`` template). Only sockets
    with a live listener are reported; stale inodes (a common case on
    long-running systems where ``$TMUX_TMPDIR`` can carry thousands of
    orphans) are silently filtered.

    **Scope caveat**: custom ``tmux -S /some/path/...`` servers that
    live OUTSIDE ``$TMUX_TMPDIR`` are not returned by the scan alone —
    there is no canonical registry for arbitrary socket paths. Supply
    known paths via ``extra_socket_paths`` to include them in the
    result, or pass the path to other tools via their ``socket_name``
    / ``socket_path`` parameters once known.

    Parameters
    ----------
    extra_socket_paths : list of str, optional
        Additional filesystem paths to probe alongside the
        ``$TMUX_TMPDIR`` scan. Each path is checked for liveness (UNIX
        ``connect()``) and queried for server metadata. Paths that do
        not exist, are not sockets, or have no listener are silently
        skipped.

    Returns
    -------
    list[ServerInfo]
        One entry per live tmux server found. Canonical-directory
        results come first, followed by successful ``extra_socket_paths``
        probes in the supplied order. Empty when nothing lives under
        ``$TMUX_TMPDIR`` and no extras are supplied or reachable.
    """
    tmux_tmpdir = os.environ.get("TMUX_TMPDIR", "/tmp")
    uid_dir = pathlib.Path(tmux_tmpdir) / f"tmux-{os.geteuid()}"
    results: list[ServerInfo] = []
    if uid_dir.is_dir():
        for entry in sorted(uid_dir.iterdir()):
            try:
                if not entry.is_socket():
                    continue
            except OSError:
                continue
            # Cheap liveness probe before the more expensive
            # ``get_server_info`` call. Stale sockets are the common case.
            if not _is_tmux_socket_live(entry):
                continue
            try:
                info = get_server_info(socket_name=entry.name)
            except ToolError:
                continue
            results.append(info)
    for raw_path in extra_socket_paths or []:
        extra = _probe_server_by_path(pathlib.Path(raw_path))
        if extra is not None:
            results.append(extra)
    return results


def register(mcp: FastMCP) -> None:
    """Register server-level tools with the MCP instance."""
    mcp.tool(
        title="Get Server Capabilities",
        annotations=ANNOTATIONS_AMBIENT_UNKNOWN,
        tags={TOOLSET_INSPECT, TAG_SELF_BOUNDED},
    )(get_server_capabilities)
    mcp.tool(
        title="List tmux Sessions",
        annotations=ANNOTATIONS_AMBIENT_UNKNOWN,
        tags={TOOLSET_INSPECT},
    )(list_sessions)
    mcp.tool(
        title="List tmux Servers",
        annotations=ANNOTATIONS_AMBIENT_UNKNOWN,
        tags={TOOLSET_INSPECT},
    )(list_servers)
    mcp.tool(
        title="Create tmux Session",
        annotations=ANNOTATIONS_AMBIENT_UNKNOWN,
        tags={TOOLSET_EXECUTE},
    )(create_session)
    mcp.tool(
        title="Kill tmux Server",
        annotations=ANNOTATIONS_AMBIENT_UNKNOWN,
        tags={TOOLSET_TEARDOWN},
    )(kill_server)
    mcp.tool(
        title="Get tmux Server Info",
        annotations=ANNOTATIONS_AMBIENT_UNKNOWN,
        tags={TOOLSET_INSPECT},
    )(get_server_info)
