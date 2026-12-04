import re

from shared import builders
from shared.http_client import post_usuario, try_json

CT_JSON_UTF8 = "application/json; charset=utf-8"

MSG_CAMPO = {
    ("nome", "CAMPO_OBRIGATORIO"): "O campo nome é obrigatório.",
    ("nome", "TIPO_INVALIDO"): "O campo nome deve ser do tipo string.",
    ("nome", "CAMPO_VAZIO"): "O campo nome não pode estar vazio.",
    ("nome", "TAMANHO_INVALIDO"): "O campo nome deve ter entre 2 e 100 caracteres.",
    ("nome", "CARACTERE_INVALIDO"): "O campo nome contém caracteres não permitidos.",
    ("data_nascimento", "CAMPO_OBRIGATORIO"): "O campo data_nascimento é obrigatório.",
    ("data_nascimento", "TIPO_INVALIDO"): "O campo data_nascimento deve ser do tipo string.",
    ("data_nascimento", "CAMPO_VAZIO"): "O campo data_nascimento não pode estar vazio.",
    ("data_nascimento", "FORMATO_INVALIDO"): "O campo data_nascimento deve estar no formato AAAA-MM-DD.",
    ("data_nascimento", "DATA_INEXISTENTE"): "O campo data_nascimento não corresponde a uma data existente.",
    (
        "data_nascimento",
        "DATA_FORA_DO_INTERVALO",
    ): "O campo data_nascimento deve estar entre 1900-01-01 e a data atual.",
    ("email", "CAMPO_OBRIGATORIO"): "O campo email é obrigatório.",
    ("email", "TIPO_INVALIDO"): "O campo email deve ser do tipo string.",
    ("email", "CAMPO_VAZIO"): "O campo email não pode estar vazio.",
    ("email", "FORMATO_INVALIDO"): "O campo email deve conter um endereço de e-mail válido.",
    ("senha", "CAMPO_OBRIGATORIO"): "O campo senha é obrigatório.",
    ("senha", "TIPO_INVALIDO"): "O campo senha deve ser do tipo string.",
    ("senha", "CAMPO_VAZIO"): "O campo senha não pode estar vazio.",
    ("senha", "TAMANHO_INVALIDO"): "O campo senha deve ter entre 8 e 128 caracteres.",
}

CAMPOS = ["nome", "data_nascimento", "email", "senha"]

ERROS = {
    "JSON_MALFORMADO": (400, "O corpo da requisição não é um JSON válido."),
    "ROTA_NAO_ENCONTRADA": (404, "Rota não encontrada."),
    "EMAIL_JA_CADASTRADO": (409, "Já existe um usuário cadastrado com este e-mail."),
    "PAYLOAD_MUITO_GRANDE": (413, "O corpo da requisição excede o tamanho máximo de 100 KiB."),
    "CONTENT_TYPE_NAO_SUPORTADO": (415, "O cabeçalho Content-Type deve ser application/json."),
    "PAYLOAD_INVALIDO": (422, "O corpo da requisição deve ser um objeto JSON."),
    "DADOS_INVALIDOS": (422, "Os dados informados são inválidos."),
    "ERRO_INTERNO": (500, "Erro interno do servidor."),
}

MSG_EMAIL_DUPLICADO = ERROS["EMAIL_JA_CADASTRADO"][1]
UUID_V4 = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
CRIADO_EM = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def detalhe(campo, codigo):
    return {"campo": campo, "codigo": codigo, "mensagem": MSG_CAMPO[(campo, codigo)]}


def assert_content_type_json_utf8(resp):
    ct = resp.headers.get("Content-Type", "")
    assert ct.replace(" ", "").lower() == CT_JSON_UTF8.replace(" ", ""), (
        f"Content-Type esperado '{CT_JSON_UTF8}', obtido '{ct}'"
    )


def _corpo_json(resp):
    corpo = try_json(resp)
    assert corpo is not None, f"corpo não é JSON (status {resp.status_code}): {resp.text[:200]!r}"
    return corpo


def assert_erro(resp, codigo, detalhes=None):
    status, mensagem = ERROS[codigo]
    assert resp.status_code == status, f"esperado {status} {codigo}, obtido {resp.status_code}: {resp.text[:300]!r}"
    assert_content_type_json_utf8(resp)
    corpo = _corpo_json(resp)
    assert isinstance(corpo, dict) and set(corpo) == {"erro"}, f"corpo deve ter só 'erro': {corpo!r}"
    erro = corpo["erro"]
    assert isinstance(erro, dict) and set(erro) == {"codigo", "mensagem", "detalhes"}, (
        f"'erro' deve ter exatamente codigo/mensagem/detalhes: {erro!r}"
    )
    assert erro["codigo"] == codigo
    assert erro["mensagem"] == mensagem
    assert isinstance(erro["detalhes"], list)
    esperado = [] if detalhes is None else detalhes
    assert erro["detalhes"] == esperado, f"detalhes esperados {esperado!r}, obtidos {erro['detalhes']!r}"
    for d in erro["detalhes"]:
        assert set(d) == {"campo", "codigo", "mensagem"}
        assert all(isinstance(v, str) for v in d.values())


def assert_dados_invalidos(resp, *pares):
    assert_erro(resp, "DADOS_INVALIDOS", [detalhe(c, k) for c, k in pares])


def assert_email_duplicado(resp):
    assert_erro(
        resp,
        "EMAIL_JA_CADASTRADO",
        [{"campo": "email", "codigo": "EMAIL_JA_CADASTRADO", "mensagem": MSG_EMAIL_DUPLICADO}],
    )


def assert_criado(resp):
    assert resp.status_code == 201, f"esperado 201, obtido {resp.status_code}: {resp.text[:300]!r}"
    assert_content_type_json_utf8(resp)
    corpo = _corpo_json(resp)
    assert set(corpo) == {"mensagem", "usuario"}, f"campos do corpo 201: {sorted(corpo)}"
    assert corpo["mensagem"] == "Usuário cadastrado com sucesso."
    usuario = corpo["usuario"]
    assert set(usuario) == {"id", "nome", "data_nascimento", "email", "criado_em"}, (
        f"campos de usuario: {sorted(usuario)}"
    )
    return usuario


def _percorrer(valor):
    if isinstance(valor, dict):
        for k, v in valor.items():
            yield k, v
            yield from _percorrer(v)
    elif isinstance(valor, list):
        for v in valor:
            yield from _percorrer(v)


def assert_sem_segredo(resp, *segredos):
    texto = resp.text
    for s in segredos:
        assert s not in texto, "a senha enviada apareceu na resposta"
    assert "$argon2" not in texto, "hash Argon2 apareceu na resposta"
    corpo = try_json(resp)
    for chave, valor in _percorrer(corpo):
        assert chave not in ("senha", "senha_hash", "password", "hash"), f"campo '{chave}' presente na resposta"


def assert_email_cadastrado(email):
    resp = post_usuario(builders.payload_valido(email=email))
    assert_email_duplicado(resp)


def assert_email_nao_cadastrado(email):
    resp = post_usuario(builders.payload_valido(email=email))
    assert resp.status_code == 201, f"o e-mail não deveria estar cadastrado (esperado 201, obtido {resp.status_code})"


def cadastrar(**overrides):
    p = builders.payload_valido(**overrides)
    usuario = assert_criado(post_usuario(p))
    return p, usuario
