from dataclasses import asdict, dataclass

from edition.catalog import EditionCatalog
from edition.continuations import check_active_points
from edition.history import EditionHistory, EditionSnapshot
from manuscript.proof import get_passed_proof


@dataclass(frozen=True)
class PublishResult:
    issuance: int
    score: str
    version: str
    session: str | None
    proof: int

    def payload(self):
        return asdict(self)


def publish(db, score, version, scope, demands):
    history = EditionHistory(db)
    existing = history.find(score, version, scope)
    if existing is not None:
        return PublishResult(**existing.summary())
    draft, checked = get_passed_proof(db, score, version)
    candidate = EditionSnapshot(None, score, version, scope, draft.manuscript, checked.payload())
    check_active_points(candidate, demands)
    issued = history.retain(candidate)
    EditionCatalog(db).activate(issued)
    return PublishResult(**issued.summary())
