"""Create a consistent local SQLite backup, including committed WAL data."""
import argparse
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def backup(source, destination):
    source, destination = Path(source), Path(destination)
    if not source.is_file():
        raise FileNotFoundError('Database not found')
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True, timeout=10)) as src:
            with closing(sqlite3.connect(destination)) as dst:
                src.backup(dst)
                if not all(row[0] == 'ok' for row in dst.execute('PRAGMA quick_check')):
                    raise RuntimeError('Backup integrity check failed')
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    return destination


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    data = Path(os.environ.get('DATA_DIR', str(Path(__file__).resolve().parent / 'data')))
    parser.add_argument('--source', type=Path, default=data / 'profiles.sqlite3')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    parser.add_argument('--destination', type=Path, default=data / 'backups' / ('profiles-' + stamp + '.sqlite3'))
    args = parser.parse_args()
    print(backup(args.source, args.destination))
