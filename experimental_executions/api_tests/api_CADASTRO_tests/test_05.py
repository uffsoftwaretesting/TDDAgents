from shared import builders as b
from shared.assertions import assert_criado
from shared.http_client import post_usuario


def test_email_e_aparado_e_convertido_para_minusculas():
    u = b.sufixo_unico()[:12]
    usuario = assert_criado(post_usuario(b.payload_valido(email=f"  Ana.Souza{u}@Exemplo.COM ")))
    assert usuario["email"] == f"ana.souza{u}@exemplo.com"
