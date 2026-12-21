"""Authentication adapter.

The application owns tenants, memberships, roles and authorization. The identity provider only
proves *who* the caller is. Local development and tests use :class:`MockIdentityProvider`
(no AWS); AWS environments use :class:`CognitoIdentityProvider` (Cognito ID tokens, RS256/JWKS).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache
from typing import Any, Protocol

import jwt

from app.core.clock import utcnow
from app.core.config import Settings, get_settings
from app.core.errors import AuthenticationError, ConflictError

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ExternalIdentity:
    subject: str
    email: str
    name: str | None = None


class IdentityProvider(Protocol):
    def verify_token(self, token: str) -> ExternalIdentity: ...

    def create_user(self, email: str, full_name: str) -> str:
        """Provision a login for an employee; returns the provider subject."""
        ...


class MockIdentityProvider:
    """HS256 tokens signed with a local-only secret. Refused outside local/test (config guard)."""

    issuer = "mercant-mock-idp"
    audience = "mercant-api"

    def __init__(self, secret: str, ttl_seconds: int) -> None:
        self._secret = secret
        self._ttl = ttl_seconds

    @staticmethod
    def subject_for(email: str) -> str:
        return f"mock:{email.strip().lower()}"

    def issue_token(self, email: str, name: str | None = None) -> str:
        now = utcnow()
        claims: dict[str, Any] = {
            "iss": self.issuer,
            "aud": self.audience,
            "sub": self.subject_for(email),
            "email": email.strip().lower(),
            "name": name,
            "iat": now,
            "exp": now + timedelta(seconds=self._ttl),
        }
        return jwt.encode(claims, self._secret, algorithm="HS256")

    def verify_token(self, token: str) -> ExternalIdentity:
        try:
            claims = jwt.decode(
                token,
                self._secret,
                algorithms=["HS256"],
                audience=self.audience,
                issuer=self.issuer,
                options={"require": ["exp", "sub", "email"]},
            )
        except jwt.PyJWTError as exc:
            raise AuthenticationError("Invalid or expired token") from exc
        return ExternalIdentity(claims["sub"], claims["email"], claims.get("name"))

    def create_user(self, email: str, full_name: str) -> str:
        return self.subject_for(email)


class CognitoIdentityProvider:
    """Verifies Cognito **ID tokens** (they carry the verified email used for onboarding)."""

    def __init__(self, settings: Settings) -> None:
        if not (settings.cognito_user_pool_id and settings.cognito_app_client_id):
            raise RuntimeError("Cognito user pool and app client id are required")
        self._pool_id = settings.cognito_user_pool_id
        self._client_id = settings.cognito_app_client_id
        self._issuer = settings.cognito_issuer
        self._region = settings.aws_region
        self._jwks = jwt.PyJWKClient(f"{self._issuer}/.well-known/jwks.json", cache_keys=True)

    def verify_token(self, token: str) -> ExternalIdentity:
        try:
            signing_key = self._jwks.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                audience=self._client_id,
                issuer=self._issuer,
                options={"require": ["exp", "sub", "email", "token_use"]},
            )
        except jwt.PyJWTError as exc:
            raise AuthenticationError("Invalid or expired token") from exc
        if claims.get("token_use") != "id":
            raise AuthenticationError("An ID token is required")
        if claims.get("email_verified") is not True:
            raise AuthenticationError("Email address is not verified")
        return ExternalIdentity(claims["sub"], str(claims["email"]).lower(), claims.get("name"))

    def create_user(self, email: str, full_name: str) -> str:
        from app.core.aws import aws_client

        client = aws_client("cognito-idp")
        try:
            response = client.admin_create_user(
                UserPoolId=self._pool_id,
                Username=email,
                UserAttributes=[
                    {"Name": "email", "Value": email},
                    {"Name": "email_verified", "Value": "true"},
                    {"Name": "name", "Value": full_name},
                ],
                DesiredDeliveryMediums=["EMAIL"],
            )
        except client.exceptions.UsernameExistsException as exc:
            raise ConflictError("A login already exists for this email") from exc
        attributes = {a["Name"]: a["Value"] for a in response["User"].get("Attributes", [])}
        return str(attributes["sub"])


@lru_cache
def get_identity_provider() -> IdentityProvider:
    settings = get_settings()
    if settings.auth_provider == "cognito":
        return CognitoIdentityProvider(settings)
    return MockIdentityProvider(
        settings.mock_auth_secret.get_secret_value(), settings.mock_token_ttl_seconds
    )
