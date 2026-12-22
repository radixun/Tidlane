# Tidlane

A minimal Kanban board for managing several Codex chats, from idea to result.

Save ideas as cards. Arrange chats in columns. Read a short result without
opening each chat. Use separate boards for daily work and GitHub contributions.

**Version 1.1.0.**
The supported target is the Codex desktop app on macOS.

![Daily work with idea cards and chat results](docs/media/daily-work.png)

Look for **Running**, **Input needed**, and **New** to see which chats need
attention. Column names and card counts stay in view when you scroll.

## Chat context and summaries

Choose a Codex model to generate a short description of each chat and a summary
of its latest result. Hover over a chat title, or focus it with the keyboard,
to read its purpose. The result stays visible on the card.

Select **Board Settings → Summaries** to choose the model, reasoning level,
language, and Fast setting. These settings apply to all boards. Model choices
come from your Codex account. They are separate from the model used for work.

Summaries use your signed-in Codex account and consume account allowance.
No separate API key is required. Summary generation reads chat content in an
isolated session; it does not add messages to the source chat. Generated text
can be incorrect. Open the source chat when details matter.

![Chat purpose and latest result](docs/media/chat-context.png)

Use **Update Summaries** to refresh open cards. This action excludes the Closed
column. Use the document icon with a check mark on a card to refresh that card alone.

## From idea to work

1. Enter an idea in the bottom input. Select a project, or keep **No Project**.
2. Select **Create Card**. This saves the idea without starting a chat.
3. Drag the idea to **In Progress** to create a chat and start work in Codex.
4. Select a chat card to send a follow-up message. Double-click it to open the chat.

The board stays open when work starts. Moving an existing chat card does not
send its original task again. If a reply is lost, use **Check Start** or
**Check Send** to check the saved receipt before another attempt.

The editor shows the selected chat and its model settings. If a chat is
active, use **Queue Message** to add the next request.

![A follow-up message for an active chat](docs/media/editor.png)

Select several ideas with a mouse rectangle. Drag them into **In Progress**
to start one chat for each idea.

Use the pencil to edit an idea. Press Enter to save. Press Shift+Enter for a
new line. You can attach files or paste an image. Select an image to view it.

## Separate boards

Select the board name, then **New Board**. Each board has its own cards, columns,
colors, order, and automatic chat additions. A chat can appear on several boards.
Removing its card does not delete the chat.

A **GitHub** board can group contribution chats by status. Give columns branch,
issue, open PR, merged PR, or closed PR icons. Cards show the PRs attached to
their Codex chats, with PR numbers and available status information.

![A separate board for GitHub contribution chats](docs/media/github-board.png)

This is a board for contribution chats. It does not create branches, merge PRs,
or synchronize GitHub Projects. Branch names in this example are chat titles.
PR status checks use the GitHub CLI (`gh`) and its existing account access.

All screenshots and recordings use fictional projects, chats, summaries, and
PRs in a local test host. The interface is the real application. Codex and
GitHub replies in these scenes are simulated.

## Colors and columns

Open **Card Settings** to set a color. Select several cards to change their
color together.

![Card colors](docs/media/card-colors.png)

Select **View → New Column**. Enter a name and choose an icon. In **Board Settings**,
set the columns for new draft cards, started work, and completed work.
A custom column can receive completed work for review. To start an idea as a
chat, drag it into the standard **In Progress** column.

![Column name, icon, and color](docs/media/custom-columns.png)

## Install on macOS

Requirements:

- The Codex desktop app with local plugin support and a signed-in account.
- The `codex` command in your shell.
- Python 3.11 or later.
- Node.js 20 or later and npm, for the source build.
- Optional: GitHub CLI, signed in, for attached PR status.

Download the source and open its folder in a terminal. Run:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
npm --prefix web ci
npm --prefix web run check
npm --prefix web run build

webkanban_runtime="$HOME/Library/Application Support/WebKanban/runtime"
python3 -m venv "$webkanban_runtime"
"$webkanban_runtime/bin/pip" install -r requirements.txt
codex plugin marketplace add "$PWD" --json
codex plugin add webkanban@webkanban-local --json
```

Restart Codex. Open Tidlane from the plugin sidebar. The technical plugin name
is `webkanban`; the app name is Tidlane.

The shared Python environment lets the installed plugin run from the Codex
cache. The launcher does not install packages at startup. See
[setup and troubleshooting](docs/SETUP.md) if startup fails.

## Board controls

| Action | Control |
| --- | --- |
| Add existing chats | **Add Chats**; select chats, then **Add Selected** |
| Add active or recent chats | Arrow beside **Add Chats** |
| Add only future chats | **Board Settings → This Board → Add New Chats** |
| Add, hide, or show columns | **View** and the column menu |
| Move columns | Unlock the column order, then drag a column title |
| Move several cards | Draw a selection rectangle in empty board space, then drag |
| Set card colors | Card menu; a selected group changes together |
| Remove cards | Card menu or Delete/Backspace; confirm removal |
| Hide the work input | **Hide Input**; use the round button to show it again |

Automatic additions are off by default. Enabling them does not import old chats.
Run-based movement is optional. Set its destination columns in **Board Settings**.

## Data and limits

Board data is stored locally in
`~/Library/Application Support/WebKanban/board.sqlite3`. Summaries use the
Codex service. GitHub status checks contact GitHub. See [data use](docs/PRIVACY.md).

Only local desktop chats are supported. Remote and cloud chats are excluded.
Run indicators show the last recorded event; after a crash they may be stale.
Codex internal commands and icon formats can change between app versions.

The board cannot change the work chat's Fast setting through the current native
command. Change it in Codex, or reset the requested setting before Send.
If the native composer is also visible, use its **Minimize composer** control.

## Development

The server uses Python and SQLite. The interface uses React, TypeScript, and
the MCP App SDK. See [development and checks](docs/DEVELOPMENT.md).

Released under the [MIT License](LICENSE). Third-party packages keep their
own licenses; see [notices](THIRD_PARTY_NOTICES.md).
