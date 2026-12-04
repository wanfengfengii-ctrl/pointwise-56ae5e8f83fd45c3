from dataclasses import dataclass


class DomainError(Exception):
    def __init__(self, status, code, position=None, detail=None):
        super().__init__(code)
        self.status = status
        self.code = code
        self.position = position
        self.detail = detail

    def payload(self):
        result = {'code': self.code}
        if self.position is not None:
            result['position'] = self.position
        if self.detail is not None:
            result['detail'] = self.detail
        return result


def fields(value, required, optional=(), position=None):
    if not isinstance(value, dict):
        raise DomainError(422, 'object_required', position)
    missing = set(required) - value.keys()
    extra = value.keys() - set(required) - set(optional)
    if missing or extra:
        raise DomainError(422, 'invalid_fields', position,
                          {'missing': sorted(missing), 'extra': sorted(extra)})
    return value


def name(value, position):
    if (not isinstance(value, str) or not 1 <= len(value) <= 80
            or value != value.strip() or not value.isprintable()):
        raise DomainError(422, 'invalid_name', position)
    return value


def spoken_text(value, position):
    if not isinstance(value, str) or not value.strip():
        raise DomainError(422, 'missing_text', position)
    return value


@dataclass(frozen=True)
class ReadingPoint:
    owner: str | None
    point: str | None

    def location(self):
        return {'owner': self.owner, 'point': self.point}


@dataclass(frozen=True)
class TextOrigin:
    score: str
    version: str
    issuance: int
    owner: str | None
    point: str
    segment: str | int
    kind: str


@dataclass(frozen=True)
class Segment:
    location: ReadingPoint
    identifier: str | int
    following: str | None
    role: str | None
    text: str | None
    call: dict | None


def index_segments(rows, owner):
    if not isinstance(rows, list):
        raise DomainError(422, 'segments_required', {'owner': owner})
    parsed = []
    identifiers = set()
    points = set()
    for number, row in enumerate(rows, 1):
        position = {'owner': owner, 'row': number}
        data = fields(row, ('point', 'id'), ('call', 'role', 'text'), position)
        point = name(data['point'], position)
        location = ReadingPoint(owner, point)
        segment_id = data['id']
        if type(segment_id) is not int:
            name(segment_id, location.location())
        if point in points or segment_id in identifiers:
            raise DomainError(422, 'duplicate_segment', location.location())
        points.add(point)
        identifiers.add(segment_id)
        if 'call' in data:
            fields(data, ('point', 'id', 'call'), position=location.location())
            parsed.append((location, segment_id, None, None, data['call']))
        else:
            fields(data, ('point', 'id', 'role', 'text'), position=location.location())
            role = name(data['role'], location.location())
            text = spoken_text(data['text'], location.location())
            parsed.append((location, segment_id, role, text, None))
    result = {}
    for offset, (location, segment_id, role, text, call) in enumerate(parsed):
        following = parsed[offset + 1][0].point if offset + 1 < len(parsed) else None
        if call is None and role is None:
            raise DomainError(422, 'object_required', location.location())
        result[location.point] = Segment(location, segment_id, following, role, text, call)
    return result
