# Setup and Troubleshooting

Follow the installation commands in the README from the source folder.
Use the same source folder when registering the local marketplace.

## Update

Get the new source. Install its Python requirements in the shared runtime.
Run `npm --prefix web ci`, then the check and build commands from the README.
Run `codex plugin add webkanban@webkanban-local --json` again. Restart Codex.
Check the version in **Board Settings**.

The installed cache and an open panel can contain different versions.
Do not edit cache files. Restart after installation to load the new server
and interface together.

## Move the source folder

If registration reports that `webkanban-local` is already added from a different
source, run these commands from the new source folder:

```sh
codex plugin marketplace remove webkanban-local --json
codex plugin marketplace add "$PWD" --json
codex plugin add webkanban@webkanban-local --json
```

This changes the local source registration. It does not remove saved board data.
Restart Codex after installation.

## Startup fails

Confirm that Python is version 3.11 or later. Confirm that the shared runtime
exists and can import `mcp` and `websockets`:

```sh
webkanban_runtime="$HOME/Library/Application Support/WebKanban/runtime"
"$webkanban_runtime/bin/python" -c 'import mcp, websockets'
```

The launcher checks a plugin `.venv`, a source `.venv`, then the shared runtime.
Set `WEBKANBAN_PYTHON` to an explicit Python executable if necessary.
Set `WEBKANBAN_RUNTIME_DIR` to use a different shared runtime folder.

## Projects or chats are unavailable

Confirm that Codex is signed in and that the project folder exists locally.
The board uses the local Codex reader connection. For the default reader socket,
it can start the Codex reader daemon when the socket is absent or refuses a
connection. An explicit `WEBKANBAN_CODEX_SOCKET` override disables this recovery.

## A start or send is uncertain

Use **Check Start** or **Check Send**. These controls read saved receipts.
They do not send the task again. Open the source chat to inspect its history.
Do not create a second card to bypass an uncertain result.

## PR state is unavailable

Confirm that `gh` is installed and that its signed-in account can read the
attached repository. Unknown status is not proof that a PR is open or closed.
Only attached `github.com` pull-request links are supported.

## Remove the plugin

Use the Codex plugin controls to uninstall Tidlane. Board data and the prepared
Python runtime are separate local files. Do not remove them if you want to keep
saved boards for a later installation. Source chats remain in Codex.
