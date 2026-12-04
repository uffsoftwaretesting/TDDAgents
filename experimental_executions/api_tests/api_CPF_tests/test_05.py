import pytest

from shared.assertions import assert_resposta_validacao
from shared.builders import dv
from shared.catalog import MOTIVO_DV
from shared.http_client import validar


@pytest.mark.parametrize(
    "base",
    [
        pytest.param("529982247", id="529982247"),
    ],
)
def test_dv2_calculado_a_partir_do_dv1_errado_nao_salva_o_cpf(base):
    d = [int(c) for c in base]
    certo = dv(d)
    errado = (certo + 3) % 10
    cpf = base + str(errado) + str(dv(d + [errado]))
    assert_resposta_validacao(validar(cpf), cpf, cpf, False, MOTIVO_DV)
