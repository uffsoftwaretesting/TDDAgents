import os

DEFAULT_BASE_URL = "http://localhost:3000"

BASE_URL = (os.environ.get("BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
HTTP_TIMEOUT = float(os.environ.get("HTTP_TIMEOUT") or 30)

PATH_VALIDACAO = "/api/v1/cpf/validacao"
PATH_DOCS = "/docs"
PATH_OPENAPI = "/docs/openapi.json"

BODY_LIMIT_BYTES = 1048576
