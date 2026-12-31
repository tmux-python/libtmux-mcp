# Get server capabilities

```{fastmcp-tool} server_tools.get_server_capabilities
```

**Use when** a tool depends on the tmux release — {tooliconl}`run-program`
above all — and you want to know whether the connected daemon can run it, and
why not, before you call it.

**Avoid when** you only need the daemon's version or liveness — use
{tooliconl}`get-server-info`.

**Side effects:** None. It reads the selected daemon afresh and does not start
one.

The report holds the daemon's PID, start time and version, and one entry for
each feature libtmux publishes: its capability ID, the first tmux release it
works on, a status and the reason. The IDs are libtmux's own and arrive
unchanged. Two of them concern programs:

| ID | What libtmux can do |
| --- | --- |
| `program-owned` | Start a program in a pane it created and own it to the end: wait for the exit, report status or signal, read bounded output, terminate on request and remove only what the call created |
| `program-argv` | Start a program from an executable and literal arguments that no shell reads |

{tooliconl}`run-program` needs `program-owned`.

A status is `supported`, `unsupported` or `unknown`. A version string libtmux
cannot read stays `unknown` and authorizes nothing. Operations recheck their
own requirements; a saved report cannot authorize a later operation after the
daemon restarts. MCP toolsets still determine the tools advertised by
`tools/list`.

**Example:**

```json
{
  "tool": "get_server_capabilities",
  "arguments": {}
}
```

Response on tmux 3.7c, showing the two program entries of the list
({class}`~libtmux_mcp.models.ServerCapabilityInfo`):

```json
{
  "pid": 41237,
  "start_time": 1798731519,
  "version": "3.7c",
  "features": [
    {
      "name": "program-argv",
      "since": "3.3a",
      "status": "supported",
      "reason": "available on tmux 3.7c"
    },
    {
      "name": "program-owned",
      "since": "3.8",
      "status": "unsupported",
      "reason": "requires tmux 3.8 or newer (daemon 3.7c)"
    }
  ]
}
```

## When libtmux has no owned programs

An installed libtmux without owned programs publishes no feature decisions.
The report then lists `program-owned` alone, with a `null` `since`, and the
reason names the installed libtmux:

```json
{
  "pid": 41237,
  "start_time": 1798731519,
  "version": "3.8",
  "features": [
    {
      "name": "program-owned",
      "since": null,
      "status": "unsupported",
      "reason": "installed libtmux 0.70.0 does not provide owned programs"
    }
  ]
}
```

```{fastmcp-tool-input} server_tools.get_server_capabilities
```
