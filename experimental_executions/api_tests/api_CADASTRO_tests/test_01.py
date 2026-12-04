from shared import builders as b
from shared.assertions import assert_criado
from shared.http_client import post_usuario


def test_cadastro_com_payload_de_referencia_retorna_201():
    payload = b.payload_valido()
    resp = post_usuario(payload)
    usuario = assert_criado(resp)
    assert usuario["nome"] == payload["nome"]
    assert usuario["data_nascimento"] == payload["data_nascimento"]
    assert usuario["email"] == payload["email"]
