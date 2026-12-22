"""Passwords, tokens, and encryption of provider keys."""
import base64
import hashlib
import hmac
import logging
import os
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

log = logging.getLogger("gateway")


def token(prefix=""):
    return prefix + secrets.token_urlsafe(32)


def fingerprint(value):
    """Tokens are long and random, so a plain hash is enough to look them up safely."""
    return hashlib.sha256(value.encode()).hexdigest()


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${digest.hex()}"


NO_ACCOUNT = hash_password(token())


def check_password(password, stored):
    # An unknown e-mail costs the same time as a wrong password, so neither can be told apart.
    salt, digest = (stored or NO_ACCOUNT).split("$")
    given = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return hmac.compare_digest(given, bytes.fromhex(digest)) and stored is not None


class Safe:
    """AES-GCM. The workspace id is bound to the text, so a sealed key copied to another
    workspace's row cannot be opened there."""

    def __init__(self):
        source = os.getenv("MASTER_KEY") or os.getenv("DATABASE_URL")
        if not source:
            log.warning("no MASTER_KEY or DATABASE_URL: saved provider keys last until the next restart")
            source = token()
        self.box = AESGCM(hashlib.sha256(b"provider keys|" + source.encode()).digest())

    def seal(self, text, workspace_id):
        nonce = secrets.token_bytes(12)
        return base64.b64encode(nonce + self.box.encrypt(nonce, text.encode(), workspace_id.encode())).decode()

    def open(self, sealed, workspace_id):
        raw = base64.b64decode(sealed)
        try:
            return self.box.decrypt(raw[:12], raw[12:], workspace_id.encode()).decode()
        except InvalidTag:
            return None  # the master key changed; the user has to enter the provider key again
