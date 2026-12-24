"""`docs/*.md` are symlinks into `src/utagoe/docs/`.

`utagoe manual` reads the packaged copies while GitHub renders the
top-level ones. the top-level files are symlinks (not duplicates) so
the two can never drift: there is only one copy of each page. this
test makes a broken or bypassed link fail loudly instead.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCE = REPO_ROOT / "docs"
MIRROR = REPO_ROOT / "src" / "utagoe" / "docs"


def test_docs_are_symlinks_to_packaged_copies() -> None:
    targets = sorted(MIRROR.glob("*.md"))
    assert targets, "no packaged docs found"
    for target in targets:
        link = SOURCE / target.name
        assert link.is_symlink(), f"not a symlink: docs/{target.name}"
        assert link.resolve() == target.resolve(), (
            f"docs/{target.name} points at {link.resolve()}, "
            f"expected {target.resolve()}"
        )
    extras = {path.name for path in SOURCE.glob("*.md")} - {
        path.name for path in targets
    }
    assert not extras, f"docs without a packaged copy: {sorted(extras)}"
