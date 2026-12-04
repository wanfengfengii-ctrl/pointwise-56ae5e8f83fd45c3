import json
from dataclasses import asdict, dataclass

from archive.origins import ArchivedOrigin, freeze_origin
from edition.history import EditionHistory
from manuscript.drafts import encode
from manuscript.segments import DomainError
from reply.origins import REPLY_KINDS, ArchivedReplyOrigin


@dataclass(frozen=True)
class BookEntry:
    session: str
    seq: int
    role: str
    reader: str
    text: str
    invocation: str | None
    origin: ArchivedOrigin

    @classmethod
    def from_payload(cls, payload):
        data = dict(payload)
        origin_data = data['origin']
        if origin_data.get('kind') in REPLY_KINDS:
            data['origin'] = ArchivedReplyOrigin(**origin_data)
        else:
            data['origin'] = ArchivedOrigin(**origin_data)
        return cls(**data)


@dataclass(frozen=True)
class BookRecord:
    book: int
    session: str
    entries: list[BookEntry]


def build_book(db, entries):
    history = EditionHistory(db)
    editions = {}
    frozen = []
    for entry in sorted(entries, key=lambda item: item.seq):
        issuance = entry.origin.issuance
        if issuance not in editions:
            editions[issuance] = history.by_id(issuance)
        origin = freeze_origin(entry, editions[issuance])
        frozen.append(BookEntry(entry.session, entry.seq, entry.role, entry.reader,
                                entry.text, entry.invocation, origin))
    return frozen


class BookStore:
    schema = '''CREATE TABLE IF NOT EXISTS books (
        id INTEGER PRIMARY KEY, session TEXT NOT NULL UNIQUE REFERENCES sessions(session), entries TEXT NOT NULL
    )'''

    def __init__(self, db):
        self.db = db

    @staticmethod
    def decode(row):
        identifier, session, data = row
        return BookRecord(identifier, session, [BookEntry.from_payload(item) for item in json.loads(data)])

    def save(self, session, entries):
        cursor = self.db.execute('INSERT INTO books (session, entries) VALUES (?, ?)',
                                 (session, encode([asdict(item) for item in entries])))
        return BookRecord(cursor.lastrowid, session, entries)

    def get(self, identifier):
        row = self.db.execute('SELECT id, session, entries FROM books WHERE id=?', (identifier,)).fetchone()
        if row is None:
            raise DomainError(404, 'book_not_found', detail=identifier)
        return self.decode(row)

    def for_session(self, session):
        row = self.db.execute('SELECT id, session, entries FROM books WHERE session=?', (session,)).fetchone()
        return self.decode(row) if row is not None else None
