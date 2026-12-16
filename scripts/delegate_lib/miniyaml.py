"""A deliberately small YAML subset, so config works with the standard library only.

Supported: nested mappings, block lists, inline [lists] and {maps}, quoted and
plain scalars, comments. Anything else (anchors, tags, block scalars, multiple
documents) raises an error instead of being silently misread.
"""
from __future__ import annotations

import re

from .util import DelegateError


def _fail(number: int, message: str):
    raise DelegateError("invalid_yaml", f"YAML line {number}: {message}", exit_code=2)


def _strip_comment(line: str) -> str:
    quote = None
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = None
        elif char in "\"'" and (index == 0 or line[index - 1] in " [{,:-"):
            quote = char
        elif char == "#" and (index == 0 or line[index - 1] in " \t"):
            return line[:index]
    return line


def _split_flow(body: str, number: int) -> list:
    parts, depth, quote, current = [], 0, None, ""
    for char in body:
        if quote:
            current += char
            quote = None if char == quote else quote
            continue
        if char in "\"'":
            quote = char
        elif char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(current.strip())
            current = ""
            continue
        current += char
    if quote or depth:
        _fail(number, "unbalanced quotes or brackets")
    if current.strip():
        parts.append(current.strip())
    return parts


def _scalar(token: str, number: int):
    token = token.strip()
    if token[:1] in ("&", "*", "!", "|", ">", "%", "@", "`"):
        _fail(number, f"unsupported YAML feature near {token[:10]!r}")
    if token[:1] == "[":
        if not token.endswith("]"):
            _fail(number, "unterminated list")
        return [_scalar(p, number) for p in _split_flow(token[1:-1], number)]
    if token[:1] == "{":
        if not token.endswith("}"):
            _fail(number, "unterminated mapping")
        result = {}
        for part in _split_flow(token[1:-1], number):
            key, sep, value = part.partition(":")
            if not sep:
                _fail(number, "expected key: value")
            result[_scalar(key, number)] = _scalar(value, number)
        return result
    if token[:1] in ('"', "'"):
        if len(token) < 2 or token[-1] != token[0]:
            _fail(number, "unterminated string")
        body = token[1:-1]
        if token[0] == "'":
            return body.replace("''", "'")
        return re.sub(r'\\(["\\nt])', lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), body)
    lowered = token.lower()
    if lowered in ("null", "~", ""):
        return None
    if lowered in ("true", "false"):
        return lowered == "true"
    if re.fullmatch(r"[-+]?\d+", token):
        return int(token)
    if re.fullmatch(r"[-+]?\d+\.\d+", token):
        return float(token)
    return token


KEY_RE = re.compile(r"""^("[^"]*"|'[^']*'|[^:\[\]{}"'][^:]*?)\s*:(\s+(.*))?$""")


def load(text: str):
    lines = []
    for number, raw in enumerate(text.splitlines(), 1):
        stripped = _strip_comment(raw).rstrip()
        if not stripped.strip() or stripped.strip() == "---" and not lines:
            continue
        if "\t" in stripped[: len(stripped) - len(stripped.lstrip())]:
            _fail(number, "tabs are not allowed for indentation")
        lines.append((len(stripped) - len(stripped.lstrip()), stripped.strip(), number))
    if not lines:
        return {}
    value, index = _block(lines, 0, lines[0][0])
    if index != len(lines):
        _fail(lines[index][2], "inconsistent indentation")
    return value


def _block(lines, index, indent):
    is_list = lines[index][1] == "-" or lines[index][1].startswith("- ")
    result = [] if is_list else {}
    while index < len(lines):
        current, content, number = lines[index]
        if current < indent:
            break
        if current > indent:
            _fail(number, "unexpected indentation")
        item = content == "-" or content.startswith("- ")
        if item != is_list:
            if is_list:
                break
            _fail(number, "list item inside a mapping")
        if is_list:
            rest = content[1:].strip()
            if not rest:
                if index + 1 < len(lines) and lines[index + 1][0] > indent:
                    value, index = _block(lines, index + 1, lines[index + 1][0])
                else:
                    value, index = None, index + 1
            elif KEY_RE.match(rest) and rest[0] not in "[{":
                lines[index] = (indent + 2, rest, number)
                value, index = _block(lines, index, indent + 2)
            else:
                value, index = _scalar(rest, number), index + 1
            result.append(value)
            continue
        match = KEY_RE.match(content)
        if not match:
            _fail(number, "expected 'key: value'")
        key = _scalar(match.group(1), number)
        if key in result:
            _fail(number, f"duplicate key {key!r}")
        rest = (match.group(3) or "").strip()
        index += 1
        if rest:
            result[key] = _scalar(rest, number)
        elif index < len(lines) and (
            lines[index][0] > indent or (lines[index][0] == indent and lines[index][1].startswith("- "))
        ):
            result[key], index = _block(lines, index, lines[index][0])
        else:
            result[key] = None
    return result, index


def frontmatter(text: str):
    """Split a markdown file into (metadata, body)."""
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end != -1:
            return load(text[4:end]) or {}, text[end + 4 :].lstrip("\n")
    return {}, text
