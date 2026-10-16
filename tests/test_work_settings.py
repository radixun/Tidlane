"""Check source settings without copying source instructions."""
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'plugin/webkanban'))
from kanban.transcript import parse_lines

class WorkSettingsTests(unittest.TestCase):
    def test_latest_settings_replace_only_known_fields(self):
        rows = [
            {'type':'session_meta','payload':{'id':'source'}},
            {'type':'turn_context','payload':{'model':'old','effort':'low','approval_policy':'never',
                'active_permission_profile':{'id':':read-only'},'workspace_roots':['/project'],
                'sandbox_policy':{'type':'read-only','network_access':False},
                'collaboration_mode':{'settings':{'developer_instructions':'PRIVATE'}}}},
            {'type':'event_msg','payload':{'type':'thread_settings_applied','thread_settings':{
                'model':'new','reasoning_effort':'high','service_tier':'priority','base_instructions':'PRIVATE'}}},
        ]
        result = parse_lines([json.dumps(row) for row in rows],'source')
        self.assertEqual(result['source_settings'],{'model':'new','effort':'high','approvalPolicy':'never',
            'permissionProfile':{'id':':read-only'},'runtimeWorkspaceRoots':['/project'],
            'sandboxPolicy':{'type':'read-only','network_access':False},'serviceTier':'priority'})
        self.assertNotIn('PRIVATE',json.dumps(result))
        self.assertEqual(result['summary_input'],{'initial_requests':[], 'last_completed_turn':None})

if __name__=='__main__':unittest.main()
