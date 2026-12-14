#!/usr/bin/env python3
"""Static HTML lint for standalone HTML files and interactive web artifacts.

Catches common mechanical regressions before browser verification:
- Non-media-query CSS max-width caps on pages, columns, prose, tables, or visuals
- Em dashes, en dashes, and spaced hyphens in visible authored UI copy
- Invalid nested interactive elements (<button> inside <button>, <a> inside <button>)
- Missing Light/Dark theme support or localStorage persistence on full HTML documents
- Missing table-layout: fixed when multiple tables are rendered in the same document

Standard library only, so it runs identically under Claude Code, Codex, and agy.

    html_lint.py [--strict] [--fragment] path/to/artifact.html [more.html ...]
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
import re
import sys

EM_DASH = "\u2014"
EN_DASH = "\u2013"
SPACED_HYPHEN = re.compile(r"(?<=\S) - (?=\S)")

# Narrow UI controls and fixed sidebars where a max-width constraint is allowed.
WIDGET_SELECTOR_TOKENS = (
    "sidebar",
    "aside",
    "tooltip",
    "popover",
    "toast",
    "modal",
    "dialog",
    "badge",
    "pill",
    "chip",
    "tag",
    "search",
    "input",
    "select",
    "button",
    "btn",
    "icon",
    "svg",
    "img",
    "thumb",
    "avatar",
    "dropdown",
    "menu",
    "kbd",
    "switch",
    "toggle",
)
LAYOUT_INLINE_TAGS = frozenset({
    "body",
    "main",
    "section",
    "article",
    "div",
    "p",
    "table",
    "header",
    "footer",
    "ul",
    "ol",
    "dl",
    "figure",
})
ALLOWED_MAX_WIDTH_VALUES = frozenset({"none", "100%", "100vw", "unset", "initial", "inherit", "fit-content", "max-content"})
PROSE_ATTRS = ("title", "placeholder", "aria-label", "alt")
SKIP_TEXT_TAGS = frozenset({"script", "style", "code", "pre", "textarea"})
INTERACTIVE_NEST_TAGS = frozenset({"button", "a"})


@dataclass
class Issue:
    severity: str  # "error" or "warning"
    line: int
    code: str
    message: str


def strip_css_comments(css: str) -> str:
    """Replace CSS comments with spaces/newlines so line numbers stay exact."""
    def repl(match: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    return re.sub(r"/\*.*?\*/", repl, css, flags=re.DOTALL)


def is_widget_selector(selector: str) -> bool:
    low = selector.lower()
    return any(re.search(rf"(?<![a-z0-9]){re.escape(tok)}(?![a-z0-9])", low) for tok in WIDGET_SELECTOR_TOKENS)


def lint_css_block(css: str, start_line: int) -> list[Issue]:
    """Scan CSS rule declarations for disallowed max-width caps."""
    issues: list[Issue] = []
    cleaned = strip_css_comments(css)
    stack: list[tuple[str, str]] = []  # (kind: "at" | "rule", header)
    buf: list[str] = []
    buf_start_line = start_line
    line = start_line

    def check_declaration(decl: str, decl_line: int, selector: str) -> None:
        m = re.match(r"^\s*max-width\s*:\s*([^;!}]+)", decl, flags=re.IGNORECASE)
        if not m:
            return
        value = m.group(1).strip().lower()
        if value in ALLOWED_MAX_WIDTH_VALUES:
            return
        if is_widget_selector(selector):
            return
        issues.append(
            Issue(
                "error",
                decl_line,
                "max-width",
                f"disallowed layout max-width ({value}) on selector '{selector.strip()[:80]}'; fill the viewport width with small fixed side padding instead",
            )
        )

    i = 0
    n = len(cleaned)
    in_str: str | None = None
    while i < n:
        ch = cleaned[i]
        if ch == "\n":
            line += 1
        if in_str:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                i += 1
                if cleaned[i] == "\n":
                    line += 1
                buf.append(cleaned[i])
            elif ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ("'", '"'):
            in_str = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "{":
            header = "".join(buf).strip()
            kind = "at" if header.startswith("@") else "rule"
            stack.append((kind, header))
            buf = []
            buf_start_line = line
        elif ch == "}":
            if stack and stack[-1][0] == "rule":
                decl = "".join(buf).strip()
                if decl:
                    check_declaration(decl, buf_start_line, stack[-1][1])
            if stack:
                stack.pop()
            buf = []
            buf_start_line = line
        elif ch == ";":
            if stack and stack[-1][0] == "rule":
                decl = "".join(buf).strip()
                if decl:
                    check_declaration(decl, buf_start_line, stack[-1][1])
            buf = []
            buf_start_line = line
        else:
            if not buf and not ch.isspace():
                buf_start_line = line
            buf.append(ch)
        i += 1

    return issues


def check_prose_text(text: str, line: int, context: str) -> list[Issue]:
    issues: list[Issue] = []
    if EM_DASH in text:
        issues.append(Issue("error", line, "em-dash", f"em dash in {context}; rewrite with colon, comma, period, or parentheses"))
    if EN_DASH in text:
        issues.append(Issue("error", line, "en-dash", f"en dash in {context}; rewrite with colon, comma, period, or parentheses"))
    if SPACED_HYPHEN.search(text):
        issues.append(Issue("error", line, "spaced-hyphen", f"spaced hyphen (' - ') in {context}; rewrite without dash stand-ins"))
    return issues


class ArtifactParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.issues: list[Issue] = []
        self.styles: list[tuple[int, str]] = []
        self.scripts: list[str] = []
        self.has_html_root = False
        self.has_doctype = False
        self.table_count = 0
        self._stack: list[str] = []
        self._capture_tag: str | None = None
        self._capture_line: int = 1
        self._capture_buf: list[str] = []

    def handle_decl(self, decl: str) -> None:
        if decl.strip().lower().startswith("doctype html"):
            self.has_doctype = True

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        low = tag.lower()
        line, _ = self.getpos()
        if low == "html":
            self.has_html_root = True
        if low == "table":
            self.table_count += 1

        if low in INTERACTIVE_NEST_TAGS:
            for ancestor in reversed(self._stack):
                if ancestor in INTERACTIVE_NEST_TAGS:
                    self.issues.append(
                        Issue(
                            "error",
                            line,
                            "nested-interactive",
                            f"nested <{low}> inside <{ancestor}>; use div[role=\"button\"] on the outer row/header when it contains clickable pills or links",
                        )
                    )
                    break

        attr_map = {k.lower(): (v or "") for k, v in attrs}
        for attr in PROSE_ATTRS:
            val = attr_map.get(attr, "")
            if val:
                self.issues.extend(check_prose_text(val, line, f'{attr}="{val[:60]}"'))

        inline_style = attr_map.get("style", "")
        if inline_style and low in LAYOUT_INLINE_TAGS:
            cls = attr_map.get("class", "") + " " + attr_map.get("id", "")
            if not is_widget_selector(cls):
                for m in re.finditer(r"max-width\s*:\s*([^;!}]+)", inline_style, flags=re.IGNORECASE):
                    val = m.group(1).strip().lower()
                    if val not in ALLOWED_MAX_WIDTH_VALUES:
                        self.issues.append(
                            Issue(
                                "error",
                                line,
                                "max-width",
                                f"disallowed inline max-width ({val}) on <{low}>; fill the viewport width instead",
                            )
                        )

        self._stack.append(low)
        if low in ("style", "script"):
            self._capture_tag = low
            self._capture_line = line
            self._capture_buf = []

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if self._stack and self._stack[-1] == tag.lower():
            self._stack.pop()
        if self._capture_tag == tag.lower():
            self._capture_tag = None

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if self._capture_tag == low:
            body = "".join(self._capture_buf)
            if low == "style":
                self.styles.append((self._capture_line, body))
            elif low == "script":
                self.scripts.append(body)
            self._capture_tag = None
            self._capture_buf = []
        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx] == low:
                del self._stack[idx:]
                break

    def handle_data(self, data: str) -> None:
        if self._capture_tag is not None:
            self._capture_buf.append(data)
            return
        if any(t in SKIP_TEXT_TAGS for t in self._stack):
            return
        if not data.strip():
            return
        line, _ = self.getpos()
        parent = self._stack[-1] if self._stack else "document"
        self.issues.extend(check_prose_text(data, line, f"<{parent}> text"))


def lint_html(text: str, *, fragment: bool = False) -> list[Issue]:
    parser = ArtifactParser()
    parser.feed(text)
    parser.close()
    issues = list(parser.issues)

    all_css = "\n".join(css for _, css in parser.styles)
    all_js = "\n".join(parser.scripts)
    for start_line, css in parser.styles:
        issues.extend(lint_css_block(css, start_line))

    is_full_doc = (not fragment) and (parser.has_html_root or parser.has_doctype)
    if is_full_doc:
        has_dark_css = bool(re.search(r"data-theme|\.dark\b|theme-dark|prefers-color-scheme\s*:\s*dark", all_css, re.IGNORECASE))
        has_storage = "localStorage" in all_js
        if not (has_dark_css and has_storage):
            issues.append(
                Issue(
                    "warning",
                    1,
                    "theme-toggle",
                    "full HTML document appears to lack Light/Dark theme CSS or localStorage persistence",
                )
            )

    if parser.table_count >= 2 and "table-layout" not in all_css.lower():
        issues.append(
            Issue(
                "warning",
                1,
                "table-alignment",
                f"document renders {parser.table_count} <table> elements without CSS table-layout: fixed; stacked tables may drift horizontally",
            )
        )

    issues.sort(key=lambda item: (item.line, 0 if item.severity == "error" else 1, item.code))
    return issues


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Lint standalone HTML files and interactive web artifacts.")
    ap.add_argument("files", nargs="+", type=Path, help="HTML file(s) to check")
    ap.add_argument("--strict", action="store_true", help="Exit non-zero on warnings as well as errors")
    ap.add_argument("--fragment", action="store_true", help="Treat input as an HTML fragment (skip full-document theme check)")
    args = ap.parse_args(argv)

    total_errors = 0
    total_warnings = 0
    for path in args.files:
        if not path.is_file():
            print(f"{path}: file not found", file=sys.stderr)
            return 2
        text = path.read_text(encoding="utf-8")
        issues = lint_html(text, fragment=args.fragment)
        for issue in issues:
            if issue.severity == "error":
                total_errors += 1
            else:
                total_warnings += 1
            print(f"{path}:{issue.line}: [{issue.severity.upper()}:{issue.code}] {issue.message}")

    print(f"html_lint: {len(args.files)} file(s), {total_errors} error(s), {total_warnings} warning(s)")
    if total_errors or (args.strict and total_warnings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
