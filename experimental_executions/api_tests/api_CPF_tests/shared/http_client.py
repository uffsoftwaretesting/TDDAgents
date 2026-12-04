import json
import socket
import ssl
from dataclasses import dataclass, field
from urllib.parse import urlparse

import requests
from requests.structures import CaseInsensitiveDict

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


def post_cpf(payload, *, headers=None, params=None):
    h = {"Content-Type": "application/json"}
    if headers:
        h.update(headers)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return request("POST", settings.PATH_VALIDACAO, headers=h, params=params, body=body)


def validar(cpf, **kw):
    return post_cpf({"cpf": cpf}, **kw)


def post_raw(body, content_type="application/json", *, headers=None, params=None, path=None):
    h = {}
    if content_type is not None:
        h["Content-Type"] = content_type
    if headers:
        h.update(headers)
    return request("POST", path or settings.PATH_VALIDACAO, headers=h, params=params, body=body)


def get(path, *, headers=None, params=None, allow_redirects=False):
    return request("GET", path, headers=headers, params=params, allow_redirects=allow_redirects)


def try_json(resp):
    try:
        return resp.json()
    except ValueError:
        return None


@dataclass
class RawResponse:
    status: int
    headers: dict = field(default_factory=dict)
    body: bytes = b""
    raw: bytes = b""

    @property
    def status_code(self):
        return self.status

    @property
    def text(self):
        return self.body.decode("utf-8", errors="replace")

    def json(self):
        return json.loads(self.body.decode("utf-8"))


def _destino():
    p = urlparse(settings.BASE_URL)
    porta = p.port or (443 if p.scheme == "https" else 80)
    return p.scheme, p.hostname, porta, p.netloc


def host_header():
    return _destino()[3]


def _parse(dados):
    cab, _, corpo = dados.partition(b"\r\n\r\n")
    linhas = cab.split(b"\r\n")
    partes = linhas[0].split(b" ", 2)
    assert len(partes) >= 2 and partes[0].startswith(b"HTTP/"), f"resposta não HTTP: {dados[:200]!r}"
    status = int(partes[1])
    headers = CaseInsensitiveDict()
    for l in linhas[1:]:
        if b":" in l:
            k, v = l.split(b":", 1)
            headers[k.strip().lower().decode("latin-1")] = v.strip().decode("latin-1")
    if headers.get("transfer-encoding", "").lower() == "chunked":
        corpo = _dechunk(corpo)
    return RawResponse(status, headers, corpo, dados)


def _dechunk(b):
    out = b""
    while b:
        tam, _, resto = b.partition(b"\r\n")
        try:
            n = int(tam.split(b";")[0], 16)
        except ValueError:
            break
        if n == 0:
            break
        out += resto[:n]
        b = resto[n + 2 :]
    return out


def raw_http(request_bytes, *, timeout=None):
    esquema, host, porta, _ = _destino()
    timeout = timeout or settings.HTTP_TIMEOUT
    s = socket.create_connection((host, porta), timeout=timeout)
    try:
        if esquema == "https":
            s = ssl.create_default_context().wrap_socket(s, server_hostname=host)
        try:
            s.sendall(request_bytes)
        except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
            pass
        dados = b""
        try:
            while True:
                bloco = s.recv(65536)
                if not bloco:
                    break
                dados += bloco
                if b"\r\n\r\n" in dados and _resposta_completa(dados):
                    break
        except (ConnectionResetError, socket.timeout):
            if not dados:
                raise
        return _parse(dados)
    finally:
        try:
            s.close()
        except OSError:
            pass


def _resposta_completa(dados):
    cab, _, corpo = dados.partition(b"\r\n\r\n")
    cab_l = cab.lower()
    if b"transfer-encoding: chunked" in cab_l:
        return corpo.endswith(b"0\r\n\r\n")
    for l in cab_l.split(b"\r\n"):
        if l.startswith(b"content-length:"):
            return len(corpo) >= int(l.split(b":", 1)[1])
    return False


def montar_requisicao(metodo="POST", caminho=None, *, cabecalhos=None, corpo=b"", content_length="auto", fechar=True):
    if isinstance(corpo, str):
        corpo = corpo.encode("utf-8")
    caminho = caminho or settings.PATH_VALIDACAO
    linhas = [f"{metodo} {caminho} HTTP/1.1", f"Host: {host_header()}"]
    for k, v in cabecalhos or []:
        linhas.append(f"{k}: {v}")
    if content_length == "auto":
        if corpo or metodo in ("POST", "PUT", "PATCH"):
            linhas.append(f"Content-Length: {len(corpo)}")
    elif content_length is not None:
        linhas.append(f"Content-Length: {content_length}")
    if fechar:
        linhas.append("Connection: close")
    return ("\r\n".join(linhas) + "\r\n\r\n").encode("latin-1") + corpo
