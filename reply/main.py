import json
from dataclasses import asdict, dataclass, field, replace

from floor.invocations import InvocationStore
from floor.playback import PlaybackLog
from floor.sessions import SessionStore
from manuscript.drafts import encode
from manuscript.segments import DomainError
from production.cast import reader_for
from production.plan import RunningPlanStore
from reply import origins as reply_origins
from reply.origins import (
    KIND_ANSWER, KIND_WITHDRAW, SOURCE_DEVICE, SOURCE_MAIN,
    STATUS_ANSWERED, STATUS_OPEN, STATUS_WITHDRAWN, SETTLED_STATUSES, ReplyOrigin,
)
from reply.peer import PeerError, peer_call, peer_get
from reply.receipts import ReplyReceiptStore
from reply.validation import check_fields, require_name, require_port, require_positive_int, require_text


@dataclass(frozen=True)
class ReplySlot:
    slot: int
    session: str
    device: str
    question_seq: int
    answers: tuple
    withdraw_unanswered: str
    withdraw_interrupted: str
    question_origin: dict
    question_role: str
    status: str = STATUS_OPEN
    synced: tuple = field(default_factory=tuple)        # 已核回的答语 part 序号
    peer_requests: dict = field(default_factory=dict)   # part -> 嘉宾端原请求号
    withdrawal: str | None = None
    withdrawal_request: str | None = None

    def to_payload(self):
        return asdict(self)

    @classmethod
    def from_payload(cls, value):
        return cls(
            slot=value['slot'], session=value['session'], device=value['device'],
            question_seq=value['question_seq'], answers=tuple(value['answers']),
            withdraw_unanswered=value['withdraw_unanswered'],
            withdraw_interrupted=value['withdraw_interrupted'],
            question_origin=value['question_origin'], question_role=value['question_role'],
            status=value['status'], synced=tuple(value.get('synced', ())),
            peer_requests=dict(value.get('peer_requests', {})),
            withdrawal=value.get('withdrawal'), withdrawal_request=value.get('withdrawal_request'),
        )


class ReplySlotStore:
    schema = '''CREATE TABLE IF NOT EXISTS reply_slots (
        session TEXT PRIMARY KEY, slot INTEGER NOT NULL UNIQUE, payload TEXT NOT NULL
    )'''

    def __init__(self, db):
        self.db = db

    def get(self, session):
        row = self.db.execute('SELECT payload FROM reply_slots WHERE session=?', (session,)).fetchone()
        return None if row is None else ReplySlot.from_payload(json.loads(row[0]))

    def by_id(self, session, slot):
        record = self.get(session)
        if record is None or record.slot != slot:
            raise DomainError(404, 'reply_slot_not_found', detail={'session': session, 'slot': slot})
        return record

    def next_slot(self):
        row = self.db.execute('SELECT COALESCE(MAX(slot), 0) + 1 FROM reply_slots').fetchone()
        return row[0]

    def save(self, record):
        self.db.execute(
            'INSERT INTO reply_slots (session, slot, payload) VALUES (?, ?, ?) '
            'ON CONFLICT(session) DO UPDATE SET slot=excluded.slot, payload=excluded.payload',
            (record.session, record.slot, encode(record.to_payload())),
        )

    def has_pending(self, session):
        record = self.get(session)
        return record is not None and record.status not in SETTLED_STATUSES

def build_order(record):
    return {
        'session': record.session, 'slot': record.slot, 'device': record.device,
        'question_seq': record.question_seq, 'answers': list(record.answers),
        'withdraw_unanswered': record.withdraw_unanswered,
        'withdraw_interrupted': record.withdraw_interrupted,
        'question_origin': record.question_origin, 'question_role': record.question_role,
    }


def slot_view(record, playback):
    speeches = [entry for entry in playback.entries_for(record.session)
                if getattr(entry.origin, 'kind', None) in reply_origins.REPLY_KINDS
                and getattr(entry.origin, 'slot', None) == record.slot]
    return {'kind': 'reply_slot', **record.to_payload(),
            'spoken': [entry.payload() for entry in speeches]}


def pending_payload(record):
    return {'error': {'code': 'reply_pending',
                      'detail': {'session': record.session, 'slot': record.slot,
                                 'status': record.status}}}


def open_slot(db, data):
    check_fields(data, ('action', 'session', 'request', 'question_seq', 'device', 'answers',
                        'withdraw_unanswered', 'withdraw_interrupted'))
    if data['action'] != 'open':
        raise DomainError(400, 'invalid_param', detail='action')
    session = require_name(data['session'], 'session')
    request = require_name(data['request'], 'request')
    question_seq = require_positive_int(data['question_seq'], 'question_seq')
    device = require_name(data['device'], 'device')
    answers = data['answers']
    if not isinstance(answers, list) or len(answers) != 2:
        raise DomainError(400, 'invalid_param', detail='answers')
    answers = tuple(require_text(text, 'answers') for text in answers)
    withdraw_unanswered = require_text(data['withdraw_unanswered'], 'withdraw_unanswered')
    withdraw_interrupted = require_text(data['withdraw_interrupted'], 'withdraw_interrupted')
    params = {'op': 'slot-open', 'question_seq': question_seq, 'device': device,
              'answers': list(answers), 'withdraw_unanswered': withdraw_unanswered,
              'withdraw_interrupted': withdraw_interrupted}

    store = ReplySlotStore(db)
    existing = store.get(session)
    if existing is not None:
        if (existing.question_seq, existing.device, existing.answers,
                existing.withdraw_unanswered, existing.withdraw_interrupted) == (
                question_seq, device, answers, withdraw_unanswered, withdraw_interrupted):
            return 200, {'kind': 'reply_slot_opened', 'slot': existing.slot,
                         'order': build_order(existing)}
        raise DomainError(409, 'reply_slot_conflict', detail={'session': session})

    state = SessionStore(db).load(session)
    if state.closed or state.done:
        raise DomainError(409, 'reply_slot_not_allowed', detail=session)
    if InvocationStore(db).active_frames(session):
        raise DomainError(409, 'reply_slot_not_allowed', detail=session)

    playback = PlaybackLog(db)
    question = playback.get(session, question_seq)
    if question is None or question.invocation is not None or question.origin.kind != 'body':
        raise DomainError(409, 'reply_question_invalid',
                          detail={'session': session, 'question_seq': question_seq})
    latest = playback.entries_for(session)
    if not latest or latest[-1].seq != question_seq:
        raise DomainError(409, 'reply_question_not_latest',
                          detail={'session': session, 'question_seq': question_seq})

    record = ReplySlot(
        slot=store.next_slot(), session=session, device=device, question_seq=question_seq,
        answers=answers, withdraw_unanswered=withdraw_unanswered,
        withdraw_interrupted=withdraw_interrupted,
        question_origin=asdict(question.origin), question_role=question.role,
    )
    store.save(record)
    ReplyReceiptStore(db).record(session, request, params, 200,
                                 {'slot': record.slot})
    return 200, {'kind': 'reply_slot_opened', 'slot': record.slot, 'order': build_order(record)}


def _append_reply_speech(db, record, *, source, text, reply_kind, part, peer_request):
    playback = PlaybackLog(db)
    reader = record.device if source == SOURCE_DEVICE else reader_for(
        RunningPlanStore(db).load(record.session).cast, record.question_role)
    origin = ReplyOrigin(
        score=record.question_origin['score'], version=record.question_origin['version'],
        issuance=record.question_origin['issuance'], owner=None,
        point=f"reply-{record.slot}", segment=f"reply-{record.slot}-{reply_kind}"
        + (f"-{part}" if part is not None else ""),
        kind=reply_kind, source=source, slot=record.slot, device=record.device,
        reply_kind=reply_kind, part=part, peer_request=peer_request,
    )
    return playback.append(record.session, record.question_role, reader, text, None, origin)


def _fetch_device(record, peer_port):
    if peer_port is None:
        raise PeerError('no peer port')
    from urllib.parse import urlencode
    query = urlencode({'session': record.session, 'slot': record.slot, 'device': record.device})
    status, payload = peer_get(peer_port, '/reply-device?' + query)
    if status == 200:
        return payload
    if status == 404:
        raise DomainError(404, 'reply_slot_not_found', detail={'session': record.session,
                                                               'slot': record.slot})
    raise PeerError(f'status {status}')


def _sync_answers(db, record, peer_port):
    """核回嘉宾端答语；返回 (record, device_view)，无法核回时抛 PeerError。"""
    view = _fetch_device(record, peer_port)
    store = ReplySlotStore(db)
    peer_requests = dict(record.peer_requests)
    synced = list(record.synced)
    for answer in view.get('spoken', []):
        origin = answer['origin']
        part = origin['part']
        if part not in (1, 2):
            continue
        if part in synced:
            peer_requests.setdefault(str(part), answer.get('request'))
            continue
        if answer['text'] != record.answers[part - 1]:
            raise DomainError(409, 'reply_answer_conflict', detail={'slot': record.slot, 'part': part})
        peer_request = answer.get('request')
        _append_reply_speech(db, record, source=SOURCE_DEVICE, text=answer['text'],
                             reply_kind=KIND_ANSWER, part=part, peer_request=peer_request)
        synced.append(part)
        if peer_request is not None:
            peer_requests[str(part)] = peer_request
    record = replace(record, synced=tuple(sorted(synced)), peer_requests=peer_requests)
    if len(record.synced) == 2 and record.status == STATUS_OPEN:
        record = replace(record, status=STATUS_ANSWERED)
    store.save(record)
    return record, view


def _settle_withdraw(db, record, device_view, peer_port, request):
    spoken_parts = {item['origin']['part'] for item in device_view.get('spoken', [])
                    if item['origin'].get('part') in (1, 2)}
    if 2 in spoken_parts:
        return 409, {'error': {'code': 'reply_withdraw_refused',
                               'detail': {'session': record.session, 'slot': record.slot}}}
    store = ReplySlotStore(db)
    # 先核回尚未入账的首答。
    record, device_view = _sync_answers(db, record, peer_port)
    spoken_parts = {item['origin']['part'] for item in device_view.get('spoken', [])
                    if item['origin'].get('part') in (1, 2)}
    if 2 in spoken_parts:
        return 409, {'error': {'code': 'reply_withdraw_refused',
                               'detail': {'session': record.session, 'slot': record.slot}}}
    if 1 in spoken_parts:
        text = record.withdraw_interrupted
    else:
        text = record.withdraw_unanswered
    peer_request = device_view.get('return', {}).get('request')
    entry = _append_reply_speech(db, record, source=SOURCE_MAIN, text=text,
                                 reply_kind=KIND_WITHDRAW, part=None, peer_request=peer_request)
    record = replace(record, status=STATUS_WITHDRAWN, withdrawal=text,
                     withdrawal_request=peer_request)
    store.save(record)
    return 200, {'kind': 'reply_withdrawn', 'slot': record.slot, 'status': record.status,
                 'spoken': entry.payload()}


def withdraw_slot(db, data):
    check_fields(data, ('action', 'session', 'request', 'slot'), ('peer_port',))
    if data['action'] != 'withdraw':
        raise DomainError(400, 'invalid_param', detail='action')
    session = require_name(data['session'], 'session')
    request = require_name(data['request'], 'request')
    slot = require_positive_int(data['slot'], 'slot')
    peer_port = None
    if 'peer_port' in data:
        peer_port = require_port(data['peer_port'], 'peer_port')
    params = {'op': 'slot-withdraw', 'slot': slot}

    receipts = ReplyReceiptStore(db)
    replayed = receipts.replay(session, request, params)
    if replayed is not None:
        return replayed
    record = ReplySlotStore(db).by_id(session, slot)
    if record.status == STATUS_ANSWERED:
        # 次答已实读：撤问始终被拒绝，仍可核回完整回答。
        result = {'error': {'code': 'reply_withdraw_refused',
                            'detail': {'session': session, 'slot': slot}}}
        return receipts.record(session, request, params, 409, result)
    if record.status == STATUS_WITHDRAWN:
        result = {'kind': 'reply_slot_status', 'slot': record.slot, 'status': record.status}
        return receipts.record(session, request, params, 200, result)
    try:
        status, result = _withdraw_live(db, record, peer_port, request)
    except PeerError:
        # 仅连接/协议层面的暂不可核回转 202；业务 404/409 照常抛出并随事务回滚。
        return 202, pending_payload(record)
    receipts.record(session, request, params, status, result)
    return status, result


def _withdraw_live(db, record, peer_port, request):
    if peer_port is None:
        raise PeerError('no peer port')
    body = {'action': 'return', 'session': record.session, 'slot': record.slot,
            'device': record.device, 'request': f'main-{record.slot}-return'}
    status, payload = peer_call(peer_port, '/reply-device', body)
    if status == 404:
        raise DomainError(404, 'reply_slot_not_found', detail={'session': record.session,
                                                               'slot': record.slot})
    if status == 409 and payload.get('error', {}).get('code') == 'reply_return_rejected':
        # 次答已实读：先核回两句完整回答再拒绝撤问。
        record, _ = _sync_answers(db, record, peer_port)
        return 409, {'error': {'code': 'reply_withdraw_refused',
                               'detail': {'session': record.session, 'slot': record.slot}}}
    if status != 200:
        raise PeerError(f'status {status}')
    return _settle_withdraw(db, record, payload, peer_port, request)


def collect_slot(db, data):
    check_fields(data, ('action', 'session', 'request', 'slot'), ('peer_port',))
    if data['action'] != 'collect':
        raise DomainError(400, 'invalid_param', detail='action')
    session = require_name(data['session'], 'session')
    request = require_name(data['request'], 'request')
    slot = require_positive_int(data['slot'], 'slot')
    peer_port = None
    if 'peer_port' in data:
        peer_port = require_port(data['peer_port'], 'peer_port')
    params = {'op': 'slot-collect', 'slot': slot}

    receipts = ReplyReceiptStore(db)
    replayed = receipts.replay(session, request, params)
    if replayed is not None:
        return replayed
    record = ReplySlotStore(db).by_id(session, slot)
    if record.status in SETTLED_STATUSES:
        result = {'kind': 'reply_slot_status', 'slot': record.slot, 'status': record.status}
        return receipts.record(session, request, params, 200, result)
    try:
        record, _ = _sync_answers(db, record, peer_port)
    except PeerError:
        return 202, pending_payload(record)
    if record.status in SETTLED_STATUSES:
        result = {'kind': 'reply_slot_status', 'slot': record.slot, 'status': record.status}
        return receipts.record(session, request, params, 200, result)
    return 202, pending_payload(record)

def get_slot(db, session, slot):
    require_name(session, 'session')
    identifier = require_positive_int(slot, 'slot')
    record = ReplySlotStore(db).by_id(session, identifier)
    return 200, slot_view(record, PlaybackLog(db))
