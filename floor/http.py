import argparse
import json
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlencode, urlsplit

from archive.book import BookStore
from archive.close import close_performance
from archive.lookup import book, lookup_entry
from edition.catalog import EditionCatalog
from edition.continuations import ContinuationNeeds
from edition.history import EditionHistory
from edition.publish import publish
from floor.advance import advance
from floor.invocations import InvocationStore, active_body_needs, active_talk_needs, enter_invocation, finish_invocation
from floor.playback import PlaybackLog
from floor.receipts import ReceiptStore, receipt
from floor.sessions import SessionStore, open_session
from manuscript.drafts import DraftStore, encode
from manuscript.proof import proof
from manuscript.segments import DomainError, fields, name
from production.plan import RunningPlanStore
from reply import device as reply_device
from reply import main as reply_main
from reply.receipts import ReplyReceiptStore
from reply.validation import check_fields as reply_fields


@contextmanager
def transaction(path, write):
    with closing(sqlite3.connect(path, timeout=10, isolation_level=None)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise


def initialize(path):
    stores = (DraftStore, EditionHistory, EditionCatalog, SessionStore, RunningPlanStore,
              InvocationStore, PlaybackLog, ReceiptStore, BookStore,
              ReplyReceiptStore, reply_main.ReplySlotStore, reply_device.DeviceSlotStore)
    with transaction(path, True) as db:
        for store in stores:
            db.execute(store.schema)


def named_payload(data, required, optional=()):
    fields(data, required, optional)
    return {key: name(value, key) for key, value in data.items()}


def publish_for_scope(db, raw):
    data = named_payload(raw, ('score', 'version'), ('session',))
    score, scope = data['score'], data.get('session', '')
    catalog = EditionCatalog(db)
    plans = RunningPlanStore(db)
    invocations = InvocationStore(db)
    demands = []
    for state in SessionStore(db).live(score):
        affected = state.session == scope if scope else not catalog.has_override(score, state.session)
        if affected:
            frames = invocations.active_frames(state.session)
            demands.append(ContinuationNeeds(state.session, plans.load(state.session),
                                             active_body_needs(state, frames), active_talk_needs(frames)))
    return publish(db, score, data['version'], scope, demands).payload()


def invoke(db, raw):
    fields(raw, ('session', 'request', 'role', 'action'), ('call', 'invocation'))
    action = raw['action']
    if action == 'enter':
        data = named_payload(raw, ('session', 'request', 'role', 'action', 'call'))
        return enter_invocation(db, data['session'], data['request'], data['role'], data['call'])
    if action == 'finish':
        data = named_payload(raw, ('session', 'request', 'role', 'action', 'invocation'))
        return finish_invocation(db, data['session'], data['request'], data['role'], data['invocation'])
    raise DomainError(422, 'invalid_action', 'action')


def route_post(db, path, data):
    if path == '/proof':
        checked = proof(db, data)
        return (200 if checked.passed else 422), checked.payload()
    if path == '/publish':
        return 200, publish_for_scope(db, data)
    if path == '/open':
        return 200, open_session(db, **named_payload(data, ('score', 'version', 'session')))
    if path == '/next':
        return 200, advance(db, **named_payload(data, ('session', 'request', 'role')))
    if path == '/invoke':
        return 200, invoke(db, data)
    if path == '/close':
        return 200, close_performance(db, **named_payload(data, ('session', 'request')))
    if path == '/reply-slot':
        return reply_main.open_slot(db, data) if data.get('action') == 'open' else route_slot_action(db, data)
    if path == '/reply-device':
        return reply_device.dispatch(db, data)
    raise DomainError(404, 'route_not_found')


def route_slot_action(db, data):
    reply_fields(data, ('action', 'session', 'request', 'slot'), ('peer_port',))
    if data['action'] == 'withdraw':
        return reply_main.withdraw_slot(db, data)
    if data['action'] == 'collect':
        return reply_main.collect_slot(db, data)
    raise DomainError(400, 'invalid_param', detail='action')


def positive_integer(value, position):
    if len(value) > 18 or not value.isascii() or not value.isdecimal() or int(value) < 1:
        raise DomainError(422, 'invalid_number', position)
    return int(value)


def route_get(db, path, data):
    if path == '/proof':
        params = named_payload(data, ('score', 'version'))
        draft = DraftStore(db).get(**params)
        if not draft.proof_result:
            raise DomainError(404, 'proof_not_found')
        return 200, draft.proof_result
    if path == '/publish':
        params = named_payload(data, ('score',), ('session', 'version'))
        catalog = EditionCatalog(db)
        score, session = params['score'], params.get('session')
        if 'version' in params:
            return 200, catalog.get(score, params['version'], session).payload()
        return 200, catalog.current_for(score, session).payload()
    if path == '/receipt':
        return 200, receipt(db, **named_payload(data, ('session', 'request')))
    if path == '/book':
        fields(data, ('book',), ('seq',))
        identifier = positive_integer(data['book'], 'book')
        if 'seq' in data:
            return 200, lookup_entry(db, identifier, positive_integer(data['seq'], 'seq'))
        return 200, book(db, identifier)
    if path == '/reply-slot':
        reply_fields(data, ('session', 'slot'))
        return reply_main.get_slot(db, data['session'], data['slot'])
    if path == '/reply-device':
        reply_fields(data, ('session', 'slot', 'device'))
        return reply_device.get_device(db, data['session'], data['slot'], data['device'])
    raise DomainError(404, 'route_not_found')


def query_data(query):
    try:
        pairs = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=16)
    except ValueError as error:
        raise DomainError(400, 'invalid_query') from error
    if any(len(values) != 1 for values in pairs.values()):
        raise DomainError(400, 'duplicate_query_parameter')
    return {key: values[0] for key, values in pairs.items()}


def unique_json_object(pairs):
    value = {}
    for key, member in pairs:
        if key in value:
            raise DomainError(400, 'duplicate_json_key', key)
        value[key] = member
    return value


def reject_constant(value):
    raise DomainError(400, 'invalid_json', detail=value)


class ReadingHTTPHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.process(False)

    def do_POST(self):
        self.process(True)

    def read_json(self):
        length = self.headers.get('Content-Length', '')
        if not length.isascii() or not length.isdecimal() or len(length) > 12:
            raise DomainError(400, 'invalid_content_length')
        count = int(length)
        if count > 1_048_576:
            raise DomainError(413, 'request_too_large')
        if self.headers.get_content_type() != 'application/json':
            raise DomainError(415, 'json_required')
        try:
            raw = self.rfile.read(count).decode('utf-8')
            # Encoding with strict UTF-8 rejects escaped unpaired surrogates too.
            value = json.loads(raw, object_pairs_hook=unique_json_object, parse_constant=reject_constant)
            encode(value).encode('utf-8')
            return value
        except (ValueError, UnicodeError, RecursionError) as error:
            raise DomainError(400, 'invalid_json') from error

    def process(self, write):
        try:
            target = urlsplit(self.path)
            if write:
                if target.query:
                    raise DomainError(400, 'unexpected_query')
                data = self.read_json()
            else:
                data = query_data(target.query)
            dispatch = route_post if write else route_get
            with transaction(self.server.database, write) as db:
                status, result = dispatch(db, target.path, data)
        except DomainError as error:
            status, result = error.status, {'error': error.payload()}
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            status, result = 503, {'error': {'code': 'database_busy'}}
        payload = encode(result).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            return

    def log_message(self, format, *args):
        # Request identifiers remain in the business receipts.
        return


class ReadingServer(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, database, port):
        self.database = database
        super().__init__(('127.0.0.1', port), ReadingHTTPHandler)


def serve(database, port=8765):
    database = str(database)
    initialize(database)
    return ReadingServer(database, port)


@contextmanager
def running_server(database):
    with serve(database, 0) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
        thread.start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()
            thread.join()


def demo():
    sample = Path(__file__).resolve().parents[1] / 'samples' / 'riverside.json'
    manuscript = json.loads(sample.read_text(encoding='utf-8'))
    session = 'evening'
    with tempfile.TemporaryDirectory(prefix='reading-demo-') as work:
        with running_server(Path(work) / 'reading.sqlite3') as port:
            def call(path, data=None):
                with closing(HTTPConnection('127.0.0.1', port, timeout=5)) as client:
                    if data is None:
                        client.request('GET', path)
                    else:
                        client.request('POST', path, encode(data).encode('utf-8'),
                                       {'Content-Type': 'application/json'})
                    reply = client.getresponse()
                    result = json.load(reply)
                    if reply.status != 200:
                        raise RuntimeError(f'{path} returned {reply.status}: {result}')
                    return result

            def floor_call(path, request, role, **extra):
                return call(path, {'session': session, 'request': request, 'role': role, **extra})

            checked = call('/proof', manuscript)
            issued = call('/publish', {'score': manuscript['score'], 'version': manuscript['version']})
            call('/open', {'score': issued['score'], 'version': issued['version'], 'session': session})
            floor_call('/next', 'n1', 'lead')
            a = floor_call('/invoke', 'a', 'lead', action='enter', call='A')
            floor_call('/next', 'n2', 'lead')
            floor_call('/invoke', 'a-out', 'lead', action='finish', invocation=a['invocation'])
            floor_call('/next', 'n3', 'lead')
            pause = floor_call('/next', 'bridge-pause', 'relay')
            b = floor_call('/invoke', 'b', 'relay', action='enter', call='B')
            floor_call('/next', 'n4', 'lead')
            floor_call('/invoke', 'b-out', 'relay', action='finish', invocation=b['invocation'])
            floor_call('/next', 'n5', 'relay')
            finished = floor_call('/next', 'n6', 'relay')
            closed = call('/close', {'session': session, 'request': 'close'})
            volume = call('/book?' + urlencode({'book': closed['book']}))
    actual = [[step['call'], step['resume'], step['text']]
              for step in checked['steps'] if step['kind'] == 'return']
    expected = [['A', 'RA', '回到河岸'], ['B', 'RB', '回到石桥']]
    heard = [entry['text'] for entry in volume['entries']]
    expected_heard = ['沿河开场', '河桥导赏', '回到河岸', '再看河岸',
                      '河桥导赏', '回到石桥', '桥下收束']
    if actual != expected or heard != expected_heard:
        raise RuntimeError(f'Unexpected return routes or playback: {actual}, {heard}')
    if pause['kind'] != 'pause' or finished['kind'] != 'finished':
        raise RuntimeError(f'Unexpected handoff or terminal result: {pause}, {finished}')
    print('POINTWISE_SCENARIO ' + encode({
        'case_id': 'v1.explicit_routes',
        'input': {'score': manuscript['score'], 'scene_order': manuscript['scene_order'],
                  'calls': [manuscript['scenes'][1]['segments'][1]['call'],
                            manuscript['scenes'][0]['segments'][0]['call']]},
        'expected': expected, 'actual': actual,
        'downstream_expected': expected_heard, 'downstream_actual': heard,
        'code_paths': ['manuscript/walk.py', 'edition/continuations.py', 'floor/invocations.py', 'archive/book.py'],
        'oracle': 'Manually follow A to RA, skipping the next printed row, then follow B to RB.',
    }))
    print(encode(volume))


def main():
    parser = argparse.ArgumentParser(description='青汀社区读剧台')
    commands = parser.add_subparsers(dest='command', required=True)
    daemon = commands.add_parser('serve')
    daemon.add_argument('--db', required=True)
    daemon.add_argument('--port', type=int, default=8765)
    commands.add_parser('demo')
    args = parser.parse_args()
    if args.command == 'demo':
        demo()
        return
    with serve(args.db, args.port) as server:
        print(f'青汀社区读剧台运行于 127.0.0.1:{server.server_address[1]}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
