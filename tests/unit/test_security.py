import uuid

import pytest

from app.core.security import (
    InvalidTokenError,
    create_access_token,
    create_refresh_token,
    decode_access_token,
    decode_refresh_token,
    hash_password,
    verify_password,
)


def test_password_hashing():
    password = "MySecret123!"
    hashed = hash_password(password)
    assert hashed != password
    assert verify_password(password, hashed)
    assert not verify_password("WrongPassword", hashed)


def test_create_and_decode_access_token():
    user_id = str(uuid.uuid4())
    token = create_access_token(user_id, "user")
    payload = decode_access_token(token)
    assert payload["sub"] == user_id
    assert payload["role"] == "user"
    assert payload["type"] == "access"
    assert "jti" in payload
    assert "exp" in payload


def test_create_and_decode_refresh_token():
    user_id = str(uuid.uuid4())
    token = create_refresh_token(user_id, "admin")
    payload = decode_refresh_token(token)
    assert payload["sub"] == user_id
    assert payload["type"] == "refresh"
    assert "role" not in payload  # Refresh tokens don't carry role


def test_decode_access_token_rejects_refresh_token():
    user_id = str(uuid.uuid4())
    refresh = create_refresh_token(user_id, "user")
    with pytest.raises(InvalidTokenError):
        decode_access_token(refresh)


def test_decode_refresh_token_rejects_access_token():
    user_id = str(uuid.uuid4())
    access = create_access_token(user_id, "user")
    with pytest.raises(InvalidTokenError):
        decode_refresh_token(access)


def test_decode_invalid_token():
    with pytest.raises(InvalidTokenError):
        decode_access_token("not-a-valid-token")


def test_password_hash_different_each_time():
    password = "SamePassword"
    hash1 = hash_password(password)
    hash2 = hash_password(password)
    assert hash1 != hash2  # bcrypt uses random salt
    assert verify_password(password, hash1)
    assert verify_password(password, hash2)
