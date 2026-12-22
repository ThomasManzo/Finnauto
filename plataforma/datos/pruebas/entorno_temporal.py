"""Corre comandos sobre un Postgres descartable, sin abrir la base habitual."""
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from embedded_postgres import get_server


def main():
    with TemporaryDirectory(prefix='finauto-pruebas-') as carpeta:
        servidor = get_server(Path(carpeta) / 'pg', cleanup_mode='delete')
        try:
            info = servidor.get_postmaster_info()
            entorno = dict(os.environ, FINAUTO_DEBUG='1', FINAUTO_DB_URL='postgresql://postgres@/postgres?' +
                           urlencode({'host': str(info.socket_dir), 'port': info.port}))
            raiz = Path(__file__).resolve().parents[2]
            for comando in (['check'], ['makemigrations', '--check'], ['test', '--noinput', *sys.argv[1:]]):
                if subprocess.call([sys.executable, 'manage.py', *comando], cwd=raiz, env=entorno):
                    return 1
        finally:
            servidor.cleanup()
    return 0


if __name__ == '__main__':
    sys.exit(main())
