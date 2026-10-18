"""Real HTTP catalog/confirmation paths over fake physical adapters."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_bench_server import ServerBase
from test_bench_loader import Fixture


class CatalogHTTP(Fixture, ServerBase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.setup()
        self.bench.loader.catalog = self.catalog
        self.calls = []
        async def program(board, data, output, pids):
            self.calls.append((board.id, data))
        self.bench.loader.programmer = program
        self.headers = await self.cookie()
        await self.bench.ownership.attach('de2-115')
        self.base = '/api/boards/de2-115'

    async def post(self, suffix, body):
        response = await self.client.post(self.base + suffix, json=body, headers=self.headers)
        return response.status, await response.json()

    async def test_confirm_execute_and_progress(self):
        response = await self.client.get(self.base + '/catalog', headers=self.headers)
        catalog = await response.json()
        image = catalog['images'][0]
        self.assertTrue(image['eligible'])
        ws = await self.client.ws_connect('/ws/boards/de2-115', headers=self.headers)
        initial = await self.until(ws, 'board')
        self.assertIn('loader', initial)
        code, confirmation = await self.post('/confirm', dict(action='program', image=image['id']))
        self.assertEqual(code, 200)
        self.assertIn(image['id'], confirmation['subject'])
        code, result = await self.post('/program', dict(image=image['id'], token=confirmation['token']))
        self.assertEqual(code, 200)
        self.assertEqual(result['loader']['image'], image['id'])
        self.assertEqual(result['loader']['progress']['phase'], 'complete')
        for _ in range(10):
            started = await self.until(ws, 'board')
            if started['loader']['busy'] == 'program':
                break
        self.assertEqual(started['loader']['busy'], 'program')
        self.assertEqual(self.calls, [('de2-115', self.image)])
        code, error = await self.post('/program', dict(image=image['id'], token=confirmation['token']))
        self.assertEqual(code, 403)
        self.assertEqual(error['category'], 'confirmation')
        await ws.close()

    async def test_changed_content_and_bad_request_do_not_program(self):
        image = self.catalog.images('de2-115')[0]
        code, confirmation = await self.post('/confirm', dict(action='program', image=image.id))
        self.assertEqual(code, 200)
        self.receipt['commit'] = 'b' * 40
        self.write_receipt()
        code, error = await self.post('/program', dict(image=image.id, token=confirmation['token']))
        self.assertEqual(code, 404)
        self.assertEqual(error['category'], 'not-found')
        new_id = self.catalog.images('de2-115')[0].id
        code, _ = await self.post('/program', dict(image=new_id, token=confirmation['token']))
        self.assertEqual(code, 403)
        code, _ = await self.post('/confirm', dict(action='load', program='missing'))
        self.assertEqual(code, 404)
        code, _ = await self.post('/program', [])
        self.assertEqual(code, 400)
        self.assertEqual(self.calls, [])

    async def test_publication_busy_is_structured_and_never_programs(self):
        from unittest.mock import patch
        from ownership import Refused
        with patch.object(self.catalog, 'images', side_effect=Refused('busy', 'publication in progress; refresh')):
            response = await self.client.get(self.base + '/catalog', headers=self.headers)
            self.assertEqual(response.status, 409)
            self.assertEqual((await response.json())['category'], 'busy')
        self.assertEqual(self.calls, [])
