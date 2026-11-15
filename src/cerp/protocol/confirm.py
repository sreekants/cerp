"""Two-step confirmation for destructive tools (MPC001-064 requirements 2 and 3).

A destructive tool called without a token changes nothing: it returns a preview and a ``confirm_token``.
Called again with that token, it acts. A token is HMAC-SHA256 signed and bound to:

* the principal (another user cannot use it),
* the action (tool name) and the record it names,
* the record's concurrency token (MPC001-163) when the preview was made, so a record changed since the
  preview cannot be acted on with the old token,

and it expires after ten minutes. A token is single-use in effect: the tools that use it make the record
unreachable (a deleted record reads as not found), so a second use fails.

Key: like cursors (MPC001-023), until key management (MPC001-056) supplies one, each process makes a random
key at start, kept only in memory; tokens do not survive a restart, and the client simply asks again.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Callable
from typing import Final

from cerp.protocol.errors import ConflictError, ValidationError

CONFIRM_SECONDS: Final = 600.0
MAX_TOKEN_CHARS: Final = 512
_SIG_BYTES: Final = 16


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class ConfirmSigner:
    def __init__(
        self,
        key: bytes | None = None,
        *,
        ttl: float = CONFIRM_SECONDS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._key = key or secrets.token_bytes(32)
        self.ttl = ttl
        self._clock = clock

    def _sign(self, body: bytes) -> bytes:
        return hmac.new(self._key, body, hashlib.sha256).digest()[:_SIG_BYTES]

    def issue(self, *, principal: str, action: str, subject: str, version: str) -> str:
        body = json.dumps(
            {"p": principal, "a": action, "s": subject, "v": version, "e": int(self._clock() + self.ttl)},
            separators=(",", ":"),
        ).encode()
        return f"{_b64(body)}.{_b64(self._sign(body))}"

    def _read(self, token: str) -> dict[str, object] | None:
        """The signed body of a well-formed token, or None."""
        if len(token) > MAX_TOKEN_CHARS or token.count(".") != 1:
            return None
        body_text, sig_text = token.split(".", 1)
        try:
            body, sig = _unb64(body_text), _unb64(sig_text)
            data = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            return None
        if _b64(body) != body_text or _b64(sig) != sig_text:  # one token, one spelling
            return None
        if not hmac.compare_digest(self._sign(body), sig) or not isinstance(data, dict):
            return None
        return data

    def check(self, token: str, *, principal: str, action: str, subject: str, version: str) -> None:
        """Raise :class:`ValidationError` for a token that is not valid for this principal, action and record,
        and :class:`ConflictError` when the record changed since the token was issued."""
        data = self._read(token)
        if (
            data is None
            or data.get("p") != principal
            or data.get("a") != action
            or data.get("s") != subject
            or not isinstance(expires := data.get("e"), int)
            or expires < self._clock()
        ):
            raise ValidationError(
                "the confirmation token is invalid or expired; call again without it to get a new one",
                field="confirm_token",
            )
        if data.get("v") != version:
            raise ConflictError(
                "the record changed after the confirmation token was issued; call again without it to review"
            )
