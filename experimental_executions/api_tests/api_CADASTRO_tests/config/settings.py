import os

DEFAULT_BASE_URL = "http://localhost:3000"

BASE_URL = (os.environ.get("BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
HTTP_TIMEOUT = float(os.environ.get("HTTP_TIMEOUT") or 30)
CLOCK_SKEW_TOLERANCE_MS = int(os.environ.get("CLOCK_SKEW_TOLERANCE_MS") or 1000)

PATH_USUARIOS = "/api/v1/usuarios"
PATH_DOCS = "/docs"
PATH_OPENAPI = "/docs/openapi.json"

BODY_LIMIT_BYTES = 102400
