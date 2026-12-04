import json
from dataclasses import dataclass

from floor.playback import PlaybackLog
from manuscript.drafts import encode
from manuscript.segments import DomainError


@dataclass(frozen=True)
class RequestReceipt:
    params: dict
    result: dict
    seq: int | None


class ReceiptStore:
    schema = '''CREATE TABLE IF NOT EXISTS receipts (
        session TEXT NOT NULL REFERENCES sessions(session), request TEXT NOT NULL,
        params TEXT NOT NULL, result TEXT NOT NULL, seq INTEGER,
        PRIMARY KEY (session, request), FOREIGN KEY (session, seq) REFERENCES playback(session, seq)
    )'''

    def __init__(self, db):
        self.db = db

    def find(self, session, request):
        row = self.db.execute('SELECT params, result, seq FROM receipts WHERE session=? AND request=?',
                              (session, request)).fetchone()
        if row is None:
            return None
        params, result, seq = row
        return RequestReceipt(json.loads(params), json.loads(result), seq)

    def replay(self, session, request, params):
        saved = self.find(session, request)
        if saved is None:
            return None
        if saved.params != params:
            raise DomainError(409, 'request_conflict', detail={'session': session, 'request': request})
        return saved.result

    def record(self, session, request, params, result, seq=None):
        self.db.execute(
            'INSERT INTO receipts (session, request, params, result, seq) VALUES (?, ?, ?, ?, ?)',
            (session, request, encode(params), encode(result), seq),
        )
        return result


def receipt(db, session, request):
    saved = ReceiptStore(db).find(session, request)
    if saved is None or saved.seq is None:
        raise DomainError(404, 'receipt_not_spoken', detail={'session': session, 'request': request})
    entry = PlaybackLog(db).get(session, saved.seq)
    if entry is None:
        raise RuntimeError('Receipt refers to missing playback')
    return entry.payload()
