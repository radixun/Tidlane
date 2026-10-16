"""Read attached PRs and their check state. Never change a PR."""

import asyncio
import json
import re
import shutil
import time


class PullRequests:
    cache = {}

    def __init__(self, icons):
        self.icons = icons
        self.jobs = {}
        self.slots = asyncio.Semaphore(3)

    async def read(self, thread_id, rpc):
        try:
            page = await rpc.call('thread/attachment/list', {'threadId':thread_id}, timeout=5)
        except Exception:
            return []
        result = []
        for item in page.get('data', []):
            if item.get('attachmentType') != 'pull_request':
                continue
            url = (item.get('payload') or {}).get('url', '')
            if not re.fullmatch(r'https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/pull/[0-9]+', url):
                continue
            cached = self.cache.get(url)
            if (not cached or time.monotonic() - cached[0] >= 60) and (url not in self.jobs or self.jobs[url].done()):
                self.jobs[url] = asyncio.create_task(self.refresh(url))
            status = cached[1] if cached else {'state':'unknown', 'checks':'unknown', 'label':'Pull request: checking status'}
            result.append({'url':url, **status, 'svg':self.icons.get('pr-' + (status['state'] if status['state'] in ('open','closed','merged') else 'open'))})
        return result

    async def refresh(self, url):
        async with self.slots:
            await self.status(url)

    async def close(self):
        tasks = [task for task in self.jobs.values() if not task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.jobs.clear()

    async def status(self, url):
        cached = self.cache.get(url)
        if cached and time.monotonic() - cached[0] < 60:
            return cached[1]
        status = {'state':'unknown', 'checks':'unknown', 'label':'Pull request: status unavailable'}
        command = shutil.which('gh')
        if command:
            process = None
            try:
                process = await asyncio.create_subprocess_exec(command, 'pr', 'view', url, '--json', 'state,isDraft,statusCheckRollup', stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
                output, _ = await asyncio.wait_for(process.communicate(), 8)
                if process.returncode == 0:
                    status = self.normalize(json.loads(output))
            except (OSError, ValueError, TimeoutError):
                pass
            finally:
                if process and process.returncode is None:
                    process.kill()
                    await process.wait()
        self.cache[url] = time.monotonic(), status
        return status

    @staticmethod
    def normalize(data):
        state = str(data.get('state','unknown')).lower()
        checks = data.get('statusCheckRollup') or []
        values = [str(item.get('conclusion') or item.get('state') or item.get('status') or '').upper() for item in checks]
        failure = {'FAILURE','ERROR','CANCELLED','TIMED_OUT','ACTION_REQUIRED','STARTUP_FAILURE'}
        success = {'SUCCESS','NEUTRAL','SKIPPED'}
        check = 'failure' if any(value in failure for value in values) else 'pending' if any(value not in success for value in values) else 'success' if values else 'unknown'
        label = ('Draft PR' if data.get('isDraft') and state == 'open' else f'{state.title()} PR') + (f': checks {check}' if state == 'open' else '')
        return {'state':state, 'checks':check, 'label':label}
