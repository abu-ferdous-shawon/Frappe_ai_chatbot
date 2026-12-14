import time
import uuid
from dataclasses import dataclass

TTL_SECONDS = 1800   # pictures are forgotten after 30 minutes

_SIGNATURES = (
    ("image/jpeg", (b"\xff\xd8\xff",)),
    ("image/png", (b"\x89PNG\r\n\x1a\n",)),
    ("image/gif", (b"GIF87a", b"GIF89a")),
)


def sniff_image(data: bytes) -> str | None:
    """Decide the picture type from the file's first bytes. SVG is deliberately refused."""
    for mime, signatures in _SIGNATURES:
        if data.startswith(signatures):
            return mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@dataclass(frozen=True)
class Picture:
    owner: str      # the user who asked for it; only they can fetch it
    data: bytes
    mime: str
    name: str
    created: float


def _cache():
    from frappe_ai_assistant.engine.core.cache import get_cache
    return get_cache()


def save_picture(owner: str, name: str, data: bytes, mime: str) -> dict:
    picture_id = uuid.uuid4().hex   # unguessable, and the owner is checked too
    _cache().set_value(f"ai_assistant_picture|{picture_id}",
                       Picture(owner, data, mime, name, time.time()), expires_in_sec=TTL_SECONDS)
    return {"id": picture_id, "name": name}


def get_picture(picture_id: str, owner: str) -> Picture | None:
    """Return the picture only if it belongs to this user and has not expired."""
    picture = _cache().get_value(f"ai_assistant_picture|{picture_id}")
    if picture is None or picture.owner != owner or picture.created < time.time() - TTL_SECONDS:
        return None
    return picture
