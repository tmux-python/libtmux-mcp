# Run program

```{fastmcp-tool} program_tools.run_program
```

**Use when** you want one program run to completion with an exact exit status
or signal, in a pane this call creates and removes, without touching a shell
you already have open.

**Avoid when** the command needs shell syntax, an existing shell's state or
interactive input — use {tooliconl}`run-command` or {tooliconl}`send-keys`.
Check {tooliconl}`get-server-capabilities` first when the tmux release is
unknown.

**Side effects:** Starts the program, which can do whatever its arguments say.
Creates one window in the borrowed session and removes it afterwards. On an
unsupported tmux or libtmux it creates nothing; see {doc}`index`.

Pass an executable and its arguments. A lone executable is a valid `argv`. No
command shell expands the arguments; invoke a shell explicitly when the
application needs one.

**Example:**

```json
{
  "tool": "run_program",
  "arguments": {
    "session_id": "$0",
    "argv": ["sh", "-c", "printf 'first line\\nfinal line without newline'; exit 7"],
    "timeout": 20
  }
}
```

Response ({class}`~libtmux_mcp.models.ProgramRunResult`):

```json
{
  "pane_id": "%3",
  "exit_status": 7,
  "exit_signal": null,
  "screen_text": "first line\nfinal line without newline",
  "screen_truncated": false,
  "history_complete": null,
  "pane_removed": true,
  "effective_timeout": 20.0
}
```

`exit_status` is exact. `screen_text` can lack the end of the output when the
program exits right after writing it, as this one does; see
{doc}`index` for the cause and what to do when the last lines matter.

A program ended by a signal has a `null` `exit_status` and the signal in
`exit_signal`, spelled as tmux reports it: the number on Linux (`"15"`), the
name on platforms whose C library has one.

A nonzero application exit is a successful tool result with that exit status.
An operation or cleanup failure is a tool error; its metadata preserves
available exit and capture evidence and identifies any retained cleanup owner.
See {doc}`index` for cancellation, output bounds and recovery.

```{fastmcp-tool-input} program_tools.run_program
```
