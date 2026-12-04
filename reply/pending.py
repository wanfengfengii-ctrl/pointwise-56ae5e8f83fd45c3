import json

from manuscript.segments import DomainError
from reply.origins import SETTLED_STATUSES


class PendingReply(DomainError):
    def __init__(self, record):
        super().__init__(202, 'reply_pending', detail={'session': record['session'],
                                                       'slot': record['slot'],
                                                       'status': record['status']})

def load_slot(db, session):
    row = db.execute('SELECT payload FROM reply_slots WHERE session=?', (session,)).fetchone()
    return None if row is None else json.loads(row[0])


def require_no_pending(db, session):
    """答完或撤问辞实读并核回前，本场领读、调用和收场一律 202。"""
    record = load_slot(db, session)
    if record is not None and record['status'] not in SETTLED_STATUSES:
        raise PendingReply(record)
