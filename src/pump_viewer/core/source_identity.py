"""Local file identity; no project-specific assumptions."""
from pathlib import Path
import os
import hashlib


def signature(stat):
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def snapshot(paths):
    return {str(Path(p).absolute()): signature(Path(p).stat()) for p in paths}


def assert_unchanged(expected):
    if snapshot(expected) != expected:
        raise ValueError('Model/reference files changed; reopen the model before exporting.')


def sha256_file(path):
    from pump_viewer.analysis.work import checkpoint
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            checkpoint()
            digest.update(block)
    return digest.hexdigest()
