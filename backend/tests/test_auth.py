"""
Unit tests for JWT service and password hashing.
No database or HTTP server needed.
"""
import time
import pytest
from jose import jwt

from app.auth.jwt_service import (
    create_access_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.config import settings


# ── Password hashing ──────────────────────────────────────────────────────────

def test_hash_and_verify_correct_password():
    hashed = hash_password("MySecretPass123!")
    assert verify_password("MySecretPass123!", hashed)


def test_verify_wrong_password_fails():
    hashed = hash_password("correct-horse-battery-staple")
    assert not verify_password("wrong-password", hashed)


def test_hashes_are_unique():
    h1 = hash_password("same-password")
    h2 = hash_password("same-password")
    assert h1 != h2  # bcrypt salts are random


# ── JWT creation & decoding ────────────────────────────────────────────────────

def test_create_and_decode_token():
    payload = {
        "sub": "user-id-123",
        "email": "alice@example.com",
        "roles": ["admin"],
        "tenant_id": "tenant-abc",
    }
    token = create_access_token(payload)
    decoded = decode_token(token)

    assert decoded["sub"] == "user-id-123"
    assert decoded["email"] == "alice@example.com"
    assert decoded["roles"] == ["admin"]
    assert decoded["tenant_id"] == "tenant-abc"


def test_token_contains_expiry():
    token = create_access_token({"sub": "u1", "email": "u@x.com"})
    decoded = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    assert "exp" in decoded
    assert decoded["exp"] > time.time()


def test_tampered_token_raises():
    from jose import JWTError
    token = create_access_token({"sub": "u1", "email": "u@x.com"})
    tampered = token[:-5] + "XXXXX"
    with pytest.raises(JWTError):
        decode_token(tampered)


def test_token_signed_with_wrong_key_raises():
    from jose import JWTError
    # Create a token with a different secret
    bad_token = jwt.encode(
        {"sub": "u1", "email": "u@x.com"},
        "wrong-secret",
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(JWTError):
        decode_token(bad_token)


# ── Role extraction round-trip ────────────────────────────────────────────────

def test_roles_survive_round_trip():
    roles = ["admin", "finance_controller", "support_agent"]
    token = create_access_token({"sub": "u1", "email": "u@x.com", "roles": roles})
    decoded = decode_token(token)
    assert decoded["roles"] == roles


def test_missing_roles_defaults_gracefully():
    token = create_access_token({"sub": "u1", "email": "u@x.com"})
    decoded = decode_token(token)
    # No roles key → consumer should handle None / missing gracefully
    assert "sub" in decoded
