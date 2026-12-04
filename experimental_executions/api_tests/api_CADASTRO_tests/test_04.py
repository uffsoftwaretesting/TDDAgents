import pytest

from shared import builders as b
from shared.assertions import assert_dados_invalidos
from shared.http_client import post_usuario


@pytest.mark.parametrize(
    "data",
    [
        pytest.param("2023-02-29", id="2023-02-29"),
    ],
)
def test_data_inexistente_retorna_422(data):
    resp = post_usuario(b.payload_valido(data_nascimento=data))
    assert_dados_invalidos(resp, ("data_nascimento", "DATA_INEXISTENTE"))
