"""Pydantic models for MCP tool inputs and outputs."""

from __future__ import annotations

import typing as t

from pydantic import BaseModel, ConfigDict, Field


class ProgramRunResult(BaseModel):
    """Exit evidence and bounded rendered output after owned pane cleanup."""

    pane_id: str
    exit_status: int | None
    exit_signal: str | None
    screen_text: str = Field(
        description=(
            "Rendered terminal tail; stdout and stderr share the PTY. "
            "Output written just before the exit can be missing"
        )
    )
    screen_truncated: bool = Field(
        description="The MCP byte limit removed older captured text"
    )
    history_complete: None = Field(
        default=None, description="Complete program output is not established"
    )
    pane_removed: t.Literal[True] = True
    effective_timeout: float


class ProgramObservation(BaseModel):
    """Evidence retained before a failed program operation, when available."""

    exit_status: int | None
    exit_signal: str | None
    screen_text: str | None
    screen_truncated: bool
    history_complete: None = None


class _ProgramRunState(BaseModel):
    """Target and cleanup disposition shared by summaries and details."""

    run_id: str
    operation: t.Literal["run", "capabilities"]
    session_id: str | None
    socket_name: str | None
    socket_path: str | None
    status: t.Literal["running", "cleanup_required", "cleanup_in_progress"]
    pane_id: str | None
    pane_state: (
        t.Literal["not-submitted", "unverified", "receipt-recorded", "removed"] | None
    )
    cleanup_pending: bool | None


class ProgramRunSummary(_ProgramRunState):
    """One recovery record with a 256-byte error preview."""

    error_preview: str | None


class ProgramRunPage(BaseModel):
    """Current recovery summaries in creation order, with optional continuation."""

    items: list[ProgramRunSummary]
    next_cursor: str | None


class ProgramRunInfo(_ProgramRunState):
    """One owner with bounded errors and any previously captured result."""

    error: str | None
    cleanup_errors: list[str]
    last_observation: ProgramObservation | None


class ProgramCleanupResult(BaseModel):
    """Verified cleanup of the retained owner identified by run_id."""

    run_id: str
    pane_id: str | None
    cleanup_pending: t.Literal[False] = False


class LibraryFeatureInfo(BaseModel):
    """One libtmux feature decision for the connected daemon."""

    name: str = Field(description="Capability ID as libtmux publishes it")
    since: str | None = Field(
        description="First tmux release it works on; null when libtmux lacks it"
    )
    status: t.Literal["supported", "unsupported", "unknown"]
    reason: str


class ServerCapabilityInfo(BaseModel):
    """Fresh daemon identity and advisory library feature decisions."""

    pid: int
    start_time: int
    version: str
    features: list[LibraryFeatureInfo]


class SessionInfo(BaseModel):
    """Serialized tmux session."""

    session_id: str = Field(description="Session ID (e.g. '$1')")
    session_name: str | None = Field(default=None, description="Session name")
    window_count: int = Field(description="Number of windows")
    session_attached: str | None = Field(
        default=None, description="Attached client count"
    )
    session_created: str | None = Field(default=None, description="Creation timestamp")
    active_pane_id: str | None = Field(
        default=None,
        description=(
            "Pane id (``%N``) of the session's active pane. Guaranteed "
            "non-None on ``create_session`` return (libtmux creates the "
            "session with one initial pane). May be None from "
            "``list_sessions`` rows for sessions in transient teardown "
            "states where ``active_pane`` is unavailable."
        ),
    )


class WindowInfo(BaseModel):
    """Serialized tmux window."""

    window_id: str = Field(description="Window ID (e.g. '@1')")
    window_name: str | None = Field(default=None, description="Window name")
    window_index: str | None = Field(default=None, description="Window index")
    session_id: str | None = Field(default=None, description="Parent session ID")
    session_name: str | None = Field(default=None, description="Parent session name")
    pane_count: int = Field(description="Number of panes")
    window_layout: str | None = Field(default=None, description="Layout string")
    window_active: str | None = Field(
        default=None, description="Active flag ('1' or '0')"
    )
    window_width: str | None = Field(default=None, description="Width in columns")
    window_height: str | None = Field(default=None, description="Height in rows")
    active_pane_id: str | None = Field(
        default=None,
        description="Pane id (``%N``) of the window's active pane.",
    )


class PaneInfo(BaseModel):
    """Serialized tmux pane."""

    pane_id: str = Field(description="Pane ID (e.g. '%1')")
    pane_index: str | None = Field(default=None, description="Pane index")
    pane_width: str | None = Field(default=None, description="Width in columns")
    pane_height: str | None = Field(default=None, description="Height in rows")
    pane_left: int | None = Field(
        default=None,
        description="Left edge column, 0-based and window-relative.",
    )
    pane_top: int | None = Field(
        default=None,
        description="Top edge row, 0-based and window-relative.",
    )
    pane_right: int | None = Field(
        default=None,
        description="Right edge column (inclusive), window-relative.",
    )
    pane_bottom: int | None = Field(
        default=None,
        description="Bottom edge row (inclusive), window-relative.",
    )
    pane_at_left: bool | None = Field(
        default=None,
        description="True when the pane touches the window's left edge.",
    )
    pane_at_right: bool | None = Field(
        default=None,
        description="True when the pane touches the window's right edge.",
    )
    pane_at_top: bool | None = Field(
        default=None,
        description=(
            "True when the pane touches the window's top edge. tmux "
            "accounts for ``pane-border-status`` here, so the top row "
            "may be 1 instead of 0 when the status bar is at the top."
        ),
    )
    pane_at_bottom: bool | None = Field(
        default=None,
        description="True when the pane touches the window's bottom edge.",
    )
    pane_tty: str | None = Field(
        default=None,
        description="TTY device path of the pane (e.g. '/dev/pts/5').",
    )
    pane_current_command: str | None = Field(
        default=None, description="Running command"
    )
    pane_current_path: str | None = Field(
        default=None, description="Current working directory"
    )
    pane_pid: str | None = Field(default=None, description="Process ID")
    pane_title: str | None = Field(default=None, description="Pane title")
    pane_active: str | None = Field(
        default=None, description="Active flag ('1' or '0')"
    )
    window_id: str | None = Field(default=None, description="Parent window ID")
    session_id: str | None = Field(default=None, description="Parent session ID")
    is_caller: bool | None = Field(
        default=None,
        description=(
            "MCP caller identity for this pane. ``True`` when the pane "
            "matches the caller's ``TMUX_PANE`` *and* lives on the same "
            "tmux socket as the caller's ``TMUX`` (verified via socket "
            "realpath); ``False`` otherwise, including the case where "
            "the pane id matches but the socket does not or cannot be "
            "proven to; ``None`` when the MCP process is not running "
            "inside tmux at all."
        ),
    )


class PaneContentMatch(BaseModel):
    """A pane whose captured content matched a search pattern."""

    pane_id: str = Field(description="Pane ID (e.g. '%1')")
    pane_left: int | None = Field(
        default=None,
        description="Left edge column, 0-based and window-relative.",
    )
    pane_top: int | None = Field(
        default=None,
        description="Top edge row, 0-based and window-relative.",
    )
    pane_right: int | None = Field(
        default=None,
        description="Right edge column (inclusive), window-relative.",
    )
    pane_bottom: int | None = Field(
        default=None,
        description="Bottom edge row (inclusive), window-relative.",
    )
    pane_at_left: bool | None = Field(
        default=None,
        description="True when the pane touches the window's left edge.",
    )
    pane_at_right: bool | None = Field(
        default=None,
        description="True when the pane touches the window's right edge.",
    )
    pane_at_top: bool | None = Field(
        default=None,
        description=(
            "True when the pane touches the window's top edge. tmux "
            "accounts for ``pane-border-status`` here."
        ),
    )
    pane_at_bottom: bool | None = Field(
        default=None,
        description="True when the pane touches the window's bottom edge.",
    )
    pane_tty: str | None = Field(
        default=None,
        description="TTY device path of the pane (e.g. '/dev/pts/5').",
    )
    pane_current_command: str | None = Field(
        default=None, description="Running command"
    )
    pane_current_path: str | None = Field(
        default=None, description="Current working directory"
    )
    window_id: str | None = Field(default=None, description="Parent window ID")
    window_name: str | None = Field(default=None, description="Parent window name")
    session_id: str | None = Field(default=None, description="Parent session ID")
    session_name: str | None = Field(default=None, description="Parent session name")
    matched_lines: list[str] = Field(description="Lines containing the match")
    is_caller: bool | None = Field(
        default=None,
        description=(
            "MCP caller identity for this pane. ``True`` when the pane "
            "matches the caller's ``TMUX_PANE`` *and* lives on the same "
            "tmux socket as the caller's ``TMUX`` (verified via socket "
            "realpath); ``False`` otherwise, including the case where "
            "the pane id matches but the socket does not or cannot be "
            "proven to; ``None`` when the MCP process is not running "
            "inside tmux at all."
        ),
    )


class ServerInfo(BaseModel):
    """Serialized tmux server info."""

    is_alive: bool = Field(description="Whether the server is running")
    socket_name: str | None = Field(default=None, description="Socket name")
    socket_path: str | None = Field(default=None, description="Socket path")
    session_count: int = Field(description="Number of sessions")
    version: str | None = Field(default=None, description="tmux version")


class OptionResult(BaseModel):
    """Result of a show_option call."""

    option: str = Field(description="Option name")
    value: t.Any = Field(description="Option value")


class OptionSetResult(BaseModel):
    """Result of a set_option call."""

    option: str = Field(description="Option name")
    value: str = Field(description="Value that was set")
    status: str = Field(description="Operation status")


class EnvironmentResult(BaseModel):
    """Result of a show_environment call."""

    variables: dict[str, str | bool] = Field(description="Environment variable mapping")


class EnvironmentSetResult(BaseModel):
    """Result of a set_environment call."""

    name: str = Field(description="Variable name")
    value: str = Field(description="Value that was set")
    status: str = Field(description="Operation status")


class WaitForTextResult(BaseModel):
    """Result of a bounded wait for new pane output.

    Deliberately free of inference. Every field is something the tool
    observed directly — a match, a clock reading, a tmux flag. There is
    no "likely cause", no "next action", no quiescence verdict: a
    confidently-wrong diagnosis costs the agent more than an honest
    "nothing appeared, here is what the pane shows".

    Field count is load-bearing. ``outputSchema`` is re-sent on every
    request of every session, so a field that no agent branches on is a
    permanent tax. ``outcome`` carries what three separate booleans
    carried before it.
    """

    found: bool = Field(
        description=(
            "True when a ``patterns`` entry matched new output, or, with "
            "``patterns=null``, when any new output appeared."
        )
    )
    outcome: t.Literal[
        "matched", "any_output", "stopped", "alternate_screen", "timeout"
    ] = Field(
        description=(
            "How the wait ended. ``matched``: a ``patterns`` entry hit. "
            "``any_output``: ``patterns`` was omitted and something — "
            "possibly just a prompt repaint — was written; read it as "
            "'the pane moved', never as 'the command finished'. "
            "``stopped``: a ``stop`` failure marker hit. "
            "``alternate_screen``: the pane was under a pager, editor, or "
            "full-screen TUI, which repaints the whole grid, so matching "
            "was suppressed — read the screen with snapshot_pane instead "
            "of retrying. ``timeout``: nothing matched in the budget."
        )
    )
    matched_index: int | None = Field(
        default=None,
        description=(
            "Zero-based index into ``patterns``, or into ``stop`` when "
            "``outcome`` is ``stopped``. Null otherwise."
        ),
    )
    matched_lines: list[str] = Field(
        default_factory=list,
        description="Newly-written lines that matched (empty on timeout).",
    )
    tail: list[str] = Field(
        default_factory=list,
        description=(
            "Rows from the entry cursor row down at the final poll, "
            "tail-limited by lines and bytes. Includes stale rows excluded "
            "from matching, so "
            "it shows what the pane looks like, not what matched. On a "
            "timeout this usually already contains the answer — read it "
            "before retrying with a different pattern."
        ),
    )
    saw_new_output: bool = Field(
        default=False,
        description=(
            "True when content was written on or below the entry cursor row. "
            "Read it with ``found=false``: true means output arrived and did "
            "not match — read ``tail`` and fix the pattern; false means the "
            "pane was quiet — suspect the command never ran, or check "
            "``alternate_screen``."
        ),
    )
    matched_at_entry: bool = Field(
        default=False,
        description=(
            "True when ``patterns`` already matched on-screen text before the "
            "wait began and nothing new matched after. The wait holds out for "
            "a FRESH occurrence, so re-running a command whose output looks "
            "identical still works. Read it as: the text is there, but it "
            "predates your call."
        ),
    )
    alternate_screen: bool = Field(
        default=False,
        description=(
            "True when the pane was on the terminal's alternate screen at "
            "any point during the wait."
        ),
    )
    pane_id: str = Field(description="Pane ID that was polled")
    elapsed_seconds: float = Field(description="Time spent waiting in seconds")
    effective_timeout: float = Field(
        description=(
            "Seconds actually enforced. Server policy caps the requested "
            "``timeout``; compare against what you passed to see a clamp."
        )
    )


class CaptureSinceResult(BaseModel):
    """Incremental pane capture result with an opaque resume cursor."""

    pane_id: str = Field(description="Pane ID that was captured")
    cursor: str = Field(description="Opaque cursor to pass back to ``capture_since``")
    lines: list[str] = Field(
        default_factory=list,
        description="Captured lines, oldest first and tail-preserved if truncated",
    )
    elapsed_seconds: float = Field(description="Time spent capturing in seconds")
    lines_missed: bool = Field(
        default=False,
        description=(
            "True when prior history was no longer available, so ``lines`` "
            "is a conservative current visible capture rather than a complete delta"
        ),
    )
    truncated: bool = Field(
        default=False,
        description="True when ``lines`` was truncated by max_lines or max_bytes",
    )
    truncated_lines: int = Field(
        default=0,
        description="Number of lines dropped from the head when truncating",
    )
    truncated_bytes: int = Field(
        default=0,
        description="Approximate UTF-8 bytes dropped from the head when truncating",
    )


class RunCommandResult(BaseModel):
    """Result of running a shell command in a pane."""

    pane_id: str = Field(description="Pane ID that received the command")
    exit_status: int | None = Field(
        default=None,
        description="Shell exit status, or None when the command timed out",
    )
    timed_out: bool = Field(description="True when the wait timed out")
    elapsed_seconds: float = Field(description="Time spent waiting in seconds")
    output: list[str] = Field(
        default_factory=list,
        description="Tail-preserved pane output after the wait completes",
    )
    output_truncated: bool = Field(
        default=False,
        description="True when output was tail-preserved to stay within max_lines",
    )
    output_truncated_lines: int = Field(
        default=0,
        description="Number of pane lines dropped from the head when truncating",
    )
    effective_timeout: float = Field(
        description=(
            "Seconds actually enforced for command completion. Server "
            "policy caps the requested ``timeout``; compare against what "
            "you passed to see a clamp."
        )
    )


class SendKeysOperation(BaseModel):
    """One raw-input operation for batch sending.

    Used by :func:`~libtmux_mcp.tools.pane_tools.send_keys_batch`.
    """

    model_config = ConfigDict(extra="forbid")

    keys: str = Field(description="Keys or text to send.")
    pane_id: str | None = Field(
        default=None,
        description="Pane ID (e.g. '%1').",
    )
    session_name: str | None = Field(
        default=None,
        description="Session name for pane resolution.",
    )
    session_id: str | None = Field(
        default=None,
        description="Session ID (e.g. '$1') for pane resolution.",
    )
    window_id: str | None = Field(
        default=None,
        description="Window ID for pane resolution.",
    )
    enter: bool = Field(
        default=True,
        description="Whether to press Enter after sending keys.",
    )
    literal: bool = Field(
        default=False,
        description="Whether to send keys literally with no tmux key interpretation.",
    )
    suppress_history: bool = Field(
        default=False,
        description=(
            "Suppress shell history by prepending a space where the shell "
            "ignores space-prefixed commands."
        ),
    )


class SendKeysOperationResult(BaseModel):
    """Per-operation result from batch sending.

    Returned by :func:`~libtmux_mcp.tools.pane_tools.send_keys_batch`.
    """

    index: int = Field(description="Zero-based index in the submitted operation list.")
    pane_id: str | None = Field(
        default=None,
        description="Resolved pane ID, or None if target resolution failed.",
    )
    success: bool = Field(description="True when this operation sent successfully.")
    error: str | None = Field(
        default=None,
        description="Error message for this operation, if it failed.",
    )
    elapsed_seconds: float = Field(description="Time spent on this operation.")


class SendKeysBatchResult(BaseModel):
    """Structured result for a batch of raw-input send operations."""

    results: list[SendKeysOperationResult] = Field(
        default_factory=list,
        description="Per-operation results in attempted order.",
    )
    succeeded: int = Field(description="Number of operations sent successfully.")
    failed: int = Field(description="Number of operations that failed.")
    stopped_at: int | None = Field(
        default=None,
        description=(
            "Index where processing stopped because on_error='stop', or None "
            "when all operations were attempted."
        ),
    )


class ToolCallOperation(BaseModel):
    """One nested MCP tool call for a batch wrapper."""

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(description="Registered MCP tool name to call.")
    arguments: dict[str, t.Any] = Field(
        default_factory=dict,
        description="Arguments for the nested tool call.",
    )


class ToolCallOperationResult(BaseModel):
    """Per-operation result from a generic MCP tool batch."""

    index: int = Field(description="Zero-based index in the submitted operation list.")
    tool: str = Field(description="Nested tool name that was attempted.")
    success: bool = Field(description="True when this nested tool call succeeded.")
    error: str | None = Field(
        default=None,
        description="Error message for this operation, if it failed.",
    )
    content: list[dict[str, t.Any]] = Field(
        default_factory=list,
        description="MCP content blocks returned by the nested tool.",
    )
    structured_content: dict[str, t.Any] | None = Field(
        default=None,
        description="Structured content returned by the nested tool, if any.",
    )
    meta: dict[str, t.Any] | None = Field(
        default=None,
        description="Runtime metadata returned by the nested tool, if any.",
    )
    elapsed_seconds: float = Field(description="Time spent on this operation.")


class ToolCallBatchResult(BaseModel):
    """Structured result for a serial batch of MCP tool calls."""

    results: list[ToolCallOperationResult] = Field(
        default_factory=list,
        description="Per-operation results in attempted order.",
    )
    succeeded: int = Field(description="Number of nested tool calls that succeeded.")
    failed: int = Field(description="Number of nested tool calls that failed.")
    stopped_at: int | None = Field(
        default=None,
        description=(
            "Index where processing stopped because on_error='stop', or None "
            "when all operations were attempted."
        ),
    )
    response_truncated: bool = Field(
        default=False,
        description=(
            "True when nested result payloads were elided to keep the batch "
            "response under the server response cap."
        ),
    )
    response_truncated_bytes: int = Field(
        default=0,
        description="Approximate serialized bytes removed from nested result payloads.",
    )


class PaneSnapshot(BaseModel):
    """Rich screen capture with metadata: content, cursor, mode, and scroll state."""

    pane_id: str = Field(description="Pane ID (e.g. '%1')")
    content: str = Field(description="Visible pane text")
    cursor_x: int = Field(description="Cursor column (0-based)")
    cursor_y: int = Field(description="Cursor row (0-based)")
    pane_width: int = Field(description="Pane width in columns")
    pane_height: int = Field(description="Pane height in rows")
    pane_left: int | None = Field(
        default=None,
        description="Left edge column, 0-based and window-relative.",
    )
    pane_top: int | None = Field(
        default=None,
        description="Top edge row, 0-based and window-relative.",
    )
    pane_right: int | None = Field(
        default=None,
        description="Right edge column (inclusive), window-relative.",
    )
    pane_bottom: int | None = Field(
        default=None,
        description="Bottom edge row (inclusive), window-relative.",
    )
    pane_at_left: bool | None = Field(
        default=None,
        description="True when the pane touches the window's left edge.",
    )
    pane_at_right: bool | None = Field(
        default=None,
        description="True when the pane touches the window's right edge.",
    )
    pane_at_top: bool | None = Field(
        default=None,
        description=(
            "True when the pane touches the window's top edge. tmux "
            "accounts for ``pane-border-status`` here."
        ),
    )
    pane_at_bottom: bool | None = Field(
        default=None,
        description="True when the pane touches the window's bottom edge.",
    )
    pane_tty: str | None = Field(
        default=None,
        description="TTY device path of the pane (e.g. '/dev/pts/5').",
    )
    pane_pid: str | None = Field(default=None, description="Process ID")
    pane_dead: bool | None = Field(
        default=None,
        description="True when tmux reports the pane process has exited.",
    )
    alternate_on: bool | None = Field(
        default=None,
        description="True when the pane is using the alternate screen.",
    )
    pane_in_mode: bool = Field(description="True if pane is in copy-mode or view-mode")
    pane_mode: str | None = Field(
        default=None, description="Mode name (e.g. 'copy-mode') or None if normal"
    )
    scroll_position: int | None = Field(
        default=None,
        description="Lines scrolled back in copy mode (None if not in copy mode)",
    )
    history_size: int = Field(description="Total scrollback lines available")
    title: str | None = Field(default=None, description="Pane title")
    pane_current_command: str | None = Field(
        default=None, description="Running command"
    )
    pane_current_path: str | None = Field(
        default=None, description="Current working directory"
    )
    is_caller: bool | None = Field(
        default=None,
        description=(
            "MCP caller identity for this pane. ``True`` when the pane "
            "matches the caller's ``TMUX_PANE`` *and* lives on the same "
            "tmux socket as the caller's ``TMUX`` (verified via socket "
            "realpath); ``False`` otherwise, including the case where "
            "the pane id matches but the socket does not or cannot be "
            "proven to; ``None`` when the MCP process is not running "
            "inside tmux at all."
        ),
    )
    content_truncated: bool = Field(
        default=False,
        description=(
            "True if ``content`` was tail-preserved to stay within "
            "``max_lines``; oldest lines were dropped."
        ),
    )
    content_truncated_lines: int = Field(
        default=0,
        description="Number of lines dropped from the head when truncating.",
    )


class SearchPanesResult(BaseModel):
    """Paginated result of :func:`~libtmux_mcp.tools.pane_tools.search_panes`.

    Wrapping the match list lets us surface bounded-output information
    that a bare ``list`` of
    :class:`~libtmux_mcp.models.PaneContentMatch` rows cannot: whether
    pagination truncated the result set, which panes were skipped, and
    the ``offset``/``limit`` that produced this page. Agents can
    re-request with a higher ``offset`` to retrieve subsequent pages.
    """

    matches: list[PaneContentMatch] = Field(
        default_factory=list,
        description="PaneContentMatch entries for this page.",
    )
    truncated: bool = Field(
        default=False,
        description=(
            "True when the result set was truncated by ``limit`` or "
            "by ``max_matched_lines_per_pane`` on any pane."
        ),
    )
    truncated_panes: list[str] = Field(
        default_factory=list,
        description=(
            "Pane IDs that matched but were skipped because the global "
            "``limit`` was already satisfied. Re-request with a larger "
            "``offset`` to retrieve them."
        ),
    )
    total_panes_matched: int = Field(
        description=(
            "Total number of panes that matched the pattern before "
            "``offset`` / ``limit`` were applied."
        ),
    )
    offset: int = Field(description="The ``offset`` that produced this page.")
    limit: int | None = Field(description="The ``limit`` that produced this page.")


class HookEntry(BaseModel):
    """One entry in a tmux hook array.

    Hooks like ``session-renamed`` are arrays — they can have multiple
    commands registered at sparse indices.
    :class:`~libtmux_mcp.models.HookEntry` flattens one index+command
    pair into a serialisable row.
    """

    hook_name: str = Field(description="Hook name (e.g. 'pane-exited').")
    index: int | None = Field(
        default=None,
        description=(
            "Array index for array-style hooks (e.g. session-renamed[3]). "
            "``None`` for scalar hooks."
        ),
    )
    command: str = Field(description="tmux command string registered at that index.")


class HookListResult(BaseModel):
    """Structured result for hook introspection.

    Returned by :func:`~libtmux_mcp.tools.hook_tools.show_hooks` and
    :func:`~libtmux_mcp.tools.hook_tools.show_hook`.
    Flat list of :class:`~libtmux_mcp.models.HookEntry` instances so
    MCP clients can iterate without caring whether the underlying tmux
    hook is scalar or array-shaped.
    """

    entries: list[HookEntry] = Field(default_factory=list)


class BufferRef(BaseModel):
    """Handle returned by :func:`~libtmux_mcp.tools.buffer_tools.load_buffer`.

    Agent-created tmux paste buffers are namespaced with a per-call UUID
    to avoid collisions on the server-global buffer namespace when
    concurrent agents (or parallel tool calls from a single agent) are
    staging content. Callers must use the ``buffer_name`` this model
    carries on subsequent
    :func:`~libtmux_mcp.tools.buffer_tools.paste_buffer`,
    :func:`~libtmux_mcp.tools.buffer_tools.show_buffer`, and
    :func:`~libtmux_mcp.tools.buffer_tools.delete_buffer` calls.
    """

    buffer_name: str = Field(
        description=(
            "The actual tmux buffer name (with prefix and UUID nonce). "
            "Pass this back to paste_buffer/show_buffer/delete_buffer."
        ),
    )
    logical_name: str | None = Field(
        default=None,
        description="Optional logical name supplied by the caller, if any.",
    )


class BufferContent(BaseModel):
    """Structured result of :func:`~libtmux_mcp.tools.buffer_tools.show_buffer`."""

    buffer_name: str = Field(description="Agent-namespaced buffer name.")
    content: str = Field(description="Buffer contents as text.")
    content_truncated: bool = Field(
        default=False,
        description=(
            "True if ``content`` was tail-preserved to stay within "
            "``max_lines``; oldest lines were dropped."
        ),
    )
    content_truncated_lines: int = Field(
        default=0,
        description="Number of lines dropped from the head when truncating.",
    )
