"""NF-1: the simplest role check that separates member and admin, plus "is this agent's manager". Users live in
config/users.yaml, plus people an admin invited (NF-1a, bta/accounts/people.py)."""

import hashlib
import hmac
import secrets

from bta.config import User, users

ITERATIONS = 200_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS).hex()
    return f"pbkdf2_sha256${ITERATIONS}${salt}${digest}"


def check_password(user_id: str, password: str) -> User | None:
    """`user_id` may be the user's id or email. A Google-only account has no password to check (NF-1b)."""
    user = users().get(user_id) or next((u for u in users().values()
                                         if u.email and u.email.lower() == user_id.strip().lower()), None)
    if user is None or not user.password_hash:
        return None
    _, iterations, salt, digest = user.password_hash.split("$")
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations)).hex()
    return user if hmac.compare_digest(candidate, digest) else None


def can_view_run(user: User, run: dict, manager_of: str) -> bool:
    """Members see their own runs; the agent's manager sees the agent's runs; admins see everything."""
    return user.role == "admin" or run["user_id"] == user.id or user.id == manager_of
