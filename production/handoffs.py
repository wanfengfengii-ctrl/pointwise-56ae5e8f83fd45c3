from manuscript.segments import DomainError
from production.cast import reader_for


def resolve_next_reader(plan, required_role):
    reader = reader_for(plan.cast, required_role)
    if reader is None:
        raise DomainError(409, 'unassigned_role', detail=required_role)
    return reader


def authorize_handoff(plan, required_role, supplied_role):
    if required_role is not None and supplied_role != required_role:
        raise DomainError(409, 'wrong_role', detail={'expected': required_role})
    return resolve_next_reader(plan, supplied_role)
