import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from shared import builders as b
from shared.assertions import assert_email_cadastrado, assert_email_duplicado
from shared.http_client import post_usuario

N = 10


def _disparar(payloads):
    barreira = threading.Barrier(len(payloads))

    def enviar(payload):
        barreira.wait(timeout=30)
        return post_usuario(payload)

    with ThreadPoolExecutor(max_workers=len(payloads)) as pool:
        return list(pool.map(enviar, payloads))


def test_dez_requisicoes_simultaneas_com_mesmo_email_geram_um_201_e_nove_409():
    email = b.email_unico()
    respostas = _disparar([b.payload_valido(email=email) for _ in range(N)])
    contagem = Counter(r.status_code for r in respostas)
    assert contagem == {201: 1, 409: N - 1}, f"status obtidos: {dict(contagem)}"
    for r in respostas:
        if r.status_code == 409:
            assert_email_duplicado(r)
    assert_email_cadastrado(email)
