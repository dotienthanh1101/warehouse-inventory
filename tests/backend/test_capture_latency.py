"""Queue notifications stay local to a task, with an authenticated DB reread."""
import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch
from fastapi import HTTPException

from backend.app.tasks.image_task_api import read_task
from backend.app.tasks.image_tasks import ImageTasks


class NotificationTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.tasks = ImageTasks(None)
        self.task_id = 'c'*32
        self.user = {'user_id':'user','warehouse_id':'warehouse'}
        self.request = SimpleNamespace(headers={'prefer':'wait=2'}, state=SimpleNamespace(identity=self.user),
            app=SimpleNamespace(state=SimpleNamespace(image_tasks=self.tasks)))
        self.row = dict(kind='capture',state='running',task_id=self.task_id)
        self.done = asyncio.Event()
        self.tasks.running_done[self.task_id] = self.done
        self.tasks.public = lambda row: dict(state=row['state'])
        self.completed = dict(self.row,state='completed',result=dict(review_id='a'*32,private='private'))

    async def test_completion_returns_only_draft_id(self):
        self.tasks.get = Mock(side_effect=[self.row,self.completed])
        read = asyncio.create_task(read_task(self.task_id,self.request))
        await asyncio.sleep(.05)
        self.assertFalse(read.done())
        self.done.set()
        result = await asyncio.wait_for(read,1)
        self.assertEqual(result,dict(state='completed',review_id='a'*32))
        self.assertEqual(self.tasks.get.call_count,2)
        for call in self.tasks.get.call_args_list:
            self.assertEqual(call.args,(self.user,self.task_id))

    async def test_completion_racing_first_read(self):
        self.tasks.running_done.clear()
        self.tasks.get = Mock(side_effect=[self.row,self.completed])
        result = await read_task(self.task_id,self.request)
        self.assertEqual(result['state'],'completed')

    async def test_default_status_request_does_not_wait(self):
        self.request.headers = {}
        self.tasks.get = Mock(return_value=self.row)
        self.assertEqual(await read_task(self.task_id,self.request),dict(state='running'))
        self.tasks.get.assert_called_once()

    async def test_no_wait_before_access_check(self):
        self.tasks.get = Mock(side_effect=HTTPException(404))
        with self.assertRaises(HTTPException):
            await read_task(self.task_id,self.request)

    async def test_wait_timeout_returns_current_state(self):
        self.tasks.get = Mock(return_value=self.row)
        with patch.object(self.done,'wait',side_effect=TimeoutError):
            self.assertEqual(await read_task(self.task_id,self.request),dict(state='running'))
        self.assertEqual(self.tasks.get.call_count,2)

    async def test_submit_during_claim_wakes_idle_worker(self):
        tasks = self.tasks
        loop = asyncio.get_running_loop()
        def claim():
            if tasks.claim.call_count == 1:
                loop.call_soon_threadsafe(tasks.wake.set)
            else:
                tasks.stopping = True
                loop.call_soon_threadsafe(tasks.wake.set)
        tasks.claim = Mock(side_effect=claim)
        await asyncio.wait_for(tasks._loop(),.4)
        self.assertEqual(tasks.claim.call_count,2)
