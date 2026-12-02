"""Restore a verified PostgreSQL backup into a NEW disposable database.

Uses the configured database credentials; never restores over an existing DB.
Run: python scripts/restore_drill.py /protected/backup/platform-TIMESTAMP
"""
import os
from pathlib import Path
import subprocess
import sys
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'NDOH_regulatory_bodies.settings')

import django
django.setup()
from django.conf import settings
from apps.common.backup import pg_tool, verify_backup
import psycopg2
from psycopg2 import sql


def main(directory):
    directory = Path(directory).resolve()
    manifest = verify_backup(directory)
    if manifest['database_engine'] != 'django.db.backends.postgresql':
        raise RuntimeError('This drill requires a PostgreSQL backup.')
    db = settings.DATABASES['default']
    name = 'ndoh_restore_drill_' + uuid.uuid4().hex[:16]
    options = dict(host=db.get('HOST'), port=db.get('PORT'), user=db.get('USER'), password=db.get('PASSWORD'))
    admin = psycopg2.connect(dbname=db['NAME'], **options)
    admin.autocommit = True
    created = False
    try:
        with admin.cursor() as cursor:
            cursor.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        created = True
        env = dict(os.environ, PGPASSWORD=str(db.get('PASSWORD') or ''))
        args = [pg_tool('pg_restore'), '--exit-on-error', '--no-owner', '--no-acl', '--dbname', name]
        for flag, field in [('--host', 'HOST'), ('--port', 'PORT'), ('--username', 'USER')]:
            if db.get(field):
                args.extend([flag, str(db[field])])
        args.append(str(directory / 'database.dump'))
        result = subprocess.run(args, env=env, capture_output=True, timeout=1800)
        if result.returncode:
            raise RuntimeError('Restore failed; database output withheld because it may contain record data.')
        restored = psycopg2.connect(dbname=name, **options)
        try:
            with restored.cursor() as cursor:
                counts = {}
                for table in ['django_migrations', 'accounts_user', 'workforce_nursingprofessional', 'dashboard_mappedentity']:
                    cursor.execute(sql.SQL('SELECT COUNT(*) FROM {}').format(sql.Identifier(table)))
                    counts[table] = cursor.fetchone()[0]
        finally:
            restored.close()
        with zipfile.ZipFile(directory / 'media.zip') as archive:
            if archive.testzip() is not None:
                raise RuntimeError('Media ZIP failed its full decompression check.')
            media_count = len(archive.infolist())
        print('PostgreSQL restore succeeded. Restored table counts:', counts)
        print('Media entries fully decompressed and verified:', media_count)
        print('Database restore and archive integrity passed; application-level recovery UAT is still required.')
    finally:
        try:
            if created:
                # Only drop the uniquely generated database that this invocation created.
                with admin.cursor() as cursor:
                    cursor.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(name)))
        finally:
            admin.close()


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Usage: python scripts/restore_drill.py BACKUP_DIRECTORY')
    main(sys.argv[1])
