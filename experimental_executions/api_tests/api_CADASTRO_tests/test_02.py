from shared.assertions import assert_dados_invalidos
from shared.http_client import post_usuario


def test_quatro_campos_invalidos_geram_quatro_detalhes_em_ordem_canonica():
    payload = {"nome": "A", "data_nascimento": "2023-02-29", "email": "x", "senha": "123"}
    resp = post_usuario(payload)
    assert_dados_invalidos(
        resp,
        ("nome", "TAMANHO_INVALIDO"),
        ("data_nascimento", "DATA_INEXISTENTE"),
        ("email", "FORMATO_INVALIDO"),
        ("senha", "TAMANHO_INVALIDO"),
    )
