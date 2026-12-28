"""Publish complete bounded contract receipts without replacing earlier evidence."""
from __future__ import annotations
import json
import math
import os
from pathlib import Path
import stat
import uuid


def member_limit():
    # Artifact admission imports discovery; receipt I/O must not introduce a
    # discovery/population import cycle before the CLI has selected its duty.
    from ..reporting.artifacts import MAX_MEMBER_BYTES
    return MAX_MEMBER_BYTES


def ordinary_path(path):
    path=Path(path).absolute()
    if any(parent.is_symlink() for parent in (path,*path.parents)):
        raise ValueError('Receipt path must not traverse symlinks')
    return path


def fingerprint(value):
    return value.st_dev,value.st_ino,value.st_size,value.st_mtime_ns,value.st_ctime_ns


def read_receipt(path):
    """Read an explicitly supplied ordinary member within the transport bound."""
    path=ordinary_path(path);limit=member_limit();metadata=path.lstat()
    if not stat.S_ISREG(metadata.st_mode) or not 0<metadata.st_size<=limit:
        raise ValueError('Receipt must be a nonempty bounded ordinary JSON file')
    descriptor=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(descriptor,'rb') as stream:
        before=os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or fingerprint(before)!=fingerprint(metadata):
            raise ValueError('Receipt identity changed before reading')
        body=stream.read(limit+1);after=os.fstat(stream.fileno())
    if not 0<len(body)<=limit or fingerprint(before)!=fingerprint(after) or fingerprint(after)!=fingerprint(path.lstat()):
        raise ValueError('Receipt changed or exceeded its transport bound while reading')
    ordinary_path(path)
    def unique(pairs):
        value={}
        for name,item in pairs:
            if name in value:raise ValueError('Duplicate receipt JSON key')
            value[name]=item
        return value
    def nonfinite(value):
        raise ValueError('Nonfinite receipt JSON value')
    def finite(value):
        parsed=float(value)
        if not math.isfinite(parsed):raise ValueError('Nonfinite receipt JSON number')
        return parsed
    return json.loads(body.decode('utf-8'),object_pairs_hook=unique,parse_constant=nonfinite,parse_float=finite)


def synchronize_directory(path):
    descriptor=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(descriptor)
    finally:os.close(descriptor)


def publish_receipt(path,value):
    """Publish once at a caller-admitted owning-artifacts path.

    A killed writer can leave its recognizable pending member for inspection.
    Each attempt owns a different pending name, so it never blocks a subsequent
    attempt at the same final path or permits replacing an earlier receipt.
    """
    path=ordinary_path(path)
    if path.exists():raise FileExistsError(path)
    limit=member_limit();pending=path.with_name('.'+path.name+'.pending-'+uuid.uuid4().hex)
    descriptor=os.open(pending,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        with os.fdopen(descriptor,'wb') as stream:
            size=0
            encoder=json.JSONEncoder(indent=2,ensure_ascii=True,allow_nan=False)
            for chunk in encoder.iterencode(value):
                body=chunk.encode('utf-8');size+=len(body)
                if size+1>limit:raise ValueError('Receipt exceeds its transport member bound')
                stream.write(body)
            stream.write(b'\n');stream.flush();os.fsync(stream.fileno())
        # Admit the exact serialized form too: converted object keys must not
        # publish duplicate JSON names that the maintained reader would refuse.
        read_receipt(pending)
        ordinary_path(path)
        os.link(pending,path,follow_symlinks=False)
        synchronize_directory(path.parent)
    finally:
        pending.unlink()
        synchronize_directory(path.parent)
