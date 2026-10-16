"""Load fictional release scenes into the temporary desktop test host."""
from pathlib import Path


def seed(env):
    service = env['kanban'].service
    server, chats, rpc = env['server'], env['CHATS'], env['RPC']
    store = server.root_service.store
    for card in store.cards():
        store.remove(card['thread_id'])
    chats.clear()
    store.update_board('Daily Work', {'type':'icon','value':'desk-globe','color':'blue'})
    store.settings({'auto_move':False})
    store.update_column('not_started', 'Ideas', {'type':'icon','value':'book','color':'orange'})
    github_id = store.create_board('GitHub', {'type':'git','value':'branch','color':'purple'})
    github = service.Store(store.path, github_id)
    for column, title, icon in zip(github.columns(), ['Ideas','In Progress','Merged','Closed'], ['issue','branch','merged','closed']):
        github.update_column(column['id'], title, {'type':'git','value':icon})
    projects = {
        'atlas': ('Atlas Notes','book','blue'),
        'harbor': ('Harbor UI','palette','purple'),
        'orbit': ('Orbit CLI','terminal','green'),
    }
    for key in projects:
        (Path(env['TEMP'].name)/key).mkdir()
    rows = [
        ('search','Add search filters','atlas','in_progress','Find saved notes by tag and date. Keep all search actions available from the keyboard.','Tag and date filters are complete. All 24 search checks passed. Empty results show a clear message. Keyboard focus stays in the search field. Next: review the filter labels.',None),
        ('export','Export notes to Markdown','atlas','completed','Export saved notes as Markdown files.','Export keeps links, code blocks, and images. All 18 export checks passed.',None),
        ('colors','Add theme colors','harbor','completed','Add a dark theme to the desktop interface.','The dark theme is complete. Text contrast and keyboard focus checks passed.',None),
        ('shortcuts','Review keyboard shortcuts','orbit','not_started','Choose keyboard shortcuts for common commands.','Three shortcut groups are ready for review. The help screen lists each command.',None),
        ('sync','Keep notes available offline','atlas','in_progress','Keep recent notes available without a network connection.','Local storage is ready. Conflict checks now cover edits from two devices.',None),
        ('focus','Fix focus in settings','harbor','in_progress','Keep keyboard focus inside the settings window.','Tab order is correct. Escape closes the window and restores focus to its control.',None),
        ('reports','Add report filters','orbit','in_progress','Filter reports by date and command status.','Date filters work. Three boundary cases remain before the review.',None),
        ('help','Update command help','orbit','completed','Make command examples easier to follow.','Help now includes six complete examples. Command checks passed.',None),
        ('archive','Replace the old toolbar','harbor','closed','Compare two desktop toolbar designs.','The compact layout was selected. This alternative is closed.',None),
        ('widgets','Add desktop widgets','atlas','closed','Check a desktop widget for recent notes.','The feature was removed from this release. Recent notes stay in the main window.',None),
        ('gh-docs','docs/command-examples','orbit','completed','Add complete examples for each command.','PR #44 merged. Examples include the expected output.',('merged',44,'success')),
        ('gh-focus','fix/settings-focus','harbor','in_progress','Restore focus after the settings window closes.','PR #21 is open. Keyboard checks passed. Review is in progress.',('open',21,'success')),
        ('gh-table','feat/table-export','atlas','not_started','Preserve tables in Markdown exports.','The format and sample files are ready. Implementation has not started.',None),
        ('gh-search','feat/search-filters','atlas','in_progress','Add tag filters to the search command.','PR #42 is open. Search checks passed. Review the empty-result message.',('open',42,'success')),
        ('gh-theme','feat/dark-theme','harbor','in_progress','Add dark theme support to the settings panel.','Draft PR #18 contains the theme styles. The focus and contrast checks are next.',('open',18,'pending')),
        ('gh-export','fix/export-paths','orbit','completed','Correct file paths in exported reports.','PR #37 merged. Export now handles spaces and Unicode in file names.',('merged',37,'success')),
        ('gh-cache','spike/search-cache','atlas','completed','Compare two search cache designs.','PR #39 closed. The existing index met the response-time target without a cache.',('closed',39,'unknown')),
    ]
    for tid,title,project,status,context,result,pr in rows:
        chats[tid] = dict(title=title,project=project,status=status,requests=[context],result=result,pr=pr)
        target = github if tid.startswith('gh-') else store
        target.select_many([tid])
        kind = 'closed' if tid == 'gh-cache' else status
        column = next(c['id'] for c in target.columns() if c['kind'] == kind or kind == 'closed' and c['title'] == 'Closed')
        target.move(tid,column)
        target.color(tid, {'search':12,'sync':15,'focus':10,'reports':5,'export':15,'colors':10,'gh-search':12,'gh-theme':10,'gh-export':15,'gh-focus':5}.get(tid,0))
        source = {'initial_requests':[context],'last_completed_turn':None}
        key = service.Service.summary_key(tid,source,target.settings())
        assert target.claim_summary(tid,key,'demo')
        target.finish_summary(tid,key,'demo',{'context':context,'last_run':result,'source_turn_id':'demo-turn','source_has_context':True})
    for text,project,color in [
        ('Add a reading list. Group notes by topic and show the next unread item.','atlas',12),
        ('Add a quick capture button. Save a note without leaving the current view.','atlas',15),
        ('Add export presets. Save the output format and folder for each report.','orbit',5),
        ('Add a color preview to theme settings. Show text and controls together.','harbor',10),
    ]:
        tid=store.create_idea('not_started',text,project)
        store.color(tid,color)
    for text,project,color in [
        ('Add JSON output to the status command. Include examples and tests.','orbit',15),
        ('Add saved search filters. Keep each filter in the local settings.','atlas',12),
        ('Add release checks for keyboard navigation.','harbor',10),
    ]:
        tid=github.create_idea(next(c['id'] for c in github.columns() if c['kind']=='not_started'),text,project)
        github.color(tid,color)
    original = rpc.call
    async def call(self,name,args,**kwargs):
        if name == 'thread/start':
            tid = 'demo-start-' + str(len(chats))
            chats[tid] = {'title':'New Chat','status':'in_progress','project':args.get('projectId','atlas')}
            return {'thread':{'id':tid,'projectId':args.get('projectId')},'cwd':args['cwd']}
        if name == 'thread/read' and args['threadId'].startswith('demo-start-'):
            tid=args['threadId']; c=chats[tid]
            return {'thread':{'id':tid,'name':c['title'],'projectId':c['project'],'cwd':str(Path(env['TEMP'].name)/c['project']),'status':{'type':c.get('rpc_status','idle')}}}
        if name == 'project/list':
            return {'data':[{'id':key,'name':value[0],'roots':[{'path':str(Path(env['TEMP'].name)/key)}]} for key,value in projects.items()]}
        if name == 'thread/goal/get': return {'goal':None}
        if name == 'model/list':
            return {'data':[{'id':model,'displayName':label,'defaultReasoningEffort':'low','supportedReasoningEfforts':[{'reasoningEffort':e} for e in ('low','medium','high')]} for model,label in [('gpt-6-luna','GPT-6 Luna'),('gpt-6.1-sol','GPT-6.1 Sol'),('gpt-6-astra','GPT-6 Astra')]]}
        return await original(self,name,args,**kwargs)
    rpc.call = call
    async def project(self,thread,*args):
        key = chats.get(thread.get('id'),{}).get('project', thread.get('projectId','atlas'))
        name,icon,color = projects.get(key,projects['atlas'])
        return {'id':key,'name':name,'appearance':{'color':color,'marker':{'kind':'icon','icon':icon},'svg':self.icons.get(icon)}}
    async def prs(self,tid,rpc):
        value = chats[tid].get('pr')
        if not value: return []
        state,number,checks = value
        return [{'url':f'https://github.com/example/{chats[tid]["project"]}/pull/{number}','state':state,'checks':checks,'label':('Draft PR' if tid=='gh-theme' else state.title()+' PR'),'svg':self.icons.get('pr-'+state)}]
    original_admit = service.native.admit
    async def admit(thread_id,text,message_id,source):
        chats[thread_id]['title'] = text.split('.')[0]
        await original_admit(thread_id,text,message_id,source)
    service.native.admit = admit
    service.Projects.resolve = project
    env['PullRequests'].read = prs
    env['MODE']['demo_boards'] = {'daily':'default','github':github_id}
    assert len(store.cards()) == 14 and len(github.cards()) == 10
