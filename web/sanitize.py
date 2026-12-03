"""Sanitizing utility against XSS when converting Markdown to HTML

Conversion uses markdown-it-py (CommonMark compliant; processing time is roughly proportional to input length),
lets raw HTML in the input through, and finally keeps only allowed tags and attributes with nh3.

To render Japanese AI output the same way as the earlier Python-Markdown, two differences from CommonMark are
compensated for (headings with no space right after `#`, and emphasis adjacent to Japanese).
The emphasis fix mirrors markdown-it-py internals (``StateInline.scanDelims``),
so verify with ``tests/unit/test_sanitize.py`` when bumping the dependency's major version.
"""

import re
import types
from typing import Sequence

import nh3
from markdown_it import MarkdownIt
from markdown_it.common.utils import isMdAsciiPunct, isPunctChar, isWhiteSpace
from markdown_it.renderer import RendererHTML
from markdown_it.rules_inline import emphasis
from markdown_it.rules_inline.state_inline import Scanned, StateInline
from markdown_it.token import Token
from markdown_it.utils import EnvType, OptionsDict

# HTML tags allowed by the markdown filter. ``img`` is left out on purpose: an
# image is fetched as soon as the page opens, so an off-origin ``src`` written
# by prompt-injected model output would leak whatever is in its URL without a
# click (the CSP in ``web/security_headers.py`` also blocks it in the browser).
ALLOWED_TAGS = {
    "p",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "ul",
    "ol",
    "li",
    "br",
    "hr",
    "strong",
    "em",
    "b",
    "i",
    "u",
    "s",
    "del",
    "code",
    "pre",
    "blockquote",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "a",
    "div",
    "span",
    "dl",
    "dt",
    "dd",
    "sup",
    "sub",
}

# Allowed attributes
ALLOWED_ATTRIBUTES: dict[str, set[str]] = {
    "a": {"href", "title", "target"},
    "td": {"align"},
    "th": {"align"},
    "code": {"class"},
    "pre": {"class"},
    "span": {"class"},
    "div": {"class"},
}


# Japanese ranges (kana, kanji, full-width symbols)
_CJK_RANGES = (
    (0x3000, 0x303F),  # CJK symbols and punctuation (「」、。)
    (0x3040, 0x30FF),  # Hiragana, Katakana
    (0x31F0, 0x31FF),  # Katakana phonetic extensions
    (0x3400, 0x4DBF),  # CJK unified ideographs extension A
    (0x4E00, 0x9FFF),  # CJK unified ideographs
    (0xF900, 0xFAFF),  # CJK compatibility ideographs
    (0xFF00, 0xFFEF),  # Halfwidth and fullwidth forms
)


def _is_cjk(char: str) -> bool:
    code = ord(char)
    return any(low <= code <= high for low, high in _CJK_RANGES)


def _scan_delims_cjk(self: StateInline, start: int, canSplitWord: bool) -> Scanned:
    """``StateInline.scanDelims`` that also lets ``*`` / ``_`` open/close next to Japanese.

    CommonMark does not treat ``**「重要」**です`` or ``**50%**でした`` as
    emphasis, because the markers sit between punctuation and a letter.
    Japanese has no spaces between words, so a marker next to a CJK character
    is also accepted as flanking (the rule Python-Markdown effectively used).
    """
    pos = start
    maximum = self.posMax
    marker = self.src[start]
    last_char = self.src[start - 1] if start > 0 else " "
    while pos < maximum and self.src[pos] == marker:
        pos += 1
    count = pos - start
    next_char = self.src[pos] if pos < maximum else " "

    last_punct = isMdAsciiPunct(ord(last_char)) or isPunctChar(last_char)
    next_punct = isMdAsciiPunct(ord(next_char)) or isPunctChar(next_char)
    last_space = isWhiteSpace(ord(last_char))
    next_space = isWhiteSpace(ord(next_char))

    left_flanking = not next_space and (
        not next_punct or last_space or last_punct or _is_cjk(last_char)
    )
    right_flanking = not last_space and (
        not last_punct or next_space or next_punct or _is_cjk(next_char)
    )
    can_open = left_flanking and (canSplitWord or not right_flanking or last_punct)
    can_close = right_flanking and (canSplitWord or not left_flanking or next_punct)
    return Scanned(can_open, can_close, count)


def _emphasis_cjk(state: StateInline, silent: bool) -> bool:
    """The emphasis rule, scanning delimiters with :func:`_scan_delims_cjk`."""
    if "scanDelims" not in vars(state):
        state.scanDelims = types.MethodType(_scan_delims_cjk, state)  # type: ignore[method-assign]
    return emphasis.tokenize(state, silent)


_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_ATX_WITHOUT_SPACE_RE = re.compile(r"^( {0,3}#{1,6})(?=[^\s#])")


def _space_after_atx_hashes(text: str) -> str:
    """Insert the space CommonMark requires after heading hashes (``##見出し``).

    Python-Markdown accepted headings without the space and Japanese AI output
    often omits it. Lines inside fenced code blocks are left untouched.
    """
    lines = text.split("\n")
    fence = ""
    for i, line in enumerate(lines):
        match = _FENCE_RE.match(line)
        if match:
            marker = match.group(1)
            if not fence:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = ""
            continue
        if not fence:
            lines[i] = _ATX_WITHOUT_SPACE_RE.sub(r"\1 ", line, count=1)
    return "\n".join(lines)


def _build_renderer() -> MarkdownIt:
    """Build the shared Markdown renderer.

    ``breaks`` keeps the former ``nl2br`` behaviour, ``table`` the former
    ``tables`` extension (fenced code is part of CommonMark). Only explicit
    ``http(s)://`` URLs are auto-linked, as before.

    Raises:
        RuntimeError: linkify-it-py (the ``linkify`` extra) is not installed.
    """
    md = MarkdownIt(
        "commonmark", {"breaks": True, "html": True, "linkify": True}
    ).enable(["table", "linkify"])
    if md.linkify is None:
        raise RuntimeError("linkify-it-py is required: install markdown-it-py[linkify]")
    md.linkify.set({"fuzzy_link": False, "fuzzy_email": False, "fuzzy_ip": False})
    for schema in ("//", "ftp:", "mailto:"):
        md.linkify.add(schema, None)  # Only http(s):// is auto-linked
    md.inline.ruler.at("emphasis", _emphasis_cjk)

    def link_open(
        self: RendererHTML,
        tokens: Sequence[Token],
        idx: int,
        options: OptionsDict,
        env: EnvType,
    ) -> str:
        token = tokens[idx]
        if token.markup == "linkify":
            # Only auto-linked URLs open in a new tab (nh3 adds rel)
            token.attrSet("target", "_blank")
        return self.renderToken(tokens, idx, options, env)

    md.add_render_rule("link_open", link_open)
    return md


_md = _build_renderer()


def render_markdown(text: str) -> str:
    """Render Markdown to HTML and keep only the allowed tags and attributes."""
    html = _md.render(_space_after_atx_hashes(text))
    return nh3.clean(
        html,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
    )
