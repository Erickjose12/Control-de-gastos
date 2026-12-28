"""Respaldo completo de los datos de Finanzas Local.

Usa el mismo codigo que el boton "Crear respaldo" de Perfil: copia la base de datos (via la API
de backup de sqlite3, segura aunque el servidor este corriendo) y todas las carpetas de adjuntos
en un unico .zip con marca de fecha/hora dentro de backups/.

Uso:
    .venv\\Scripts\\python.exe scripts\\backup.py          (Windows)
    python3 scripts/backup.py                            (Linux / PythonAnywhere)

Respeta las mismas variables de entorno que server.py (FINANZAS_DATA_DIR, FINANZAS_DEMO,
FINANZAS_BACKUP_DIR, FINANZAS_BACKUP_KEEP; por defecto conserva los ultimos 30 respaldos).
Para programarlo en PythonAnywhere (pestana Tasks) usa:
    FINANZAS_DATA_DIR=/home/USUARIO/finanzas_data python3 /home/USUARIO/Control-de-gastos/scripts/backup.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import server  # noqa: E402


def main() -> None:
    if not server.DATA.exists():
        print(f"No existe la carpeta de datos ({server.DATA}); nada que respaldar.")
        return
    for account in server.list_accounts():
        with server.use_account(account):
            backup = server.create_backup_file()
            print(f"Respaldo guardado en: {server.backup_dir() / backup['name']} ({backup['size'] / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
