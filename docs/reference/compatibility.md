(compatibility)=

# Compatibility

## Python versions

| Python | Status |
|--------|--------|
| 3.11 | Supported |
| 3.12 | Supported |
| 3.13 | Supported |
| 3.14 | Supported |
| PyPy | Supported |

## tmux versions

| tmux | Status |
|------|--------|
| >= 3.2a | Supported |
| < 3.2a | Not supported (libtmux requirement) |

{tooliconl}`run-program` needs tmux 3.8 or newer. On an older daemon it starts
nothing and returns an unsupported-feature error.
{tooliconl}`get-server-capabilities` reports each feature's first tmux release
and whether the connected daemon has it.

## Dependencies

| Package | Required version |
|---------|-----------------|
| [libtmux](https://libtmux.git-pull.com/) | >= 0.70.0, < 1.0 |
| [AnyIO](https://anyio.readthedocs.io/) | >= 4.16.0, < 5.0 |
| [FastMCP](https://github.com/jlowin/fastmcp) | >= 4.0.2, < 5.0.0 |
| [regex](https://github.com/mrabarnett/mrab-regex) | >= 2024.11.6 |

{tooliconl}`run-program` also needs a libtmux that provides owned programs,
which [libtmux#833](https://github.com/tmux-python/libtmux/pull/833) adds. The
server finds out when it runs: with a libtmux inside the range above that lacks
them, every other tool works, {tooliconl}`run-program` returns the
unsupported-feature error, and {tooliconl}`get-server-capabilities` names the
installed libtmux as the reason.

## MCP clients

| Client | Tested | Transport |
|--------|--------|-----------|
| Claude Code | Yes | stdio |
| Claude Desktop | Yes | stdio |
| Codex CLI | Yes | stdio |
| Gemini CLI | Yes | stdio |
| Cursor | Yes | stdio |
| MCP Inspector | Yes | stdio |

## OS support

| Platform | Status |
|----------|--------|
| Linux | Supported |
| macOS | Supported |
| WSL2 | Supported |
| Windows (native) | Not supported (tmux requires Unix) |
