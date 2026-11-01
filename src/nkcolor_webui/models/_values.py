"""Validation and immutable JSON-value helpers for API models."""

from __future__ import annotations

import math
from types import MappingProxyType
from typing import Any, Mapping, Optional, Sequence, Tuple


EMPTY_MAPPING = MappingProxyType({})


def require_mapping(value: object, name: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{name} must be an object")
    if not all(isinstance(key, str) for key in value):
        raise TypeError(f"{name} keys must be strings")
    return value


def freeze_json(value: object, name: str = "value") -> object:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{name} must contain finite numbers")
        return value
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise TypeError(f"{name} keys must be strings")
        return MappingProxyType(
            {key: freeze_json(item, f"{name}.{key}") for key, item in value.items()}
        )
    if isinstance(value, (list, tuple)):
        return tuple(freeze_json(item, name) for item in value)
    raise TypeError(f"{name} must contain JSON values")


def freeze_mapping(value: object, name: str) -> Mapping[str, object]:
    mapping = require_mapping(value, name)
    frozen = freeze_json(mapping, name)
    assert isinstance(frozen, Mapping)
    return frozen


def thaw_json(value: object) -> object:
    if isinstance(value, Mapping):
        return {key: thaw_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [thaw_json(item) for item in value]
    return value


def extras_from(mapping: Mapping[str, object], known: Sequence[str]) -> Mapping[str, object]:
    known_keys = set(known)
    return freeze_mapping(
        {key: value for key, value in mapping.items() if key not in known_keys},
        "extra fields",
    )


def text(value: object, name: str, *, empty: bool = True) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if not empty and not value:
        raise ValueError(f"{name} must not be empty")
    return value


def optional_text(value: object, name: str) -> Optional[str]:
    if value is None:
        return None
    return text(value, name)


def boolean(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise TypeError(f"{name} must be a boolean")
    return value


def integer(value: object, name: str) -> int:
    if isinstance(value, bool):
        raise TypeError(f"{name} must be an integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        raise TypeError(f"{name} must be an integer") from None
    if isinstance(value, float) and value != parsed:
        raise TypeError(f"{name} must be an integer")
    return parsed


def optional_integer(value: object, name: str) -> Optional[int]:
    if value is None:
        return None
    return integer(value, name)


def finite_float(value: object, name: str) -> float:
    if isinstance(value, bool):
        raise TypeError(f"{name} must be a number")
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        raise TypeError(f"{name} must be a number") from None
    if not math.isfinite(parsed):
        raise ValueError(f"{name} must be finite")
    return parsed


def numeric_quad(value: object, name: str) -> Tuple[float, float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError(f"{name} must contain four numbers")
    return tuple(finite_float(item, name) for item in value)  # type: ignore[return-value]

