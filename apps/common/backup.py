"""Local backup creation and integrity checks. No credentials are archived."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import zipfile
from contextlib import closing

from django.conf import settings
from django.core.management.base import CommandError
from django.utils import timezone


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def pg_tool(name):
    configured = os.environ.get('PG_BIN', '')
    path = Path(configured) / (name + ('.exe' if os.name == 'nt' else '')) if configured else None
    resolved = str(path) if path and path.is_file() else shutil.which(name)
    if not resolved:
        raise CommandError(f'{name} was not found. Install PostgreSQL client tools and set PG_BIN.')
    return resolved


def create_backup(root):
    root = Path(root).expanduser().resolve()
    media = Path(settings.MEDIA_ROOT).resolve()
    private = Path(getattr(settings, 'PRIVATE_COLLECTION_ROOT', media.parent / 'private_collections')).resolve()
    for public_root in [media, private, Path(settings.STATIC_ROOT).resolve(), Path(settings.BASE_DIR) / 'static']:
        if root == public_root or public_root in root.parents:
            raise CommandError('Backups must be stored outside media and static directories.')
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    destination = root / timezone.now().strftime('platform-%Y%m%dT%H%M%S%fZ')
    destination.mkdir(mode=0o700)
    db = settings.DATABASES['default']
    engine = db['ENGINE']
    try:
        if engine == 'django.db.backends.postgresql':
            database = destination / 'database.dump'
            env = dict(os.environ, PGPASSWORD=str(db.get('PASSWORD') or ''))
            args = [pg_tool('pg_dump'), '--format=custom', '--no-owner', '--no-acl', '--file', str(database)]
            for option, field in [('--host', 'HOST'), ('--port', 'PORT'), ('--username', 'USER')]:
                if db.get(field):
                    args.extend([option, str(db[field])])
            args.extend(['--dbname', str(db['NAME'])])
            subprocess.run(args, env=env, check=True, capture_output=True, timeout=1800)
            subprocess.run([pg_tool('pg_restore'), '--list', str(database)], check=True, capture_output=True, timeout=60)
        elif engine == 'django.db.backends.sqlite3':
            database = destination / 'database.sqlite3'
            source_path = Path(db['NAME']).resolve()
            with closing(sqlite3.connect(source_path.as_uri() + '?mode=ro', uri=True)) as source, closing(sqlite3.connect(database)) as target:
                source.backup(target)
                if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    raise CommandError('SQLite backup integrity check failed.')
        else:
            raise CommandError('Unsupported database engine for backup.')
        uploads = destination / 'media.zip'
        if not media.is_dir():
            raise CommandError('MEDIA_ROOT does not exist; refusing an incomplete backup.')
        with zipfile.ZipFile(uploads, 'w', compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
            for path in media.rglob('*'):
                if path.is_symlink() or not path.resolve().is_relative_to(media):
                    raise CommandError('Media symlinks are unsupported; use a storage snapshot instead.')
                if path.is_file():
                    archive.write(path, path.relative_to(media).as_posix())
        with zipfile.ZipFile(uploads) as archive:
            if archive.testzip() is not None:
                raise CommandError('Media backup integrity check failed.')
        files = [database, uploads]
        if private.is_dir():
            evidence = destination / 'private_collections.zip'
            with zipfile.ZipFile(evidence, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
                for path in private.rglob('*'):
                    if path.is_symlink() or not path.resolve().is_relative_to(private):
                        raise CommandError('Private evidence symlinks are unsupported.')
                    if path.is_file():
                        archive.write(path, path.relative_to(private).as_posix())
            files.append(evidence)
        manifest = {
            'version': 1, 'created_at': timezone.now().isoformat(), 'database_engine': engine,
            'consistency': 'Database snapshot; pause application writes for a coordinated database/media recovery point.',
            'files': {path.name: {'sha256': digest(path), 'bytes': path.stat().st_size} for path in files},
        }
        (destination / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        return destination
    except subprocess.SubprocessError as exc:
        # Do not echo connection strings, usernames, or database output to logs.
        raise CommandError(f'PostgreSQL backup failed ({type(exc).__name__}); no completed manifest was written.') from None


def verify_backup(directory):
    directory = Path(directory).resolve()
    try:
        manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
        expected_db = 'database.dump' if manifest['database_engine'] == 'django.db.backends.postgresql' else 'database.sqlite3'
        if manifest['version'] != 1 or set(manifest['files']) not in ({expected_db, 'media.zip'}, {expected_db, 'media.zip', 'private_collections.zip'}):
            raise ValueError('Invalid backup manifest')
        for name, expected in manifest['files'].items():
            path = directory / name
            if path.is_symlink() or not path.is_file() or path.stat().st_size != expected['bytes'] or digest(path) != expected['sha256']:
                raise ValueError(f'Integrity check failed for {name}')
        with zipfile.ZipFile(directory / 'media.zip') as archive:
            if archive.testzip() is not None:
                raise ValueError('Media archive is damaged')
        if 'private_collections.zip' in manifest['files']:
            with zipfile.ZipFile(directory / 'private_collections.zip') as archive:
                if archive.testzip() is not None:
                    raise ValueError('Private evidence archive is damaged')
        return manifest
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as exc:
        raise CommandError(f'Backup verification failed: {exc}') from None
