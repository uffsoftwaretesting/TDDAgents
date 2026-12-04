from config import settings
from shared import builders as b
from shared.assertions import assert_erro
from shared.http_client import post_raw

LIMITE = settings.BODY_LIMIT_BYTES


def test_corpo_com_102401_bytes_retorna_413_mesmo_sendo_json_valido():
    corpo = b.corpo_json_com_tamanho(b.payload_valido(), LIMITE + 1)
    assert len(corpo) == 102401
    assert_erro(post_raw(corpo), "PAYLOAD_MUITO_GRANDE")
