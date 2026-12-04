from dataclasses import dataclass

from manuscript.segments import TextOrigin

# 实读种类（origin.kind）
KIND_ANSWER = 'reply_answer'
KIND_WITHDRAW = 'reply_withdraw'
REPLY_KINDS = (KIND_ANSWER, KIND_WITHDRAW)

# 实读发声端（origin.source）
SOURCE_MAIN = 'main'
SOURCE_DEVICE = 'device'

# 本轮状态
STATUS_OPEN = 'open'          # 已开单，尚未结清
STATUS_ANSWERED = 'answered'  # 两句答语均已核回
STATUS_WITHDRAWN = 'withdrawn'  # 撤问辞已实读并核回
SETTLED_STATUSES = (STATUS_ANSWERED, STATUS_WITHDRAWN)


@dataclass(frozen=True)
class ReplyOrigin(TextOrigin):
    source: str
    slot: int
    device: str
    reply_kind: str
    part: int | None
    peer_request: str | None


@dataclass(frozen=True)
class ArchivedReplyOrigin:
    # 字段与 archive.origins.ArchivedOrigin 对齐，另加问答原执字段。
    score: str
    version: str
    issuance: int
    owner: str | None
    point: str
    segment: str | int
    kind: str
    proof: int
    source: str
    slot: int
    device: str
    reply_kind: str
    part: int | None
    peer_request: str | None


def is_reply_origin(origin):
    return getattr(origin, 'kind', None) in REPLY_KINDS


def freeze_reply_origin(origin, proof):
    return ArchivedReplyOrigin(
        score=origin.score, version=origin.version, issuance=origin.issuance,
        owner=origin.owner, point=origin.point, segment=origin.segment, kind=origin.kind,
        proof=proof, source=origin.source, slot=origin.slot, device=origin.device,
        reply_kind=origin.reply_kind, part=origin.part, peer_request=origin.peer_request,
    )
