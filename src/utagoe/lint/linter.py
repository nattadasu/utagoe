"""Single-pass ASS lyric linter (UGL- codes)."""

from __future__ import annotations

import re
from contextlib import suppress
from dataclasses import dataclass

import ass

from utagoe.ass_meta import BREAK_TOKEN, CONFIG_ACTOR, canonical_effect_token
from utagoe.lint.codes import BRAND_LOWER_START, CODES, normalize_code, split_code_list
from utagoe.lyrics.karaoke import strip_ass_tags as karaoke_strip

# fmt: off
_NUMBER_WORDS = (
      "eleven",  "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
    "nineteen",  "twenty",   "thirty",    "forty",   "fifty",   "sixty",   "seventy",   "eighty",
      "ninety", "hundred", "thousand",  "million",
)
# fmt: on
_SMART_QUOTES = "“”„‟′″‴‵‶‷‘’‚‛"
_KARAOKE_RE = re.compile(r"\{\\[kK][a-z]*(\d+(?:\.\d+)?)\}")
_TAG_RE = re.compile(r"\{\\[^}]+\}")
_OVERRIDE_RE = re.compile(r"\{[^}]*\}")
_BARE_K_RE = re.compile(r"^\{\\k\d+(?:\.\d+)?\}$")
_FURIGANA_SEPS = ("|", "｜")
_KNOWN_STYLES = frozenset(
    {
        "default",
        "verse",
        "chorus",
        "prechorus",
        "pre-chorus",
        "pre_chorus",
        "hook",
        "bridge",
        "intro",
        "outro",
        "refrain",
        "instrumental",
    }
)
_PLACEHOLDER_RE = re.compile(r"replace\s+with\s+lyrics", re.IGNORECASE)

#: CPS at or below which a line counts as slow for its duration.
_SLOW_CPS = 5.0
#: Slow-line warning at this duration; instrumental error past this one.
_WARN_SLOW_SECONDS = 10.0
_FAIL_SLOW_SECONDS = 30.0


@dataclass
class LintIssue:
    """One lint finding (line = Dialogue ordinal, 0 = file-level)."""

    line: int
    code: str
    message: str
    level: str
    context: str
    full_line: str
    start_time: float | None = None

    def to_dict(self) -> dict[str, object]:
        """Convert to a JSON-serializable mapping."""
        return {
            "line": self.line,
            "code": self.code,
            "message": self.message,
            "level": self.level,
            "context": self.context,
            "full_line": self.full_line,
            "start_time": self.start_time,
        }


def strip_ass_tags(text: str) -> str:
    """Remove ASS override blocks; ``\\N`` becomes a space (collapsed)."""
    cleaned = _OVERRIDE_RE.sub("", text).replace("\\N", " ").replace("\\n", " ")
    return re.sub(r"\s+", " ", cleaned).strip()


class UtagoeLinter:
    """Lint one parsed ASS document."""

    def __init__(
        self,
        doc: ass.Document | None,
        *,
        disabled_global: set[str] | None = None,
        allowed_uppers_global: set[str] | None = None,
        max_line_length: int = 80,
    ) -> None:
        self.doc = doc
        self.disabled_global = disabled_global or set()
        self.allowed_uppers_global = allowed_uppers_global or set()
        self.max_line_length_default = max_line_length
        self.max_line_length = max_line_length
        self.allowed_uppers: set[str] = set(allowed_uppers_global or set())
        self.issues: list[LintIssue] = []
        self.disabled_file: set[str] = set()
        self.enabled_file: set[str] = set()
        self.all_disabled = False
        self.has_karaoke = False
        self.has_plain = False

    # -- suppression ---------------------------------------------------

    def _is_disabled(self, code: str, line_skips: set[str]) -> bool:
        if "*" in line_skips:
            return True
        if code in line_skips:
            return True
        if self.all_disabled and code not in self.enabled_file:
            return True
        if code in self.disabled_global:
            return True
        return code in self.disabled_file and code not in self.enabled_file

    def _add(
        self,
        code: str,
        line: int,
        context: str,
        skips: set[str],
        full_line: str,
        start_time: float | None = None,
    ) -> None:
        if code not in CODES or self._is_disabled(code, skips):
            return
        rule = CODES[code]
        self.issues.append(
            LintIssue(
                line, code, rule.message, rule.level, context, full_line, start_time
            )
        )

    @staticmethod
    def _line_skips(effect: str | None) -> set[str]:
        skips: set[str] = set()
        if not effect:
            return skips
        for token in effect.split():
            low = token.lower()
            if low == "lint:skip":
                return {"*"}
            if low.startswith("lint:skip:"):
                payload = token[len("lint:skip:") :]
                for part in re.split(r"[,]+", payload):
                    code = normalize_code(part)
                    if code is not None:
                        if code == "*":
                            return {"*"}
                        skips.add(code)
        return skips

    def _apply_inline_config(self, effect: str | None, text: str | None) -> None:
        """Fold one ``UTAGOE:CONFIG`` comment into file state (position-free)."""
        low = (effect or "").strip().lower()
        if low in ("lint:alloweduppers", "lint:allowedupper"):
            for word in (text or "").split():
                if word:
                    self.allowed_uppers.add(word)
        elif low == "maxlinelength":
            with suppress(TypeError, ValueError):
                self.max_line_length = int((text or "").strip())

    def _process_comment(self, event: ass.Comment) -> None:
        if (event.name or "").strip() != CONFIG_ACTOR:
            return
        self._apply_inline_config(event.effect, event.text)
        low = (event.effect or "").strip().lower()
        base = low.removesuffix("s")
        if base == "lint:disable":
            codes = split_code_list(event.text or "")
            if not codes:
                self.all_disabled = True
            else:
                if "*" in codes:
                    self.all_disabled = True
                self.disabled_file.update(c for c in codes if c != "*")
        elif base == "lint:enable":
            codes = split_code_list(event.text or "")
            if not codes:
                self.all_disabled = False
                self.disabled_file.clear()
            else:
                if "*" in codes:
                    self.all_disabled = False
                    self.disabled_file.clear()
                self.enabled_file.update(c for c in codes if c != "*")
                self.disabled_file.difference_update(codes)

    def _prescan(self, events: list[ass.Event]) -> None:
        for event in events:
            if type(event).__name__ != "Comment":
                continue
            assert isinstance(event, ass.Comment)
            if (event.name or "").strip() != CONFIG_ACTOR:
                continue
            self._apply_inline_config(event.effect, event.text)

    # -- main loop -----------------------------------------------------

    def lint(self) -> tuple[list[LintIssue], list[LintIssue]]:
        """Run all checks; return ``(errors, warnings)``."""
        if self.doc is None:
            issue = LintIssue(0, "UGL-000", CODES["UGL-000"].message, "error", "", "")
            return [issue], []
        events = list(self.doc.events)
        self._prescan(events)
        ordinal = 0
        prev_start: float | None = None
        for event in events:
            if type(event).__name__ == "Comment":
                assert isinstance(event, ass.Comment)
                self._process_comment(event)
                continue
            if type(event).__name__ != "Dialogue":
                continue
            assert isinstance(event, ass.Dialogue)
            ordinal += 1
            self._check_dialogue(event, ordinal, prev_start)
            try:
                prev_start = event.start.total_seconds()
            except (AttributeError, TypeError, ValueError):
                prev_start = None
        self._check_file_level()
        errors = [i for i in self.issues if i.level == "error"]
        warnings = [i for i in self.issues if i.level == "warning"]
        return errors, warnings

    def _check_dialogue(
        self, event: ass.Dialogue, ordinal: int, prev_start: float | None
    ) -> None:
        raw_text = event.text or ""
        stripped = karaoke_strip(raw_text)
        plain = strip_ass_tags(raw_text)
        skips = self._line_skips(event.effect)
        try:
            start = event.start.total_seconds()
            end = event.end.total_seconds()
        except (AttributeError, TypeError, ValueError):
            start, end = 0.0, 0.0

        style = (event.style or "").strip()
        style_low = style.lower()
        tokens = (event.effect or "").split()
        has_break = any(
            canonical_effect_token(token) == BREAK_TOKEN for token in tokens
        )

        if prev_start is not None and start < prev_start - 1e-9:
            self._add(
                "UGL-701",
                ordinal,
                f"{start:.2f} < {prev_start:.2f}",
                skips,
                plain,
                start,
            )
        if end <= start:
            self._add("UGL-702", ordinal, f"{start:.2f}-{end:.2f}", skips, plain, start)

        if style_low not in _KNOWN_STYLES:
            self._add("UGL-801", ordinal, style, skips, plain, start)
        self._check_effect_tokens(tokens, ordinal, skips, plain, start)

        is_instrumental = style_low == "instrumental"
        if is_instrumental and plain.strip():
            self._add("UGL-803", ordinal, plain, skips, plain, start)

        has_k_tags = bool(_KARAOKE_RE.search(raw_text))
        if has_k_tags:
            self.has_karaoke = True
        elif plain.strip() and not is_instrumental:
            self.has_plain = True

        if _PLACEHOLDER_RE.search(plain):
            self._add("UGL-703", ordinal, "Replace with lyrics", skips, plain, start)
        elif not plain.strip() and not is_instrumental and not has_break:
            self._add("UGL-703", ordinal, "", skips, plain, start)
            return

        if not plain.strip():
            return

        self._check_capitalization(ordinal, plain, skips, start)
        self._check_punctuation(ordinal, plain, skips, start)
        self._check_formatting(ordinal, plain, stripped, skips, start)
        self._check_special(ordinal, plain, skips, start)
        self._check_arabic(ordinal, plain, skips, start)
        self._check_breaks(ordinal, raw_text, plain, skips, start)
        self._check_numbers(ordinal, plain, skips, start)
        self._check_multipliers(ordinal, plain, skips, start)
        self._check_nonvocal(ordinal, plain, raw_text, skips, start)
        self._check_speech(ordinal, plain, skips, start)
        self._check_karaoke_duration(ordinal, raw_text, start, end, plain, skips)
        self._check_ruby(ordinal, plain, raw_text, start, skips)
        self._check_duration(ordinal, plain, start, end, skips, start)

    def _check_effect_tokens(
        self,
        tokens: list[str],
        ordinal: int,
        skips: set[str],
        plain: str,
        start_time: float | None = None,
    ) -> None:
        for token in tokens:
            low = token.lower()
            if low == "lint:skip" or low.startswith("lint:skip:"):
                if low.startswith("lint:skip:"):
                    payload = token[len("lint:skip:") :]
                    if any(
                        part and normalize_code(part) is None
                        for part in re.split(r"[,]+", payload)
                    ):
                        self._add("UGL-802", ordinal, token, skips, plain, start_time)
                        continue
                if token != canonical_effect_token(token):
                    self._add("UGL-805", ordinal, token, skips, plain, start_time)
                continue
            canonical = canonical_effect_token(token)
            if canonical is None:
                self._add("UGL-802", ordinal, token, skips, plain, start_time)
            elif canonical != token:
                self._add("UGL-805", ordinal, token, skips, plain, start_time)

    def _check_file_level(self) -> None:
        skips: set[str] = set()
        if self.has_karaoke and self.has_plain:
            self._add("UGL-311", 0, "mixed karaoke/plain", skips, "")
        if self.doc is not None and not self._has_title():
            self._add("UGL-804", 0, "Title", skips, "")

    def _has_title(self) -> bool:
        assert self.doc is not None
        if str(self.doc.info.get("Title", "")).strip():
            return True
        for event in self.doc.events:
            if type(event).__name__ != "Comment":
                continue
            assert isinstance(event, ass.Comment)
            if (event.name or "").strip() != "UTAGOE:META" or (
                event.effect or ""
            ).strip() != "Title":
                continue
            if (event.text or "").strip():
                return True
        return False

    # -- guideline text checks (UGL- codes) --------------------------------

    def _check_capitalization(
        self, line: int, text: str, skips: set[str], start_time: float | None = None
    ) -> None:
        if not any(c.isupper() or c.islower() for c in text if c.isalpha()):
            return
        if (
            text
            and text[0].isalpha()
            and not text[0].isupper()
            and not any(text.startswith(p) for p in BRAND_LOWER_START)
        ):
            self._add("UGL-101", line, text[0], skips, text, start_time)
        for word in text.split():
            core = re.sub(r"^[^A-Za-z]+|[^A-Za-z]+$", "", word)
            if not core:
                continue
            alpha = [c for c in core if c.isalpha()]
            if (
                len(alpha) >= 2
                and all(c.isupper() for c in alpha)
                and core not in self.allowed_uppers
            ):
                self._add("UGL-102", line, core, skips, text, start_time)
                break
        words = [w for w in text.split() if len(w) > 3 and w.isalpha()]
        if len(words) > 2 and all(w[0].isupper() for w in words):
            self._add("UGL-103", line, " ".join(words), skips, text, start_time)

    def _check_punctuation(
        self, line: int, text: str, skips: set[str], start_time: float | None = None
    ) -> None:
        rstrip = text.rstrip()
        if rstrip.endswith((",", "、")):
            self._add("UGL-201", line, rstrip[-1], skips, text, start_time)
        if rstrip.endswith((".", "。")) and not re.search(r"[A-Z]\.$|\.{3}$", rstrip):
            self._add("UGL-202", line, rstrip[-1], skips, text, start_time)
        match = re.search(
            r"(?<!\.)\.\.(?!\.)|\.{4,}|[!?]{2,}|[!?]\.(?!\.)|\.\.?[!?]", text
        )
        if match:
            self._add("UGL-203", line, match.group(), skips, text, start_time)
        match = re.search(r"\s+[,.!?;:]", text)
        if match:
            self._add("UGL-204", line, match.group(), skips, text, start_time)
        match = re.search(r"[,.!?;:][a-zA-Z]", text)
        if match:
            self._add("UGL-205", line, match.group(), skips, text, start_time)

    def _check_formatting(
        self,
        line: int,
        text: str,
        raw: str,
        skips: set[str],
        start_time: float | None = None,
    ) -> None:
        if "  " in raw:
            match = re.search(r"  +", raw)
            self._add(
                "UGL-301",
                line,
                match.group() if match else "  ",
                skips,
                text,
                start_time,
            )
        if raw != raw.strip():
            self._add("UGL-302", line, "", skips, text, start_time)
        smart = [c for c in text if c in _SMART_QUOTES]
        if smart:
            self._add("UGL-303", line, "".join(smart), skips, text, start_time)
        match = re.search(r"\.{3}", text)
        if match:
            self._add("UGL-304", line, match.group(), skips, text, start_time)
        if len(text) > self.max_line_length:
            self._add(
                "UGL-307",
                line,
                f"Length {len(text)} > {self.max_line_length}",
                skips,
                text,
                start_time,
            )

    def _check_special(
        self, line: int, text: str, skips: set[str], start_time: float | None = None
    ) -> None:
        if "[" in text or "]" in text:
            self._add(
                "UGL-401",
                line,
                "".join(c for c in text if c in "[]"),
                skips,
                text,
                start_time,
            )
        match = re.search(r"\*\*+", text)
        if match:
            self._add("UGL-402", line, match.group(), skips, text, start_time)

    def _check_arabic(
        self, line: int, text: str, skips: set[str], start_time: float | None = None
    ) -> None:
        letters = len(re.findall(r"[\u0621-\u064A]", text))
        vowels = len(re.findall(r"[\u064B-\u0652]", text))
        total = letters + vowels
        if total < 5 or total == 0:
            return
        if vowels / total > 0.15:
            self._add(
                "UGL-403",
                line,
                f"{vowels} vowels ({vowels / total:.2%}) is > 15% of {total} Arabic characters",
                skips,
                text,
                start_time,
            )

    def _check_breaks(
        self,
        line: int,
        raw: str,
        text: str,
        skips: set[str],
        start_time: float | None = None,
    ) -> None:
        if "\\N" in raw or "\\n" in raw:
            self._add("UGL-305", line, "", skips, text, start_time)

    def _check_numbers(
        self, line: int, text: str, skips: set[str], start_time: float | None = None
    ) -> None:
        lowered = text.lower()
        for word in _NUMBER_WORDS:
            if re.search(rf"\b{word}\b", lowered):
                self._add("UGL-404", line, word, skips, text, start_time)
                break

    def _check_multipliers(
        self, line: int, text: str, skips: set[str], start_time: float | None = None
    ) -> None:
        match = re.search(r"\([xX×]\s*\d+\)", text)
        if match:
            self._add("UGL-405", line, match.group(), skips, text, start_time)

    def _check_nonvocal(
        self,
        line: int,
        text: str,
        raw: str,
        skips: set[str],
        start_time: float | None = None,
    ) -> None:
        match = re.search(
            r"\((Verse|Chorus|Bridge|Intro|Outro|Hook|Pre-Chorus)[\s\-][^)]*\)",
            text,
            re.IGNORECASE,
        )
        if match:
            self._add("UGL-501", line, match.group(), skips, text, start_time)
        match = re.search(r"\*[^*]+\*", text)
        if match:
            self._add("UGL-502", line, match.group(), skips, text, start_time)
        for tag in _TAG_RE.finditer(raw):
            block = tag.group()
            if re.search(r"\\[kK]", block):
                if not _BARE_K_RE.match(block):
                    self._add("UGL-306", line, block, skips, raw, start_time)
            else:
                self._add("UGL-306", line, block, skips, raw, start_time)

    def _check_speech(
        self, line: int, text: str, skips: set[str], start_time: float | None = None
    ) -> None:
        if '"' not in text:
            return
        match = re.search(r'"[A-Z]', text)
        if (
            match
            and not re.search(r',\s*"[A-Z]', text)
            and not text.strip().startswith('"')
        ):
            self._add("UGL-601", line, match.group(), skips, text, start_time)
        for quote in re.findall(r'"([^"]+)"', text):
            if quote and quote[0].isalpha() and not quote[0].isupper():
                self._add("UGL-602", line, f'"{quote}"', skips, text, start_time)

    def _check_duration(
        self,
        ordinal: int,
        plain: str,
        start: float,
        end: float,
        skips: set[str],
        start_time: float | None = None,
    ) -> None:
        duration = end - start
        if duration <= 0 or not plain.strip():
            return
        cps = len(plain) / duration
        if cps > _SLOW_CPS:
            return
        context = f"{cps:.1f} CPS over {duration:.1f}s"
        if duration > _FAIL_SLOW_SECONDS:
            self._add("UGL-705", ordinal, context, skips, plain, start_time)
        elif duration >= _WARN_SLOW_SECONDS:
            self._add("UGL-704", ordinal, context, skips, plain, start_time)

    def _check_karaoke_duration(
        self, line: int, raw: str, start: float, end: float, plain: str, skips: set[str]
    ) -> None:
        amounts = [float(m.group(1)) / 100.0 for m in _KARAOKE_RE.finditer(raw)]
        if not amounts:
            return
        if abs(sum(amounts) - (end - start)) > 0.06:
            self._add(
                "UGL-310",
                line,
                f"karaoke {sum(amounts):.2f}s vs event {end - start:.2f}s",
                skips,
                plain,
                start,
            )

    def _check_ruby(
        self, line: int, plain: str, raw: str, start: float, skips: set[str]
    ) -> None:
        parts = _KARAOKE_RE.split(raw)
        if len(parts) == 1:
            chunks = [plain]
        else:
            chunks = []
            for i in range(1, len(parts), 2):
                nxt = parts[i + 1] if i + 1 < len(parts) else ""
                chunks.append(karaoke_strip(nxt))
        seen_syllable = False
        for chunk in chunks:
            for sep in _FURIGANA_SEPS:
                if sep not in chunk:
                    continue
                main, _, furi = chunk.partition(sep)
                if not main or not furi:
                    self._add("UGL-312", line, chunk, skips, plain, start)
                break
            else:
                if chunk.strip():
                    if chunk.strip() in ("#", "＃"):
                        if not seen_syllable:
                            self._add("UGL-312", line, chunk, skips, plain, start)
                    else:
                        seen_syllable = True
                continue
            main_text = chunk.partition(sep)[0]
            if main_text.strip() and main_text.strip() not in ("#", "＃"):
                seen_syllable = True
