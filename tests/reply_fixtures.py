import json
import re
import select
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRIDGE_SAMPLE = ROOT / 'samples' / 'bridge_reply.json'


def http_json(port, path, body=None):
    with closing(HTTPConnection('127.0.0.1', port, timeout=5)) as client:
        if body is None:
            client.request('GET', path)
        else:
            client.request('POST', path, json.dumps(body, ensure_ascii=False).encode('utf-8'),
                           {'Content-Type': 'application/json'})
        response = client.getresponse()
        raw = response.read().decode('utf-8')
        return response.status, json.loads(raw) if raw else {}


@contextmanager
def start_node(database):
    argv = [sys.executable, '-B', '-m', 'floor.http', 'serve', '--db',
            str(Path(database).resolve()), '--port', '0']
    with subprocess.Popen(argv, cwd=ROOT, stdout=subprocess.PIPE, text=True,
                          encoding='utf-8') as child:
        try:
            if not select.select([child.stdout], [], [], 5)[0]:
                raise RuntimeError('Reading service did not announce its port')
            line = child.stdout.readline().strip()
            match = re.search(r'127\.0\.0\.1:([0-9]+)$', line)
            if match is None:
                raise RuntimeError(f'Reading service did not start: {line!r}')
            yield int(match[1])
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)


class TwoNodeCase(unittest.TestCase):
    """主台与嘉宾席各持独立 SQLite 文件，端间走环回 HTTP。"""

    session = 'bridge'
    device = 'guest-1'
    answers = ['那座桥', '是木工们一起修的']
    withdraw_unanswered = '这题先略过'
    withdraw_interrupted = '我们先讲到这里'

    def setUp(self):
        self.score = json.loads(BRIDGE_SAMPLE.read_text(encoding='utf-8'))
        self.edition = {'score': self.score['score'], 'version': self.score['version']}
        self.work = tempfile.TemporaryDirectory(prefix='reply-test-')
        self.addCleanup(self.work.cleanup)
        self.main_db = Path(self.work.name) / 'main.sqlite3'
        self.guest_db = Path(self.work.name) / 'guest.sqlite3'
        self.guest_node = start_node(self.guest_db)
        self.guest = self.guest_node.__enter__()
        self.addCleanup(self.guest_node.__exit__, None, None, None)
        self.main_node = start_node(self.main_db)
        self.main = self.main_node.__enter__()
        self.addCleanup(self.main_node.__exit__, None, None, None)
        self._slots = 0
        self.prepare()

    def call(self, port, path, body=None, status=200):
        actual, value = http_json(port, path, body)
        self.assertEqual(actual, status, (path, value))
        return value

    def restart_main(self):
        self.main_node.__exit__(None, None, None)
        self.main_node = start_node(self.main_db)
        self.main = self.main_node.__enter__()
        self.addCleanup(self.main_node.__exit__, None, None, None)

    def restart_guest(self):
        self.guest_node.__exit__(None, None, None)
        self.guest_node = start_node(self.guest_db)
        self.guest = self.guest_node.__enter__()
        self.addCleanup(self.guest_node.__exit__, None, None, None)

    def prepare(self):
        self.call(self.main, '/proof', self.score)
        self.call(self.main, '/publish', self.edition)
        self.call(self.main, '/open', {**self.edition, 'session': self.session})

    def ask_question(self, request='q'):
        question = self.call(self.main, '/next',
                             {'session': self.session, 'request': request, 'role': 'host'})
        self.assertEqual(question['text'], '请说说那座桥')
        return question

    def open_slot(self, request='slot-open', **overrides):
        question_seq = overrides.pop('question_seq', None)
        if question_seq is None:
            question_seq = self.ask_question()['seq']
        payload = {'action': 'open', 'session': self.session, 'request': request,
                   'question_seq': question_seq, 'device': self.device,
                   'answers': self.answers,
                   'withdraw_unanswered': self.withdraw_unanswered,
                   'withdraw_interrupted': self.withdraw_interrupted, **overrides}
        opened = self.call(self.main, '/reply-slot', payload)
        self._slots = max(self._slots, opened['slot'])
        return opened

    def install(self, order=None, opened=None, device=None, request='install', status=200):
        opened = opened or self.opened
        order = order if order is not None else opened['order']
        return self.call(self.guest, '/reply-device',
                         {'action': 'install', 'session': self.session, 'slot': opened['slot'],
                          'device': device or self.device, 'request': request,
                          'order': order}, status=status)

    def answer(self, part, request=None, status=200):
        request = request or f'answer-{part}'
        return self.call(self.guest, '/reply-device',
                         {'action': 'answer', 'session': self.session, 'slot': self.opened['slot'],
                          'device': self.device, 'request': request, 'part': part}, status=status)

    def collect(self, request='collect', port=True, status=200):
        body = {'action': 'collect', 'session': self.session, 'request': request,
                'slot': self.opened['slot']}
        if port:
            body['peer_port'] = self.guest
        return self.call(self.main, '/reply-slot', body, status=status)

    def withdraw(self, request='withdraw', port=True, status=200):
        body = {'action': 'withdraw', 'session': self.session, 'request': request,
                'slot': self.opened['slot']}
        if port:
            body['peer_port'] = self.guest
        return self.call(self.main, '/reply-slot', body, status=status)

    def main_view(self):
        return self.call(self.main, f'/reply-slot?session={self.session}&slot={self.opened["slot"]}')

    def device_view(self):
        return self.call(self.guest, f'/reply-device?session={self.session}'
                         f'&slot={self.opened["slot"]}&device={self.device}')

    def resume_and_close(self):
        resume = self.call(self.main, '/next',
                           {'session': self.session, 'request': 'resume', 'role': 'host'})
        self.assertEqual(resume['text'], '接回正文')
        finished = self.call(self.main, '/next',
                             {'session': self.session, 'request': 'end', 'role': 'host'})
        self.assertEqual(finished['kind'], 'finished')
        closed = self.call(self.main, '/close',
                           {'session': self.session, 'request': 'close'})
        return self.call(self.main, f"/book?book={closed['book']}")

    @property
    def opened(self):
        if not hasattr(self, '_opened'):
            self._opened = self.open_slot()
        return self._opened
