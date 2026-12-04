import json
from dataclasses import asdict, dataclass, replace

from edition.catalog import EditionCatalog
from edition.continuations import resolve_body_point, resolve_talk_point
from floor.playback import PlaybackLog
from floor.receipts import ReceiptStore
from floor.sessions import SessionStore, require_running
from manuscript.calls import resolve_call_site
from manuscript.drafts import encode
from manuscript.segments import DomainError, ReadingPoint, TextOrigin
from production.breaks import find_break
from production.handoffs import authorize_handoff
from production.plan import RunningPlanStore
from reply.pending import require_no_pending


@dataclass(frozen=True)
class InvocationFrame:
    invocation: str
    depth: int
    talk: str
    point: str | None
    continuation: str | None
    return_text: str
    return_role: str
    return_origin: TextOrigin

    @classmethod
    def decode(cls, value):
        data = json.loads(value)
        data['return_origin'] = TextOrigin(**data['return_origin'])
        return cls(**data)


class InvocationStore:
    schema = '''CREATE TABLE IF NOT EXISTS invocations (
        session TEXT NOT NULL REFERENCES sessions(session), depth INTEGER NOT NULL,
        payload TEXT NOT NULL, PRIMARY KEY (session, depth)
    )'''

    def __init__(self, db):
        self.db = db

    def active_frames(self, session):
        cursor = self.db.execute('SELECT payload FROM invocations WHERE session=? ORDER BY depth',
                                 (session,))
        return [InvocationFrame.decode(row[0]) for row in cursor]

    def save(self, session, frame):
        self.db.execute(
            'INSERT INTO invocations (session, depth, payload) VALUES (?, ?, ?) '
            'ON CONFLICT (session, depth) DO UPDATE SET payload=excluded.payload',
            (session, frame.depth, encode(asdict(frame))),
        )

    def pop(self, session, frame):
        self.db.execute('DELETE FROM invocations WHERE session=? AND depth=?', (session, frame.depth))


def active_body_needs(state, frames):
    if frames:
        return frames[0].continuation
    return state.point


def active_talk_needs(frames):
    if not frames:
        return ()
    # A suspended parent's saved cursor still points to the call it made.
    # Its actual next position is the child's declared return point.
    needs = [ReadingPoint(parent.talk, child.continuation)
             for parent, child in zip(frames, frames[1:])]
    needs.append(ReadingPoint(frames[-1].talk, frames[-1].point))
    return tuple(point for point in needs if point.point is not None)


def current_position(db, state, frames):
    edition = EditionCatalog(db).current_for(state.score, state.session)
    if frames:
        top = frames[-1]
        segment = resolve_talk_point(edition, top.talk, top.point)
    else:
        segment = resolve_body_point(edition, state.point)
    return edition, segment


def enter_invocation(db, session, request, role, call):
    receipts = ReceiptStore(db)
    params = {'op': 'enter', 'role': role, 'call': call}
    old = receipts.replay(session, request, params)
    if old is not None:
        return old
    sessions = SessionStore(db)
    state = sessions.load(session)
    require_running(state)
    require_no_pending(db, session)
    invocations = InvocationStore(db)
    frames = invocations.active_frames(session)
    edition, segment = current_position(db, state, frames)
    site = resolve_call_site(edition.index.sites, segment)
    if site is None or site.identifier != call:
        raise DomainError(409, 'wrong_call', detail={'expected': site.identifier if site else None})
    plan = RunningPlanStore(db).load(session)
    authorize_handoff(plan, site.role, role)
    if not frames:
        stop = find_break(plan.breaks, state.breaks, edition.order, state.point)
        if stop is not None:
            raise DomainError(409, 'pause_required', detail=stop.identifier)
        sessions.save(replace(state, point=None))
    frame = InvocationFrame(request, len(frames), site.talk,
                            edition.index.talks[site.talk].entrance.point,
                            site.continuation.point, site.text, site.role,
                            edition.origin(segment, 'return'))
    invocations.save(session, frame)
    result = {'kind': 'entered', 'session': session, 'invocation': frame.invocation,
              'call': call, 'talk': frame.talk}
    return receipts.record(session, request, params, result)


def finish_invocation(db, session, request, role, invocation):
    receipts = ReceiptStore(db)
    params = {'op': 'finish', 'role': role, 'invocation': invocation}
    old = receipts.replay(session, request, params)
    if old is not None:
        return old
    sessions = SessionStore(db)
    state = sessions.load(session)
    require_running(state)
    require_no_pending(db, session)
    invocations = InvocationStore(db)
    frames = invocations.active_frames(session)
    if not frames or frames[-1].invocation != invocation:
        raise DomainError(409, 'wrong_invocation', detail={'expected': frames[-1].invocation if frames else None})
    frame = frames[-1]
    if frame.point is not None:
        raise DomainError(409, 'talk_unfinished', detail=frame.point)
    reader = authorize_handoff(RunningPlanStore(db).load(session), frame.return_role, role)
    current = EditionCatalog(db).current_for(state.score, session)
    if len(frames) > 1:
        parent = frames[-2]
        resolve_talk_point(current, parent.talk, frame.continuation)
        invocations.save(session, replace(parent, point=frame.continuation))
    else:
        resolve_body_point(current, frame.continuation)
        sessions.save(replace(state, point=frame.continuation))
    played = PlaybackLog(db).append(session, role, reader, frame.return_text,
                                    frame.invocation, frame.return_origin)
    invocations.pop(session, frame)
    return receipts.record(session, request, params, played.payload(), played.seq)
