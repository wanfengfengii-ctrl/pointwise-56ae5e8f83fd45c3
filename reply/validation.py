from manuscript.segments import DomainError


def check_fields(value, required, optional=()):
    if not isinstance(value, dict):
        raise DomainError(400, 'invalid_param', detail='object')
    missing = set(required) - value.keys()
    extra = value.keys() - set(required) - set(optional)
    if missing or extra:
        raise DomainError(400, 'invalid_param',
                          detail={'missing': sorted(missing), 'extra': sorted(extra)})
    return value


def require_name(value, position):
    if (not isinstance(value, str) or not 1 <= len(value) <= 80
            or value != value.strip() or not value.isprintable()):
        raise DomainError(400, 'invalid_param', detail=position)
    return value


def require_text(value, position):
    if not isinstance(value, str) or not value.strip():
        raise DomainError(400, 'invalid_param', detail=position)
    return value


def require_positive_int(value, position):
    if type(value) is int:
        if value < 1:
            raise DomainError(400, 'invalid_param', detail=position)
        return value
    # 查询参数均为字符串，沿用原服务对正整数查询值的宽容解析。
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 18:
        return int(value)
    raise DomainError(400, 'invalid_param', detail=position)


def require_port(value, position):
    if type(value) is not int or not 1 <= value <= 65535:
        raise DomainError(400, 'invalid_param', detail=position)
    return value
