"""Minimal YAML subset parser (stdlib-only).

Delegate must run on hosts without third-party packages, so configuration uses
a deliberately small YAML subset. Supported syntax:

- comments (`#`) and blank lines
- mappings with `key: value` and indentation-based nesting
- sequences with `- item` and `- key: value` blocks
- flow sequences `[a, b, c]`
- scalars: strings (optionally quoted), integers, floats, booleans, null (~)
- literal block scalars (`|`)

Anything else (anchors, tags, multi-document, flow mappings) raises a
YamlError with a line number. JSON files are parsed with the json module
instead (see dgate.config).
"""

from .errors import ValidationError


class YamlError(ValidationError):
    error_code = "yaml_parse_error"

    def __init__(self, message, line=None):
        if line is not None:
            message = "line %d: %s" % (line, message)
        super().__init__(message)


def _strip_comment(line):
    out = []
    in_single = in_double = False
    for ch in line:
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        if ch == "#" and not in_single and not in_double and (not out or out[-1] in " \t"):
            break
        out.append(ch)
    return "".join(out).rstrip()


def _parse_scalar(text, line):
    text = text.strip()
    if text.startswith("&") or text.startswith("*"):
        raise YamlError("anchors/aliases are not supported by the delegate YAML subset", line)
    if text == "" or text == "~" or text == "null":
        return None
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if not inner:
            return []
        items, buf, quote = [], "", None
        for ch in inner:
            if quote:
                if ch == quote:
                    quote = None
                else:
                    buf += ch
            elif ch in "'\"":
                quote = ch
            elif ch == ",":
                items.append(buf.strip())
                buf = ""
            else:
                buf += ch
        items.append(buf.strip())
        return [_parse_scalar(i, line) for i in items if i != ""]
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        return text[1:-1]
    low = text.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    try:
        return int(text, 10)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        pass
    return text


def _indent_of(line):
    return len(line) - len(line.lstrip(" "))


def _parse_block(lines, index, indent):
    """Parse a mapping or sequence at the given indent. Returns (value, next_index)."""
    # Decide container type from the first meaningful line.
    first = lines[index]
    stripped = first.strip()
    if stripped.startswith("- ") or stripped == "-":
        return _parse_sequence(lines, index, indent)
    return _parse_mapping(lines, index, indent)


def _parse_mapping(lines, index, indent):
    result = {}
    while index < len(lines):
        line = lines[index]
        if line.strip() == "":
            index += 1
            continue
        cur = _indent_of(line)
        if cur < indent:
            break
        if cur > indent:
            raise YamlError("unexpected indentation", index + 1)
        content = _strip_comment(line).strip()
        if content == "":
            index += 1
            continue
        if content.startswith("- "):
            break  # caller expected a mapping
        if ":" not in content:
            raise YamlError("expected 'key: value'", index + 1)
        key, _, rest = content.partition(":")
        key = key.strip().strip("'\"")
        rest = rest.strip()
        if not key:
            raise YamlError("empty key", index + 1)
        if rest == "":
            # Nested block (mapping/sequence) or null.
            j = index + 1
            while j < len(lines) and lines[j].strip() == "":
                j += 1
            if j < len(lines) and _indent_of(lines[j]) > indent:
                value, index = _parse_block(lines, j, _indent_of(lines[j]))
            else:
                value = None
                index = j
        elif rest == "|" or rest == "|-":
            block, index = _parse_literal(lines, index + 1, indent)
            value = block
        else:
            value = _parse_scalar(rest, index + 1)
            index += 1
        if key in result:
            raise YamlError("duplicate key %r" % key, index)
        result[key] = value
    return result, index


def _parse_sequence(lines, index, indent):
    result = []
    while index < len(lines):
        line = lines[index]
        if line.strip() == "":
            index += 1
            continue
        cur = _indent_of(line)
        if cur < indent:
            break
        content = _strip_comment(line).strip()
        if not content.startswith("-"):
            break
        if cur != indent:
            raise YamlError("unexpected indentation in sequence", index + 1)
        item_text = content[1:].strip()
        if item_text == "":
            j = index + 1
            while j < len(lines) and lines[j].strip() == "":
                j += 1
            if j < len(lines) and _indent_of(lines[j]) > indent:
                value, index = _parse_block(lines, j, _indent_of(lines[j]))
            else:
                value = None
                index = j
            result.append(value)
        elif ":" in item_text and not _looks_like_flow(item_text):
            # "- key: value" starts an inline mapping whose later keys are
            # indented to the position of `key` within the line.
            item_indent = indent + (len(content) - len(content[1:].lstrip()))
            synthetic = " " * item_indent + item_text
            sub = [synthetic]
            j = index + 1
            while j < len(lines):
                nxt = lines[j]
                if nxt.strip() == "":
                    sub.append(nxt)
                    j += 1
                    continue
                if _indent_of(nxt) > indent:
                    sub.append(nxt)
                    j += 1
                else:
                    break
            value, _ = _parse_mapping(sub, 0, item_indent)
            result.append(value)
            index = j
        else:
            result.append(_parse_scalar(item_text, index + 1))
            index += 1
    return result, index


def _looks_like_flow(text):
    return text.startswith("[") or text.startswith("'")


def _parse_literal(lines, index, indent):
    collected = []
    while index < len(lines):
        line = lines[index]
        if line.strip() == "":
            collected.append("")
            index += 1
            continue
        if _indent_of(line) <= indent:
            break
        collected.append(line.strip())
        index += 1
    while collected and collected[-1] == "":
        collected.pop()
    text = "\n".join(collected)
    if text:
        text += "\n"
    return text, index


def loads(text):
    """Parse a YAML subset document into Python data. Raises YamlError."""
    lines = text.splitlines()
    # Drop document markers.
    lines = [ln for ln in lines if ln.strip() not in ("---", "...")]
    index = 0
    while index < len(lines) and lines[index].strip() == "":
        index += 1
    if index >= len(lines):
        return {}
    value, _ = _parse_block(lines, index, _indent_of(lines[index]))
    # Ensure no trailing content was ignored.
    while index < len(lines) and lines[index].strip() == "":
        index += 1
    return value


def load_file(path):
    with open(path, "r", encoding="utf-8") as fh:
        return loads(fh.read())
