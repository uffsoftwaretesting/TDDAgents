from shared.builders import classificar, completar, corromper_dv, cpfs_validos_gerados, mascarar
from shared.http_client import try_json, validar


def _entradas():
    validos = cpfs_validos_gerados(120)
    entradas = []
    for c in validos:
        entradas += [c, mascarar(c), corromper_dv(c, 9), corromper_dv(c, 10), mascarar(corromper_dv(c, 10))]
        entradas += [c[:-1], c + "0", " " + c, mascarar(c)[:-1]]
    entradas += [str(d) * 11 for d in range(10)] + [mascarar(str(d) * 11) for d in range(10)]
    entradas += [completar(f"{n:09d}") for n in range(0, 400)]
    return entradas


def test_resultado_da_api_coincide_com_as_quatro_condicoes_em_varredura_ampla():
    divergencias = []
    for e in _entradas():
        resp = validar(e)
        esperado = classificar(e)
        if resp.status_code != 200:
            divergencias.append((e, resp.status_code))
            continue
        c = try_json(resp)
        obtido = (c["cpf_normalizado"], c["valido"], c["motivo"])
        if obtido != esperado:
            divergencias.append((e, obtido, esperado))
    assert not divergencias, f"{len(divergencias)} divergência(s), primeiras: {divergencias[:5]}"
