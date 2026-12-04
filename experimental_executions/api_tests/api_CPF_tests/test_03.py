import pytest

from shared.assertions import assert_resposta_validacao
from shared.catalog import MOTIVO_FORMATO
from shared.http_client import validar


@pytest.mark.parametrize(
    "cpf",
    [
        pytest.param("５２９９８２２４７２５", id="largura_total"),
    ],
)
def test_digitos_nao_ascii_sao_formato_invalido(cpf):
    assert_resposta_validacao(validar(cpf), cpf, None, False, MOTIVO_FORMATO)
