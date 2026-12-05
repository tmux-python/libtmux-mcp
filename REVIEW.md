# Code and architecture review (`tmux-python/libtmux-mcp`)

Posture: `experimental` (pre-1.0 Model Context Protocol server over `libtmux`; repair asymmetric or leaky contracts at the owning module and update callers, tool docs under `docs/tools/`, and `CHANGES` in the same diff).

[Posture](https://github.com/tmux-python/.github/blob/HEAD/CONTRIBUTING.md#posture) defines `experimental`, `stable` and `private`.

Review the complete change against `<base>`, including untracked files. Report all findings in one pass without editing files. [Writing conventions](.github/WRITING.md) · [Contributing gates](.github/CONTRIBUTING.md) · [AI policy](https://github.com/tmux-python/.github/blob/HEAD/AI_POLICY.md).

## 1. Layer ownership

`libtmux-mcp` owns MCP server construction, toolset filtering (`inspect`, `manage`, `execute`, `teardown`), Pydantic output models, `tmux://` resources, prompt recipes, and bounded cancellable waits. `libtmux` owns tmux object identity, target resolution, format queries, and non-blocking `Server` / `Session` / `Window` / `Pane` mutations.

| Layer | Modules | Owns | Must not own |
| --- | --- | --- | --- |
| Server and middleware | `src/libtmux_mcp/server.py`, `middleware.py`, `__main__.py` | FastMCP construction, `<= 2048`-byte startup instruction budget, `LIBTMUX_TOOLSETS` gating, response size caps, and MCP error boundary | Per-tool tmux command logic or import-time logging handler configuration |
| MCP tools, resources, and prompts | `src/libtmux_mcp/tools/*`, `resources/*`, `prompts/*`, `models.py` | Tool schemas, single and batch operations (`batch_tools.py`), `tmux://` URI views, prompt templates, and typed Pydantic outputs | Duplicating resolver logic outside `_utils.py`, unguarded host-pane mutation (`TMUX_PANE`), or direct `subprocess` calls |
| Resolution, history, and bounded waits | `src/libtmux_mcp/_utils.py`, `_history.py`, `_wait_policy.py`, `_tmux_proc.py` | Server cache, `.refresh()` object resolution, caller self-protection, command history, wait budgets, and cancellable `tmux` child execution for bounded blocking waits (`tmux wait-for`) | Bypassing `libtmux` for ordinary session/window/pane state queries or leaking orphaned `tmux` children on cancellation |
| `tmux` substrate (`libtmux`) | External `tmux-python/libtmux` public API | `Server`, `Session`, `Window`, `Pane`, options, hooks, and pytest `server`/`session`/`window`/`pane` fixtures | MCP tool schemas, FastMCP middleware, or agent CLI config rewriting (`scripts/mcp_swap.py`) |

### Changing the map

Do not `BLOCK` against `<base>:REVIEW.md`'s prior owner row when a pull request migrates an invariant cleanly to a single owner, updates callers, tests, and `REVIEW.md` in the same diff, and states the old and new owner in the pull request description.

### Adapters and format leaks

- **Adapter versus duplicated rule**: MCP tools translate agent arguments and errors around `libtmux` objects and `_utils.py` resolvers. Block when a tool re-implements target lookup, wait-budget math, or `libtmux` format parsing locally, shells out to `tmux` outside `_tmux_proc.py`'s cancellable wait boundary, or adds new `libtmux._internal` imports (the existing `LOOKUP_NAME_MAP` import in `_utils.py` is migration debt, not precedent).
- **Zero-import format leaks**: Check dependency direction even when imports stay clean. Block `src/libtmux_mcp/*` modules that parse `syrupy` `.ambr` snapshot containers, branch on `PYTEST_CURRENT_TEST`, or store test-only state on `models.py` or server caches.

### Rejected here

- **Stale cached `libtmux` attributes**: Call `.refresh()` before trusting cached `Session`, `Window`, or `Pane` attributes that external tmux activity can change, and check sibling single-item and batch tools (`batch_tools.py`, `pane_tools/*`) together.
- **Silent partial multi-step or batch failure**: When `batch_tools.py`, `pane_tools/io.py`, or `scripts/mcp_swap.py` executes multiple operations sequentially, surface exact per-step results or roll back atomically so callers know what state already persisted before retrying.
- **Blind `--snapshot-update` refreshes**: Pair any `syrupy` snapshot update with semantic assertions on structured tool outputs, toolset annotations, or error payloads, and verify `docs/tools/` stays aligned with live `{fastmcp-tool}` schemas.
- **Timing `sleep()` loops or leaked `TMUX` env state**: Wait on deterministic channels/output conditions rather than fixed sleeps, and keep tests isolated from the host tmux client.
- **Unpinned upstream workarounds**: Track temporary `libtmux`, `fastmcp`, or `tmux` version workarounds in `.github/workarounds.toml` verified by the shared `check-workarounds` action in CI.

## 2. Regression baseline and decision

1. For bug fixes and behavioral changes, reproduce the failure on `<base>` (or on `<pre_fix_head>` when fixing a defect introduced earlier in the same open pull request) through the MCP tool, resource, middleware, or `mcp_swap.py` entry point against an isolated tmux server.
2. Verify the production-only revert check fails the new test inside the real owner call (for behavioral changes), then run `uv run ruff check . .github/scripts`, `uv run ruff format . .github/scripts --check`, `uv run ty check`, `uv run pytest`, and the shared `libtmux/.github/actions/check-workarounds` action, which CI runs.
3. Emit `BLOCK` or `NO FINDINGS` (plus optional non-blocking `NOTE` items). Before emitting `BLOCK` on placement, weigh the strongest boundary-adapter or ownership-transfer counter-case and state a concrete test, command, or code observation that would prove the finding wrong.

## 3. Verdict

These rules decide which findings block.

- **Base run**: A finding that code misbehaves shows its check run on `<base>` and on the change, with one line of output from each.
- **Existing and separate**: Behavior `<base>` already has does not block. Report it as a `NOTE`, unless the change adds a promise the behavior breaks; then the broken promise is the finding.
- **Unverified**: A gate nobody ran is unverified. Name the command that would run it. It holds the merge until someone runs it, and it does not make the verdict `BLOCK`.
- **Behavior defects**: A behavior defect blocks when a caller can reach it in a supported environment, or when it breaks a promise in the pull request description, a docstring, help text or the changelog. Otherwise it is a `NOTE`.
- **Checks and claims**: A weakened check, a rule written in a second place and a behavior claimed as tested with no test that bites block whether or not a caller reaches them.
