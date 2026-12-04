from dataclasses import dataclass, field, replace

from floor.invocations import InvocationStore, current_position
from floor.playback import PlaybackLog
from floor.receipts import ReceiptStore
from floor.sessions import SessionStore, require_running
from manuscript.calls import resolve_call_site
from production.breaks import find_break, mark_reported
from production.handoffs import authorize_handoff
from production.plan import RunningPlanStore
from reply.pending import require_no_pending


@dataclass(frozen=True)
class AdvanceResult:
    kind: str
    session: str
    details: dict = field(default_factory=dict)

    def payload(self):
        return {'kind': self.kind, 'session': self.session, **self.details}


def advance(db, session, request, role):
    receipts = ReceiptStore(db)
    params = {'op': 'next', 'role': role}
    old = receipts.replay(session, request, params)
    if old is not None:
        return old
    sessions = SessionStore(db)
    state = sessions.load(session)
    require_running(state)
    require_no_pending(db, session)
    invocations = InvocationStore(db)
    frames = invocations.active_frames(session)
    frame = frames[-1] if frames else None
    edition, segment = current_position(db, state, frames)
    plan = RunningPlanStore(db).load(session)
    if segment is None:
        if frame is not None:
            authorize_handoff(plan, frame.return_role, role)
            result = AdvanceResult('talk_end', session, {'invocation': frame.invocation})
        else:
            authorize_handoff(plan, None, role)
            sessions.save(replace(state, done=True))
            result = AdvanceResult('finished', session)
        return receipts.record(session, request, params, result.payload())
    site = resolve_call_site(edition.index.sites, segment)
    reader = authorize_handoff(plan, site.role if site else segment.role, role)
    if frame is None:
        stop = find_break(plan.breaks, state.breaks, edition.order, state.point)
        if stop is not None:
            sessions.save(replace(state, breaks=mark_reported(state.breaks, stop)))
            result = AdvanceResult('pause', session, {'break': stop.identifier, 'scene': stop.scene,
                                                       'point': stop.point, 'role': role})
            return receipts.record(session, request, params, result.payload())
    if site is not None:
        result = AdvanceResult('call', session, {'call': site.identifier, 'talk': site.talk,
                                                  'point': segment.location.point, 'role': role})
        return receipts.record(session, request, params, result.payload())
    if frame is None:
        sessions.save(replace(state, point=segment.following))
        origin = edition.origin(segment, 'body')
        invocation = None
    else:
        invocations.save(session, replace(frame, point=segment.following))
        origin = edition.origin(segment, 'talk')
        invocation = frame.invocation
    played = PlaybackLog(db).append(session, role, reader, segment.text, invocation, origin)
    return receipts.record(session, request, params, played.payload(), played.seq)
