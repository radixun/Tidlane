"""Read lifecycle events and visible text from one selected local transcript.

The rollout format is an internal Codex format. Unknown events do not imply
completion. A start event records the last known state, not process liveness.
"""

import json
import os
import re
from pathlib import Path


def user_text(text):
    if text.lstrip().startswith(('<environment_context>', '# AGENTS.md instructions', '<permissions instructions>')):
        return ''
    return re.sub(r'^\s*<external_codex_apps_open_page>.*?</external_codex_apps_open_page>\s*', '', text, flags=re.S)


def native_work_text(payload):
    """Read user work sent by the native chat command."""
    if payload.get('type') != 'function_call_output' or payload.get('namespace') != 'codex_app' or payload.get('name') != 'send_message_to_thread':
        return None
    output = payload.get('output')
    if not isinstance(output,str):
        return None
    match = re.fullmatch(r'<codex_delegation>\n  <source_thread_id>[^<]+</source_thread_id>\n  <input>([^<]*)</input>\n</codex_delegation>',output)
    if not match:
        return None
    return match[1].replace('&lt;','<').replace('&gt;','>').replace('&amp;','&')


def read_transcript(path: Path, thread_id: str) -> dict:
    home = Path(os.environ.get('CODEX_HOME', str(Path.home() / '.codex')))
    roots = [home / 'sessions', home / 'archived_sessions']
    resolved = path.resolve()
    if not any(resolved.is_relative_to(root.resolve()) for root in roots):
        raise ValueError("The transcript is outside the local Codex session directories.")
    with resolved.open(encoding="utf-8") as stream:
        return parse_lines(stream, thread_id)


def parse_lines(lines, thread_id: str) -> dict:
    verified = False
    turns = {}
    current = None
    first_requests = []
    source_settings = {}
    pending_input = {}
    for line in lines:
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            # The app can be writing the final line.
            continue
        payload = row.get("payload", {})
        if row.get("type") == "session_meta":
            verified = payload.get("id") == thread_id
        if row.get("type") == "turn_context":
            names = {'model':'model', 'effort':'effort', 'approval_policy':'approvalPolicy',
                     'approvals_reviewer':'approvalsReviewer', 'active_permission_profile':'permissionProfile',
                     'sandbox_policy':'sandboxPolicy', 'cwd':'cwd', 'workspace_roots':'runtimeWorkspaceRoots', 'service_tier':'serviceTier'}
            source_settings.update({target:payload[key] for key,target in names.items() if key in payload})
        if payload.get('type') == 'thread_settings_applied':
            saved = payload.get('thread_settings', {})
            names = {'model':'model', 'reasoning_effort':'effort', 'service_tier':'serviceTier',
                     'approval_policy':'approvalPolicy', 'approvals_reviewer':'approvalsReviewer',
                     'active_permission_profile':'permissionProfile', 'cwd':'cwd',
                     'runtime_workspace_roots':'runtimeWorkspaceRoots'}
            source_settings.update({target:saved[key] for key,target in names.items() if key in saved})
        if row.get("type") == "event_msg":
            kind = payload.get("type")
            tid = payload.get("turn_id") or payload.get("turn_attribution", {}).get("turn_id")
            if kind == "task_started" and tid:
                pending_input = {key:value for key,value in pending_input.items() if value}
                current = tid
                turns[tid] = {"id": tid, "status": "in_progress", "at": row.get("timestamp"), "started_at": row.get("timestamp"), "messages": []}
            elif kind in ("task_complete", "turn_aborted", "task_interrupted"):
                tid = tid or current
                pending_input = {key:value for key,value in pending_input.items() if value} if kind == 'task_complete' else {}
                if tid in turns:
                    turns[tid]["status"] = "completed" if kind == "task_complete" else "interrupted"
                    turns[tid]["at"] = row.get("timestamp")
                    answer = payload.get("last_agent_message")
                    if answer and not any(m["role"] == "assistant" for m in turns[tid]["messages"]):
                        turns[tid]["messages"].append({"role": "assistant", "text": answer[:12000]})
        if row.get('type') == 'response_item':
            work_text = native_work_text(payload)
            if work_text is not None:
                pending_input.clear()
                if work_text.strip() and len(first_requests) < 3:
                    first_requests.append(work_text[:6000])
                if current in turns and work_text.strip():
                    turns[current]['messages'].append({'role':'user','text':work_text[:12000]})
            name = payload.get('name', '')
            if payload.get('type') == 'function_call' and name.split('.')[-1] in ('request_user_input', 'request_user_input_async'):
                pending_input[payload.get('call_id')] = name.endswith('_async')
            if payload.get('type') == 'function_call_output' and not pending_input.get(payload.get('call_id'), False):
                pending_input.pop(payload.get('call_id'), None)
            if payload.get('type') == 'message' and payload.get('role') == 'user':
                visible_text = user_text('\n'.join(item.get('text','') for item in payload.get('content',[]) if item.get('type') == 'input_text'))
                if visible_text.strip():
                    pending_input.clear()
        if row.get("type") == "response_item" and payload.get("type") == "message":
            role = payload.get("role")
            if role not in ("user", "assistant") or (role == "assistant" and payload.get("phase") != "final"):
                continue
            text = "\n".join(c.get("text", "") for c in payload.get("content", []) if c.get("type") in ("input_text", "output_text"))
            # Instructions injected by the host are not user requests.
            if role == 'user':
                text = user_text(text)
            if role == "user" and text.strip() and len(first_requests) < 3:
                first_requests.append(text[:6000])
            if current in turns and text.strip():
                turns[current]["messages"].append({"role": role, "text": text[:12000]})
    if not verified:
        raise ValueError("The transcript does not match the selected chat.")
    ordered = list(turns.values())
    latest = ordered[-1] if ordered else None
    completed = next((t for t in reversed(ordered) if t["status"] == "completed"), None)
    return {
        "needs_input": bool(pending_input),
        "source_settings": source_settings,
        "last_run_started_at": latest.get("started_at") if latest else None,
        "run": {"status": latest["status"] if latest else "not_started", "turn_id": latest["id"] if latest else None,
                "started_at": latest.get("started_at") if latest else None,
                "observed_at": latest["at"] if latest else None, "source": "local_transcript", "live_verified": False},
        "summary_input": {"initial_requests": first_requests, "last_completed_turn": completed},
    }
