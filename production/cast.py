from dataclasses import dataclass

from manuscript.segments import DomainError, name


@dataclass(frozen=True)
class Cast:
    assignments: dict[str, str]


def validate_cast(assignments, required):
    if not isinstance(assignments, dict):
        raise DomainError(422, 'cast_required', 'cast')
    cast = Cast({name(role, 'cast'): name(reader, {'role': role})
                 for role, reader in assignments.items()})
    for role, location in required.items():
        if role not in cast.assignments:
            raise DomainError(422, 'missing_role', location, role)
    return cast


def reader_for(cast, role):
    return cast.assignments.get(role)
