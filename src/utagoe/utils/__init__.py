"""Small file utilities: compact ELRC, minify ASS, and snap to keyframes."""

from utagoe.utils.acoustid import META_ACTOR as ACOUSTID_META_ACTOR
from utagoe.utils.acoustid import META_EFFECT as ACOUSTID_META_EFFECT
from utagoe.utils.acoustid import (
    apply_to_ass,
    find_external_tool,
    fingerprint,
    fingerprint_and_copy,
    read_embedded_acoustid,
)
from utagoe.utils.compact import CompactStats, compact_lrc
from utagoe.utils.minify import MinifyStats, minify_ass
from utagoe.utils.snap import SnapStats, snap_document

__all__ = [
    "ACOUSTID_META_ACTOR",
    "ACOUSTID_META_EFFECT",
    "CompactStats",
    "MinifyStats",
    "SnapStats",
    "apply_to_ass",
    "compact_lrc",
    "find_external_tool",
    "fingerprint",
    "fingerprint_and_copy",
    "minify_ass",
    "read_embedded_acoustid",
    "snap_document",
]
