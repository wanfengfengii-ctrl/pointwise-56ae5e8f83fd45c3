import json
from dataclasses import asdict, dataclass

from edition.catalog import EditionCatalog
from edition.continuations import resolve_body_point
from manuscript.drafts import encode
from manuscript.segments import DomainError
from production.breaks import BreakProgress
from production.plan import RunningPlanStore


@dataclass(frozen=True)
class SessionState:
    session: str
    score: str
    point: str | None
    done: bool = False
    closed: bool = False
    breaks: BreakProgress = BreakProgress()


class SessionStore:
    schema = '''CREATE TABLE IF NOT EXISTS sessions (
        session TEXT PRIMARY KEY, score TEXT NOT NULL, active INTEGER NOT NULL, payload TEXT NOT NULL
    )'''

    def __init__(self, db):
        self.db = db

    @staticmethod
    def decode(value):
        state = json.loads(value)
        state['breaks'] = BreakProgress(tuple(state['breaks']['reported']))
        return SessionState(**state)

    def find(self, session):
        row = self.db.execute('SELECT payload FROM sessions WHERE session=?', (session,)).fetchone()
        return None if row is None else self.decode(row[0])

    def load(self, session):
        state = self.find(session)
        if state is None:
            raise DomainError(404, 'session_not_found', detail=session)
        return state

    def save(self, state):
        self.db.execute(
            'INSERT INTO sessions (session, score, active, payload) VALUES (?, ?, ?, ?) '
            'ON CONFLICT (session) DO UPDATE SET active=excluded.active, payload=excluded.payload',
            (state.session, state.score, int(not state.done and not state.closed), encode(asdict(state))),
        )

    def live(self, score):
        rows = self.db.execute('SELECT payload FROM sessions WHERE score=? AND active=1 ORDER BY session',
                               (score,))
        return [self.decode(row[0]) for row in rows]


def require_running(state):
    if state.closed:
        raise DomainError(409, 'session_closed', detail=state.session)


def open_session(db, score, version, session):
    sessions = SessionStore(db)
    if sessions.find(session) is not None:
        raise DomainError(409, 'session_exists', detail=session)
    edition = EditionCatalog(db).current_for(score, session)
    if edition.version != version:
        raise DomainError(409, 'edition_not_current', detail={'requested': version, 'current': edition.version})
    start = edition.order.entrance
    resolve_body_point(edition, start)
    sessions.save(SessionState(session, score, start))
    RunningPlanStore(db).save(session, edition.plan)
    return {'kind': 'opened', 'session': session, 'version': edition.version,
            'point': start, 'plan': edition.plan.payload()}
