# Release Checks

## Tidlane 1.1.0

The following checks passed on macOS.

| Check | Result |
| --- | --- |
| Python unit tests | 251 passed |
| Card context rendering | 13 passed |
| TypeScript and production build | Passed |
| Desktop interface, attachments, and colors | 15 passed |
| Board isolation and message recovery | 18 passed |
| Card creation after lost replies | 10 passed |
| Draft editing and one-time start | 21 passed |
| Card content, draft conversion, and reduced motion | 23 passed |
| Long scroll, column headings, and drops | 11 passed |
| Group actions | 20 passed |
| Card movement, focus, and overlapping updates | 43 passed |
| MCP board, draft, column, and attachment checks | Passed |
| Installed plugin files | All 21 files match the source |
| Codex plugin loader, tools, icons, and interface resource | Passed |

The 161 desktop checks used temporary boards and simulated Codex replies.
A new process from the Codex desktop app loaded the installed plugin.
These checks did not start a live chat, send a message, or run a model.

## Tidlane 1.0.0

The following records apply only to the macOS release of 2026-10-16.

### Passed

| Check | Result |
| --- | --- |
| Clean Python dependency installation | Passed |
| Python unit suite in the public source tree | 250 tests passed |
| Card context rendering | 13 checks passed |
| TypeScript and production build | Passed |
| Desktop interface, attachments, and colors | 13 checks passed |
| Board isolation and uncertain message recovery | 18 checks passed |
| Repeated card creation after lost replies | 10 checks passed |
| Draft editing and one-time start | 21 checks passed |
| Draft conversion, content changes, and reduced motion | 23 checks passed |
| Long-scroll card drops | 10 checks passed |
| Group selection, movement, color, and failed saves | 20 checks passed |
| Image viewing and keyboard focus | 16 checks passed |
| Public-candidate MCP board persistence and attachment validation | Passed |
| Candidate installation in an isolated Codex home | Passed |
| Candidate loader, tools, UI resource, and 19 installed file hashes | Passed |
| Source registration change and candidate installation in the normal cache | Passed |
| Live summary on synthetic input: GPT-6 Luna, low, Fast | Passed |
| Owner review of all six screenshots | Approved |
| npm dependency audit | No known vulnerabilities reported |

### Test scope

The 131 desktop checks use the built interface with temporary storage and
simulated Codex replies. They check interface behavior. Native checks below
check the connection to the Codex app.

The plugin passed installation and loader checks in an isolated Codex home
and the normal app cache. Installed plugin files matched the public source.
A live summary check used fictional text and the signed-in Codex account.
The selected model, reasoning level, Fast setting, and text limits passed.

### Native checks

The installed app retained saved boards and cards after restart. An idea drop
started one chat and kept the board open without an ownership warning. The
card moved to Done. Two more messages completed in the same chat. A custom
Review column received completed work. A double click opened the same chat
with all three replies.

Board creation, idea saving, card color, input visibility, column creation,
completion destinations, summary updates, and model selection passed. The
owner confirmed image preview, attachment sending, and the installed symbol.

Version 1.0.0 uses the accepted release candidate code. Only the version fields,
built version label, and release documents changed after native acceptance.

### Media and public files

All six screenshots use fictional data. The Daily Work board has 14 cards;
the GitHub board has 10. Neither board has an empty column. Group movement,
card colors, summary settings, custom columns, and completion movement were
checked with the built interface. The owner approved all six screenshots and
the symbol with five separate cards.

The complete public tree and release archive require an independent check
for private data, credentials, internal details, and license requirements
before publication. Review records remain outside the published source tree.
