"""``idempotency_key`` on every write tool (CERP001-003 G9, MPC002-085).

:func:`idempotent` wraps a write tool so it takes an optional ``idempotency_key``. The key, the caller and a
hash of the arguments are recorded in cerp's own store (:mod:`cerp.data.idempotency`) before the write runs;
a repeat returns the first result and writes nothing. The tool's own code does not change.
"""

from __future__ import annotations

import functools
import hashlib
import inspect
import json
from collections.abc import Callable
from typing import Annotated, Any, Final, get_type_hints

from pydantic import BaseModel, StringConstraints

from cerp.data.idempotency import IdempotencyStore
from cerp.protocol.errors import Busy, ConflictError

PARAM: Final = "idempotency_key"
KeyText = Annotated[str, StringConstraints(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")]


def args_hash(tool: str, kwargs: dict[str, Any]) -> str:
    blob = json.dumps({"tool": tool, "args": kwargs}, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def idempotent(
    fn: Callable[..., BaseModel], name: str, store: IdempotencyStore, principal: Callable[[], str]
) -> Callable[..., BaseModel]:
    """``fn`` with a keyword-only ``idempotency_key`` (8-128 letters, digits and ``._:-``)."""
    hints = get_type_hints(fn, include_extras=True)
    returns = hints["return"]
    sig = inspect.signature(fn)
    params = [p.replace(annotation=hints.get(p.name, p.annotation)) for p in sig.parameters.values()]
    params.append(
        inspect.Parameter(PARAM, inspect.Parameter.KEYWORD_ONLY, default=None, annotation=KeyText | None)
    )

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> BaseModel:
        key = kwargs.pop(PARAM, None)
        if not key:
            return fn(*args, **kwargs)
        bound = sig.bind(*args, **kwargs)
        who = principal()
        seen = store.reserve(who, key, name, args_hash(name, dict(bound.arguments)))
        if seen is not None:
            if not seen.same:
                raise ConflictError(
                    f"{PARAM} was already used for a different change; use a new key for a new change",
                    field=PARAM,
                )
            if seen.result is None:
                raise Busy(f"the change with this {PARAM} is still being made; ask again shortly")
            return returns.model_validate_json(seen.result)  # type: ignore[no-any-return]
        try:
            result = fn(*args, **kwargs)
        except BaseException:
            store.release(who, key)  # nothing was written: the same key may be used again
            raise
        store.finish(who, key, result.model_dump_json())
        return result

    del wrapper.__wrapped__  # the SDK must read the new signature, not the tool's own
    wrapper.__signature__ = sig.replace(parameters=params, return_annotation=returns)  # type: ignore[attr-defined]
    wrapper.__annotations__ = {**{p.name: p.annotation for p in params}, "return": returns}
    if wrapper.__doc__:
        wrapper.__doc__ += (
            f"\n\n        `{PARAM}`: give a new value per intended change; a repeat with the same value and"
            " arguments within 24 hours returns the first result and changes nothing."
        )
    return wrapper
