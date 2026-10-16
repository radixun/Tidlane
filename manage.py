"""Select a chat or read the local board from the command line."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "plugin/webkanban"))
from kanban.service import Service


async def main():
    parser = argparse.ArgumentParser(description="Manage the local Tidlane board.")
    commands = parser.add_subparsers(dest="command", required=True)
    select = commands.add_parser("select", help="Select one local chat.")
    select.add_argument("thread_id")
    commands.add_parser("inspect", help="Read the selected card.")
    commands.add_parser("summarize", help="Create a summary with the saved model.")
    args = parser.parse_args()
    service = Service(auto_summary=False)
    try:
        if args.command == "select":
            result = await service.select(args.thread_id, schedule=False)
        elif args.command == "summarize":
            request = await service.summarize()
            if service.task:
                await service.task
            result = await service.board(schedule=False)
            target = next((card for card in result['cards'] if card['thread_id'] == request['thread_id']), None)
            if target is None:
                raise RuntimeError('The selected card is no longer available.')
            error = target['generation']['error'] or target.get('error')
            if error:
                raise RuntimeError(error)
        else:
            result = await service.board(schedule=False)
    finally:
        await service.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
