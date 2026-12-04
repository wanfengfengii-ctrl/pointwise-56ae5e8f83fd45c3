from dataclasses import asdict, dataclass

from manuscript.drafts import DraftStore
from manuscript.segments import DomainError, fields
from manuscript.walk import index_score, walk_score
from production.plan import build_running_plan
from production.scene_order import compile_scene_order


@dataclass(frozen=True)
class ProofResult:
    proof: int
    score: str
    version: str
    passed: bool
    steps: list[dict]
    body_points: list[str]
    roles: dict[str, dict]
    plan: dict | None
    error: dict | None

    def payload(self):
        return asdict(self)


def proof(db, submission):
    fields(submission, ('score', 'version', 'scenes', 'scene_order', 'talks', 'cast', 'breaks'))
    store = DraftStore(db)
    draft = store.save(submission)
    if draft.proof_result is not None:
        return ProofResult(**draft.proof_result)
    manuscript = draft.manuscript
    try:
        order = compile_scene_order(manuscript['scenes'], manuscript['scene_order'])
        index = index_score(order.rows, manuscript['talks'])
        result = walk_score(index, order.entrance)
        plan = build_running_plan(manuscript, order, result.roles)
        checked = ProofResult(draft.identifier, draft.score, draft.version, True,
                              [asdict(step) for step in result.steps], result.body_points,
                              result.roles, plan.payload(), None)
    except DomainError as error:
        checked = ProofResult(draft.identifier, draft.score, draft.version,
                              False, [], [], {}, None, error.payload())
    store.set_proof_result(draft, checked.payload())
    return checked


def get_passed_proof(db, score, version):
    draft = DraftStore(db).get(score, version)
    if not draft.proof_result or not draft.proof_result['passed']:
        raise DomainError(409, 'proof_required', detail={'score': score, 'version': version})
    return draft, ProofResult(**draft.proof_result)
