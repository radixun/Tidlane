# Development Rules

Use Python for the server and data storage. Use React and TypeScript for the
MCP App interface and native command bridge. Use SQLite for local data.
This combination keeps the MCP App SDK, the native bridge, and the local
database compatible with the installed plugin.

Use desktop interfaces. Run macOS application tests on macOS. Use temporary
data for tests. Keep test files and review output in `.agent-work/`.
Run one test browser at a time. Close it when checks finish.

Keep the MCP App SDK. Keep source chat IDs and history. Use the current Codex
app to start source work. Do not send a message again after an uncertain reply.
Use saved receipts to check the result.

Keep both plugin manifests at the same version. Set the version before the
UI build. Run Python tests, TypeScript checks, and the build after code changes.
Check native actions in Codex before release. Browser fixtures cannot prove
native command behavior.

Use short, clear English text. Keep technical names and identifiers correct.
