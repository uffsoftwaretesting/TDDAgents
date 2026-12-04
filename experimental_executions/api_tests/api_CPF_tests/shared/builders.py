from shared.catalog import CPFS_VALIDOS


def dv(digitos):
    n = len(digitos)
    soma = sum(d * (n + 1 - i) for i, d in enumerate(digitos))
    r = soma % 11
    return 0 if r < 2 else 11 - r


def completar(base9):
    d = [int(c) for c in base9]
    d.append(dv(d))
    d.append(dv(d))
    return "".join(map(str, d))


def mascarar(cpf11):
    assert len(cpf11) == 11 and cpf11.isascii() and cpf11.isdigit()
    return f"{cpf11[0:3]}.{cpf11[3:6]}.{cpf11[6:9]}-{cpf11[9:11]}"


def e_repetido(cpf11):
    return len(set(cpf11)) == 1


def corromper_dv(cpf11, posicao):
    d = list(cpf11)
    d[posicao] = str((int(d[posicao]) + 1) % 10)
    return "".join(d)


def cpfs_validos_gerados(quantidade=60, passo=7919):
    vistos, saida, n = set(), [], 12345
    while len(saida) < quantidade:
        base = f"{n % 10**9:09d}"
        n += passo
        c = completar(base)
        if not e_repetido(c) and c not in vistos:
            vistos.add(c)
            saida.append(c)
    return saida


VALIDO_PADRAO = "52998224725"
VALIDO_PADRAO_MASCARA = CPFS_VALIDOS[VALIDO_PADRAO]


def classificar(entrada):
    import re

    if re.fullmatch(r"[0-9]{11}", entrada, re.ASCII) and entrada.isascii():
        n = entrada
    elif re.fullmatch(r"[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}", entrada, re.ASCII) and entrada.isascii():
        n = entrada.replace(".", "").replace("-", "")
    else:
        return None, False, "FORMATO_INVALIDO"
    if e_repetido(n):
        return n, False, "SEQUENCIA_REPETIDA"
    d = [int(c) for c in n]
    if d[9] != dv(d[:9]) or d[10] != dv(d[:10]):
        return n, False, "DIGITO_VERIFICADOR_INVALIDO"
    return n, True, None
