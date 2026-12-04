from config import settings
from shared import http_client as h
from shared.assertions import assert_resposta_validacao
from shared.catalog import MOTIVO_FORMATO
from shared.scenarios import corpo_de_tamanho


def test_corpo_de_exatamente_1048576_bytes_nao_e_rejeitado():
    corpo = corpo_de_tamanho(settings.BODY_LIMIT_BYTES)
    assert len(corpo) == 1048576
    resp = h.post_raw(corpo)
    cpf = "a" * (1048576 - len('{"cpf":""}'))
    assert_resposta_validacao(resp, cpf, None, False, MOTIVO_FORMATO)
