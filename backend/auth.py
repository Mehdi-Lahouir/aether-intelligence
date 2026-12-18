from uuid import UUID

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2AuthorizationCodeBearer
from jwt.exceptions import PyJWKClientConnectionError

ISSUER = "http://localhost:8080/realms/aether"
PROTOCOL = "/protocol/openid-connect"
oauth = OAuth2AuthorizationCodeBearer(
    auto_error=False,
    authorizationUrl=ISSUER + PROTOCOL + "/auth",
    tokenUrl=ISSUER + PROTOCOL + "/token",
    scopes={"openid": "Identity", "email": "Email verification"},
)
keys = jwt.PyJWKClient(
    "http://keycloak:8080/realms/aether" + PROTOCOL + "/certs", timeout=4
)


def authenticate(token: str | None = Depends(oauth)) -> UUID:
    if not token:
        raise HTTPException(401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"})
    try:
        key = keys.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token, key.key, algorithms=["RS256"], issuer=ISSUER, audience="aether-api",
            options={"require": ["exp", "iat", "sub"]},
        )
        if claims.get("azp") != "aether-web" or claims.get("typ") != "Bearer":
            raise jwt.InvalidTokenError()
        user_id = UUID(claims["sub"])
    except PyJWKClientConnectionError:
        raise HTTPException(503, "Identity provider unavailable") from None
    except (jwt.PyJWTError, ValueError, TypeError):
        raise HTTPException(401, "Invalid access token", headers={"WWW-Authenticate": "Bearer"}) from None
    if claims.get("email_verified") is not True:
        raise HTTPException(403, "Verified email required")
    return user_id
