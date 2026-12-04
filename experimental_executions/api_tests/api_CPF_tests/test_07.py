import pytest

from shared.assertions import assert_resposta_validacao
from shared.http_client import validar


@pytest.mark.parametrize(
    "cpf, normalizado, motivo",
    [
        pytest.param("1111111111", None, "FORMATO_INVALIDO", id="1111111111"),
    ],
)
def test_primeiro_criterio_nao_atendido_determina_o_motivo(cpf, normalizado, motivo):
    assert_resposta_validacao(validar(cpf), cpf, normalizado, False, motivo)
