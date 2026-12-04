from shared import builders as b
from shared.assertions import assert_criado, assert_email_cadastrado
from shared.http_client import post_usuario


def test_valores_com_sintaxe_sql_sao_armazenados_como_dados():
    u = b.sufixo_unico()[:12]
    nome = "Robert'); DROP TABLE usuarios;--"
    email = f"o'{u}@exemplo.com"
    usuario = assert_criado(post_usuario(b.payload_valido(nome=nome, email=email, senha="'; DROP TABLE usuarios;--")))
    assert usuario["nome"] == nome
    assert usuario["email"] == email
    assert_email_cadastrado(email)
    assert_criado(post_usuario(b.payload_valido()))
