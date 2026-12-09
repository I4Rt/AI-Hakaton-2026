import bcrypt

# bcrypt работает максимум с 72 байтами пароля, более длинные значения обрезаются.
MAX_PASSWORD_BYTES = 72

def __to_bytes(password: str) -> bytes:
    return password.encode('utf-8')[:MAX_PASSWORD_BYTES]

def hash_password(password: str) -> str:
    return bcrypt.hashpw(__to_bytes(password), bcrypt.gensalt()).decode('utf-8')

def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(__to_bytes(password), password_hash.encode('utf-8'))
    except (ValueError, TypeError):
        return False
