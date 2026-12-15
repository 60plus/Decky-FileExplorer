import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch
from urllib.parse import unquote

import test_queue as queue_fixtures
from fileexplorer.jobs import Jobs, atomic_json
from fileexplorer.service import Cancelled
from fileexplorer import worker


class RestartQueueTests(unittest.TestCase):
    tearDown = queue_fixtures.QueueTests.tearDown
    submit = queue_fixtures.QueueTests.submit
    finish = queue_fixtures.QueueTests.finish

    def setUp(self):
        queue_fixtures.QueueTests.setUp(self)
        self.service.session_connections['test'] = dict(host='nas', share='data')

    def interrupted(self, action='move', destination=None):
        job = self.jobs.start_operation(action, self.files[:1], destination or str(self.destination))
        job.update(status='cancelled')
        atomic_json(self.jobs._folder(job['id']) / 'state.json', job)
        return job

    def restart(self, job):
        # The original worker has acknowledged Cancel and stopped in this fixture.
        with patch.object(self.jobs, 'resolve_conflict', return_value=True):
            return self.jobs.restart_conflict(job['id'], 'conflict')

    def plan(self, job):
        return json.loads((self.jobs._folder(job['id']) / 'plan.json').read_text())

    def request(self, job):
        return json.loads((self.jobs._folder(job['id']) / 'request.json').read_text())

    def run_worker(self, job):
        with patch('fileexplorer.worker.signal.signal'):
            worker.run(self.jobs._folder(job['id']))
        return self.jobs.state(job['id'])

    def test_move_restart_waits_for_live_source_mutation_without_network_io(self):
        old = self.interrupted(destination='smb://test/target')
        with self.jobs._mutation('rename', self.files[:1]):
            with patch('fileexplorer.vfs.VFS.mkdir', side_effect=AssertionError('Network I/O in manager')):
                new = self.restart(old)
            self.assertEqual(new['status'], 'queued')
            self.assertIn('file or folder change', new['phase'])
        self.jobs.pump()
        self.assertEqual(self.jobs.state(new['id'])['status'], 'running')
        self.assertTrue(self.request(new)['create_destination'])
        self.assertTrue(unquote(self.plan(new)['destination']).startswith('smb://test/target/FileExplorer retry '))

    def test_recoverable_copy_restart_also_defers_smb_folder_creation(self):
        old = self.interrupted('copy', 'smb://test/target')
        with self.jobs._mutation('rename', ['smb://test/target']):
            with patch('fileexplorer.vfs.VFS.mkdir', side_effect=AssertionError('Network I/O in manager')):
                new = self.restart(old)
            self.assertEqual(new['status'], 'queued')
        self.jobs.pump()
        self.assertEqual(self.jobs.state(new['id'])['status'], 'running')
        self.assertTrue(self.plan(new)['create_destination'])

    def test_restarted_move_can_run_beside_unrelated_copy(self):
        old = self.interrupted()
        other = self.submit(self.files[1:2])[0]
        new = self.restart(old)
        self.assertEqual(new['status'], 'running')
        self.assertEqual(self.jobs.state(other['id'])['status'], 'running')
        self.assertFalse(Path(self.plan(new)['destination']).exists())

    def test_restart_respects_global_five_worker_limit(self):
        active = self.submit(self.files[1:5], limit=5)
        old = self.interrupted()
        active += self.submit(self.files[5:6], 'parallel')
        new = self.restart(old)
        self.assertEqual(new['status'], 'queued')
        self.finish(active[0])
        self.jobs.pump()
        self.assertEqual(self.jobs.state(new['id'])['status'], 'running')

    def test_slow_smb_destination_creation_does_not_block_other_manager(self):
        old = self.interrupted(destination='smb://test/target')
        new = self.restart(old)
        folder = self.jobs._folder(new['id'])
        entered, release = Event(), Event()
        other = Jobs(self.service)

        def slow_mkdir(location):
            entered.set()
            if not release.wait(5): raise TimeoutError('Test mkdir was not released')

        with patch('fileexplorer.vfs.VFS.mkdir', side_effect=slow_mkdir), ThreadPoolExecutor(2) as pool:
            operation = pool.submit(worker.prepare_destination, folder, self.service, self.request(new), new)
            try:
                self.assertTrue(entered.wait(2))
                self.assertEqual(pool.submit(other.list_jobs).result(timeout=1)[0]['id'], new['id'])
                free = pool.submit(other.submit_copy, self.files[1:2], str(self.destination), 'parallel').result(timeout=1)[0]
                self.assertEqual(free['status'], 'running')
                with self.assertRaisesRegex(ValueError, 'running or queued'):
                    other.rename('smb://test/target', 'renamed')
            finally:
                release.set()
            operation.result(timeout=2)
        self.assertFalse(self.plan(new)['create_destination'])

    def test_restart_worker_preserves_old_target_and_copies_into_fresh_folder(self):
        (self.destination / 'file-0.txt').write_text('old target')
        for action in ('copy', 'move'):
            with self.subTest(action=action):
                old = self.interrupted(action)
                new = self.restart(old)
                done = self.run_worker(new)
                self.assertEqual(done['status'], 'done', done)
                self.assertEqual(Path(done['outputs'][0]).read_text(), '0')
                self.assertEqual((self.destination / 'file-0.txt').read_text(), 'old target')
                self.assertEqual(Path(self.files[0]).exists(), action == 'copy')
                self.assertFalse(self.plan(new)['create_destination'])

    def test_failed_creation_keeps_source_and_resume_retries_creation(self):
        old = self.interrupted('copy')
        new = self.restart(old)
        with patch('fileexplorer.vfs.VFS.mkdir', side_effect=PermissionError('Share is read-only')):
            failed = self.run_worker(new)
        self.assertEqual(failed['status'], 'error')
        self.assertIn('Permission denied', failed['error'])
        self.assertTrue(self.plan(new)['create_destination'])
        self.assertTrue(Path(self.files[0]).exists())
        resumed = self.jobs.retry(new['id'], 'resume')
        self.assertEqual(self.plan(resumed)['destination'], self.plan(new)['destination'])
        self.assertEqual(self.run_worker(resumed)['status'], 'done')

    def test_restart_after_failed_creation_uses_existing_parent(self):
        old = self.interrupted('copy')
        new = self.restart(old)
        with patch('fileexplorer.vfs.VFS.mkdir', side_effect=TimeoutError('Disconnected')):
            self.run_worker(new)
        again = self.jobs.retry(new['id'], 'restart')
        destination = Path(self.plan(again)['destination'])
        self.assertEqual(destination.parent, self.destination)
        self.assertNotEqual(str(destination), self.plan(new)['destination'])
        self.assertEqual(self.run_worker(again)['status'], 'done')

    def test_existing_restart_destination_is_not_reused_or_overwritten(self):
        new = self.restart(self.interrupted('copy'))
        destination = Path(self.plan(new)['destination'])
        destination.mkdir()
        original = destination / 'file-0.txt'
        original.write_text('foreign data')
        failed = self.run_worker(new)
        self.assertEqual(failed['status'], 'error')
        self.assertEqual(original.read_text(), 'foreign data')
        self.assertEqual(Path(self.files[0]).read_text(), '0')

    def test_cancel_before_creation_does_not_create_a_folder(self):
        new = self.restart(self.interrupted('copy'))
        self.jobs.cancel(new['id'])
        cancelled = self.run_worker(new)
        self.assertEqual(cancelled['status'], 'cancelled')
        self.assertFalse(Path(self.plan(new)['destination']).exists())
        self.assertEqual(Path(self.files[0]).read_text(), '0')

    def test_cancel_during_creation_keeps_empty_folder_and_all_sources(self):
        new = self.restart(self.interrupted('copy'))
        folder = self.jobs._folder(new['id'])
        def create_and_cancel(location):
            Path(location).mkdir()
            self.jobs.cancel(new['id'])
        with patch('fileexplorer.vfs.VFS.mkdir', side_effect=create_and_cancel):
            with self.assertRaises(Cancelled):
                worker.prepare_destination(folder, self.service, self.request(new), new)
        self.assertEqual(list(Path(self.plan(new)['destination']).iterdir()), [])
        self.assertFalse(self.plan(new)['create_destination'])
        self.assertTrue(Path(self.files[0]).exists())
