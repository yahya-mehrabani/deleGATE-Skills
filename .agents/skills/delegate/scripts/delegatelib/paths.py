"""Safe path handling: traversal prevention and repo discovery.

Artifact and state paths must always resolve inside their authorized root.
Absolute paths pointing outside the root, or any '..' component that escapes
the root, are rejected before any file operation happens.
"""

import os


class PathError(Exception):
    pass


def safe_resolve(root, relative):
    root = os.path.abspath(root)
    candidate = os.path.abspath(os.path.join(root, str(relative)))
    if candidate != root and not candidate.startswith(root + os.sep):
        raise PathError(f"path escapes authorized root: {relative!r}")
    return candidate


def ensure_inside(root, candidate):
    root = os.path.abspath(root)
    candidate = os.path.abspath(candidate)
    if candidate != root and not candidate.startswith(root + os.sep):
        raise PathError(f"path escapes authorized root: {candidate!r}")
    return candidate


def find_repo_root(start=None):
    start = os.path.abspath(start or os.getcwd())
    current = start
    while True:
        if os.path.isdir(os.path.join(current, ".git")) or os.path.isfile(os.path.join(current, ".git")):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent


def repo_root_or_error(explicit=None):
    from .errors import UsageError

    if explicit:
        root = os.path.abspath(explicit)
        if not os.path.isdir(root):
            raise UsageError(f"repo root does not exist: {root}")
        return root
    found = find_repo_root()
    if not found:
        raise UsageError(
            "no git repository found from the current directory; pass --repo-root explicitly"
        )
    return found
