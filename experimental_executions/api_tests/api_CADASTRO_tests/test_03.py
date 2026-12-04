from shared import builders as b
from shared.assertions import assert_dados_invalidos, assert_email_nao_cadastrado
from shared.http_client import post_usuario


def test_422_nao_cria_registro_para_o_email_informado():
    email = b.email_unico()
    resp = post_usuario(b.payload_valido(email=email, nome="A"))
    assert_dados_invalidos(resp, ("nome", "TAMANHO_INVALIDO"))
    assert_email_nao_cadastrado(email)
