from datetime import datetime, timedelta, timezone
from secrets import token_bytes

import jwt

from src.dto.auth_dto import LoginDTO
from src.tools.security import MAX_PASSWORD_BYTES, verify_password

from .service_protocol import ServiceProtocol


ADMIN_USERNAME = 'admin'
ADMIN_PASSWORD_HASH = '$2b$12$s4J9hfScXQNPYBQwauKMfuOEn8vw5XBUV7EVkfv8nDz9C6eiBIK0y'
JWT_ALGORITHM = 'HS256'


class AuthService(ServiceProtocol):
    def __init__(self, secret: str | None, ttl_seconds: int) -> None:
        self._secret = secret if secret is not None else token_bytes(32)
        self._ttl_seconds = ttl_seconds

    def on_startup_initialization(self) -> None:
        pass

    def login(self, credentials: LoginDTO) -> str:
        password = credentials.password.get_secret_value()
        if (
            credentials.username != ADMIN_USERNAME
            or len(password.encode('utf-8', errors='surrogatepass')) > MAX_PASSWORD_BYTES
            or not verify_password(password, ADMIN_PASSWORD_HASH)
        ):
            raise self.AuthenticationException('Invalid username or password')

        expires_at = datetime.now(timezone.utc) + timedelta(seconds=self._ttl_seconds)
        return jwt.encode({'sub': ADMIN_USERNAME, 'exp': expires_at}, self._secret, algorithm=JWT_ALGORITHM)

    def require_admin(self, token: str | None) -> str:
        if not token:
            raise self.AuthenticationException('Authentication required')

        try:
            claims = jwt.decode(
                token, self._secret, algorithms=[JWT_ALGORITHM], options={'require': ['sub', 'exp']},
            )
        except jwt.InvalidTokenError as exc:
            raise self.AuthenticationException('Invalid or expired session') from exc

        if claims['sub'] != ADMIN_USERNAME:
            raise self.AuthenticationException('Invalid session user')
        return ADMIN_USERNAME
