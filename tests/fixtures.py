import json
import tempfile
import time
import unittest
from contextlib import closing
from http.client import HTTPConnection
from itertools import count
from pathlib import Path
from urllib.parse import urlencode

from floor.http import running_server


SAMPLE = Path(__file__).resolve().parents[1] / 'samples' / 'riverside.json'


def manuscript(nested=False):
    result = json.loads(SAMPLE.read_text(encoding='utf-8'))
    if nested:
        result['talks']['H'].extend([
            {'point': 'N', 'id': 3, 'call': {'id': 'N', 'talk': 'J', 'return_to': 'h-tail',
                                           'role': 'lead', 'return_text': '回到导赏'}},
            {'point': 'h-tail', 'id': 2, 'role': 'lead', 'text': '外层续读'},
        ])
        result['talks']['J'] = [{'point': 'j', 'id': 1, 'role': 'lead', 'text': '内层导赏'}]
    return result


def body(data, scene):
    return next(item['segments'] for item in data['scenes'] if item['id'] == scene)


def amend(version='V2', nested=False, remove_ra=False, remove_parent_point=False):
    data = manuscript(nested)
    data['version'] = version
    bank = body(data, 'bank')
    bank[:] = [item for item in bank if item['point'] != 'A']
    if remove_ra:
        bank[:] = [item for item in bank if item['point'] != 'RA']
    else:
        next(item for item in bank if item['point'] == 'RA')['text'] = '请看旧照片'
    body(data, 'bridge')[0]['call']['return_text'] = '回到桥下'
    if remove_parent_point:
        data['talks']['H'][1]['call']['return_to'] = None
        data['talks']['H'].pop()
    return data


def direct():
    data = manuscript()
    for scene in data['scenes']:
        scene['segments'] = [segment for segment in scene['segments'] if 'call' not in segment]
    data['talks'] = {}
    return data


def finish_data(invocation, request='a-out', session='evening', role='lead'):
    return {'session': session, 'request': request, 'role': role, 'action': 'finish', 'invocation': invocation}


def http(port, path, data=None):
    with closing(HTTPConnection('127.0.0.1', port, timeout=5)) as client:
        if data is None:
            client.request('GET', path)
        else:
            client.request('POST', path, json.dumps(data, ensure_ascii=False).encode('utf-8'),
                           {'Content-Type': 'application/json'})
        response = client.getresponse()
        return response.status, json.load(response)


class HttpCase(unittest.TestCase):
    session = 'evening'

    def setUp(self):
        self.work = tempfile.TemporaryDirectory(prefix='reading-test-')
        self.addCleanup(self.work.cleanup)
        self.database = Path(self.work.name) / 'reading.sqlite3'
        self.sequence = count(1)
        self.server = None
        self.start()
        self.addCleanup(self.stop)

    def start(self):
        manager = running_server(self.database)
        self.port = manager.__enter__()
        self.server = manager

    def stop(self):
        if self.server is not None:
            server, self.server = self.server, None
            server.__exit__(None, None, None)

    def restart(self):
        self.stop()
        self.start()

    def call(self, path, data=None, status=200):
        received, value = http(self.port, path, data)
        self.assertEqual(received, status, (path, value))
        return value

    def get(self, path, status=200, **params):
        return self.call(path + '?' + urlencode(params), status=status)

    def submit(self, data, status=200):
        return self.call('/proof', data, status)

    def sign(self, version, status=200, **options):
        return self.call('/publish', {'score': 'river', 'version': version, **options}, status)

    def prepare(self, data=None):
        data = manuscript() if data is None else data
        self.assertTrue(self.submit(data)['passed'])
        issued = self.sign(data['version'])
        self.call('/open', {'score': 'river', 'version': data['version'], 'session': self.session})
        return issued

    def operate(self, path, role, status=200, request=None, **params):
        request = f'op-{next(self.sequence)}' if request is None else request
        return self.call(path, {'session': self.session, 'request': request, 'role': role, **params}, status)

    def advance(self, role='lead', **options):
        return self.operate('/next', role, **options)

    def enter(self, call='A', role='lead', **options):
        return self.operate('/invoke', role, action='enter', call=call, **options)

    def finish(self, invocation, role='lead', **options):
        return self.operate('/invoke', role, action='finish', invocation=invocation, **options)

    def close(self, status=200, request='close'):
        return self.call('/close', {'session': self.session, 'request': request}, status)

    def begin_a(self):
        self.assertEqual(self.advance()['text'], '沿河开场')
        return self.enter()['invocation']

    def finish_after_a(self):
        self.assertEqual(self.advance('relay')['kind'], 'pause')
        b = self.enter('B', 'relay')['invocation']
        self.assertEqual(self.advance()['text'], '河桥导赏')
        returned = self.finish(b, 'relay')
        self.assertEqual(self.advance('relay')['text'], '桥下收束')
        self.assertEqual(self.advance('relay')['kind'], 'finished')
        return returned

    def discard_reply(self, path, data):
        with closing(HTTPConnection('127.0.0.1', self.port, timeout=5)) as client:
            client.request('POST', path, json.dumps(data).encode('utf-8'),
                           {'Content-Type': 'application/json'})
            query = urlencode({'session': data['session'], 'request': data['request']})
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                status, committed = http(self.port, '/receipt?' + query)
                if status == 200:
                    return committed
                self.assertEqual(status, 404, committed)
                self.assertEqual(committed['error']['code'], 'receipt_not_spoken')
                time.sleep(0.01)
        self.fail('The independent receipt lookup did not observe a committed broadcast')
