import json

from manuscript.drafts import encode
from manuscript.segments import DomainError


class ReplyReceiptStore:
    """问答端各自的请求号空间，办理结果按同号同参复领。"""

    schema = '''CREATE TABLE IF NOT EXISTS reply_receipts (
        session TEXT NOT NULL, request TEXT NOT NULL, params TEXT NOT NULL,
        status INTEGER NOT NULL, result TEXT NOT NULL,
        PRIMARY KEY (session, request)
    )'''

    def __init__(self, db):
        self.db = db

    def find(self, session, request):
        row = self.db.execute(
            'SELECT params, status, result FROM reply_receipts WHERE session=? AND request=?',
            (session, request),
        ).fetchone()
        if row is None:
            return None
        params, status, result = row
        return json.loads(params), status, json.loads(result)

    def replay(self, session, request, params):
        saved = self.find(session, request)
        if saved is None:
            return None
        saved_params, status, result = saved
        if saved_params != params:
            raise DomainError(409, 'request_conflict', detail={'session': session, 'request': request})
        return status, result

    def record(self, session, request, params, status, result):
        self.db.execute(
            'INSERT INTO reply_receipts (session, request, params, status, result) VALUES (?, ?, ?, ?, ?)',
            (session, request, encode(params), status, encode(result)),
        )
        return status, result
