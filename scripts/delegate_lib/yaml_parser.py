"""YAML parser with PyYAML fast-path and stdlib-only deterministic fallback."""

from __future__ import annotations

from typing import Any


class YamlParseError(ValueError):
    """Raised when YAML input is malformed."""


def _split_top_level(text: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    quote: str | None = None
    escaped = False
    cur: list[str] = []
    for ch in text:
        if escaped:
            cur.append(ch)
            escaped = False
            continue
        if quote is not None:
            cur.append(ch)
            if ch == "\\" and quote == '"':
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            cur.append(ch)
            continue
        if ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
            if depth < 0:
                raise YamlParseError(f"Unbalanced closing bracket in flow value: {text!r}")
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    if quote is not None or depth != 0:
        raise YamlParseError(f"Unterminated flow value or quote: {text!r}")
    tail = "".join(cur)
    if tail.strip():
        parts.append(tail)
    return parts


def _parse_scalar(raw: str) -> Any:
    s = raw.strip()
    if s in ("", "~", "null", "Null", "NULL"):
        return None
    if s in ("true", "True", "TRUE"):
        return True
    if s in ("false", "False", "FALSE"):
        return False
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        return [_parse_scalar(x) for x in _split_top_level(inner)] if inner else []
    if s.startswith("{") and s.endswith("}"):
        inner = s[1:-1].strip()
        out: dict[str, Any] = {}
        for part in (_split_top_level(inner) if inner else []):
            if ":" not in part:
                raise YamlParseError(f"Invalid inline mapping entry: {part!r}")
            k, _, v = part.partition(":")
            out[str(_parse_scalar(k.strip()))] = _parse_scalar(v)
        return out
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        inner = s[1:-1]
        if s[0] == '"':
            inner = (
                inner.replace('\\"', '"')
                .replace("\\n", "\n")
                .replace("\\t", "\t")
                .replace("\\\\", "\\")
            )
        else:
            inner = inner.replace("''", "'")
        return inner
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        return s


def _strip_comment(line: str) -> str:
    quote: str | None = None
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if quote is not None:
            if ch == "\\" and quote == '"':
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
        elif ch == "#" and (idx == 0 or line[idx - 1] in (" ", "\t")):
            return line[:idx]
    return line


def _split_key_val(text: str) -> tuple[str, str] | None:
    quote: str | None = None
    for idx, ch in enumerate(text):
        if quote is not None:
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
        elif ch == ":" and (idx + 1 == len(text) or text[idx + 1] in (" ", "\t")):
            return text[:idx].strip(), text[idx + 1 :].strip()
    return None


def parse_yaml_stdlib(text: str) -> Any:
    """Parse a clean YAML subset using Python stdlib only."""
    raw_lines = text.splitlines()
    tokens: list[tuple[int, str, int]] = []
    idx = 0
    while idx < len(raw_lines):
        raw = raw_lines[idx]
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise YamlParseError(f"Tabs are not permitted for YAML indentation (line {idx + 1})")
        cleaned = _strip_comment(raw).rstrip()
        stripped = cleaned.strip()
        if not stripped or stripped in ("---", "..."):
            idx += 1
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        tokens.append((indent, stripped, idx + 1))
        idx += 1

    if not tokens:
        return {}

    def parse_block(pos: int, indent: int) -> tuple[Any, int]:
        if tokens[pos][1] == "-" or tokens[pos][1].startswith("- "):
            items: list[Any] = []
            while pos < len(tokens) and tokens[pos][0] == indent and (
                tokens[pos][1] == "-" or tokens[pos][1].startswith("- ")
            ):
                body = tokens[pos][1][1:].strip() if tokens[pos][1] == "-" else tokens[pos][1][2:].strip()
                line_no = tokens[pos][2]
                pos += 1
                if not body:
                    if pos < len(tokens) and tokens[pos][0] > indent:
                        val, pos = parse_block(pos, tokens[pos][0])
                        items.append(val)
                    else:
                        items.append(None)
                    continue
                kv = _split_key_val(body)
                if kv and not body.startswith(("[", "{", "'", '"')):
                    k, v = kv
                    item: dict[str, Any] = {}
                    if v in ("|", ">"):
                        raise YamlParseError(f"Block scalar inside inline list item unsupported at line {line_no}")
                    if v:
                        item[str(_parse_scalar(k))] = _parse_scalar(v)
                    elif pos < len(tokens) and tokens[pos][0] > indent + 2:
                        item[str(_parse_scalar(k))], pos = parse_block(pos, tokens[pos][0])
                    else:
                        item[str(_parse_scalar(k))] = None
                    if pos < len(tokens) and tokens[pos][0] > indent:
                        sub, pos = parse_block(pos, tokens[pos][0])
                        if isinstance(sub, dict):
                            item.update(sub)
                    items.append(item)
                else:
                    items.append(_parse_scalar(body))
            return items, pos

        mapping: dict[str, Any] = {}
        while pos < len(tokens) and tokens[pos][0] == indent and not (
            tokens[pos][1] == "-" or tokens[pos][1].startswith("- ")
        ):
            line_no = tokens[pos][2]
            kv = _split_key_val(tokens[pos][1])
            if not kv:
                raise YamlParseError(f"Expected key: value at line {line_no}: {tokens[pos][1]!r}")
            k_raw, v_raw = kv
            key = str(_parse_scalar(k_raw))
            pos += 1
            if v_raw in ("|", ">"):
                block_lines: list[str] = []
                block_indent: int | None = None
                while pos < len(tokens) and tokens[pos][0] > indent:
                    if block_indent is None:
                        block_indent = tokens[pos][0]
                    pad = " " * max(0, tokens[pos][0] - block_indent)
                    block_lines.append(pad + tokens[pos][1])
                    pos += 1
                mapping[key] = ("\n".join(block_lines) if v_raw == "|" else " ".join(block_lines))
            elif v_raw:
                mapping[key] = _parse_scalar(v_raw)
            elif pos < len(tokens) and tokens[pos][0] > indent:
                mapping[key], pos = parse_block(pos, tokens[pos][0])
            elif pos < len(tokens) and tokens[pos][0] == indent and (
                tokens[pos][1] == "-" or tokens[pos][1].startswith("- ")
            ):
                mapping[key], pos = parse_block(pos, indent)
            else:
                mapping[key] = None
        return mapping, pos

    result, end_pos = parse_block(0, tokens[0][0])
    if end_pos != len(tokens):
        raise YamlParseError(f"Unexpected indentation at line {tokens[end_pos][2]}")
    return result


def load_yaml(text: str, *, force_stdlib: bool = False) -> Any:
    """Load YAML safely, preferring PyYAML if available unless force_stdlib=True."""
    if not force_stdlib:
        try:
            import yaml  # type: ignore

            data = yaml.safe_load(text)
            return {} if data is None else data
        except ImportError:
            pass
        except Exception as exc:
            raise YamlParseError(str(exc)) from exc
    return parse_yaml_stdlib(text)
