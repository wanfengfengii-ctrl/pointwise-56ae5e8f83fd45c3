from dataclasses import asdict, dataclass, replace

from archive.book import BookRecord, BookStore, build_book
from floor.invocations import InvocationStore
from floor.playback import PlaybackLog
from floor.receipts import ReceiptStore
from floor.sessions import SessionStore
from manuscript.segments import DomainError
from reply.pending import require_no_pending


@dataclass(frozen=True)
class CloseResult:
    record: BookRecord

    def payload(self):
        return {'kind': 'closed', **asdict(self.record)}


def close_performance(db, session, request):
    receipts = ReceiptStore(db)
    params = {'op': 'close'}
    old = receipts.replay(session, request, params)
    if old is not None:
        return old
    sessions = SessionStore(db)
    state = sessions.load(session)
    require_no_pending(db, session)
    frames = InvocationStore(db).active_frames(session)
    if frames or not state.done:
        raise DomainError(409, 'performance_unfinished', detail={
            'body_finished': state.done, 'active_invocations': [frame.invocation for frame in frames],
        })
    books = BookStore(db)
    record = books.for_session(session)
    if record is None:
        entries = build_book(db, PlaybackLog(db).entries_for(session))
        record = books.save(session, entries)
        sessions.save(replace(state, closed=True))
    return receipts.record(session, request, params, CloseResult(record).payload())
