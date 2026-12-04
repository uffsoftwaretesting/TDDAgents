import pytest

from config import settings
from shared.assertions import assert_erro
from shared.http_client import post_raw


@pytest.mark.parametrize(
    "corpo, content_type, erro",
    [
        pytest.param(
            b"x" * (settings.BODY_LIMIT_BYTES + 1),
            "application/json",
            "PAYLOAD_MUITO_GRANDE",
            id="413_vence_json_malformado",
        ),
    ],
)
def test_primeiro_erro_na_ordem_de_precedencia_e_o_unico_retornado(corpo, content_type, erro):
    assert_erro(post_raw(corpo, content_type=content_type), erro)
