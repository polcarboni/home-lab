"""Translator API on the Jetson (ADR 0013).

Step 2: only a health check, protected by the API key.
Start: uvicorn app.main:create_app --factory --host <tailscale-ip> --port 8000
"""

import hmac
import os

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

MIN_KEY_LENGTH = 32


def create_app(api_key: str | None = None) -> FastAPI:
    """Build the app. The key comes from TRANSLATOR_API_KEY unless given (tests)."""
    if api_key is None:
        api_key = os.environ.get("TRANSLATOR_API_KEY", "")
    if len(api_key) < MIN_KEY_LENGTH:
        # Refuse to start without a proper key, never run open.
        raise RuntimeError(
            f"TRANSLATOR_API_KEY is missing or shorter than {MIN_KEY_LENGTH} characters"
        )

    bearer = HTTPBearer(auto_error=False)

    def require_key(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> None:
        given = creds.credentials if creds else ""
        # compare_digest: same time for every wrong key (no guessing by timing)
        if not hmac.compare_digest(given.encode(), api_key.encode()):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="not allowed",
                headers={"WWW-Authenticate": "Bearer"},
            )

    # No /docs or /openapi.json: nothing is readable without the key.
    app = FastAPI(
        title="translator-api",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        dependencies=[Depends(require_key)],
    )

    @app.get("/v1/health")
    def health() -> dict:
        return {"status": "ok"}

    return app
