from dataclasses import asdict, dataclass

from manuscript.calls import resolve_call_site
from manuscript.segments import TextOrigin
from reply.origins import freeze_reply_origin, is_reply_origin


@dataclass(frozen=True)
class ArchivedOrigin(TextOrigin):
    proof: int


def freeze_origin(entry, edition):
    origin = entry.origin
    if is_reply_origin(origin):
        # 问答实读不落在稿本段上，锚定提问所在正式稿的校样，保留问答自身原执。
        return freeze_reply_origin(origin, edition.proof['proof'])
    segment = edition.index.sections.get(origin.owner, {}).get(origin.point)
    if segment is None or edition.origin(segment, origin.kind) != origin:
        raise RuntimeError(f'Missing original location for playback {entry.session}/{entry.seq}')
    if origin.kind == 'return':
        site = resolve_call_site(edition.index.sites, segment)
        if site is None:
            raise RuntimeError(f'Missing original call for playback {entry.session}/{entry.seq}')
        expected_text, expected_role = site.text, site.role
    else:
        expected_text, expected_role = segment.text, segment.role
    if (expected_text, expected_role) != (entry.text, entry.role):
        raise RuntimeError(f'Original text disagrees with playback {entry.session}/{entry.seq}')
    return ArchivedOrigin(**asdict(origin), proof=edition.proof['proof'])
