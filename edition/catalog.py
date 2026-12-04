from edition.history import EditionHistory
from manuscript.segments import DomainError


class EditionCatalog:
    schema = '''CREATE TABLE IF NOT EXISTS current_editions (
        score TEXT NOT NULL, scope TEXT NOT NULL, issuance INTEGER NOT NULL REFERENCES editions(id),
        PRIMARY KEY (score, scope)
    )'''

    def __init__(self, db):
        self.db = db
        self.history = EditionHistory(db)

    def get(self, score, version, scope=None):
        return self.history.get(score, version, scope)

    def has_override(self, score, session):
        row = self.db.execute('SELECT 1 FROM current_editions WHERE score=? AND scope=?',
                              (score, session)).fetchone()
        return row is not None

    def current_for(self, score, session=None):
        scope = session or ''
        row = self.db.execute(
            "SELECT issuance FROM current_editions WHERE score=? AND scope IN ('', ?) "
            'ORDER BY (scope=?) DESC LIMIT 1', (score, scope, scope),
        ).fetchone()
        if row is None:
            raise DomainError(404, 'edition_not_found', detail={'score': score, 'session': session})
        return self.history.by_id(row[0])

    def activate(self, edition):
        self.db.execute(
            'INSERT INTO current_editions (score, scope, issuance) VALUES (?, ?, ?) '
            'ON CONFLICT (score, scope) DO UPDATE SET issuance=excluded.issuance',
            (edition.score, edition.scope, edition.issuance),
        )
