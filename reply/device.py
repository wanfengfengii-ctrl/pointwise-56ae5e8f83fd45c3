import json
from dataclasses import asdict, dataclass, field, replace

from manuscript.drafts import encode
from manuscript.segments import DomainError
from reply.origins import KIND_ANSWER, ReplyOrigin
from reply.receipts import ReplyReceiptStore
from reply.validation import check_fields, require_name, require_positive_int


@dataclass(frozen=True)
class DeviceSpeech:
    part: int
    text: str
    request: str
    seq: int
    origin: dict


@dataclass(frozen=True)
class DeviceSlot:
    session: str
    slot: int
    device: str
    order: dict
    installed: bool = True
    returned: bool = False
    return_request: str | None = None
    speeches: tuple = field(default_factory=tuple)

    def to_payload(self):
        return asdict(self)

    @classmethod
    def from_payload(cls, value):
        return cls(
            session=value['session'], slot=value['slot'], device=value['device'],
            order=value['order'], installed=value.get('installed', True),
            returned=value.get('returned', False),
            return_request=value.get('return_request'),
            speeches=tuple(DeviceSpeech(**item) for item in value.get('speeches', ())),
        )


class DeviceSlotStore:
    schema = '''CREATE TABLE IF NOT EXISTS reply_device_slots (
        session TEXT NOT NULL, slot INTEGER NOT NULL, device TEXT NOT NULL, payload TEXT NOT NULL,
        PRIMARY KEY (session, slot, device)
    )'''

    def __init__(self, db):
        self.db = db

    def find(self, session, slot, device):
        row = self.db.execute(
            'SELECT payload FROM reply_device_slots WHERE session=? AND slot=? AND device=?',
            (session, slot, device),
        ).fetchone()
        return None if row is None else DeviceSlot.from_payload(json.loads(row[0]))

    def load(self, session, slot, device):
        record = self.find(session, slot, device)
        if record is None:
            raise DomainError(404, 'reply_slot_not_found',
                              detail={'session': session, 'slot': slot, 'device': device})
        return record

    def save(self, record):
        self.db.execute(
            'INSERT INTO reply_device_slots (session, slot, device, payload) VALUES (?, ?, ?, ?) '
            'ON CONFLICT(session, slot, device) DO UPDATE SET payload=excluded.payload',
            (record.session, record.slot, record.device, encode(record.to_payload())),
        )


def _expected_order(data):
    return {key: data[key] for key in ('session', 'slot', 'device', 'question_seq', 'answers',
                                       'withdraw_unanswered', 'withdraw_interrupted',
                                       'question_origin', 'question_role')}


def install(db, data):
    check_fields(data, ('action', 'session', 'slot', 'device', 'request', 'order'))
    if data['action'] != 'install':
        raise DomainError(400, 'invalid_param', detail='action')
    session = require_name(data['session'], 'session')
    slot = require_positive_int(data['slot'], 'slot')
    device = require_name(data['device'], 'device')
    request = require_name(data['request'], 'request')
    order = data['order']
    params = {'op': 'device-install', 'order': order}
    receipts = ReplyReceiptStore(db)
    replayed = receipts.replay(session, request, params)
    if replayed is not None:
        return replayed

    required_order = ('session', 'slot', 'device', 'question_seq', 'answers',
                      'withdraw_unanswered', 'withdraw_interrupted', 'question_origin',
                      'question_role')
    if not isinstance(order, dict) or set(order.keys()) != set(required_order):
        raise DomainError(400, 'invalid_param', detail='order')
    if (order['session'], order['slot'], order['device']) != (session, slot, device):
        raise DomainError(409, 'reply_order_conflict')

    store = DeviceSlotStore(db)
    existing = store.find(session, slot, device)
    if existing is not None:
        if existing.order != order:
            raise DomainError(409, 'reply_order_conflict')
        result = {'kind': 'reply_installed', 'session': session, 'slot': slot, 'device': device}
        return receipts.record(session, request, params, 200, result)

    record = DeviceSlot(session, slot, device, order)
    store.save(record)
    result = {'kind': 'reply_installed', 'session': session, 'slot': slot, 'device': device}
    return receipts.record(session, request, params, 200, result)


def _answer_origin(record, part, request):
    return ReplyOrigin(
        score=record.order['question_origin']['score'],
        version=record.order['question_origin']['version'],
        issuance=record.order['question_origin']['issuance'],
        owner=None, point=f"reply-{record.slot}",
        segment=f"reply-{record.slot}-answer-{part}", kind=KIND_ANSWER,
        source='device', slot=record.slot, device=record.device,
        reply_kind=KIND_ANSWER, part=part, peer_request=None,
    )


def answer(db, data):
    check_fields(data, ('action', 'session', 'slot', 'device', 'request', 'part'))
    if data['action'] != 'answer':
        raise DomainError(400, 'invalid_param', detail='action')
    session = require_name(data['session'], 'session')
    slot = require_positive_int(data['slot'], 'slot')
    device = require_name(data['device'], 'device')
    request = require_name(data['request'], 'request')
    part = require_positive_int(data['part'], 'part')
    if part not in (1, 2):
        raise DomainError(400, 'invalid_param', detail='part')
    params = {'op': 'device-answer', 'part': part}
    receipts = ReplyReceiptStore(db)
    replayed = receipts.replay(session, request, params)
    if replayed is not None:
        return replayed

    store = DeviceSlotStore(db)
    record = store.load(session, slot, device)
    if record.returned:
        raise DomainError(409, 'reply_returned', detail={'session': session, 'slot': slot})
    spoken_parts = [speech.part for speech in record.speeches]
    if part in spoken_parts:
        # 同参复领由 receipts 处理；同 part 换号属于失格重投。
        raise DomainError(409, 'reply_answer_conflict', detail={'part': part})
    expected = part - 1
    if spoken_parts != list(range(1, part)):
        raise DomainError(409, 'reply_answer_out_of_order', detail={'part': part})

    text = record.order['answers'][part - 1]
    seq = len(record.speeches) + 1
    speech = DeviceSpeech(part, text, request, seq, asdict(_answer_origin(record, part, request)))
    record = replace(record, speeches=(*record.speeches, speech))
    store.save(record)
    result = {'kind': 'reply_spoken', 'session': session, 'slot': slot, 'device': device,
              'part': part, 'seq': seq, 'request': request, 'text': text,
              'origin': speech.origin}
    return receipts.record(session, request, params, 200, result)


def device_return(db, data):
    check_fields(data, ('action', 'session', 'slot', 'device', 'request'))
    if data['action'] != 'return':
        raise DomainError(400, 'invalid_param', detail='action')
    session = require_name(data['session'], 'session')
    slot = require_positive_int(data['slot'], 'slot')
    device = require_name(data['device'], 'device')
    request = require_name(data['request'], 'request')
    params = {'op': 'device-return'}
    receipts = ReplyReceiptStore(db)
    replayed = receipts.replay(session, request, params)
    if replayed is not None:
        return replayed

    store = DeviceSlotStore(db)
    record = store.load(session, slot, device)
    spoken_parts = [speech.part for speech in record.speeches]
    if 2 in spoken_parts:
        raise DomainError(409, 'reply_return_rejected', detail={'session': session, 'slot': slot})
    if record.returned:
        result = {'kind': 'reply_returned', 'session': session, 'slot': slot, 'device': device,
                  'return': {'request': record.return_request},
                  'withdraw_unanswered': record.order['withdraw_unanswered'],
                  'withdraw_interrupted': record.order['withdraw_interrupted'],
                  'spoken': [asdict(speech) for speech in record.speeches]}
        return receipts.record(session, request, params, 200, result)

    record = replace(record, returned=True, return_request=request)
    store.save(record)
    result = {'kind': 'reply_returned', 'session': session, 'slot': slot, 'device': device,
              'return': {'request': request},
              'withdraw_unanswered': record.order['withdraw_unanswered'],
              'withdraw_interrupted': record.order['withdraw_interrupted'],
              'spoken': [asdict(speech) for speech in record.speeches]}
    return receipts.record(session, request, params, 200, result)


def dispatch(db, data):
    action = data.get('action') if isinstance(data, dict) else None
    if action == 'install':
        return install(db, data)
    if action == 'answer':
        return answer(db, data)
    if action == 'return':
        return device_return(db, data)
    raise DomainError(400, 'invalid_param', detail='action')


def get_device(db, session, slot, device):
    require_name(session, 'session')
    identifier = require_positive_int(slot, 'slot')
    require_name(device, 'device')
    record = DeviceSlotStore(db).load(session, identifier, device)
    return 200, {
        'kind': 'reply_device', 'session': session, 'slot': identifier, 'device': device,
        'status': 'returned' if record.returned else 'open',
        'spoken': [asdict(speech) for speech in record.speeches],
        'return': {'request': record.return_request} if record.returned else None,
    }
