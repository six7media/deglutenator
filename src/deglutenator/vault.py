"""One encrypted file holds the ChatGPT sign-in. The owner's password is its only key.

The key lives in memory while the owner is signed in, so a copy of the file is useless without the password.
"""

import base64
import json
import os
import secrets
import tempfile
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidKey
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

COST = 2**15
MIN_PASSWORD = 12


class WrongPassword(Exception):
    pass


def _key(password: str, salt: bytes, cost: int) -> bytes:
    raw = Scrypt(salt=salt, length=32, n=cost, r=8, p=1).derive(password.encode())
    return base64.urlsafe_b64encode(raw)


class Vault:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._fernet: Fernet | None = None
        self._head: dict[str, Any] = {}
        self.data: dict[str, Any] = {}

    @property
    def exists(self) -> bool:
        return self.path.exists()

    @property
    def is_open(self) -> bool:
        return self._fernet is not None

    def create(self, password: str) -> None:
        if self.exists:
            raise FileExistsError("A password is already set")
        if len(password) < MIN_PASSWORD:
            raise ValueError(f"Use at least {MIN_PASSWORD} characters.")
        salt = secrets.token_bytes(16)
        self._head = {"version": 1, "salt": base64.b64encode(salt).decode(), "cost": COST}
        self._fernet = Fernet(_key(password, salt, COST))
        self.data = {}
        self.save()

    def open(self, password: str) -> None:
        stored = json.loads(self.path.read_text("utf-8"))
        fernet = Fernet(_key(password, base64.b64decode(stored["salt"]), stored["cost"]))
        try:
            data = json.loads(fernet.decrypt(stored["box"].encode()))
        except (InvalidToken, InvalidKey) as error:
            raise WrongPassword from error
        if not self.is_open:
            self._fernet, self.data = fernet, data
            self._head = {name: stored[name] for name in ("version", "salt", "cost")}

    def close(self) -> None:
        self._fernet, self.data = None, {}

    def save(self) -> None:
        if not self._fernet:
            raise RuntimeError("The vault is closed")
        box = self._fernet.encrypt(json.dumps(self.data).encode()).decode()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(dir=self.path.parent)  # mkstemp makes the file 0600
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump({**self._head, "box": box}, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, self.path)
