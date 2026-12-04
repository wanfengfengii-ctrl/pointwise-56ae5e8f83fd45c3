from dataclasses import dataclass

from manuscript.calls import CallSite, Talk, index_call_sites, resolve_call_site
from manuscript.segments import DomainError, ReadingPoint, index_segments, name


@dataclass(frozen=True)
class ScoreIndex:
    sections: dict
    talks: dict
    sites: dict

    @property
    def body(self):
        return self.sections[None]


@dataclass(frozen=True)
class WalkStep:
    kind: str
    owner: str | None
    point: str
    segment: str | int
    role: str
    text: str | None = None
    call: str | None = None
    talk: str | None = None
    resume: str | None = None


@dataclass(frozen=True)
class WalkResult:
    steps: list[WalkStep]
    body_points: list[str]
    roles: dict[str, dict]


def index_score(body_rows, raw_talks):
    if not isinstance(raw_talks, dict):
        raise DomainError(422, 'talks_required', 'talks')
    talks = {}
    sections = {None: index_segments(body_rows, None)}
    for key, rows in raw_talks.items():
        owner = name(key, 'talks')
        sections[owner] = index_segments(rows, owner)
        talks[owner] = Talk(owner, sections[owner])
    return ScoreIndex(sections, talks, index_call_sites(sections))


def execution_edges(index):
    edges, roles = {}, {}
    for owner, section in index.sections.items():
        for segment in section.values():
            location = segment.location
            site = resolve_call_site(index.sites, segment)
            if site is None:
                roles.setdefault(segment.role, location.location())
                outgoing = [ReadingPoint(owner, segment.following)]
            else:
                if site.talk not in index.talks:
                    raise DomainError(422, 'missing_talk', location.location(), site.talk)
                if site.continuation.point is not None and site.continuation.point not in section:
                    raise DomainError(422, 'missing_continuation', location.location(),
                                      site.continuation.location())
                outgoing = [index.talks[site.talk].entrance, site.continuation]
                roles.setdefault(site.role, location.location())
            edges[location] = [target for target in outgoing if target.point is not None]
    return edges, roles


def verify_exit_paths(edges):
    finished = set()
    for start in edges:
        if start in finished:
            continue
        visiting = {start}
        stack = [(start, iter(edges[start]))]
        while stack:
            point, successors = stack[-1]
            target = next(successors, None)
            if target is None:
                stack.pop()
                visiting.remove(point)
                finished.add(point)
            elif target in visiting:
                raise DomainError(422, 'cycle', point.location(), target.location())
            elif target not in finished:
                visiting.add(target)
                stack.append((target, iter(edges[target])))


def call_step(site, kind):
    source = site.source
    return WalkStep(kind, source.location.owner, source.location.point, source.identifier,
                    site.role, site.text if kind == 'return' else None,
                    site.identifier, site.talk, site.continuation.point)


def walk_score(index, entrance):
    edges, roles = execution_edges(index)
    verify_exit_paths(edges)
    steps = []
    pending = [ReadingPoint(None, entrance)]
    while pending:
        task = pending.pop()
        if isinstance(task, CallSite):
            steps.append(call_step(task, 'return'))
        elif task.point is not None:
            segment = index.sections[task.owner][task.point]
            site = resolve_call_site(index.sites, segment)
            if site is not None:
                steps.append(call_step(site, 'enter'))
                pending.extend((site.continuation, site, index.talks[site.talk].entrance))
            else:
                kind = 'body' if task.owner is None else 'talk'
                steps.append(WalkStep(kind, task.owner, task.point, segment.identifier,
                                      segment.role, segment.text))
                pending.append(ReadingPoint(task.owner, segment.following))
        if len(steps) > 20_000:
            raise DomainError(422, 'walk_too_long', 'steps', 20_000)
    return WalkResult(steps, list(index.body), roles)
