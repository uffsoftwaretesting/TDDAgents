import pytest

from shared.assertions import assert_resposta_validacao


@pytest.mark.parametrize(
    "cpf, normalizado, motivo",
    [
        pytest.param("52998224715", "52998224715", "DIGITO_VERIFICADOR_INVALIDO", id="dv1_errado"),
    ],
)
def test_cpf_invalido_retorna_200_com_valido_false(cpf, normalizado, motivo):
    from shared.http_client import validar

    resp = validar(cpf)
    assert resp.status_code == 200, f"CPF inválido em requisição bem-formada deve ser 200, obtido {resp.status_code}"
    assert_resposta_validacao(resp, cpf, normalizado, False, motivo)
