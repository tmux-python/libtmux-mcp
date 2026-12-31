# Owned programs

Run an executable with literal arguments in a fresh PTY, read its exit and
rendered output, then remove its pane. The borrowed session and its existing
panes survive. Use {tool}`run-program` for a bounded command on tmux 3.8+.
Use {tool}`run-command` when the command needs an existing interactive shell.

Discover a stable session ID with {tool}`list-sessions`, then check
{tool}`get-server-capabilities` for the `program-owned` feature before you
call {tool}`run-program`.

## What a run needs

{tool}`run-program` needs a connected tmux 3.8 or newer and an installed
libtmux that provides owned programs, which
[libtmux#833](https://github.com/tmux-python/libtmux/pull/833) adds. The server
checks both when the tool is called, not when it is installed.

When either is missing, the call starts nothing: no window or pane is created
and no record is kept. It returns an error whose text begins
`Unsupported feature program-owned:` and continues with the reason. On tmux
3.7c the reason reads:

```text
Unsupported feature program-owned: An owned program requires tmux 3.8 or newer (daemon 3.7c)
```

With a libtmux that has no owned programs it names the installed libtmux:

```text
Unsupported feature program-owned: installed libtmux 0.70.0 does not provide owned programs
```

{tool}`get-server-capabilities` reports the same reason without attempting a
run. {tool}`list-program-runs`, {tool}`get-program-run` and
{tool}`cleanup-program` read this server's own records, so they keep working
and have nothing to report.

## Cancellation and recovery

Request cancellation signals the native worker, which attempts cleanup before
the server handler settles. An MCP client can acknowledge cancellation before
remote cleanup finishes. {tool}`list-program-runs` reports running workers and
retained cleanup summaries in pages of four (at most sixteen).
Use {tool}`get-program-run` to inspect one owner's bounded error and prior-output
details. Records survive request cancellation, including
repeated cancellation during cleanup.

Failed calls include `program_cleanup_errors` and any `program_observation` in
MCP error metadata. If cleanup remains pending, `program_recovery_id` identifies
the original owner. Call {tool}`cleanup-program` with that ID after correcting
the cause. Retry is serialized and rechecks the original ownership. Missing
receipts or replaced lifetimes refuse cleanup; a pane ID alone cannot establish
ownership. Do not infer that a missing receipt means creation failed.

At most 32 running, queued or unresolved owners share capacity. New work is
refused before effects when capacity is full. Records are never evicted to make
room. They exist in this MCP process and do not survive a process restart.
An unverified receipt can require operator intervention; this API cannot adopt
or force-delete an arbitrary pane to settle the record.

## Output and lifetime limits

The result is a tail of rendered terminal history and screen. Stdout and stderr
share the PTY. `screen_truncated` reports clipping by the MCP byte bound;
`history_complete` remains `null` because tmux may have discarded earlier
history. A core capture exceeding its own bound fails rather than returning
unmarked loss. This initial tool does not expose raw streaming or a persistent
interactive handle.

The end of the output can be missing when the program exits right after
writing it. tmux
[marks the pane exited when it collects the program](https://github.com/tmux/tmux/blob/3.8/server.c#L489-L514)
and
[closes the terminal unless it sees bytes pending at that moment](https://github.com/tmux/tmux/blob/3.8/window.c#L494-L516).
The loss is rare and has been seen on every tmux release tested, 3.8 included.
`exit_status` and `exit_signal` are exact either way. A program whose last
lines matter should stay until they are on the screen, or write them to a
file.

`timeout` is clamped to `LIBTMUX_MCP_WAIT_MAX_SECONDS`; successful results report
`effective_timeout`. Cleanup has separate finite budgets and can continue after
the operation deadline. Pane removal closes the PTY but does not prove that
every descendant exited. Terminal ownership does not restrict filesystem,
network or privilege access, and it provides no controller-crash lease.

```{toctree}
:maxdepth: 1

run-program
list-program-runs
get-program-run
cleanup-program
```
