import json
from dataclasses import dataclass

from manuscript.drafts import encode
from production.breaks import validate_breaks
from production.cast import Cast, validate_cast


@dataclass(frozen=True)
class RunningPlan:
    scene_order: tuple[str, ...]
    cast: Cast
    breaks: dict[str, str]

    def payload(self):
        return {'scene_order': list(self.scene_order), 'cast': self.cast.assignments,
                'breaks': self.breaks}

    @classmethod
    def from_payload(cls, payload):
        return cls(tuple(payload['scene_order']), Cast(payload['cast']), payload['breaks'])


def build_running_plan(manuscript, order, roles):
    cast = validate_cast(manuscript['cast'], roles)
    breaks = validate_breaks(manuscript['breaks'], order)
    return RunningPlan(order.ids, cast, breaks)


class RunningPlanStore:
    schema = '''CREATE TABLE IF NOT EXISTS running_plans (
        session TEXT PRIMARY KEY, payload TEXT NOT NULL
    )'''

    def __init__(self, db):
        self.db = db

    def save(self, session, plan):
        self.db.execute('INSERT INTO running_plans (session, payload) VALUES (?, ?)',
                        (session, encode(plan.payload())))

    def load(self, session):
        row = self.db.execute('SELECT payload FROM running_plans WHERE session=?', (session,)).fetchone()
        if row is None:
            raise RuntimeError(f'Missing running plan for {session}')
        return RunningPlan.from_payload(json.loads(row[0]))
