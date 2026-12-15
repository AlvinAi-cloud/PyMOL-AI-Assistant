"""A private project per live scene. Only the explicit recovery picker can cross scenes."""
from contextlib import contextmanager
from pathlib import Path
import hashlib
import json
import uuid

from .config import write_json


def scene_identity(cmd):
    """Detect externally loaded/replaced molecular objects without transmitting coordinates.

    The local array's identity also changes on reloading the same PDB under
    the same name. Assistant changes are adopted after each batch.
    """
    objects = []
    for name in cmd.get_names("objects"):
        kind = cmd.get_type(name)
        if kind == "object:molecule":
            token = None
            try:
                frame = cmd.get_coordset(name, 1, copy=0)
                if frame is not None:
                    token = (frame.__array_interface__["data"][0], frame.shape,
                             hashlib.blake2s(frame[::max(1, len(frame)//64)].tobytes()).digest())
            except Exception:
                pass
            objects.append((name, kind, token))
        elif kind not in {"object:measurement", "object:group", "object:alignment"}:
            objects.append((name, kind, None))
    return tuple(sorted(objects))


def new_project(cmd):
    token = uuid.uuid4().hex
    adopt_scene(cmd, token)
    return token


def project_for(cmd):
    state = cmd.__dict__.get("_pma_project")
    if not state:
        return new_project(cmd)
    current = scene_identity(cmd)
    if state[0] != current:
        # Reopening the very same saved document can reallocate all arrays.
        def content(rows):
            return [(name, kind, data[1:] if data else None) for name, kind, data in rows]
        if not state[2] or cmd.get("session_file") != state[2] or content(state[0]) != content(current):
            return new_project(cmd)
    cmd._pma_project = (current, state[1], cmd.get("session_file"))
    return state[1]


def adopt_scene(cmd, project):
    cmd._pma_project = (scene_identity(cmd), project, cmd.get("session_file"))


@contextmanager
def preserve_document(cmd):
    """Native .pse load/save changes PyMOL's Save target even for temporary files."""
    original = cmd.get("session_file")
    try:
        yield
    finally:
        if cmd.get("session_file") != original:
            cmd.set("session_file", original, quiet=1)


def scope_key(connection):
    info = connection or {}
    # Avoid storing any login, path or key in the name.
    key = [info.get(k, "") for k in ("provider", "endpoint", "accountId", "scope")]
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()[:24]


class Conversations:
    """Persist chat text locally. Tool traces and images never become chat memory."""
    def __init__(self, directory):
        self.directory = Path(directory) / "conversations"
        self.scope = self.current = None
        self.recent = {}

    def switch(self, project, connection):
        scope = (project, scope_key(connection))
        if scope == self.scope:
            return False
        self.scope = scope
        self.select(self.recent.get(scope) or uuid.uuid4().hex)
        return True

    def select(self, identifier=None):
        self.current = identifier or uuid.uuid4().hex
        self.recent[self.scope] = self.current

    @property
    def folder(self):
        return self.directory.joinpath(*self.scope)

    @property
    def path(self):
        return self.folder / (self.current + ".json")

    def save(self, history):
        rows = [row for row in history if row["role"] in ("You", "Assistant")][-60:]
        if rows:
            write_json(self.path, rows)
        else:
            self.path.unlink(missing_ok=True)

    @staticmethod
    def read(path):
        try:
            if path.stat().st_size <= 4_000_000:
                items = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(items, list):
                    return [r for r in items[-60:] if isinstance(r, dict)
                            and r.get("role") in ("You", "Assistant") and isinstance(r.get("text"), str)]
        except (OSError, ValueError):
            pass
        return []

    def entries(self, archived=False):
        matches = self.directory.glob("*/*/*.json") if archived else self.folder.glob("*.json")
        return sorted((p for p in matches if p.is_file() and not p.is_symlink()),
                      key=lambda p: p.stat().st_mtime, reverse=True)
