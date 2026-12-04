import pytest

from shared.assertions import assert_resposta_validacao
from shared.catalog import MOTIVO_SEQUENCIA
from shared.http_client import validar


@pytest.mark.parametrize(
    "cpf",
    [
        pytest.param("00000000000", id="00000000000"),
    ],
)
def test_sequencia_repetida_sem_mascara_e_invalida(cpf):
    assert_resposta_validacao(validar(cpf), cpf, cpf, False, MOTIVO_SEQUENCIA)
