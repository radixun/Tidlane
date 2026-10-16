"""Run the local Tidlane MCP App."""

import asyncio
import hashlib
import json
from pathlib import Path

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.server.lowlevel.helper_types import ReadResourceContents

from kanban.service import Service
from kanban.native import caller as native_caller

PLUGIN_ROOT = Path(__file__).parent
UI_HTML = (PLUGIN_ROOT / "ui/index.html").read_text()
LEGACY_URI = "ui://webkanban/board"
URI = f"{LEGACY_URI}/{hashlib.sha256(UI_HTML.encode()).hexdigest()}.html"
server = Server("webkanban", version=json.loads((PLUGIN_ROOT / "plugin.json").read_text())["version"])
root_service = Service()
services = {"default": root_service}


def board_service(board_id=None):
    board_id = board_id or root_service.store.get("active_board_id", "default")
    if board_id not in services:
        from kanban.store import Store
        services[board_id] = Service(Store(root_service.store.path, board_id))
    return services[board_id]
OBJECT = {"type": "object", "additionalProperties": False}
READ = types.ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
WRITE = types.ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
APP = {"ui": {"resourceUri": URI, "visibility": ["app", "model"]}, "openai/ui": {"entrypoints": [{"type": "global", "header": {"enabled": False}}, {"type": "thread"}]}}
HIDDEN = {"ui": {"visibility": ["app"]}}
ATTACHMENTS = {'type':'array','maxItems':8,'items':{'type':'object','properties':{'name':{'type':'string'},'data':{'type':'string'},'type':{'type':'string'}},'required':['name','data','type'],'additionalProperties':False}}
APPEARANCE = {'type':['object','null'],'additionalProperties':False,'properties':{
    'type':{'enum':['icon','emoji','git']},'value':{'type':'string','maxLength':32},
    'color':{'type':['string','null']}},'required':['type','value']}


@server.list_tools()
async def list_tools():
    result = [
        types.Tool(name="open_board", title="Tidlane", description="Open the local board. Summaries update automatically and use the Codex account allowance.", inputSchema=OBJECT, outputSchema={"type": "object"}, annotations=WRITE, _meta=APP),
        types.Tool(name="read_board", title="Read Board", description="Read selected cards and update their summaries when needed.", inputSchema=OBJECT, outputSchema={"type": "object"}, annotations=WRITE, _meta=HIDDEN),
        types.Tool(name="read_run_status", title="Read Run Status", description="Read local run events and update card destinations without summary or PR requests.", inputSchema=OBJECT, outputSchema={"type":"object"}, annotations=WRITE, _meta=HIDDEN),
        types.Tool(name="refresh_all", title="Refresh Cards", description="Read all open cards and generate new summaries with the selected Codex model and speed. Exclude Closed cards. This uses the Codex account allowance.", inputSchema=OBJECT, outputSchema={"type":"object"}, annotations=WRITE, _meta=HIDDEN),
        types.Tool(name="list_chats", title="List Chats", description="List current local Codex chats with project names. Do not add cards.", inputSchema=OBJECT, outputSchema={"type":"object"}, annotations=READ, _meta=HIDDEN),
        types.Tool(name="list_projects", title="List Projects", description="List local Codex projects with available folders.", inputSchema=OBJECT, outputSchema={"type":"object"}, annotations=READ, _meta=HIDDEN),
        types.Tool(name="prepare_chat", title="Prepare Chat", description="Check that the board server released the chat before opening it in Codex. Do not resume or interrupt work.", inputSchema={**OBJECT,'properties':{'thread_id':{'type':'string'}},'required':['thread_id']}, outputSchema={'type':'object'}, annotations=READ, _meta=HIDDEN),
        types.Tool(name="list_column_icons", title="List Column Icons", description="List native Codex icons and Git states.", inputSchema=OBJECT, outputSchema={"type":"object"}, annotations=READ, _meta=HIDDEN),
        types.Tool(name="select_chat", title="Select Chat", description="Select one local chat by its ID. Use only the chat that the user selects.", inputSchema={**OBJECT, "properties": {"thread_id": {"type": "string"}}, "required": ["thread_id"]}, outputSchema={"type": "object"}, annotations=WRITE, _meta=HIDDEN),
        types.Tool(name="list_models", title="List Models", description="List available Codex models and reasoning effort values.", inputSchema=OBJECT, outputSchema={"type": "object"}, annotations=READ, _meta=HIDDEN),
        types.Tool(name="settings.read", title="Read Settings", description="Read the summary model settings.", inputSchema=OBJECT, outputSchema={"type": "object", "properties": {"schema": {"type": "object"}, "values": {"type": "object"}, "layout": {"type": "array", "items": {"type": "object"}}}, "required": ["schema", "values"]}, annotations=READ, _meta=HIDDEN),
        types.Tool(name="settings.update", title="Update Settings", description="Set the summary model, reasoning effort, Fast mode, draft card column, and automatic card movement.", inputSchema={**OBJECT, "properties": {"set": {"type": "object", "properties": {"draft_model": {"type": "string"}, "draft_effort": {"type": "string"}, "model": {"type": "string"}, "effort": {"type": "string"}, "auto_move":{"type":"boolean"}, "idea_column_id":{"type":["string","null"]}, "running_column_id":{"type":["string","null"]}, "completed_column_id":{"type":["string","null"]}, "fast":{"type":"boolean"}, "language":{"type":"string","enum":["en","ru","de","fr","es","it","pt","zh","ja"]}}, "additionalProperties": False, "minProperties": 1}}, "required": ["set"]}, outputSchema={"type": "object"}, annotations=WRITE, _meta=HIDDEN),
        types.Tool(name="summarize_chat", title="Summarize Chat", description="Start an isolated ephemeral Codex run to summarize the selected chat. This uses the user's Codex account allowance.", inputSchema=OBJECT, outputSchema={"type": "object"}, annotations=WRITE, _meta=HIDDEN),
    ] + [types.Tool(name=name, title=title, description=description,
            inputSchema={**OBJECT,'properties':properties,'required':[key for key in properties if key not in ('before_id','destination_id','appearance','model','effort','fast','attachments','idea','ideas') and not (name == 'update_card_settings' and key == 'title') and not (name == 'create_idea' and key in ('text','project_id','creation_id'))]},
            outputSchema={'type':'object'}, annotations=WRITE, _meta=HIDDEN)
         for name,title,description,properties in [
            ('create_board','Create Board','Create an empty board with a name and icon.', {'title':{'type':'string','minLength':1,'maxLength':60},'appearance':APPEARANCE}),
            ('update_board','Update Board','Set the board name and icon.', {'title':{'type':'string','minLength':1,'maxLength':60},'appearance':APPEARANCE}),
            ('select_board','Select Board','Open the board selected by the user.', {'board_id':{'type':'string','minLength':1}}),
            ('set_auto_add','Add New Chats','Set automatic additions for this board. Add only new local chats after the setting is saved. Do not start work.', {'mode':{'enum':['off','project','all']},'project_id':{'type':['string','null']}}),
            ('add_chats','Add Chats','Add only the local chats selected by the user.', {'thread_ids':{'type':'array','items':{'type':'string'},'uniqueItems':True}}),
            ('add_all_chats','Add All Chats','Add all current local chats when the user requests this action.', {}),
            ('add_active_chats','Add Active Runs','Add local chats with active runs to the In Progress column. Move existing active cards to that column. Do not start source work.', {}),
            ('smart_add_chats','Add Recent Chats','Add current local chats with a run started in the last 24 hours when the user requests this action.', {}),
            ('add_chat','Add Chat','Add only a local chat selected by the user.', {'thread_id':{'type':'string'}}),
            ('create_idea','Create Card','Add a draft card in the selected draft card column. Save its text and optional project. Do not start work.', {'column_id':{'type':'string'},'text':{'type':'string','maxLength':32000},'project_id':{'type':['string','null']},'attachments':ATTACHMENTS,'creation_id':{'type':'string','minLength':1,'maxLength':120}}),
            ('update_idea','Save Card','Save card text and its selected project. Do not start work.', {'thread_id':{'type':'string'},'text':{'type':'string','maxLength':32000},'project_id':{'type':['string','null']},'revision':{'type':'integer','minimum':0},'attachments':ATTACHMENTS}),
            ('check_idea','Check Card Start','Check an unconfirmed card start. Do not send the text again.', {'thread_id':{'type':'string'}}),
            ('check_chat_message','Check Send','Check one message. Do not send it again.', {'thread_id':{'type':'string'},'submission_id':{'type':'string','minLength':1,'maxLength':120}}),
            ('acknowledge_chat_message','Acknowledge Send','Record that the interface received the message result.', {'thread_id':{'type':'string'},'submission_id':{'type':'string','minLength':1,'maxLength':120}}),
            ('clear_column','Remove All Cards','Remove all cards from one column. Keep source chats and history.', {'column_id':{'type':'string'}}),
            ('remove_cards','Remove Cards','Remove selected cards from this board. Keep source chats and history.', {'thread_ids':{'type':'array','items':{'type':'string'},'uniqueItems':True,'minItems':1}}),
            ('remove_chat','Remove Card','Remove a card from the board. Keep the source chat.', {'thread_id':{'type':'string'}}),
            ('create_column','Create Column','Add a custom column.', {'title':{'type':'string','minLength':1,'maxLength':60},'appearance':APPEARANCE}),
            ('rename_column','Rename Column','Set the name of a column. Keep its status role.', {'column_id':{'type':'string'},'title':{'type':'string','minLength':1,'maxLength':60}}),
            ('update_column','Update Column','Set the column name and icon. Keep its status role.', {'column_id':{'type':'string'},'title':{'type':'string','minLength':1,'maxLength':60},'appearance':APPEARANCE}),
            ('delete_column','Remove Column','Remove a column and move its cards to the selected column. Disable its automatic status destination.', {'column_id':{'type':'string'},'destination_id':{'type':'string'}}),
            ('set_column_hidden','Hide Column','Hide or show a column. Keep its cards.', {'column_id':{'type':'string'},'hidden':{'type':'boolean'}}),
            ('move_card','Move Card','Move a card. A draft card moved to In Progress starts a new chat in its selected project.', {'thread_id':{'type':'string'},'column_id':{'type':'string'},'before_id':{'type':['string','null']},'idea':{'type':'object','properties':{'text':{'type':'string','maxLength':32000},'project_id':{'type':['string','null']},'revision':{'type':'integer','minimum':0},'attachments':ATTACHMENTS},'required':['text','project_id','revision'],'additionalProperties':False}}),
            ('move_cards','Move Cards','Move selected cards together. Draft cards moved to In Progress start through the native app.', {'thread_ids':{'type':'array','items':{'type':'string'},'uniqueItems':True,'minItems':1},'column_id':{'type':'string'},'before_id':{'type':['string','null']},'ideas':{'type':'object','additionalProperties':{'type':'object','properties':{'text':{'type':'string','maxLength':32000},'project_id':{'type':['string','null']},'revision':{'type':'integer','minimum':0},'attachments':ATTACHMENTS},'required':['text','project_id','revision'],'additionalProperties':False}}}),
            ('sort_cards','Sort Cards','Sort cards in each column by the last run start or put active runs first.', {'direction':{'enum':['newest_first','newest_last','active_first']}}),
            ('set_compact_mode','Set Compact Mode','Show compact cards or full cards.', {'enabled':{'type':'boolean'}}),
            ('refresh_card','Refresh Card','Generate a fresh summary for one selected card. This uses the Codex account allowance.', {'thread_id':{'type':'string','minLength':1}}),
            ('acknowledge_card','Acknowledge Card','Record the run that the user opened.', {'thread_id':{'type':'string'},'turn_id':{'type':'string','maxLength':120}}),
            ('prepare_chat_message','Prepare Message','Save a message ID before Send. Do not start source work.', {'thread_id':{'type':'string'},'submission_id':{'type':'string','minLength':1,'maxLength':120},'text':{'type':'string','maxLength':32000},'attachments':ATTACHMENTS,'model':{'type':'string'},'effort':{'type':'string'},'fast':{'type':'boolean'}}),
            ('send_chat_message','Send Chat Message','Add work to the selected source chat queue after the user selects Send. Use the selected model settings. Keep its permissions. This uses the Codex account allowance.', {'thread_id':{'type':'string'},'submission_id':{'type':'string','minLength':1,'maxLength':120},'text':{'type':'string','maxLength':32000},'attachments':ATTACHMENTS,'model':{'type':'string'},'effort':{'type':'string'},'fast':{'type':'boolean'}}),
            ('update_card_settings','Save Card Settings','Save the card column, color, and icon. Rename its source chat when a title is supplied.', {'thread_id':{'type':'string'},'column_id':{'type':'string'},'color':{'type':'integer','minimum':0,'maximum':19},'appearance':APPEARANCE,'title':{'type':'string','minLength':1,'maxLength':200}}),
            ('set_card_icon','Set Card Icon','Set an icon for this card. Keep the source chat unchanged.', {'thread_id':{'type':'string'},'appearance':APPEARANCE}),
            ('set_card_color','Set Card Color','Set one of the 20 light card colors.', {'thread_id':{'type':'string'},'color':{'type':'integer','minimum':0,'maximum':19}}),
            ('set_cards_color','Set Selected Card Color','Set the same color for selected cards on this board.', {'thread_ids':{'type':'array','items':{'type':'string'},'uniqueItems':True,'minItems':1},'color':{'type':'integer','minimum':0,'maximum':19}}),
            ('set_column_lock','Set Column Lock','Lock or unlock column movement.', {'locked':{'type':'boolean'}}),
            ('reorder_columns','Reorder Columns','Set the complete order of all columns. The order must be unlocked.', {'column_ids':{'type':'array','items':{'type':'string'},'uniqueItems':True}}),
         ]]
    next(tool for tool in result if tool.name == 'settings.update').inputSchema['properties']['auto_add'] = {**OBJECT, 'properties':{'mode':{'enum':['off','project','all']},'project_id':{'type':['string','null']}},'required':['mode','project_id']}
    for tool in result:
        tool.inputSchema.setdefault('properties', {}).setdefault('board_id', {'type':'string','minLength':1})
    return result


@server.list_resources()
async def list_resources():
    return [types.Resource(uri=URI, name="Tidlane", mimeType="text/html;profile=mcp-app")]


@server.read_resource()
async def read_resource(uri):
    if str(uri) not in (URI, LEGACY_URI):
        raise ValueError("Unknown resource.")
    return [ReadResourceContents(mime_type="text/html;profile=mcp-app", content=UI_HTML,
        meta={"ui": {"csp": {"connectDomains": [], "resourceDomains": []}, "prefersBorder": False}, "openai/ui": {"availableDisplayModes": ["inline", "fullscreen"], "preferredDisplayMode": "fullscreen"}})]


@server.call_tool()
async def call_tool(name, arguments):
    try:
        meta = server.request_context.meta
        native_caller.set(meta.model_dump(by_alias=True) if meta else {})
    except LookupError:
        native_caller.set({})
    service = board_service(arguments.get('board_id'))
    if name == 'create_board':
        board_id = service.store.create_board(arguments['title'], arguments.get('appearance'))
        service = board_service(board_id)
        root_service.store.put('active_board_id', board_id)
        return await service.board()
    if name == 'select_board':
        root_service.store.put('active_board_id', service.store.board_id)
        return await service.board()
    if name == 'update_board':
        service.store.update_board(arguments['title'], arguments.get('appearance'))
        return await service.board()
    if name in ("open_board", "read_board"):
        return await service.board()
    if name == 'read_run_status':
        return service.run_statuses()
    if name == 'refresh_all':
        return await service.refresh_all()
    if name == 'refresh_card':
        return await service.refresh_card(arguments['thread_id'])
    if name == 'list_chats':
        return await service.list_chats()
    if name == 'list_projects':
        return await service.list_projects()
    if name == 'set_auto_add':
        return await service.set_auto_add(arguments['mode'],arguments.get('project_id'))
    if name == 'create_idea':
        idea_id = service.store.create_idea(arguments['column_id'],arguments.get('text',''),arguments.get('project_id'),arguments.get('attachments'),arguments.get('creation_id'))
        board = await service.board()
        board['created_idea_id'] = idea_id
        return board
    if name == 'update_idea':
        service.store.update_idea(arguments['thread_id'],arguments['text'],arguments['project_id'],arguments['revision'],arguments.get('attachments'))
        return await service.board()
    if name == 'check_idea':
        return await service.check_idea(arguments['thread_id'])
    if name == 'prepare_chat':
        return await service.prepare_chat(arguments['thread_id'])
    if name == 'move_cards':
        return await service.move_cards(arguments['thread_ids'],arguments['column_id'],arguments.get('before_id'),arguments.get('ideas'))
    if name == 'move_card':
        return await service.move_card(arguments['thread_id'],arguments['column_id'],arguments.get('before_id'),arguments.get('idea'))
    if name == 'list_column_icons':
        return service.column_icons()
    if name == 'acknowledge_card':
        if not any(card['thread_id'] == arguments['thread_id'] for card in service.store.cards()):
            raise ValueError('Select a card on this board.')
        service.store.put('attention_seen:' + arguments['thread_id'], arguments['turn_id'])
        return {'acknowledged':True}
    if name == 'prepare_chat_message':
        return service.prepare_message(arguments['thread_id'],arguments['text'],arguments.get('model'),arguments.get('effort'),arguments.get('fast'),arguments.get('attachments'),arguments['submission_id'])
    if name == 'send_chat_message':
        if not arguments.get('submission_id'):
            raise ValueError('Reload Tidlane before you send a message. A message ID is required.')
        if service.store.message(arguments['thread_id'],arguments['submission_id']) is None:
            raise ValueError('Prepare the message before you send it.')
        return await service.send_message(arguments['thread_id'],arguments['text'],arguments.get('model'),arguments.get('effort'),arguments.get('fast'),arguments.get('attachments'),arguments['submission_id'])
    if name == 'check_chat_message':
        return await service.check_message(arguments['thread_id'],arguments['submission_id'])
    if name == 'acknowledge_chat_message':
        service.store.acknowledge_message(arguments['thread_id'],arguments['submission_id'])
        return {'acknowledged':True}
    if name in ("select_chat", "add_chat"):
        return await service.select(arguments["thread_id"])
    if name == 'add_chats':
        return await service.add_chats(arguments['thread_ids'])
    if name == 'add_active_chats':
        return await service.add_active_chats()
    if name in ('add_all_chats','smart_add_chats'):
        return await service.add_chats(mode='all' if name == 'add_all_chats' else 'recent')
    if name == 'update_card_settings':
        return await service.update_card_settings(arguments['thread_id'], arguments['column_id'], arguments['color'], arguments.get('appearance'), arguments.get('title'))
    mutations = {
        'clear_column': lambda: service.store.clear_column(arguments['column_id']),
        'remove_cards': lambda: service.store.remove_many(arguments['thread_ids']),
        'remove_chat': lambda: service.store.remove(arguments['thread_id']),
        'create_column': lambda: service.store.create_column(arguments['title'],arguments.get('appearance')),
        'rename_column': lambda: service.store.rename_column(arguments['column_id'],arguments['title']),
        'update_column': lambda: service.store.update_column(arguments['column_id'],arguments['title'],**({'appearance':arguments['appearance']} if 'appearance' in arguments else {})),
        'delete_column': lambda: service.store.delete_column(arguments['column_id'],arguments.get('destination_id')),
        'set_column_hidden': lambda: service.store.set_column_hidden(arguments['column_id'],arguments['hidden']),
        'sort_cards': lambda: service.store.sort_cards(arguments['direction']),
        'set_compact_mode': lambda: service.store.set_compact_mode(arguments['enabled']),
        'set_card_icon': lambda: service.store.card_appearance(arguments['thread_id'],arguments.get('appearance')),
        'set_card_color': lambda: service.store.color(arguments['thread_id'],arguments['color']),
        'set_cards_color': lambda: service.store.color_many(arguments['thread_ids'],arguments['color']),
        'set_column_lock': lambda: service.store.set_column_lock(arguments['locked']),
        'reorder_columns': lambda: service.store.reorder_columns(arguments['column_ids']),
    }
    if name in mutations:
        mutations[name]()
        return await service.board()
    if name == "list_models":
        return {"models": await service.catalog()}
    if name == "summarize_chat":
        return await service.summarize()
    if name == "settings.read":
        models = await service.catalog()
        values = service.values()
        model = values['model']
        chosen = next((m for m in models if m["id"] == model), None)
        efforts = [r["reasoningEffort"] for r in chosen["supportedReasoningEfforts"]] if chosen else []
        return {"schema": {"type": "object", "properties": {
            "model": {"type": "string", "title": "Codex summary model", "enum": [m["id"] for m in models]},
            "effort": {"type": "string", "title": "Reasoning effort", "enum": efforts},
            "draft_model": {"type":"string", "title":"Draft Chat Model", "enum":["", *[m["id"] for m in models]]},
            "draft_effort": {"type":"string", "title":"Draft Chat Reasoning"},
            "auto_move": {"type":"boolean", "title":"Move cards with run state"},
            **{key:{"type":["string","null"],"title":title,"enum":[None,*[c['id'] for c in service.columns()]]} for key,title in [('idea_column_id','Create Draft Cards in'),('running_column_id','When Work Starts, Move to'),('completed_column_id','When Work Finishes, Move to')]},
            "language": {"type":"string", "title":"Summary Language", "enum":["en","ru","de","fr","es","it","pt","zh","ja"]}, "fast": {"type":"boolean", "title":"Fast mode"}}},
            "values": values,
            "layout": [{"kind": "group", "title": "Summary", "items": [{"kind": "property", "property": "model"}, {"kind": "property", "property": "effort"}, {"kind":"property","property":"auto_move"}, {"kind":"property","property":"idea_column_id"}, {"kind":"property","property":"running_column_id"}, {"kind":"property","property":"completed_column_id"}, {"kind":"property","property":"fast"}, {"kind":"property","property":"language"}]}]}
    if name == "settings.update":
        changed = arguments["set"]
        return {"values": await service.settings(changed.get("model"), changed.get("effort"), changed.get('auto_move'), changed.get('fast'), changed.get('language'), auto_add=arguments.get('auto_add'), **{key:changed[key] for key in ('draft_model','draft_effort','idea_column_id','running_column_id','completed_column_id') if key in changed}), 'auto_add':service.store.auto_add()}
    raise ValueError("Unknown tool.")


async def main():
    auto_add_task = asyncio.create_task(root_service.watch_auto_add())
    try:
        async with stdio_server() as (read, write):
            options = server.create_initialization_options(experimental_capabilities={"openai/settings": {"readTool": "settings.read", "updateTool": "settings.update"}})
            await server.run(read, write, options)
    finally:
        auto_add_task.cancel()
        await asyncio.gather(auto_add_task,return_exceptions=True)
        await asyncio.gather(*(service.close() for service in services.values()))


if __name__ == "__main__":
    asyncio.run(main())
