"""Serialize one book's archive operations and undo failed file replacements."""
import hashlib
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .engine import V3ValidationError


@contextmanager
def archive_lock(project):
    key = hashlib.sha256(os.path.normcase(str(project.resolve())).encode()).hexdigest()
    lock = Path(tempfile.gettempdir()) / f"novel-archive-{key}.lock"
    with lock.open("a+b") as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise V3ValidationError("本书有其他归档任务，稍后再试") from exc
        try:
            yield
        finally:
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def replace_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        item = Path(f.name)
        try:
            f.write(data)
        except BaseException:
            f.close()
            item.unlink(missing_ok=True)
            raise
    try:
        item.replace(path)
    finally:
        item.unlink(missing_ok=True)


def install(files, moved):
    """files is a sequence of (target, expected prior bytes or None, new bytes)."""
    written = []
    try:
        for path, before, after in files:
            if before is None:
                path.parent.mkdir(parents=True, exist_ok=True)
                # Do not overwrite a concurrent manual creation.
                with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
                    temp = Path(f.name)
                try:
                    temp.write_bytes(after)
                    if os.name == "nt":
                        temp.rename(path)  # Windows rejects existing destinations.
                    else:
                        os.link(temp, path)
                    written.append((path, before, after))
                finally:
                    temp.unlink(missing_ok=True)
            else:
                if path.read_bytes() != before:
                    raise V3ValidationError(f"归档期间文件已变化：{path.name}")
                replace_bytes(path, after)
                written.append((path, before, after))
    except BaseException as exc:
        conflicts = []
        for path, before, after in reversed(written):
            try:
                if path.read_bytes() != after:
                    conflicts.append(str(path))
                elif before is None:
                    path.unlink()
                else:
                    replace_bytes(path, before)
            except OSError:
                conflicts.append(str(path))
        for original, backup in reversed(moved):
            try:
                if original.exists():
                    conflicts.append(str(backup))
                else:
                    backup.rename(original)
            except OSError:
                conflicts.append(str(backup))
        if conflicts:
            raise V3ValidationError("回滚未完成，保留冲突文件供核对：" + "、".join(conflicts)) from exc
        raise
