"""Staff account creation and password verification."""

import hashlib
import hmac
import os
import re
import secrets

import database as db

_HASH_ALGORITHM = "pbkdf2_sha256"
_HASH_ROUNDS = 310_000
_USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9._-]{3,64}$")


def hash_password(password):
    if len(password) < 12:
        raise ValueError("Passwords must contain at least 12 characters.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, _HASH_ROUNDS
    )
    return f"{_HASH_ALGORITHM}${_HASH_ROUNDS}${salt.hex()}${digest.hex()}"


def verify_password(password, encoded_hash):
    try:
        algorithm, rounds_text, salt_hex, digest_hex = encoded_hash.split("$")
        rounds = int(rounds_text)
        if algorithm != _HASH_ALGORITHM or not 100_000 <= rounds <= 1_000_000:
            return False
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), rounds
        )
        return hmac.compare_digest(actual, expected)
    except (AttributeError, TypeError, ValueError):
        return False


def validate_username(username):
    normalized = username.strip().lower()
    if not _USERNAME_PATTERN.fullmatch(normalized):
        raise ValueError(
            "Usernames must be 3-64 characters and contain only letters, numbers, '.', '_' or '-'."
        )
    return normalized


def create_user(username, password, role="staff"):
    username = validate_username(username)
    if role not in ("admin", "staff"):
        raise ValueError("Role must be admin or staff.")
    if db.get_staff_user(username):
        raise ValueError("That username is already in use.")
    return db.create_staff_user(username, hash_password(password), role)


def authenticate(username, password):
    try:
        username = validate_username(username)
    except ValueError:
        return None
    user = db.get_staff_user(username)
    if not user or not user["is_active"] or not verify_password(password, user["password_hash"]):
        return None
    return {
        "id": user["id"],
        "username": user["username"],
        "role": user["role"],
    }


def bootstrap_admin_from_env():
    if db.count_staff_users():
        return

    username = os.environ.get("BOOTSTRAP_ADMIN_USERNAME", "").strip()
    password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
    if not username or not password:
        raise RuntimeError(
            "No staff accounts exist. Set BOOTSTRAP_ADMIN_USERNAME and "
            "BOOTSTRAP_ADMIN_PASSWORD in the service environment to create the first administrator."
        )
    create_user(username, password, role="admin")


def update_user_password(user_id, password):
    password_hash = hash_password(password)
    with db.get_connection() as conn:
        conn.execute(
            "UPDATE staff_users SET password_hash = ? WHERE id = ?",
            (password_hash, user_id),
        )
