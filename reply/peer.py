import json
from contextlib import closing
from http.client import HTTPConnection

from manuscript.drafts import encode


class PeerError(Exception):
    """嘉宾席暂时无法核回（连接失败或非预期应答），主台应返回 202 待核。"""

    def __init__(self, message, status=None, payload=None):
        super().__init__(message)
        self.status = status
        self.payload = payload


def _request(method, port, path, body, timeout=5):
    try:
        with closing(HTTPConnection('127.0.0.1', port, timeout=timeout)) as client:
            if method == 'GET':
                client.request('GET', path)
            else:
                client.request('POST', path, encode(body).encode('utf-8'),
                               {'Content-Type': 'application/json'})
            response = client.getresponse()
            raw = response.read().decode('utf-8')
            payload = json.loads(raw) if raw else {}
            return response.status, payload
    except (OSError, ValueError, json.JSONDecodeError) as error:
        raise PeerError(str(error)) from error


def peer_call(port, path, body, timeout=5):
    """向环回上的另一端发 JSON POST，返回 (status, payload)。连接异常转 PeerError。"""
    return _request('POST', port, path, body, timeout)


def peer_get(port, path, timeout=5):
    """向环回上的另一端发只读 GET，返回 (status, payload)。连接异常转 PeerError。"""
    return _request('GET', port, path, None, timeout)
