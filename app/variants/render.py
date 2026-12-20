# app/variants/render.py — fill {first_name} and {resource}; enforce Meta's size limits.
TEXT_MAX_BYTES = 1000
BUTTON_MAX_CHARS = 20
DEFAULT_BUTTON = "Send it to me"


def render_text(template: str, first_name: str | None, resource: str) -> str:
    out = template.replace("{first_name}", (first_name or "").strip() or "there").replace("{resource}", resource)
    raw = out.encode()
    if len(raw) >= TEXT_MAX_BYTES:
        out = raw[: TEXT_MAX_BYTES - 4].decode(errors="ignore").rstrip() + "…"
    return out


def render_button(template: str | None, resource: str) -> str:
    label = (template or DEFAULT_BUTTON).replace("{resource}", resource).strip()
    return label if 0 < len(label) <= BUTTON_MAX_CHARS else DEFAULT_BUTTON
