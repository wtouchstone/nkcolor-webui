"""Export naming rules shared by local and uploaded files."""

from __future__ import annotations

from pathlib import Path
import re


DEFAULT_NAME_TEMPLATE = "{{original name}}_edited"
_PLACEHOLDERS = re.compile(r"{{\s*([^{}]+?)\s*}}")


def render_export_name(
    template: object,
    original_name: object,
    *,
    index: int,
    frame: object = None,
) -> str:
    """Render and sanitize one extension-free export name."""
    value = str(template or DEFAULT_NAME_TEMPLATE).strip()
    original = Path(str(original_name)).stem
    replacements = {
        "original name": original,
        "index": str(int(index)),
        "frame": "" if frame is None else str(int(frame) + 1),
    }
    unknown = sorted(
        {match.group(1).strip() for match in _PLACEHOLDERS.finditer(value)}
        - replacements.keys()
    )
    if unknown:
        raise ValueError(f"unknown filename placeholder: {{{{{unknown[0]}}}}}")
    for name, replacement in replacements.items():
        value = re.sub(
            r"{{\s*" + re.escape(name) + r"\s*}}",
            lambda _match, text=replacement: text,
            value,
        )
    value = re.sub(r"[^A-Za-z0-9._ -]+", "_", value[:240]).strip(" ._")
    return value or "image"
