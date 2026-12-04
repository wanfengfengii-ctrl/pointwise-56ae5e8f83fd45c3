from dataclasses import dataclass

from manuscript.segments import DomainError, fields, name


@dataclass(frozen=True)
class SceneOrder:
    ids: tuple[str, ...]
    starts: dict[str, str]
    members: dict[str, str]
    rows: list[dict]

    @property
    def entrance(self):
        return self.starts[self.ids[0]]


def compile_scene_order(scenes, order):
    if not isinstance(scenes, list) or not scenes:
        raise DomainError(422, 'scenes_required', 'scenes')
    if not isinstance(order, list):
        raise DomainError(422, 'scene_order_required', 'scene_order')
    declared = {}
    for number, raw in enumerate(scenes, 1):
        position = {'scene_row': number}
        scene = fields(raw, ('id', 'segments'), position=position)
        key = name(scene['id'], position)
        if key in declared:
            raise DomainError(422, 'duplicate_scene', position, key)
        if not isinstance(scene['segments'], list) or not scene['segments']:
            raise DomainError(422, 'empty_scene', key)
        declared[key] = scene['segments']
    ids = tuple(name(key, 'scene_order') for key in order)
    if len(ids) != len(declared) or set(ids) != declared.keys():
        raise DomainError(422, 'invalid_scene_order', 'scene_order')
    starts, members, rows = {}, {}, []
    for key in ids:
        for number, row in enumerate(declared[key], 1):
            position = {'scene': key, 'row': number}
            if not isinstance(row, dict) or 'point' not in row:
                raise DomainError(422, 'point_required', position)
            point = name(row['point'], position)
            if point in members:
                raise DomainError(422, 'duplicate_point', position, point)
            starts.setdefault(key, point)
            members[point] = key
            rows.append(row)
    return SceneOrder(ids, starts, members, rows)


def scene_at(order, point):
    return order.members.get(point)
