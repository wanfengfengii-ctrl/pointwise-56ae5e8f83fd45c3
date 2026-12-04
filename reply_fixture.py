import json
import re
import select
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from tests.fixtures import http


ROOT = Path(__file__).resolve().parent
SESSION = 'bridge'
DEVICE = 'guest-1'
ANSWERS = ['那座桥', '是木工们一起修的']
WITHDRAW_UNANSWERED = '这题先略过'
WITHDRAW_INTERRUPTED = '我们先讲到这里'


def load_score():
    return json.loads((ROOT / 'samples' / 'bridge_reply.json').read_text(encoding='utf-8'))


@contextmanager
def start_node(database):
    argv = [sys.executable, '-B', '-m', 'floor.http', 'serve', '--db', str(Path(database).resolve()), '--port', '0']
    with subprocess.Popen(argv, cwd=ROOT, stdout=subprocess.PIPE, text=True, encoding='utf-8') as child:
        try:
            if not select.select([child.stdout], [], [], 5)[0]:
                raise RuntimeError('Reading service did not announce its port')
            line = child.stdout.readline().strip()
            address = re.search(r'127\.0\.0\.1:([0-9]+)$', line)
            if address is None:
                raise RuntimeError(f'Reading service did not start: {line!r}')
            yield int(address[1])
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)


def request(port, path, body=None, *, drop_reply=False):
    response = http(port, path, body)
    if drop_reply:
        return None
    return response


def expect(port, path, body=None, *, status=200):
    actual, value = request(port, path, body)
    if actual != status:
        raise RuntimeError(f'{path} returned {actual}, expected {status}: {value}')
    return value


def ordinary_smoke(score):
    """原有普通场流程：领读、丢弃回包、重开复领及封册。"""
    edition = {key: score[key] for key in ('score', 'version')}
    question = {'session': SESSION, 'request': 'q', 'role': 'host'}
    receipt_path = '/receipt?session=bridge&request=q'
    with tempfile.TemporaryDirectory(prefix='reading-reply-fixture-') as directory:
        main_db = Path(directory) / 'main.sqlite3'
        guest_db = Path(directory) / 'guest.sqlite3'
        with start_node(guest_db) as guest:
            with start_node(main_db) as main:
                expect(main, '/proof', score)
                expect(main, '/publish', edition)
                expect(main, '/open', {**edition, 'session': SESSION})
                request(main, '/next', question, drop_reply=True)
                first = expect(main, receipt_path)
                expect(guest, receipt_path, status=404)
            guest_proof = expect(guest, '/proof', score)
            if not guest_proof['passed']:
                raise RuntimeError('Independent service failed to proof the sample')
            with start_node(main_db) as main:
                if expect(main, receipt_path) != first or expect(main, '/next', question) != first:
                    raise RuntimeError('The original question receipt changed after restart')
                expect(main, '/next', {**question, 'request': 'n'})
                finished = expect(main, '/next', {**question, 'request': 'end'})
                if finished['kind'] != 'finished':
                    raise RuntimeError(f'Unexpected end of the sample: {finished}')
                volume = expect(main, '/close', {'session': SESSION, 'request': 'close'})
                book_id = volume['book']
                archived = expect(main, f'/book?book={book_id}')
    heard = [(item['seq'], item['text']) for item in archived['entries']]
    if heard != [(1, '请说说那座桥'), (2, '接回正文')]:
        raise RuntimeError(f'Unexpected ordinary playback: {heard}')
    return {'ordinary_book': heard, 'question_receipt': first, 'guest_proof': guest_proof['proof']}


def open_round(main, guest, question_seq, slot_request='slot-open', session=SESSION):
    opened = expect(main, '/reply-slot', {
        'action': 'open', 'session': session, 'request': slot_request,
        'question_seq': question_seq, 'device': DEVICE, 'answers': ANSWERS,
        'withdraw_unanswered': WITHDRAW_UNANSWERED,
        'withdraw_interrupted': WITHDRAW_INTERRUPTED,
    })
    expect(guest, '/reply-device', {
        'action': 'install', 'session': session, 'slot': opened['slot'],
        'device': DEVICE, 'request': 'install', 'order': opened['order'],
    })
    return opened


def finish_round_book(main, session=SESSION):
    expect(main, '/next', {'session': session, 'request': 'resume', 'role': 'host'})
    finished = expect(main, '/next', {'session': session, 'request': 'end', 'role': 'host'})
    if finished['kind'] != 'finished':
        raise RuntimeError(f'Unexpected end of the sample: {finished}')
    volume = expect(main, '/close', {'session': session, 'request': 'close'})
    return expect(main, f"/book?book={volume['book']}")


def reply_rounds(score):
    """三种收口：未开口撤问、首答后中断撤问、次答先成拒绝撤问；两端各自持久化。"""
    edition = {key: score[key] for key in ('score', 'version')}
    rounds = []
    with tempfile.TemporaryDirectory(prefix='reading-reply-round-') as directory:
        main_db = Path(directory) / 'main.sqlite3'
        guest_db = Path(directory) / 'guest.sqlite3'
        with start_node(guest_db) as guest:
            with start_node(main_db) as main:
                expect(main, '/proof', score)
                expect(main, '/publish', edition)
                expect(main, '/open', {**edition, 'session': SESSION})

                # 第一轮：未开口即撤问，听到提问、未答辞、续读正文。
                q1 = expect(main, '/next', {'session': SESSION, 'request': 'q1', 'role': 'host'})
                slot1 = open_round(main, guest, q1['seq'], 'slot-1')
                pending = expect(main, '/reply-slot',
                                 {'action': 'withdraw', 'session': SESSION, 'request': 'w1-pending',
                                  'slot': slot1['slot']}, status=202)
                if pending['error']['code'] != 'reply_pending':
                    raise RuntimeError('Withdraw without a peer port must stay pending')
                withdrawn = expect(main, '/reply-slot',
                                   {'action': 'withdraw', 'session': SESSION, 'request': 'w1',
                                    'slot': slot1['slot'], 'peer_port': guest})
                if withdrawn['spoken']['text'] != WITHDRAW_UNANSWERED:
                    raise RuntimeError('Unanswered withdraw used the wrong phrase')
                book1 = finish_round_book(main)
                heard1 = [item['text'] for item in book1['entries']]
                if heard1 != ['请说说那座桥', '这题先略过', '接回正文']:
                    raise RuntimeError(f'Unexpected unanswered round: {heard1}')
                rounds.append({'slot': slot1['slot'], 'book': heard1})

        # 重开两台（同库新端口），再办两轮，验证持久化与端口可换。
        with start_node(guest_db) as guest:
            with start_node(main_db) as main:
                expect(main, '/proof', score)
                expect(main, '/publish', edition)
                expect(main, '/open', {**edition, 'session': 'bridge-2'})
                q2 = expect(main, '/next', {'session': 'bridge-2', 'request': 'q2', 'role': 'host'})
                slot2 = open_round(main, guest, q2['seq'], 'slot-2', session='bridge-2')
                # 首答实读后丢弃回包，主台续读待核。
                request(guest, '/reply-device',
                        {'action': 'answer', 'session': 'bridge-2', 'slot': slot2['slot'],
                         'device': DEVICE, 'request': 'a1', 'part': 1}, drop_reply=True)
                pending = expect(main, '/reply-slot',
                                 {'action': 'collect', 'session': 'bridge-2', 'request': 'c2',
                                  'slot': slot2['slot'], 'peer_port': guest}, status=202)
                if pending['error']['code'] != 'reply_pending':
                    raise RuntimeError('Partial collect must remain pending')
                # 退回先于次答：迟投次答返回 409。
                expect(main, '/reply-slot',
                       {'action': 'withdraw', 'session': 'bridge-2', 'request': 'w2',
                        'slot': slot2['slot'], 'peer_port': guest})
                late = expect(guest, '/reply-device',
                              {'action': 'answer', 'session': 'bridge-2', 'slot': slot2['slot'],
                               'device': DEVICE, 'request': 'a2-late', 'part': 2}, status=409)
                if late['error']['code'] != 'reply_returned':
                    raise RuntimeError('Late answer after a return must be rejected')
                # 同号复领不添实读。
                replay = expect(guest, '/reply-device',
                                {'action': 'answer', 'session': 'bridge-2', 'slot': slot2['slot'],
                                 'device': DEVICE, 'request': 'a1', 'part': 1})
                if replay['seq'] != 1:
                    raise RuntimeError('Replayed answer must keep its original sequence')
                book2 = finish_round_book(main, 'bridge-2')
                heard2 = [(item['text'], item['origin']['kind']) for item in book2['entries']]
                if heard2 != [('请说说那座桥', 'body'), ('那座桥', 'reply_answer'),
                              ('我们先讲到这里', 'reply_withdraw'), ('接回正文', 'body')]:
                    raise RuntimeError(f'Unexpected interrupted round: {heard2}')
                rounds.append({'slot': slot2['slot'], 'book': [text for text, _ in heard2]})

                # 第三轮：次答先成，撤问 409，场册保留两次原答。
                expect(main, '/open', {**edition, 'session': 'bridge-3'})
                q3 = expect(main, '/next', {'session': 'bridge-3', 'request': 'q3', 'role': 'host'})
                slot3 = expect(main, '/reply-slot', {
                    'action': 'open', 'session': 'bridge-3', 'request': 'slot-3',
                    'question_seq': q3['seq'], 'device': DEVICE, 'answers': ANSWERS,
                    'withdraw_unanswered': WITHDRAW_UNANSWERED,
                    'withdraw_interrupted': WITHDRAW_INTERRUPTED,
                })
                expect(guest, '/reply-device', {
                    'action': 'install', 'session': 'bridge-3', 'slot': slot3['slot'],
                    'device': DEVICE, 'request': 'install-3', 'order': slot3['order'],
                })
                expect(guest, '/reply-device',
                       {'action': 'answer', 'session': 'bridge-3', 'slot': slot3['slot'],
                        'device': DEVICE, 'request': 'b1', 'part': 1})
                expect(guest, '/reply-device',
                       {'action': 'answer', 'session': 'bridge-3', 'slot': slot3['slot'],
                        'device': DEVICE, 'request': 'b2', 'part': 2})
                refused = expect(main, '/reply-slot',
                                 {'action': 'withdraw', 'session': 'bridge-3', 'request': 'w3',
                                  'slot': slot3['slot'], 'peer_port': guest}, status=409)
                if refused['error']['code'] != 'reply_withdraw_refused':
                    raise RuntimeError('A completed answer must refuse withdrawal')
                expect(main, '/reply-slot',
                       {'action': 'collect', 'session': 'bridge-3', 'request': 'c3',
                        'slot': slot3['slot'], 'peer_port': guest})
                book3 = finish_round_book(main, 'bridge-3')
                heard3 = [item['text'] for item in book3['entries']]
                if heard3 != ['请说说那座桥', '那座桥', '是木工们一起修的', '接回正文']:
                    raise RuntimeError(f'Unexpected completed round: {heard3}')
                rounds.append({'slot': slot3['slot'], 'book': heard3})
    return rounds


def smoke():
    score = load_score()
    ordinary = ordinary_smoke(score)
    rounds = reply_rounds(score)
    print(json.dumps({**ordinary, 'reply_rounds': rounds}, ensure_ascii=False))


if __name__ == '__main__':
    smoke()
