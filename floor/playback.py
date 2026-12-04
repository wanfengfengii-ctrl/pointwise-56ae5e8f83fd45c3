import json
from dataclasses import asdict, dataclass

from manuscript.drafts import encode
from manuscript.segments import TextOrigin
from reply.origins import REPLY_KINDS, ReplyOrigin


@dataclass(frozen=True)
class SpokenEntry:
    session: str
    seq: int
    role: str
    reader: str
    text: str
    invocation: str | None
    origin: TextOrigin

    def payload(self):
        return {'kind': 'spoken', **asdict(self)}

    @classmethod
    def decode(cls, value):
        data = json.loads(value)
        origin_data = data['origin']
        if origin_data.get('kind') in REPLY_KINDS:
            data['origin'] = ReplyOrigin(**origin_data)
        else:
            data['origin'] = TextOrigin(**origin_data)
        return cls(**data)


class PlaybackLog:
    schema = '''CREATE TABLE IF NOT EXISTS playback (
        session TEXT NOT NULL REFERENCES sessions(session), seq INTEGER NOT NULL,
        payload TEXT NOT NULL, PRIMARY KEY (session, seq)
    )'''

    def __init__(self, db):
        self.db = db

    def append(self, session, role, reader, text, invocation, origin):
        seq = self.db.execute('SELECT COALESCE(MAX(seq), 0) + 1 FROM playback WHERE session=?',
                              (session,)).fetchone()[0]
        entry = SpokenEntry(session, seq, role, reader, text, invocation, origin)
        self.db.execute('INSERT INTO playback (session, seq, payload) VALUES (?, ?, ?)',
                        (session, seq, encode(asdict(entry))))
        return entry

    def get(self, session, seq):
        row = self.db.execute('SELECT payload FROM playback WHERE session=? AND seq=?',
                              (session, seq)).fetchone()
        return None if row is None else SpokenEntry.decode(row[0])

    def entries_for(self, session):
        rows = self.db.execute('SELECT payload FROM playback WHERE session=? ORDER BY seq', (session,))
        return [SpokenEntry.decode(row[0]) for row in rows]
