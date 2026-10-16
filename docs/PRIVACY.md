# Data Use

Tidlane is a local plugin. It stores board settings, selected chat IDs, idea
text, summaries, and message receipts in a local SQLite database. It also
stores attachments needed for accepted or uncertain sends.

The default data folder is `~/Library/Application Support/WebKanban`.
`WEBKANBAN_DATA_DIR` selects a different folder. `CODEX_HOME` selects the Codex
configuration and transcript location.

The plugin reads local chat metadata and transcript content. When summaries
are enabled or requested, it sends selected chat content through the signed-in
Codex account in an isolated session. Account limits and Codex service terms
apply. The summary model does not write to the source chat.

Sending work, or moving an idea to In Progress, sends that task and its selected
attachments to Codex. Attached PR checks use `gh` to read GitHub. These checks
do not change PRs. Native icons are read from the installed Codex app.

The plugin has no separate Tidlane account or analytics service. Do not include
private chat data, local databases, or attachments in a public issue report.
Review screenshots and logs before sharing them.
