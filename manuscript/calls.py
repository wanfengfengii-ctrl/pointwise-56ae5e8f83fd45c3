from dataclasses import dataclass

from manuscript.segments import DomainError, ReadingPoint, Segment, fields, name, spoken_text


@dataclass(frozen=True)
class Talk:
    identifier: str
    segments: dict[str, Segment]

    @property
    def entrance(self):
        return ReadingPoint(self.identifier, next(iter(self.segments), None))


@dataclass(frozen=True)
class CallSite:
    identifier: str
    source: Segment
    talk: str
    continuation: ReadingPoint
    role: str
    text: str


def index_call_sites(sections):
    sites = {}
    for owner, segments in sections.items():
        for segment in segments.values():
            if segment.call is None:
                continue
            position = segment.location.location()
            raw = fields(segment.call, ('id', 'talk', 'return_to', 'role', 'return_text'),
                         position=position)
            identifier = name(raw['id'], position)
            if identifier in sites:
                raise DomainError(422, 'duplicate_call', position, identifier)
            target = name(raw['talk'], position)
            resume = raw['return_to']
            if resume is not None:
                name(resume, position)
            sites[identifier] = CallSite(
                identifier, segment, target, ReadingPoint(owner, resume),
                name(raw['role'], position), spoken_text(raw['return_text'], position),
            )
    return sites


def resolve_call_site(sites, segment):
    if segment is None or segment.call is None:
        return None
    return sites[segment.call['id']]
