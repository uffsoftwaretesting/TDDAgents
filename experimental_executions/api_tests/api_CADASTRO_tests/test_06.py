import pytest

from shared import builders as b
from shared.assertions import assert_criado, assert_email_duplicado
from shared.http_client import post_usuario


@pytest.mark.parametrize(
    "variacao",
    [
        pytest.param(lambda e: e.upper(), id="maiusculas"),
    ],
)
def test_variacoes_de_caixa_e_espacos_sao_o_mesmo_email(variacao):
    email = b.email_unico("Maria.Silva").lower()
    assert_criado(post_usuario(b.payload_valido(email=email)))
    assert_email_duplicado(post_usuario(b.payload_valido(email=variacao(email))))
