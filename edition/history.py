import json
from dataclasses import dataclass
from functools import cached_property

from manuscript.drafts import encode
from manuscript.segments import DomainError, TextOrigin
from manuscript.walk import index_score
from production.plan import RunningPlan
from production.scene_order import compile_scene_order


@dataclass(frozen=True)
class EditionSnapshot:
    issuance: int | None
    score: str
    version: str
    scope: str
    manuscript: dict
    proof: dict

    @cached_property
    def order(self):
        return compile_scene_order(self.manuscript['scenes'], self.manuscript['scene_order'])

    @cached_property
    def index(self):
        return index_score(self.order.rows, self.manuscript['talks'])

    @cached_property
    def plan(self):
        return RunningPlan.from_payload(self.proof['plan'])

    def origin(self, segment, kind):
        if self.issuance is None:
            raise RuntimeError('Cannot attribute text to an unissued edition')
        return TextOrigin(self.score, self.version, self.issuance, segment.location.owner,
                          segment.location.point, segment.identifier, kind)

    def summary(self):
        return {'issuance': self.issuance, 'score': self.score, 'version': self.version,
                'session': self.scope or None, 'proof': self.proof['proof']}

    def payload(self):
        return {**self.summary(), 'manuscript': self.manuscript, 'calibration': self.proof}


class EditionHistory:
    schema = '''CREATE TABLE IF NOT EXISTS editions (
        id INTEGER PRIMARY KEY, score TEXT NOT NULL, version TEXT NOT NULL, scope TEXT NOT NULL,
        manuscript TEXT NOT NULL, proof TEXT NOT NULL, UNIQUE (score, version, scope)
    )'''
    columns = 'id, score, version, scope, manuscript, proof'

    def __init__(self, db):
        self.db = db

    @staticmethod
    def decode(row):
        identifier, score, version, scope, manuscript, proof = row
        return EditionSnapshot(identifier, score, version, scope, json.loads(manuscript), json.loads(proof))

    def retain(self, candidate):
        cursor = self.db.execute(
            'INSERT INTO editions (score, version, scope, manuscript, proof) VALUES (?, ?, ?, ?, ?)',
            (candidate.score, candidate.version, candidate.scope,
             encode(candidate.manuscript), encode(candidate.proof)),
        )
        return self.by_id(cursor.lastrowid)

    def find(self, score, version, scope=None):
        if scope is None:
            clause, args = 'score=? AND version=?', (score, version)
        else:
            clause, args = 'score=? AND version=? AND scope=?', (score, version, scope)
        row = self.db.execute(f'SELECT {self.columns} FROM editions WHERE {clause} ORDER BY id LIMIT 1',
                              args).fetchone()
        return None if row is None else self.decode(row)

    def get(self, score, version, scope=None):
        result = self.find(score, version, scope)
        if result is None:
            raise DomainError(404, 'edition_not_found', detail={'score': score, 'version': version})
        return result

    def by_id(self, issuance):
        row = self.db.execute(f'SELECT {self.columns} FROM editions WHERE id=?', (issuance,)).fetchone()
        if row is None:
            raise DomainError(404, 'edition_not_found', detail={'issuance': issuance})
        return self.decode(row)
