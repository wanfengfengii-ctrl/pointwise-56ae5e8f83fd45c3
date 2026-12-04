import json
from dataclasses import dataclass

from manuscript.segments import DomainError, name


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=False, separators=(',', ':'))


@dataclass(frozen=True)
class Draft:
    identifier: int
    score: str
    version: str
    manuscript: dict
    proof_result: dict | None


class DraftStore:
    schema = '''CREATE TABLE IF NOT EXISTS drafts (
        id INTEGER PRIMARY KEY, score TEXT NOT NULL, version TEXT NOT NULL,
        manuscript TEXT NOT NULL, proof_result TEXT, UNIQUE (score, version)
    )'''

    def __init__(self, db):
        self.db = db

    def get(self, score, version):
        row = self.db.execute(
            'SELECT id, manuscript, proof_result FROM drafts WHERE score=? AND version=?',
            (score, version),
        ).fetchone()
        if row is None:
            raise DomainError(404, 'draft_not_found', detail={'score': score, 'version': version})
        identifier, manuscript, result = row
        return Draft(identifier, score, version, json.loads(manuscript),
                     json.loads(result) if result is not None else None)

    def save(self, manuscript):
        score = name(manuscript.get('score'), 'score')
        version = name(manuscript.get('version'), 'version')
        self.db.execute(
            'INSERT INTO drafts (score, version, manuscript) VALUES (?, ?, ?) '
            'ON CONFLICT (score, version) DO NOTHING',
            (score, version, encode(manuscript)),
        )
        draft = self.get(score, version)
        if encode(draft.manuscript) != encode(manuscript):
            # Object ordering is immaterial except for the order of explicitly declared lists.
            original = json.dumps(draft.manuscript, sort_keys=True)
            submitted = json.dumps(manuscript, sort_keys=True)
            if original != submitted:
                raise DomainError(409, 'draft_conflict', detail={'score': score, 'version': version})
        return draft

    def set_proof_result(self, draft, result):
        self.db.execute('UPDATE drafts SET proof_result=? WHERE id=?', (encode(result), draft.identifier))
