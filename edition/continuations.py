from dataclasses import dataclass

from manuscript.segments import DomainError, ReadingPoint
from production.plan import RunningPlan


@dataclass(frozen=True)
class ContinuationNeeds:
    session: str
    plan: RunningPlan
    body_point: str | None
    talk_points: tuple[ReadingPoint, ...]


def resolve_body_point(edition, point):
    if point is None:
        return None
    if point not in edition.proof['body_points']:
        raise DomainError(409, 'continuation_conflict', {'owner': None, 'point': point})
    return edition.index.body[point]


def resolve_talk_point(edition, owner, point):
    if point is None:
        return None
    segment = edition.index.sections.get(owner, {}).get(point)
    if segment is None:
        raise DomainError(409, 'continuation_conflict', {'owner': owner, 'point': point})
    return segment


def check_active_points(candidate, demands):
    for demand in demands:
        try:
            resolve_body_point(candidate, demand.body_point)
            for point in demand.talk_points:
                resolve_talk_point(candidate, point.owner, point.point)
        except DomainError as error:
            raise DomainError(error.status, error.code, error.position,
                              {'session': demand.session}) from error
        missing_roles = sorted(candidate.proof['roles'].keys() - demand.plan.cast.assignments.keys())
        if candidate.order.ids != demand.plan.scene_order or missing_roles:
            raise DomainError(409, 'running_plan_conflict', detail={
                'session': demand.session, 'missing_roles': missing_roles,
                'scene_order': list(demand.plan.scene_order),
            })
