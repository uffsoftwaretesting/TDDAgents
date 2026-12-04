from shared import builders as b
from shared.assertions import assert_criado, assert_sem_segredo
from shared.http_client import post_usuario


def test_resposta_201_nao_expoe_hash_nem_derivados_da_senha():
    senha = b.senha_marcador()
    resp = post_usuario(b.payload_valido(senha=senha))
    usuario = assert_criado(resp)
    assert_sem_segredo(resp, senha)
    assert not any(str(v).startswith("$") for v in usuario.values())
