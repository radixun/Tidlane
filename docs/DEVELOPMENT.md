# Development and Checks

Use Python 3.11 or later and Node.js 20 or later. Install the dependencies with
the README commands. Run macOS behavior checks on macOS.

```sh
.venv/bin/python -B -m unittest discover -s tests -v
node tests/card_context_render.mjs
npm --prefix web run check
npm --prefix web run build
```

The unit suite uses temporary data and substitutes external calls. It covers
storage migrations, board isolation, summaries, attachments, draft starts,
message receipts, and failure recovery.

For isolated MCP checks, run:

```sh
.venv/bin/python -B tests/boards_mcp_smoke.py
.venv/bin/python -B tests/draft_attachments_mcp_smoke.py
```

Read other `*_smoke.py` files before use. Some inspect the installed plugin,
read the real local chat catalog, create chats, or use account allowance.
The installed-plugin check expects the source and installed version to match.

## Desktop test host

```sh
.venv/bin/python -B tests/card_motion_fixture.py --demo
```

Open `http://127.0.0.1:43186`. This host uses temporary data and simulated
Codex and GitHub replies. The `--demo` option loads fictional release scenes.
The interface uses the same built HTML as the plugin. It is not a standalone
production server. Stop the process after use.

The browser checks exercise the interface through this host. They cannot prove
native chat ownership, real inference, or operation after a Codex restart.
Repeat those checks in the Codex app before a release.

## Source map

| Path | Purpose |
| --- | --- |
| `plugin/webkanban/server.py` | MCP tools, settings, and UI resources |
| `plugin/webkanban/kanban/service.py` | Board actions and source-chat coordination |
| `plugin/webkanban/kanban/store.py` | SQLite data, migrations, and receipts |
| `plugin/webkanban/kanban/codex.py` | Codex reader and summary sessions |
| `plugin/webkanban/kanban/native.py` | Native command requests |
| `web/native/native-bridge.ts` | MCP transport and native host bridge |
| `web/src/` | React desktop interface |
| `web/build.mjs` | Build the native bridge and self-contained UI |
| `tests/` | Unit tests and desktop fixtures |

Keep both plugin manifests at the same version. Build after setting the version.
The UI resource address contains the HTML hash to prevent stale resource use.
Keep the SDK import path and the native receipt checks.
