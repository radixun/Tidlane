"""Read project names and appearance data without changing Codex settings."""

import json
import os
from pathlib import Path
from .icons import NativeIcons


class Projects:
    def __init__(self, state_path=None):
        home = Path(os.environ.get('CODEX_HOME', str(Path.home() / '.codex')))
        self.path = state_path or home / '.codex-global-state.json'
        self.home = home
        self.icons = NativeIcons()

    def state(self):
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    async def resolve(self, thread, rpc, cache):
        fallback = {'name': Path(thread['cwd']).name, 'appearance': None}
        if 'state' not in cache:
            cache['state'] = self.state()
        state = cache['state']
        assignment = state.get('thread-project-assignments', {}).get(thread['id'], {})
        if assignment.get('projectKind') not in (None, 'local'):
            return fallback
        legacy_id = assignment.get('projectId')
        local = state.get('local-projects', {})
        legacy = local.get(legacy_id, {})
        if not thread.get('projectId') and not legacy_id:
            matches = [p for p in local.values() if thread['cwd'] in p.get('rootPaths', [])]
            if len(matches) == 1:
                legacy = matches[0]
                legacy_id = legacy.get('id')
        mapping = state.get('app-server-project-id-by-legacy-project-id-by-host', {}).get('local:' + str(self.home), {})
        project_id = thread.get('projectId') or mapping.get(legacy_id)
        project = {}
        if project_id:
            if project_id not in cache:
                try:
                    cache[project_id] = (await rpc.call('project/read', {'projectId': project_id}))['project']
                except Exception:
                    cache[project_id] = {}
            project = cache[project_id]
        metadata = project.get('metadata', {})
        appearance = state.get('project-appearances', {}).get(legacy_id, {})
        marker = appearance.get('marker')
        if metadata.get('appearance.marker'):
            try:
                marker = json.loads(metadata['appearance.marker'])
            except (ValueError, TypeError):
                pass
        color = metadata.get('appearance.color', appearance.get('color'))
        valid_marker = isinstance(marker, dict) and (
            marker.get('kind') == 'icon' and isinstance(marker.get('icon'), str) or
            marker.get('kind') == 'emoji' and isinstance(marker.get('emoji'), str))
        native = self.icons.get(marker['icon']) if valid_marker and marker['kind'] == 'icon' else None
        return {'id': project_id or legacy_id or 'unassigned',
                'name': project.get('name') or legacy.get('name') or fallback['name'],
                'appearance': {'marker': marker, 'color': color, **({'svg':native} if native else {})} if valid_marker else None}
