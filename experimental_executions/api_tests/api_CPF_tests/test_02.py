from shared.http_client import try_json, validar


def test_exemplo_cpf_valido_corpo_identico_ao_da_especificacao():
    resp = validar("529.982.247-25")
    assert resp.status_code == 200
    assert try_json(resp) == {
        "cpf": "529.982.247-25",
        "cpf_normalizado": "52998224725",
        "valido": True,
        "motivo": None,
        "mensagem": "CPF válido.",
    }
