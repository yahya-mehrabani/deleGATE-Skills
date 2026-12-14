"""Minimal YAML-subset parser (fallback when PyYAML is unavailable).

Supports the constructs the Delegate configuration uses: nested mappings,
block lists of scalars and of mappings, inline lists, quoted strings, comments.
JSON is handled transparently. When PyYAML is installed it is preferred for
full YAML fidelity; otherwise this parser keeps the skill dependency-free.

Limitations (documented): no anchors/aliases, no multi-line block scalars,
no tabs for indentation, no flow mappings.
"""

import json


def parse(text):
    text = text or ""
    try:
        import yaml  # type: ignore

        return yaml.safe_load(text)
    except ImportError:
        pass
    stripped = text.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        return json.loads(text)
    return _Parser(_lines(text)).parse()


def _lines(text):
    out = []
    for raw in text.splitlines():
        line = _strip_comment(raw).rstrip()
        if not line.strip():
            continue
        if line.strip() == "---":
            continue
        indent = len(line) - len(line.lstrip(" "))
        if line.lstrip().startswith("\t"):
            raise ValueError("tabs are not allowed for indentation in delegate.yaml")
        out.append((indent, line.strip()))
    return out


def _strip_comment(line):
    out = []
    in_single = in_double = False
    for i, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double and (i == 0 or line[i - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out)


class _Parser:
    def __init__(self, lines):
        self.lines = lines
        self.i = 0

    def parse(self):
        if not self.lines:
            return {}
        obj, _ = self._block(self.lines[0][0])
        return obj

    def _block(self, indent):
        if self.i >= len(self.lines):
            return None, self.i
        if self.lines[self.i][1].startswith("- ") or self.lines[self.i][1] == "-":
            return self._list(indent)
        return self._map(indent)

    def _map(self, indent):
        result = {}
        while self.i < len(self.lines):
            line_indent, content = self.lines[self.i]
            if line_indent < indent:
                break
            if line_indent > indent:
                raise ValueError(f"unexpected indentation at line: {content!r}")
            if content.startswith("- "):
                break
            key, sep, value = self._split_key(content)
            if not sep:
                raise ValueError(f"expected 'key: value' at line: {content!r}")
            self.i += 1
            if value:
                result[key] = _scalar(value)
            else:
                if self.i < len(self.lines):
                    next_indent, next_content = self.lines[self.i]
                    if next_indent > indent:
                        nested, self.i = self._block(next_indent)
                        result[key] = nested
                    elif next_indent == indent and next_content.startswith("- "):
                        nested, self.i = self._list(indent)
                        result[key] = nested
                    else:
                        result[key] = None
                else:
                    result[key] = None
        return result, self.i

    def _list(self, indent):
        items = []
        while self.i < len(self.lines):
            line_indent, content = self.lines[self.i]
            if line_indent < indent or not (content.startswith("- ") or content == "-"):
                break
            if line_indent > indent:
                raise ValueError(f"unexpected indentation at line: {content!r}")
            item_text = content[2:].strip() if content.startswith("- ") else ""
            dash_indent = line_indent
            self.i += 1
            if not item_text:
                nested, self.i = self._block_next_indent(dash_indent)
                items.append(nested)
                continue
            key, sep, value = self._split_key(item_text)
            if sep:
                item = {}
                item[key] = _scalar(value) if value else None
                if not value and self.i < len(self.lines) and self.lines[self.i][0] > dash_indent:
                    nested, self.i = self._block(self.lines[self.i][0])
                    if isinstance(nested, dict):
                        item.update(nested)
                    else:
                        item[key] = nested
                while self.i < len(self.lines):
                    cont_indent, cont = self.lines[self.i]
                    if cont_indent <= dash_indent:
                        break
                    k2, sep2, v2 = self._split_key(cont)
                    if not sep2:
                        raise ValueError(f"unexpected continuation at line: {cont!r}")
                    self.i += 1
                    item[k2] = _scalar(v2) if v2 else None
                    if not v2 and self.i < len(self.lines) and self.lines[self.i][0] > cont_indent:
                        nested, self.i = self._block(self.lines[self.i][0])
                        item[k2] = nested
                items.append(item)
            else:
                items.append(_scalar(item_text))
        return items, self.i

    def _block_next_indent(self, dash_indent):
        if self.i < len(self.lines) and self.lines[self.i][0] > dash_indent:
            return self._block(self.lines[self.i][0])
        return None, self.i

    @staticmethod
    def _split_key(content):
        """Split 'key: value' honoring quoted keys."""
        if content.startswith('"') or content.startswith("'"):
            quote = content[0]
            end = content.find(quote, 1)
            if end == -1:
                return content, None, None
            key = content[1:end]
            rest = content[end + 1 :].lstrip()
            if rest.startswith(":"):
                value = rest[1:].strip()
                return key, ":", value
            return content, None, None
        idx = content.find(":")
        if idx == -1:
            return content, None, None
        if idx + 1 < len(content) and content[idx + 1] not in (" ",):
            return content, None, None
        key = content[:idx].strip()
        value = content[idx + 1 :].strip()
        return key, ":", value


def _scalar(text):
    text = text.strip()
    if text and text[0] in "[{":
        if text.startswith("["):
            return _inline_list(text)
        raise ValueError(f"flow mappings are not supported in fallback YAML mode: {text!r}")
    if text.startswith(('"', "'")) and len(text) >= 2 and text[-1] == text[0]:
        return text[1:-1]
    lowered = text.lower()
    if lowered in ("null", "~", ""):
        return None
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        pass
    return text


def _inline_list(text):
    assert text.startswith("[")
    depth = 0
    end = -1
    in_s = in_d = False
    for i, ch in enumerate(text):
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == "[" and not in_s and not in_d:
            depth += 1
        elif ch == "]" and not in_s and not in_d:
            depth -= 1
            if depth == 0:
                end = i
                break
    if end == -1:
        raise ValueError(f"unterminated inline list: {text!r}")
    inner = text[1:end]
    items = []
    for part in _split_inline(inner):
        part = part.strip()
        if part:
            items.append(_scalar(part))
    return items


def _split_inline(inner):
    parts = []
    buf = []
    in_s = in_d = False
    for ch in inner:
        if ch == "'" and not in_d:
            in_s = not in_s
            buf.append(ch)
        elif ch == '"' and not in_s:
            in_d = not in_d
            buf.append(ch)
        elif ch == "," and not in_s and not in_d:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return parts
