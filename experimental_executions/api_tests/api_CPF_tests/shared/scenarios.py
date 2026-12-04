from config import settings
from shared import http_client as h
from shared.catalog import (
    ERRO_CONTENT_TYPE,
    ERRO_JSON_MALFORMADO,
    ERRO_OBRIGATORIO,
    ERRO_PAYLOAD_GRANDE,
    ERRO_PAYLOAD_INVALIDO,
    ERRO_ROTA,
    ERRO_TIPO,
    ERRO_VAZIO,
)


def corpo_de_tamanho(n):
    pad = n - len('{"cpf":""}')
    assert pad >= 0
    corpo = b'{"cpf":"' + b"a" * pad + b'"}'
    assert len(corpo) == n
    return corpo


def _grande():
    return h.post_raw(corpo_de_tamanho(settings.BODY_LIMIT_BYTES + 1))


PROVOCADORES = {
    ERRO_JSON_MALFORMADO: lambda: h.post_raw('{"cpf": "52998224725"'),
    ERRO_ROTA: lambda: h.get("/inexistente"),
    ERRO_PAYLOAD_GRANDE: _grande,
    ERRO_CONTENT_TYPE: lambda: h.post_raw('{"cpf":"52998224725"}', content_type="text/plain"),
    ERRO_PAYLOAD_INVALIDO: lambda: h.post_raw("[]"),
    ERRO_OBRIGATORIO: lambda: h.post_raw("{}"),
    ERRO_VAZIO: lambda: h.post_raw('{"cpf":""}'),
    ERRO_TIPO: lambda: h.post_raw('{"cpf":52998224725}'),
}


def provocar(codigo):
    return PROVOCADORES[codigo]()
