import uuid

REMOVER = object()


def sufixo_unico():
    return uuid.uuid4().hex


def email_unico(prefixo="usr"):
    return f"{prefixo}.{sufixo_unico()}@exemplo.com"


def senha_marcador():
    return f"Marcador#{sufixo_unico()[:12]}"


def payload_valido(**overrides):
    p = {
        "nome": "Maria da Silva",
        "data_nascimento": "1990-05-20",
        "email": email_unico(),
        "senha": "Senha@Forte123",
    }
    for chave, valor in overrides.items():
        if valor is REMOVER:
            p.pop(chave, None)
        else:
            p[chave] = valor
    return p


def local_de_tamanho(n):
    base = sufixo_unico()
    return (base + "x" * n)[:n]


def corpo_json_com_tamanho(payload, total_bytes, campo_extra="preenchimento"):
    import json

    base = json.dumps({**payload, campo_extra: ""}, ensure_ascii=False).encode("utf-8")
    faltam = total_bytes - len(base)
    assert faltam >= 0, "total_bytes menor que o corpo mínimo"
    corpo = json.dumps({**payload, campo_extra: "a" * faltam}, ensure_ascii=False).encode("utf-8")
    assert len(corpo) == total_bytes
    return corpo
