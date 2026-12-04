from dataclasses import asdict

from archive.book import BookStore
from manuscript.segments import DomainError


def book(db, identifier):
    return asdict(BookStore(db).get(identifier))


def lookup_entry(db, identifier, seq):
    record = BookStore(db).get(identifier)
    for entry in record.entries:
        if entry.seq == seq:
            return asdict(entry)
    raise DomainError(404, 'entry_not_found', detail={'book': identifier, 'seq': seq})
