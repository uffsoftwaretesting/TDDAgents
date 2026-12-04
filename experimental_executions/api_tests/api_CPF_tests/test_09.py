import pytest

from shared import http_client as h
from shared.assertions import assert_resposta_validacao
from shared.catalog import MOTIVO_FORMATO


@pytest.mark.parametrize(
    "cpf",
    [
        pytest.param("\xa0", id="espaco_nao_separavel_nbsp"),
    ],
)
def test_cadeia_com_caractere_nao_branco_segue_formato_invalido(cpf):
    resp = h.validar(cpf)
    assert_resposta_validacao(resp, cpf, None, False, MOTIVO_FORMATO)
