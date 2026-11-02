from fastapi import Header, HTTPException, status
from modules.config.config import setting
import secrets


async def require_admin(x_api_key: str = Header(default="")) -> None:
    """Protege as rotas administrativas."""
    if not setting.admin_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ADMIN_API_KEY nao configurada.",
        )

    if not secrets.compare_digest(x_api_key, setting.admin_api_key):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Chave invalida.")
