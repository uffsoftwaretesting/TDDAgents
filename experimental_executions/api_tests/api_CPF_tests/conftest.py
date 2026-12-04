import os
import sys

import pytest
import requests

RAIZ = os.path.dirname(os.path.abspath(__file__))
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)

from config import settings


@pytest.fixture(scope="session", autouse=True)
def api_acessivel():
    try:
        requests.get(settings.BASE_URL + settings.PATH_OPENAPI, timeout=settings.HTTP_TIMEOUT)
    except requests.RequestException as exc:
        pytest.exit(
            f"API inacessível em BASE_URL={settings.BASE_URL} ({type(exc).__name__}). Inicie a API ou defina BASE_URL.",
            returncode=2,
        )
