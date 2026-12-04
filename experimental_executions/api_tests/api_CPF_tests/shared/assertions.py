from shared.catalog import CATALOGO_ERROS, ERROS_DE_CAMPO, MENSAGEM_POR_MOTIVO
from shared.http_client import try_json

CAMPOS_VALIDACAO = {"cpf", "cpf_normalizado", "valido", "motivo", "mensagem"}


def msg(resp):
    return f"status={resp.status_code} corpo={resp.text[:300]!r}"


def assert_content_type_json_utf8(resp):
    ct = resp.headers.get("Content-Type", "")
    assert ct.replace(" ", "").lower() == "application/json;charset=utf-8", (
        f"Content-Type esperado 'application/json; charset=utf-8', obtido {ct!r}"
    )


def assert_resposta_validacao(resp, cpf, normalizado, valido, motivo):
    assert resp.status_code == 200, f"esperado 200; {msg(resp)}"
    assert_content_type_json_utf8(resp)
    corpo = try_json(resp)
    assert isinstance(corpo, dict), f"corpo não é objeto JSON: {resp.text[:200]!r}"
    assert set(corpo) == CAMPOS_VALIDACAO, f"campos obtidos {sorted(corpo)}; esperado {sorted(CAMPOS_VALIDACAO)}"
    assert corpo["cpf"] == cpf, f"cpf ecoado {corpo['cpf']!r} != {cpf!r}"
    assert corpo["cpf_normalizado"] == normalizado, f"cpf_normalizado {corpo['cpf_normalizado']!r} != {normalizado!r}"
    assert corpo["valido"] is valido, f"valido {corpo['valido']!r} != {valido!r}"
    assert corpo["motivo"] == motivo, f"motivo {corpo['motivo']!r} != {motivo!r}"
    assert corpo["mensagem"] == MENSAGEM_POR_MOTIVO[motivo], f"mensagem {corpo['mensagem']!r}"
    return corpo


def assert_erro(resp, codigo):
    status, mensagem = CATALOGO_ERROS[codigo]
    assert resp.status_code == status, f"esperado {status} ({codigo}); {msg(resp)}"
    assert_content_type_json_utf8(resp)
    corpo = try_json(resp)
    assert isinstance(corpo, dict), f"corpo não é objeto JSON: {resp.text[:200]!r}"
    assert set(corpo) == {"erro"}, f"campos de topo {sorted(corpo)}; esperado ['erro']"
    erro = corpo["erro"]
    assert isinstance(erro, dict) and set(erro) == {"codigo", "mensagem", "detalhes"}, f"estrutura de 'erro': {erro!r}"
    assert erro["codigo"] == codigo, f"codigo {erro['codigo']!r} != {codigo!r}"
    assert erro["mensagem"] == mensagem, f"mensagem {erro['mensagem']!r} != {mensagem!r}"
    if codigo in ERROS_DE_CAMPO:
        assert erro["detalhes"] == [{"campo": "cpf", "mensagem": mensagem}], f"detalhes {erro['detalhes']!r}"
    else:
        assert erro["detalhes"] == [], f"detalhes {erro['detalhes']!r}; esperado []"
    return corpo


def assert_sem_vazamento(resp):
    t = resp.text if hasattr(resp, "text") else resp
    baixo = t.lower()
    for proibido in (
        "stack",
        "    at ",
        "syntaxerror",
        "unexpected token",
        "fst_err",
        "fastify",
        "<html",
        "<!doctype",
        "node_modules",
        ".js:",
        ".ts:",
        "statuscode",
    ):
        assert proibido not in baixo, f"corpo vaza detalhe interno ({proibido!r}): {t[:300]!r}"
