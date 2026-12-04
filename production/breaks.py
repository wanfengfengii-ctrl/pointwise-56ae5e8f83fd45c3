from dataclasses import dataclass

from manuscript.segments import DomainError, name
from production.scene_order import scene_at


@dataclass(frozen=True)
class BreakPoint:
    identifier: str
    scene: str
    point: str


@dataclass(frozen=True)
class BreakProgress:
    reported: tuple[str, ...] = ()


def validate_breaks(value, order):
    if not isinstance(value, dict):
        raise DomainError(422, 'breaks_required', 'breaks')
    markers = {}
    used = set()
    for scene, identifier in value.items():
        if scene not in order.starts:
            raise DomainError(422, 'unknown_break_scene', 'breaks', scene)
        marker = name(identifier, {'break_scene': scene})
        if marker in used:
            raise DomainError(422, 'duplicate_break', 'breaks', marker)
        markers[scene] = marker
        used.add(marker)
    return markers


def find_break(breaks, progress, order, point):
    scene = scene_at(order, point)
    marker = breaks.get(scene)
    if marker is not None and marker not in progress.reported and point == order.starts[scene]:
        return BreakPoint(marker, scene, point)
    return None


def mark_reported(progress, stop):
    if stop.identifier in progress.reported:
        return progress
    return BreakProgress((*progress.reported, stop.identifier))
