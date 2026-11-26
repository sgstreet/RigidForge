"""The project's geometry cache: what the import worker made from a STEP file (M2 task 25).

Reading a STEP file and computing its meshes, face descriptions and unit mass properties
is most of the time it takes to open a project. ``load_step`` keeps its picklable result
in the project's ``cache/geometry`` (gitignored, regenerable; design doc section 7) and
reuses it while the key is unchanged: the file's sha256, the scale, the tessellation
deflections, ``CACHE_VERSION`` (bump it when ``LoadedStep`` or the importers change what
they produce), the mass calculation's ``CALC_VERSION`` and the RigidForge version.

The entries are pickles, which can run code when loaded, and a project directory may come
from someone else. So each entry is signed with HMAC-SHA256 under a key kept in the
user's own cache directory (``~/.cache/rigidforge/cache-key``, made on first use, mode
0600); an entry without a valid signature, for example one copied in with a project, is
ignored and rebuilt. A broken or unreadable entry is never an error: the file is loaded
from scratch. Writing replaces the source file's older entries.
"""

import contextlib
import hashlib
import hmac
import json
import os
import pickle
import secrets
from pathlib import Path

from rigidforge import __version__
from rigidforge.physics.mass import CALC_VERSION

__all__ = ["CACHE_VERSION", "GeometryCache", "cache_key", "user_key_path"]

CACHE_VERSION = 1
"""Bump when what ``load_step`` returns changes, so older entries are not used."""
_MAGIC = b"RFGEOM1\n"
_SIGNATURE = 32


def cache_key(
    sha256: str, scale_to_si: float | None, linear_deflection: float, angular_deflection: float
) -> str:
    """The entry name for one way of loading one file."""
    inputs = {
        "sha256": sha256,
        "scale_to_si": scale_to_si,
        "linear_deflection": linear_deflection,
        "angular_deflection": angular_deflection,
        "cache_version": CACHE_VERSION,
        "calc_version": CALC_VERSION,
        "rigidforge": __version__,
    }
    text = json.dumps(inputs, sort_keys=True)
    return f"{sha256[:16]}-{hashlib.sha256(text.encode()).hexdigest()[:32]}"


def user_key_path() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "rigidforge" / "cache-key"


def _user_key() -> bytes:
    """The signing key, made on first use (32 random bytes, readable by the user only)."""
    path = user_key_path()
    with contextlib.suppress(OSError):
        data = path.read_bytes()
        if len(data) == 32:
            return data
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(key)
    os.replace(temp, path)
    return path.read_bytes()


class GeometryCache:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def _file(self, key: str) -> Path:
        return self.directory / f"{key}.pickle"

    def get(self, key: str) -> object | None:
        """The cached object, or ``None`` if there is no valid, signed entry."""
        try:
            data = self._file(key).read_bytes()
            if not data.startswith(_MAGIC):
                return None
            signature = data[len(_MAGIC) : len(_MAGIC) + _SIGNATURE]
            payload = data[len(_MAGIC) + _SIGNATURE :]
            expected = hmac.new(_user_key(), payload, hashlib.sha256).digest()
            if not hmac.compare_digest(signature, expected):
                return None
            return pickle.loads(payload)
        except Exception:  # a cache problem only means loading from scratch
            return None

    def put(self, key: str, value: object) -> bool:
        """Store ``value`` (atomically) and drop older entries for the same file. Returns
        whether it was written; failing to write is not an error."""
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            payload = pickle.dumps(value, protocol=pickle.HIGHEST_PROTOCOL)
            signature = hmac.new(_user_key(), payload, hashlib.sha256).digest()
            target = self._file(key)
            temp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
            temp.write_bytes(_MAGIC + signature + payload)
            os.replace(temp, target)
            prefix = key.split("-", 1)[0]
            for old in self.directory.glob(f"{prefix}-*.pickle"):
                if old != target:
                    old.unlink(missing_ok=True)
            return True
        except OSError:
            return False
