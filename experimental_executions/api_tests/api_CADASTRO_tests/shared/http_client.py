import json

import requests

from config import settings


def url(path):
    return settings.BASE_URL + path


def request(method, path, *, headers=None, params=None, body=None, allow_redirects=False):
    if isinstance(body, str):
        body = body.encode("utf-8")
    return requests.request(
        method,
        url(path),
        headers=headers,
        params=params,
        data=body,
        timeout=settings.HTTP_TIMEOUT,
        allow_redirects=allow_redirects,
    )


def post_usuario(payload, *, headers=None, params=None):
    h = {"Content-Type": "application/json"}
    if headers:
        h.update(headers)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return request("POST", settings.PATH_USUARIOS, headers=h, params=params, body=body)


def post_raw(body, content_type="application/json", *, headers=None, params=None, path=None):
    h = {}
    if content_type is not None:
        h["Content-Type"] = content_type
    if headers:
        h.update(headers)
    return request("POST", path or settings.PATH_USUARIOS, headers=h, params=params, body=body)


def get(path, *, headers=None, params=None, allow_redirects=False):
    return request("GET", path, headers=headers, params=params, allow_redirects=allow_redirects)


def try_json(resp):
    try:
        return resp.json()
    except ValueError:
        return None
