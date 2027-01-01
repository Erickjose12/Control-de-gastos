from __future__ import annotations

import csv
import base64
import calendar
import contextvars
import functools
import socket
import hashlib
import hmac
import io
import json
import math
import mimetypes
import os
import re
import secrets
import shutil
import smtplib
import sqlite3
import ssl
import tempfile
import textwrap
import threading
import time
import traceback
import unicodedata
import zipfile
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from http import cookies
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from html import escape as xml_escape
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree
from urllib.parse import parse_qs, urlparse
from urllib.request import urlopen
from contextlib import contextmanager

try:
    from pypdf import PdfReader
except Exception:  # pragma: no cover
    PdfReader = None


ROOT = Path(__file__).parent
STATIC = ROOT / "static"
DATA = Path(os.environ.get("FINANZAS_DATA_DIR", ROOT / "data"))
DB = DATA / "finanzas.db"
WEDDING_FILES = DATA / "wedding_files"
HOUSE_FILES = DATA / "house_files"
TRANSACTION_FILES = DATA / "transaction_files"
DEBT_FILES = DATA / "debt_files"
JOB_FILES = DATA / "job_files"
PROFILE_FILES = DATA / "profile_files"
PROJECT_FILES = DATA / "project_files"
DEMO_MODE = os.environ.get("FINANZAS_DEMO", "").lower() in {"1", "true", "yes", "demo"}
EXCHANGE_RATE_URL = "https://open.er-api.com/v6/latest/USD"
DEFAULT_USD_GTQ_RATE = 7.8
LEGACY_WEDDING_DB = ROOT.parent / "Control-de-gastos-de-boda" / "data" / "boda.db"
APP_HOST = os.environ.get("FINANZAS_HOST", "127.0.0.1")
APP_PORT = int(os.environ.get("PORT", os.environ.get("FINANZAS_PORT", "8765")))
AUTH_ENABLED = os.environ.get("FINANZAS_AUTH", "1").lower() not in {"0", "false", "no", "off"}
AUTH_USER = os.environ.get("FINANZAS_USER", "ErickTest")
AUTH_PASSWORD = os.environ.get("FINANZAS_PASSWORD", "cambiar-esta-clave")
AUTH_PASSWORD_HASH = os.environ.get("FINANZAS_PASSWORD_HASH", "")
SESSION_SECRET_FROM_ENV = bool(os.environ.get("FINANZAS_SESSION_SECRET"))
# Sin secreto explicito generamos uno aleatorio por proceso: los tokens no son
# falsificables aunque no se configure. Contrapartida: las sesiones no sobreviven
# a un reinicio, algo aceptable para una app de un solo usuario.
SESSION_SECRET = os.environ.get("FINANZAS_SESSION_SECRET") or secrets.token_hex(32)
SESSION_COOKIE = "finanzas_session"
SESSION_TTL_SECONDS = int(os.environ.get("FINANZAS_SESSION_TTL", str(60 * 60 * 12)))
SECURE_COOKIE = os.environ.get("FINANZAS_SECURE_COOKIE", "").lower() in {"1", "true", "yes", "on"}


def password_matches(password: str) -> bool:
    if AUTH_PASSWORD_HASH:
        digest = hashlib.sha256(password.encode("utf-8")).hexdigest()
        return hmac.compare_digest(digest, AUTH_PASSWORD_HASH)
    return hmac.compare_digest(password, AUTH_PASSWORD)


def make_session_token(username: str, version: int = 1) -> str:
    expires_at = int(time.time()) + SESSION_TTL_SECONDS
    payload = f"{username}|{version}|{expires_at}|{secrets.token_hex(8)}"
    signature = hmac.new(SESSION_SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    token = f"{payload}|{signature}".encode("utf-8")
    return base64.urlsafe_b64encode(token).decode("ascii")


def read_session_token(token: str | None) -> tuple[str, int, str, int] | None:
    """Devuelve (usuario, version de sesion, identificador, vencimiento) si el token es valido y no vencio."""
    if not token:
        return None
    try:
        decoded = base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8")
        username, version_text, expires_at_text, nonce, signature = decoded.rsplit("|", 4)
        payload = f"{username}|{version_text}|{expires_at_text}|{nonce}"
        expected = hmac.new(SESSION_SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return None
        if int(expires_at_text) < int(time.time()):
            return None
        return username, int(version_text), nonce, int(expires_at_text)
    except Exception:
        return None


# Solo la pagina lleva la politica completa: ponerla en un PDF impediria que el navegador lo muestre.
# 'unsafe-inline' es para estilos (anchos de barras y color de la marca), nunca para scripts.
PAGE_CSP = "; ".join((
    "default-src 'self'",
    "script-src 'self' https://cdn.jsdelivr.net/npm/chart.js@4.4.4/dist/chart.umd.js",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'self'",
))


def security_headers() -> list[tuple[str, str]]:
    """Cabeceras de toda respuesta (server.py y wsgi.py). La app se incrusta a si misma para ver comprobantes."""
    headers = [
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "SAMEORIGIN"),
        ("Referrer-Policy", "same-origin"),
        ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
    ]
    if SECURE_COOKIE:
        headers.append(("Strict-Transport-Security", "max-age=31536000"))
    return headers

SAVINGS_ACCOUNT = "Banrural - Cuenta ahorro"
FUND_ACCOUNT = "GYT - Cuenta ahorro sueldo"
FUND_CATEGORY = "Fondo mensual"
# Valores con los que se crea el "Fondo mensual" cuando hace falta (ver migrate_savings_and_funds).
# Se configuran por entorno; sin configurar nacen en cero. Solo el modo demo usa montos de ejemplo.
FUND_MONTHLY_AMOUNT = float(os.environ.get("FINANZAS_FUND_MONTHLY_AMOUNT", "0") or 0)
FUND_INITIAL_BALANCE = float(os.environ.get("FINANZAS_FUND_INITIAL_BALANCE", "0") or 0)
DEMO_FUND_MONTHLY_AMOUNT = 500
DEMO_FUND_INITIAL_BALANCE = 6129.74

ACCOUNTS = [
    "GYT - Cuenta ahorro sueldo",
    "GYT - Tarjeta debito",
    "GYT - Tarjeta credito",
    "BAC - Cuenta ahorro USD",
    SAVINGS_ACCOUNT,
    "Banco Industrial - Cuenta ahorro",
    "Efectivo",
    "Otro banco",
    "Otro",
]

INCOME_CATEGORIES = ["Sueldo GYT", "Sueldo BAC USD", "Venta USD", "Trabajo extra", "Otros ingresos"]
EXPENSE_CATEGORIES = [
    "Alquiler / vivienda",
    "Servicios",
    "Supermercado",
    "Transporte",
    "Comida fuera",
    "Salud",
    "Educacion",
    "Deudas",
    "Entretenimiento",
    "Ropa",
    "Ahorro / inversion",
    "Emergencias",
    "Otros gastos",
]
SAVINGS_CATEGORIES = ["Ahorro Banrural", "Ahorro extra", "Ahorro", "Salida ahorro"]
AHORRO_CATEGORY_IN = "Ahorro"
AHORRO_CATEGORY_OUT = "Salida ahorro"
AHORRO_TYPES = ["Ahorro", "Fondo"]
TRANSFER_CATEGORIES = ["Pago tarjeta", "Transferencia entre cuentas", "Retiro efectivo", "Fondo mensual"]
CATEGORIES = INCOME_CATEGORIES + EXPENSE_CATEGORIES + SAVINGS_CATEGORIES + TRANSFER_CATEGORIES
TRANSACTION_TYPES = ["Ingreso", "Gasto", "Ahorro", "Venta USD", "Transferencia"]
WEDDING_CATEGORIES = [
    "Lugar",
    "Comida",
    "Decoracion",
    "Musica",
    "Fotografia",
    "Vestuario",
    "Invitaciones",
    "Otro",
]
DEBT_TYPES = ["Tarjeta de credito", "Prestamo", "Otro pago"]
DEBT_PAYMENT_CATEGORY = "Pago tarjeta"
HOUSE_PAYMENT_CATEGORY = "Pago casa"
WEDDING_PAYMENT_CATEGORY = "Pago boda"

# Secciones de proyecto con presupuesto que cada quien crea. El tipo es libre: estos solo sugieren categorias.
PROJECT_PAYMENT_CATEGORY = "Pago proyecto"
PROJECT_KINDS = {
    "viaje": ("Viaje o vacaciones", ["Boletos", "Hospedaje", "Alimentación", "Transporte", "Actividades", "Otro"]),
    "obra": ("Construcción o remodelación", ["Materiales", "Mano de obra", "Muebles", "Permisos", "Herramientas", "Otro"]),
    "estudios": ("Estudios o colegiatura", ["Inscripción", "Colegiatura", "Libros y útiles", "Uniforme", "Transporte", "Otro"]),
    "evento": ("Evento o celebración", ["Lugar", "Comida y bebida", "Decoración", "Invitaciones", "Música", "Fotografía", "Vestuario", "Otro"]),
    "vehiculo": ("Vehículo", ["Enganche", "Cuota", "Seguro", "Mantenimiento", "Repuestos", "Trámites", "Otro"]),
    "otro": ("Otro proyecto", ["General", "Otro"]),
}
PROJECT_ICONS = ("folder", "plane", "hammer", "book", "gift", "car", "heart", "home", "paw", "phone")
MAX_PROJECTS = 15
JOB_CONCEPTS = ["Sueldo mensual", "Aguinaldo", "Bono 14", "Otro"]
JOB_CURRENCIES = ["GTQ", "USD"]
WEDDING_SAMPLE_EXPENSES = [
    {
        "date": "2026-08-15",
        "description": "Reserva de salon",
        "category": "Lugar",
        "vendor": "Jardin Las Flores",
        "amount": 15000,
        "initialPayment": 5000,
        "paymentDate": "2026-08-15",
    },
    {
        "date": "2026-08-20",
        "description": "Cena para invitados",
        "category": "Comida",
        "vendor": "Banquetes Aurora",
        "amount": 22000,
        "initialPayment": 22000,
        "paymentDate": "2026-06-15",
    },
    {
        "date": "2026-09-01",
        "description": "Fotografia y video",
        "category": "Fotografia",
        "vendor": "Luz Studio",
        "amount": 6800,
        "initialPayment": 3500,
        "paymentDate": "2026-09-01",
    },
]
RECURRING_CATEGORIES = [
    "Vivienda",
    "Servicios",
    "Suscripciones",
    "Salud y bienestar",
    "Ahorro",
    "Otro",
]
RECURRING_PAYMENT_METHODS = ["TC", "Tarjeta de debito", "Efectivo"]
DEMO_RECURRING_SAMPLE_EXPENSES = [
    ("Internet casa", "Servicios", "TC", 325.00, "Mensual"),
    ("Streaming familiar", "Suscripciones", "TC", 89.00, "Mensual"),
    ("Gimnasio", "Salud y bienestar", "Tarjeta de debito", 180.00, "Mensual"),
    ("Cuota vivienda", "Vivienda", "Efectivo", 1200.00, "Mensual"),
    ("Respaldo nube", "Suscripciones", "TC", 240.00, "Anual"),
]

DATE_RE = re.compile(r"^(\d{2}/\d{2}/\d{4})\s+(\d+)\s+(.*)$")
AMOUNT_RE = re.compile(r"(-?Q[\d,]+\.\d{2})\s+(Q[\d,]+\.\d{2})$")
# Oficina, descripcion, referencia, secuencial y tipo de cheque: solo la descripcion dice que es el movimiento.
BANRURAL_ENTRY_RE = re.compile(r"^\d{2,5} (\S.*?)(?: (\d+))? \d{5,}(?: (?:EFECTIVO|PROPIO|LOCAL))?$", re.IGNORECASE)
GYT_INNER_DATE_RE = re.compile(r"^(\D.*?)\s+(\d{2}/\d{2}/\d{4}\s+\d+)\s+(.*-?Q[\d,]+\.\d{2}\s+Q[\d,]+\.\d{2})$")
CARD_ENTRY_RE = re.compile(r"^(\d{2}/\d{2}/\d{4})\s+(\S+)\s+(.*?)\s+(-?(?:QTZ|DOL))\s+([\d,]+\.\d{2})(?:\s*\d{1,3})?$")
PDF_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4}|\d{2}-\d{2}-\d{4})\b")
PDF_MONEY_RE = re.compile(r"-?\s*Q?\s*\d{1,3}(?:,\d{3})*(?:\.\d{2})|-?\s*Q?\s*\d+\.\d{2}")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path())
    conn.row_factory = sqlite3.Row
    return conn


# Encendido mientras se atiende una peticion; las migraciones y restauraciones no se revisan.
_guard_savings: contextvars.ContextVar[bool] = contextvars.ContextVar("guard_savings", default=False)
_written_files: contextvars.ContextVar[list | None] = contextvars.ContextVar("written_files", default=None)


@contextmanager
def db_connection():
    conn = connect()
    written: list = []  # (archivo, contenido anterior o None) guardados mientras dura la conexion
    token = _written_files.set(written)
    try:
        yield conn
        if conn.total_changes and _guard_savings.get():
            check_savings(conn)
        conn.commit()
    except BaseException:
        # Lo que se rechaza no deja su comprobante guardado sin uso.
        for file_path, previous in reversed(written):
            if previous is None:
                file_path.unlink(missing_ok=True)
            else:
                file_path.write_bytes(previous)
        raise
    finally:
        _written_files.reset(token)
        conn.close()


def migrate_jobs_schema_begin(conn: sqlite3.Connection) -> None:
    # La primera version de "Trabajos" era de montos acordados/por cobrar (columna kind). Se
    # reemplazo por un registro de pagos recibidos por empresa: si quedan tablas con el
    # esquema viejo se apartan aqui y finish_jobs_migration copia lo que tengan.
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
    if "kind" in columns:
        conn.execute("DROP TABLE IF EXISTS jobs_old")
        conn.execute("DROP TABLE IF EXISTS job_payments_old")
        conn.execute("ALTER TABLE job_payments RENAME TO job_payments_old")
        conn.execute("ALTER TABLE jobs RENAME TO jobs_old")


def finish_jobs_migration(conn: sqlite3.Connection) -> None:
    tables = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "jobs_old" not in tables:
        return
    conn.execute(
        "INSERT INTO jobs (id, name, currency, note, created_at) "
        "SELECT id, name, currency, note, created_at FROM jobs_old"
    )
    if "job_payments_old" in tables:
        conn.execute(
            """
            INSERT INTO job_payments
            (id, job_id, date, concept, amount, exchange_rate, gtq_amount, account, note, transaction_id,
             attachment_name, attachment_path, attachment_mime, created_at)
            SELECT id, job_id, date, 'Otro', amount, exchange_rate, gtq_amount, account, note, transaction_id,
                   attachment_name, attachment_path, attachment_mime, created_at
            FROM job_payments_old
            """
        )
        conn.execute("DROP TABLE job_payments_old")
    conn.execute("DROP TABLE jobs_old")


def init_db() -> None:
    token = _guard_savings.set(False)
    try:
        _init_db()
    finally:
        _guard_savings.reset(token)


def _init_db() -> None:
    data_dir().mkdir(parents=True, exist_ok=True)
    for folder in attachment_folders():
        folder.mkdir(parents=True, exist_ok=True)
    with db_connection() as conn:
        migrate_jobs_schema_begin(conn)
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS imports (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              source_name TEXT NOT NULL,
              bank TEXT NOT NULL,
              product TEXT NOT NULL,
              account TEXT NOT NULL,
              document TEXT,
              date TEXT NOT NULL,
              description TEXT NOT NULL,
              suggested_type TEXT NOT NULL,
              suggested_category TEXT NOT NULL,
              amount REAL NOT NULL,
              balance REAL,
              action TEXT NOT NULL DEFAULT 'Pendiente',
              notes TEXT,
              created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS transactions (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              date TEXT NOT NULL,
              type TEXT NOT NULL,
              category TEXT NOT NULL,
              description TEXT NOT NULL,
              account TEXT NOT NULL,
              amount REAL NOT NULL,
              source_import_id INTEGER,
              created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS wedding_settings (
              key TEXT PRIMARY KEY,
              value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS wedding_expenses (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              date TEXT NOT NULL,
              description TEXT NOT NULL,
              category TEXT NOT NULL,
              vendor TEXT NOT NULL DEFAULT '',
              amount REAL NOT NULL CHECK (amount >= 0),
              legacy_id INTEGER UNIQUE,
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS wedding_payments (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              expense_id INTEGER NOT NULL,
              date TEXT NOT NULL,
              amount REAL NOT NULL CHECK (amount > 0),
              note TEXT NOT NULL DEFAULT '',
              legacy_id INTEGER UNIQUE,
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              FOREIGN KEY (expense_id) REFERENCES wedding_expenses(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS debts (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              type TEXT NOT NULL,
              name TEXT NOT NULL,
              bank TEXT NOT NULL,
              current_balance REAL NOT NULL DEFAULT 0,
              credit_limit REAL,
              original_amount REAL,
              interest_rate REAL,
              statement_day INTEGER,
              due_day INTEGER,
              min_payment REAL,
              monthly_payment REAL,
              balance_usd REAL,
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS debt_payments (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              debt_id INTEGER NOT NULL,
              date TEXT NOT NULL,
              amount REAL NOT NULL CHECK (amount > 0),
              note TEXT NOT NULL DEFAULT '',
              origin_account TEXT,
              transaction_id INTEGER,
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              FOREIGN KEY (debt_id) REFERENCES debts(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS debt_card_months (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              debt_id INTEGER NOT NULL,
              month TEXT NOT NULL,
              original_amount REAL,
              original_amount_usd REAL,
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              UNIQUE(debt_id, month)
            );

            CREATE TABLE IF NOT EXISTS ahorros (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              type TEXT NOT NULL DEFAULT 'Ahorro',
              name TEXT NOT NULL,
              bank TEXT NOT NULL,
              account TEXT NOT NULL,
              initial_balance REAL NOT NULL DEFAULT 0,
              monthly_target REAL NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS fondos (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              name TEXT NOT NULL,
              bank TEXT NOT NULL,
              account TEXT NOT NULL,
              initial_balance REAL NOT NULL DEFAULT 0,
              monthly_target REAL NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS transactions_trash (
              trash_id INTEGER PRIMARY KEY AUTOINCREMENT,
              original_id INTEGER NOT NULL,
              date TEXT NOT NULL,
              type TEXT NOT NULL,
              category TEXT NOT NULL,
              description TEXT NOT NULL,
              account TEXT NOT NULL,
              amount REAL NOT NULL,
              source_import_id INTEGER,
              created_at TEXT NOT NULL,
              attachment_name TEXT,
              attachment_path TEXT,
              attachment_mime TEXT,
              usd_amount REAL,
              debt_id INTEGER,
              ahorro_id INTEGER,
              fund_id INTEGER,
              deleted_at TEXT NOT NULL,
              delete_reason TEXT NOT NULL DEFAULT 'manual',
              source_debt_trash_id INTEGER,
              source_ahorro_trash_id INTEGER
            );

            CREATE TABLE IF NOT EXISTS debt_payments_trash (
              trash_id INTEGER PRIMARY KEY AUTOINCREMENT,
              original_id INTEGER NOT NULL,
              debt_id INTEGER NOT NULL,
              date TEXT NOT NULL,
              amount REAL NOT NULL,
              note TEXT NOT NULL DEFAULT '',
              origin_account TEXT,
              original_transaction_id INTEGER,
              source_transaction_trash_id INTEGER,
              created_at TEXT NOT NULL,
              attachment_name TEXT,
              attachment_path TEXT,
              attachment_mime TEXT,
              currency TEXT NOT NULL DEFAULT 'GTQ',
              exchange_rate REAL,
              deleted_at TEXT NOT NULL,
              delete_reason TEXT NOT NULL DEFAULT 'manual',
              source_debt_trash_id INTEGER
            );

            CREATE TABLE IF NOT EXISTS debts_trash (
              trash_id INTEGER PRIMARY KEY AUTOINCREMENT,
              original_id INTEGER NOT NULL,
              type TEXT NOT NULL,
              name TEXT NOT NULL,
              bank TEXT NOT NULL,
              current_balance REAL NOT NULL,
              credit_limit REAL,
              credit_limit_usd REAL,
              original_amount REAL,
              interest_rate REAL,
              statement_day INTEGER,
              due_day INTEGER,
              min_payment REAL,
              monthly_payment REAL,
              balance_usd REAL,
              start_date TEXT,
              end_date TEXT,
              original_amount_usd REAL,
              created_at TEXT NOT NULL,
              deleted_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS ahorros_trash (
              trash_id INTEGER PRIMARY KEY AUTOINCREMENT,
              original_id INTEGER NOT NULL,
              type TEXT NOT NULL,
              name TEXT NOT NULL,
              bank TEXT NOT NULL,
              account TEXT NOT NULL,
              initial_balance REAL NOT NULL,
              monthly_target REAL NOT NULL,
              created_at TEXT NOT NULL,
              deleted_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS jobs (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              name TEXT NOT NULL,
              currency TEXT NOT NULL DEFAULT 'GTQ',
              note TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS job_payments (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              job_id INTEGER NOT NULL,
              date TEXT NOT NULL,
              concept TEXT NOT NULL DEFAULT 'Sueldo mensual',
              amount REAL NOT NULL CHECK (amount > 0),
              exchange_rate REAL,
              gtq_amount REAL NOT NULL,
              account TEXT,
              note TEXT NOT NULL DEFAULT '',
              transaction_id INTEGER,
              attachment_name TEXT,
              attachment_path TEXT,
              attachment_mime TEXT,
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS house_settings (
              key TEXT PRIMARY KEY,
              value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS house_payments (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              payment_date TEXT NOT NULL,
              description TEXT NOT NULL,
              amount REAL NOT NULL CHECK (amount > 0),
              attachment_name TEXT,
              attachment_path TEXT,
              attachment_mime TEXT,
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS recurring_expenses (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              name TEXT NOT NULL,
              category TEXT NOT NULL,
              account TEXT NOT NULL,
              amount REAL NOT NULL CHECK (amount > 0),
              frequency TEXT NOT NULL CHECK (frequency IN ('Mensual', 'Anual')),
              next_due_date TEXT,
              active INTEGER NOT NULL DEFAULT 1,
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS recurring_payments (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              recurring_expense_id INTEGER NOT NULL,
              month TEXT NOT NULL,
              paid_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              UNIQUE(recurring_expense_id, month),
              FOREIGN KEY (recurring_expense_id) REFERENCES recurring_expenses(id) ON DELETE CASCADE
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS monthly_budgets (
                month TEXT PRIMARY KEY,
                amount REAL NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "INSERT OR IGNORE INTO wedding_settings (key, value) VALUES ('budget', '60000')"
        )
        finish_jobs_migration(conn)
        ensure_column(conn, "job_payments", "ahorro_transaction_id", "INTEGER")
        # Perfil del usuario (una sola fila) y ajustes generales (logo y color de la marca).
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS profile (
              id INTEGER PRIMARY KEY CHECK (id = 1),
              first_name TEXT NOT NULL DEFAULT '',
              last_name TEXT NOT NULL DEFAULT '',
              phone TEXT,
              dpi TEXT,
              email TEXT,
              username TEXT,
              password_hash TEXT,
              session_version INTEGER NOT NULL DEFAULT 1,
              photo TEXT,
              updated_at TEXT
            )
            """
        )
        conn.execute("INSERT OR IGNORE INTO profile (id) VALUES (1)")
        # Sesiones cerradas con «Salir» que aun no vencen: su cookie ya no sirve aunque alguien la haya copiado.
        conn.execute(
            "CREATE TABLE IF NOT EXISTS revoked_sessions (nonce TEXT PRIMARY KEY, expires_at INTEGER NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS password_resets (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              token_hash TEXT NOT NULL UNIQUE,
              created_at INTEGER NOT NULL,
              expires_at INTEGER NOT NULL,
              used_at INTEGER
            )
            """
        )
        ensure_column(conn, "wedding_expenses", "attachment_name", "TEXT")
        ensure_column(conn, "wedding_expenses", "attachment_path", "TEXT")
        ensure_column(conn, "wedding_expenses", "attachment_mime", "TEXT")
        ensure_column(conn, "wedding_payments", "attachment_name", "TEXT")
        ensure_column(conn, "wedding_payments", "attachment_path", "TEXT")
        ensure_column(conn, "wedding_payments", "attachment_mime", "TEXT")
        ensure_column(conn, "transactions", "attachment_name", "TEXT")
        ensure_column(conn, "transactions", "attachment_path", "TEXT")
        ensure_column(conn, "transactions", "attachment_mime", "TEXT")
        ensure_column(conn, "transactions", "usd_amount", "REAL")
        ensure_column(conn, "debt_payments", "attachment_name", "TEXT")
        ensure_column(conn, "debt_payments", "attachment_path", "TEXT")
        ensure_column(conn, "debt_payments", "attachment_mime", "TEXT")
        ensure_column(conn, "debt_payments", "currency", "TEXT NOT NULL DEFAULT 'GTQ'")
        ensure_column(conn, "debt_payments", "exchange_rate", "REAL")
        ensure_column(conn, "debt_payments_trash", "currency", "TEXT NOT NULL DEFAULT 'GTQ'")
        ensure_column(conn, "debt_payments_trash", "exchange_rate", "REAL")
        ensure_column(conn, "imports", "debt_id", "INTEGER")
        ensure_column(conn, "imports", "usd_amount", "REAL")
        ensure_column(conn, "imports", "rule_key", "TEXT")
        ensure_column(conn, "imports", "edited", "INTEGER")
        ensure_column(conn, "imports", "transfer_match", "INTEGER")
        ensure_column(conn, "imports", "code", "TEXT")
        # AUTOINCREMENT: un gasto nuevo no debe heredar los abonos de uno eliminado.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS projects (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              name TEXT NOT NULL,
              icon TEXT NOT NULL,
              kind TEXT NOT NULL,
              budget REAL NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS project_expenses (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              project_id INTEGER NOT NULL,
              date TEXT NOT NULL DEFAULT '',
              description TEXT NOT NULL,
              category TEXT NOT NULL,
              vendor TEXT NOT NULL DEFAULT '',
              amount REAL NOT NULL,
              attachment_name TEXT,
              attachment_path TEXT,
              attachment_mime TEXT,
              created_at TEXT NOT NULL
            )
            """
        )
        # El abono de un proyecto es un movimiento normal que apunta a su gasto.
        ensure_column(conn, "transactions", "project_expense_id", "INTEGER")
        ensure_column(conn, "transactions_trash", "project_expense_id", "INTEGER")
        # Lo que acompaña a un elemento de la Papelera (JSON): el pago de Casa, Boda o Trabajos de un
        # movimiento, y los saldos de cada mes y la bandeja de importacion de una tarjeta.
        ensure_column(conn, "transactions_trash", "linked_payment", "TEXT")
        ensure_column(conn, "debts_trash", "extras", "TEXT")
        ensure_column(conn, "transactions", "debt_id", "INTEGER")
        ensure_column(conn, "debts", "balance_usd", "REAL")
        ensure_column(conn, "debts", "credit_limit_usd", "REAL")
        ensure_column(conn, "debts", "start_date", "TEXT")
        ensure_column(conn, "debts", "end_date", "TEXT")
        ensure_column(conn, "debts", "original_amount_usd", "REAL")
        ensure_column(conn, "debts_trash", "original_amount_usd", "REAL")
        ensure_column(conn, "transactions", "ahorro_id", "INTEGER")
        ensure_column(conn, "transactions", "fund_id", "INTEGER")
        ensure_column(conn, "ahorros", "type", "TEXT NOT NULL DEFAULT 'Ahorro'")
        ensure_column(conn, "ahorros", "monthly_target", "REAL NOT NULL DEFAULT 0")
        ensure_column(conn, "house_payments", "account", "TEXT")
        ensure_column(conn, "house_payments", "transaction_id", "INTEGER")
        ensure_column(conn, "wedding_payments", "origin_account", "TEXT")
        ensure_column(conn, "wedding_payments", "transaction_id", "INTEGER")
        if account_id() is None:
            migrate_existing_data(conn)
        migrate_usd_amount_backfill(conn)
        if not DEMO_MODE and account_id() is None:
            migrate_wedding_data(conn)
        migrate_recurring_accounts(conn)
        if account_id() is None:
            migrate_savings_and_funds(conn)
        migrate_fondos_into_ahorros(conn)
        release_fund_payments(conn)
        migrate_attachment_paths(conn)
        if DEMO_MODE and account_id() is None:
            seed_recurring_expenses(conn)
            seed_demo_data(conn)


def ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def seed_recurring_expenses(conn: sqlite3.Connection) -> None:
    count = conn.execute("SELECT COUNT(*) AS count FROM recurring_expenses").fetchone()["count"]
    if count:
        return
    now = datetime.now().isoformat(timespec="seconds")
    conn.executemany(
        """
        INSERT INTO recurring_expenses
        (name, category, account, amount, frequency, next_due_date, active, created_at)
        VALUES (?, ?, ?, ?, ?, NULL, 1, ?)
        """,
        [(*expense, now) for expense in DEMO_RECURRING_SAMPLE_EXPENSES],
    )


def seed_demo_data(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT COUNT(*) AS count FROM transactions").fetchone()["count"]:
        return
    now = datetime.now().isoformat(timespec="seconds")
    conn.executemany(
        """
        INSERT INTO transactions
        (date, type, category, description, account, amount, source_import_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?, NULL, ?)
        """,
        [
            ("2026-06-01", "Ingreso", "Sueldo GYT", "Deposito de salario principal", "GYT - Cuenta ahorro sueldo", 6500.00, now),
            ("2026-06-05", "Ingreso", "Trabajo extra", "Pago de proyecto freelance", "Banco Industrial - Cuenta ahorro", 3500.00, now),
            ("2026-06-08", "Gasto", "Supermercado", "Compra de despensa", "GYT - Tarjeta credito", 620.35, now),
            ("2026-06-10", "Gasto", "Servicios", "Pago de internet residencial", "Banco Industrial - Cuenta ahorro", 325.00, now),
            ("2026-06-12", "Gasto", "Comida fuera", "Cena familiar", "GYT - Tarjeta credito", 185.75, now),
            ("2026-06-15", "Ahorro", "Ahorro Banrural", "Ahorro quincenal", "Banrural - Cuenta ahorro", 1200.00, now),
            ("2026-06-18", "Gasto", "Otros gastos", "Compra de emergencia", "Banrural - Cuenta ahorro", 250.00, now),
            ("2026-06-20", "Venta USD", "Venta USD", "Venta de dolares demo (USD 200, TC 7.80)", "BAC - Cuenta ahorro USD", 1560.00, now),
            ("2026-06-25", "Transferencia", "Fondo mensual", "Aporte mensual a fondo", "GYT - Cuenta ahorro sueldo", 500.00, now),
        ],
    )
    conn.execute(
        """
        INSERT INTO wedding_settings (key, value)
        VALUES ('budget', '60000')
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """
    )
    wedding_count = conn.execute("SELECT COUNT(*) AS count FROM wedding_expenses").fetchone()["count"]
    if not wedding_count:
        for expense in WEDDING_SAMPLE_EXPENSES:
            cursor = conn.execute(
                """
                INSERT INTO wedding_expenses
                (date, description, category, vendor, amount, legacy_id, created_at)
                VALUES (?, ?, ?, ?, ?, NULL, ?)
                """,
                (
                    expense["date"],
                    expense["description"],
                    expense["category"],
                    expense["vendor"],
                    float(expense["amount"]),
                    now,
                ),
            )
            initial_payment = float(expense.get("initialPayment") or 0)
            if initial_payment > 0:
                conn.execute(
                    """
                    INSERT INTO wedding_payments
                    (expense_id, date, amount, note, legacy_id, created_at)
                    VALUES (?, ?, ?, 'Abono inicial demo', NULL, ?)
                    """,
                    (cursor.lastrowid, expense.get("paymentDate") or expense["date"], initial_payment, now),
                )
    house_count = conn.execute("SELECT COUNT(*) AS count FROM house_payments").fetchone()["count"]
    if not house_count:
        conn.executemany(
            """
            INSERT INTO house_payments
            (payment_date, description, amount, created_at)
            VALUES (?, ?, ?, ?)
            """,
            [
                ("2026-06-17", "Segundo abono de casa", 100000.00, now),
                ("2026-06-30", "Enganche de la casa", 200000.00, now),
            ],
        )


def migrate_recurring_accounts(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE recurring_expenses SET account='TC' WHERE account='Credito Cash'")
    conn.execute(
        "UPDATE recurring_expenses SET account='Tarjeta de debito' WHERE account='Debito GYT'"
    )
    conn.execute("UPDATE recurring_expenses SET account='Efectivo' WHERE account='Otro'")


def release_fund_payments(conn: sqlite3.Connection) -> None:
    """Un pago de casa, boda o proyecto hecho desde la cuenta de un Fondo es un gasto del mes, no del fondo."""
    conn.execute(
        """
        UPDATE transactions SET ahorro_id=NULL
        WHERE type='Gasto' AND category IN (?, ?, ?) AND ahorro_id IN (SELECT id FROM ahorros WHERE type='Fondo')
        """,
        (HOUSE_PAYMENT_CATEGORY, WEDDING_PAYMENT_CATEGORY, PROJECT_PAYMENT_CATEGORY),
    )


def migrate_attachment_paths(conn: sqlite3.Connection) -> None:
    # Las rutas de adjuntos guardadas en Windows traen "\\"; se pasan a "/" para que tambien resuelvan en Linux.
    for table in [row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]:
        columns = {row["name"] for row in conn.execute(f'PRAGMA table_info("{table}")')}
        if "attachment_path" in columns:
            conn.execute(
                f'UPDATE "{table}" SET attachment_path=REPLACE(attachment_path, char(92), \'/\') '
                "WHERE INSTR(attachment_path, char(92)) > 0"
            )


def migrate_savings_and_funds(conn: sqlite3.Connection) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    ahorro = conn.execute(
        "SELECT id FROM ahorros WHERE type='Ahorro' AND account=?", (SAVINGS_ACCOUNT,)
    ).fetchone()
    ahorro_id = ahorro["id"] if ahorro else None
    if ahorro_id is None:
        # La cuenta "Ahorro Banrural" ya no se inventa en instalaciones nuevas: solo se crea en modo demo
        # o cuando hay movimientos viejos de esa cuenta que necesitan un ahorro donde quedar vinculados.
        pending = conn.execute(
            "SELECT 1 FROM transactions WHERE account=? AND ahorro_id IS NULL LIMIT 1", (SAVINGS_ACCOUNT,)
        ).fetchone()
        if (DEMO_MODE and account_id() is None) or pending:
            cur = conn.execute(
                "INSERT INTO ahorros (type, name, bank, account, initial_balance, created_at) VALUES ('Ahorro', ?, ?, ?, 0, ?)",
                ("Ahorro Banrural", "Banrural", SAVINGS_ACCOUNT, now),
            )
            ahorro_id = cur.lastrowid
    if ahorro_id is not None:
        conn.execute(
            "UPDATE transactions SET ahorro_id=? WHERE account=? AND ahorro_id IS NULL",
            (ahorro_id, SAVINGS_ACCOUNT),
        )

    fondo = conn.execute(
        "SELECT id FROM ahorros WHERE type='Fondo' AND account=? AND name=?", (FUND_ACCOUNT, "Fondo mensual")
    ).fetchone()
    fondo_id = fondo["id"] if fondo else None
    if fondo_id is None:
        pending = conn.execute(
            "SELECT 1 FROM transactions WHERE account=? AND type='Transferencia' AND category=? AND ahorro_id IS NULL LIMIT 1",
            (FUND_ACCOUNT, FUND_CATEGORY),
        ).fetchone()
        if (DEMO_MODE and account_id() is None) or pending:
            initial = DEMO_FUND_INITIAL_BALANCE if DEMO_MODE else FUND_INITIAL_BALANCE
            monthly = DEMO_FUND_MONTHLY_AMOUNT if DEMO_MODE else FUND_MONTHLY_AMOUNT
            cur = conn.execute(
                """
                INSERT INTO ahorros (type, name, bank, account, initial_balance, monthly_target, created_at)
                VALUES ('Fondo', ?, ?, ?, ?, ?, ?)
                """,
                ("Fondo mensual", "GYT", FUND_ACCOUNT, initial, monthly, now),
            )
            fondo_id = cur.lastrowid
    if fondo_id is not None:
        conn.execute(
            """
            UPDATE transactions SET ahorro_id=?
            WHERE account=? AND type='Transferencia' AND category=? AND ahorro_id IS NULL
            """,
            (fondo_id, FUND_ACCOUNT, FUND_CATEGORY),
        )


def migrate_fondos_into_ahorros(conn: sqlite3.Connection) -> None:
    fondo_rows = conn.execute("SELECT * FROM fondos").fetchall()
    for fondo in fondo_rows:
        existing = conn.execute(
            "SELECT id FROM ahorros WHERE type='Fondo' AND name=? AND account=?",
            (fondo["name"], fondo["account"]),
        ).fetchone()
        if existing:
            ahorro_id = existing["id"]
        else:
            cur = conn.execute(
                """
                INSERT INTO ahorros (type, name, bank, account, initial_balance, monthly_target, created_at)
                VALUES ('Fondo', ?, ?, ?, ?, ?, ?)
                """,
                (
                    fondo["name"], fondo["bank"], fondo["account"],
                    fondo["initial_balance"], fondo["monthly_target"], fondo["created_at"],
                ),
            )
            ahorro_id = cur.lastrowid
        conn.execute(
            "UPDATE transactions SET ahorro_id=?, fund_id=NULL WHERE fund_id=?",
            (ahorro_id, fondo["id"]),
        )
        conn.execute("DELETE FROM fondos WHERE id=?", (fondo["id"],))


def migrate_existing_data(conn: sqlite3.Connection) -> None:
    replacements = [
        ("GYT - Cuenta sueldo", "GYT - Cuenta ahorro sueldo"),
        ("BAM - Cuenta sueldo", "BAC - Cuenta ahorro USD"),
        ("BAM", "BAC"),
    ]
    for old, new in replacements:
        conn.execute("UPDATE transactions SET account=? WHERE account=?", (new, old))
        conn.execute("UPDATE imports SET account=? WHERE account=?", (new, old))
        conn.execute("UPDATE imports SET bank=? WHERE bank=?", (new, old))
    conn.execute(
        """
        UPDATE transactions
        SET category='Sueldo GYT'
        WHERE type='Ingreso' AND category='Salario' AND account='GYT - Cuenta ahorro sueldo'
        """
    )
    conn.execute(
        """
        UPDATE transactions
        SET category='Sueldo BAC USD'
        WHERE type='Ingreso' AND category='Salario' AND account='BAC - Cuenta ahorro USD'
        """
    )
    conn.execute(
        """
        UPDATE transactions
        SET description=REPLACE(description, 'BAM', 'BAC')
        WHERE description LIKE '%BAM%'
        """
    )
    migrate_import_bank_accounts(conn)


def migrate_usd_amount_backfill(conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        "SELECT id, description FROM transactions WHERE type='Venta USD' AND usd_amount IS NULL"
    ).fetchall()
    for row in rows:
        match = re.search(r"USD\s+([\d,]+(?:\.\d+)?)", row["description"] or "")
        if not match:
            continue
        usd_amount = float(match.group(1).replace(",", ""))
        conn.execute(
            "UPDATE transactions SET usd_amount=? WHERE id=?", (usd_amount, row["id"])
        )


def bank_from_source_name(source_name: str) -> str:
    name = source_name.upper()
    if "BANRURAL" in name or name.startswith("MOVS_"):
        return "Banrural"
    if "BANCO INDUSTRIAL" in name or re.search(r"(^|[-_\s])BI($|[-_\s.])", name):
        return "Banco Industrial"
    if "BAC" in name:
        return "BAC"
    if "GYT" in name or "G&T" in name or "CONTINENTAL" in name:
        return "GYT"
    return ""


def migrate_import_bank_accounts(conn: sqlite3.Connection) -> None:
    # Una sola vez: despues la cuenta que se elige al importar no se vuelve a cambiar.
    if get_setting(conn, "import_accounts_migrated"):
        return
    set_setting(conn, "import_accounts_migrated", "1")
    for row in conn.execute("SELECT id, source_name FROM imports").fetchall():
        detected_bank = bank_from_source_name(row["source_name"])
        if not detected_bank:
            continue
        account = account_for_bank(detected_bank, "GYT - Cuenta ahorro sueldo")
        product = infer_product(account)
        conn.execute(
            "UPDATE imports SET bank=?, product=?, account=? WHERE id=?",
            (detected_bank, product, account, row["id"]),
        )
        conn.execute(
            """
            UPDATE transactions
            SET account=?
            WHERE source_import_id=?
            """,
            (account, row["id"]),
        )


def migrate_wedding_data(conn: sqlite3.Connection) -> None:
    if not LEGACY_WEDDING_DB.exists():
        return
    already_migrated = conn.execute(
        "SELECT value FROM wedding_settings WHERE key='legacy_migrated'"
    ).fetchone()
    if already_migrated:
        return
    legacy = sqlite3.connect(LEGACY_WEDDING_DB)
    legacy.row_factory = sqlite3.Row
    try:
        budget_row = legacy.execute("SELECT value FROM settings WHERE key='budget'").fetchone()
        if budget_row:
            conn.execute(
                """
                INSERT INTO wedding_settings (key, value)
                VALUES ('budget', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (budget_row["value"],),
            )

        id_map: dict[int, int] = {}
        for row in legacy.execute("SELECT * FROM expenses ORDER BY id").fetchall():
            existing = conn.execute(
                "SELECT id FROM wedding_expenses WHERE legacy_id=?",
                (row["id"],),
            ).fetchone()
            if existing:
                id_map[row["id"]] = existing["id"]
                continue
            cursor = conn.execute(
                """
                INSERT INTO wedding_expenses
                (date, description, category, vendor, amount, legacy_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["date"],
                    row["description"],
                    row["category"],
                    row["vendor"],
                    float(row["amount"]),
                    row["id"],
                    row["created_at"],
                ),
            )
            id_map[row["id"]] = cursor.lastrowid

        for row in legacy.execute("SELECT * FROM payments ORDER BY id").fetchall():
            expense_id = id_map.get(row["expense_id"])
            if not expense_id:
                continue
            conn.execute(
                """
                INSERT OR IGNORE INTO wedding_payments
                (expense_id, date, amount, note, legacy_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    expense_id,
                    row["date"],
                    float(row["amount"]),
                    row["note"],
                    row["id"],
                    row["created_at"],
                ),
            )
        conn.execute(
            "INSERT INTO wedding_settings (key, value) VALUES ('legacy_migrated', '1') "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
        )
    finally:
        legacy.close()


def seed_examples(conn: sqlite3.Connection) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    ahorro = conn.execute(
        "SELECT id FROM ahorros WHERE type='Ahorro' AND account=?", (SAVINGS_ACCOUNT,)
    ).fetchone()
    if ahorro:
        ahorro_id = ahorro["id"]
    else:
        # Los ejemplos usan la cuenta Banrural: se crea su ahorro (en una instalacion normal ya no se inventa).
        ahorro_id = conn.execute(
            "INSERT INTO ahorros (type, name, bank, account, initial_balance, created_at) VALUES ('Ahorro', ?, ?, ?, 0, ?)",
            ("Ahorro Banrural", "Banrural", SAVINGS_ACCOUNT, now),
        ).lastrowid
    rows = [
        ("2026-06-01", "Ingreso", "Sueldo GYT", "Sueldo depositado en GYT", "GYT - Cuenta ahorro sueldo", 4500, None, None, now),
        ("2026-06-15", "Ingreso", "Sueldo BAC USD", "Sueldo depositado en BAC USD", "BAC - Cuenta ahorro USD", 2500, None, None, now),
        ("2026-06-20", "Ahorro", "Ahorro Banrural", "Sobrante movido a Banrural", "Banrural - Cuenta ahorro", 1000, None, ahorro_id, now),
        ("2026-06-22", "Venta USD", "Venta USD", "Venta manual de dolares", "Banrural - Cuenta ahorro", 1500, None, ahorro_id, now),
        ("2026-06-02", "Gasto", "Alquiler / vivienda", "Renta", "GYT - Cuenta ahorro sueldo", 1500, None, None, now),
        ("2026-06-03", "Gasto", "Supermercado", "Compra semanal", "GYT - Tarjeta credito", 420, None, None, now),
        ("2026-06-05", "Gasto", "Transporte", "Gasolina / bus", "Efectivo", 180, None, None, now),
    ]
    conn.executemany(
        """
        INSERT INTO transactions
        (date, type, category, description, account, amount, source_import_id, ahorro_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


def money_to_number(value: str | float | int | None) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return 0.0
    negative = text.startswith("-") or text.startswith("(")
    cleaned = (
        text.replace("Q", "")
        .replace(",", "")
        .replace(" ", "")
        .replace("-", "")
        .replace("(", "")
        .replace(")", "")
    )
    try:
        amount = float(cleaned)
    except ValueError:
        return 0.0
    return -amount if negative else amount


def normalize_date(value: str) -> str:
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(text[:10], fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return text


class InputError(ValueError):
    """Dato no valido de quien usa el sistema: with_session_account lo responde como 400.

    Lanzarla dentro de db_connection() no guarda nada (send_error + return si guardaria lo ya escrito).
    extra viaja en la respuesta; un monto va en "limit" para que la pantalla le de formato (modo privacidad).
    """

    def __init__(self, message: str, status: int = 400, **extra) -> None:
        super().__init__(message)
        self.status = status
        self.extra = extra


MONEY_FIELDS = (
    "amount", "initialPayment", "budget", "usdAmount", "exchangeRate", "creditLimit", "creditLimitUsd",
    "originalAmount", "originalAmountUsd", "interestRate", "monthlyPayment", "initialBalance", "monthlyTarget",
)
DATE_FIELDS = ("date", "paymentDate", "startDate", "endDate")
TEXT_FIELDS = ("description", "name", "note", "vendor")
# Campos que se eligen de una lista: (nombre en pantalla).
CHOICE_FIELDS = {
    "category": "la categoría", "account": "la cuenta", "originAccount": "la cuenta", "bank": "el banco",
    "type": "el tipo", "currency": "la moneda", "frequency": "la frecuencia", "direction": "el tipo de movimiento",
}
MAX_CHOICE_LENGTH = 120
MAX_MONEY = 1e12


def valid_month(value) -> str:
    text = str(value).strip()
    if not re.fullmatch(r"(19[5-9]\d|20\d\d|2100)-(0[1-9]|1[0-2])", text):
        raise InputError("Ese mes no es válido.")
    return text


def valid_account(name, *keep) -> str:
    """Una cuenta de la persona. keep: la que ya tenia el registro, aunque se haya quitado de la lista."""
    if name not in keep and name not in load_catalog()["accounts"]:
        raise InputError("Elige una de tus cuentas.")
    return name


def check_input(body) -> dict:
    """Revisa montos y fechas de cualquier formulario antes de tocar la base. Vacio = no se escribio."""
    if not isinstance(body, dict):
        raise InputError("Los datos enviados no son válidos.")
    for key in MONEY_FIELDS:
        value = body.get(key)
        if value is None or value == "":
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise InputError("Escribe un monto válido, solo con números.") from None
        if number < 0:
            raise InputError("Los montos no pueden ser negativos.")
        if not number <= MAX_MONEY:  # tambien descarta nan e inf
            raise InputError("Escribe un monto válido: ese es demasiado grande.")
        if key in ("amount", "initialPayment") and 0 < number < 0.01:
            raise InputError("El monto más pequeño es 0.01.")
    for key in DATE_FIELDS:
        value = body.get(key)
        if value is None or value == "":
            continue
        try:
            year = datetime.strptime(normalize_date(value), "%Y-%m-%d").year
        except ValueError:
            raise InputError("Esa fecha no existe. Revísala e inténtalo de nuevo.") from None
        if not 1950 <= year <= 2100:
            raise InputError("Revisa el año de la fecha.")
    if body.get("month"):
        body["month"] = valid_month(body["month"])
    for key, label in CHOICE_FIELDS.items():
        value = body.get(key)
        if isinstance(value, (list, dict)) or len(str(value or "")) > MAX_CHOICE_LENGTH:
            raise InputError(f"Vuelve a elegir {label}: el dato que llegó no es válido.")
        if value is not None and not isinstance(value, str):
            body[key] = str(value)
    for key in TEXT_FIELDS:
        if isinstance(body.get(key), (list, dict)):
            raise InputError("Revisa los textos del formulario: hay uno que no es válido.")
        if key in body and not isinstance(body[key], str):
            body[key] = "" if body[key] is None else str(body[key])
    return body


def _display_date(date_str: str) -> str:
    year, month, day = date_str[:10].split("-")
    return f"{day}/{month}/{year}"


def due_date_in(due_day: int, year: int, month: int) -> datetime:
    return datetime(year, month, min(int(due_day), calendar.monthrange(year, month)[1]))


def due_dates_for_day(due_day: int, today: datetime) -> list[datetime]:
    # Fecha de vencimiento de una recurrencia mensual: la de este mes (puede ser pasada) y la del siguiente.
    dates = []
    for offset in (0, 1):
        index = today.month - 1 + offset
        year = today.year + index // 12
        dates.append(due_date_in(due_day, year, index % 12 + 1))
    return dates


def missed_due_dates(due_day: int, paid_months, today: datetime) -> list[datetime]:
    """Vencimientos de los meses que quedaron sin pagar desde el ultimo pagado hasta el mes anterior.

    Sin ningun pago registrado no se supone nada: puede que aun no se usara el sistema."""
    this_month = today.strftime("%Y-%m")
    last = max((month for month in paid_months if month <= this_month), default=None)
    dates = []
    if last:
        year, month = map(int, last.split("-"))
        for _ in range(12):
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
            if f"{year:04d}-{month:02d}" >= this_month:
                break
            dates.append(due_date_in(due_day, year, month))
    return dates


def due_label(days: int, due_date: str) -> str:
    shown = _display_date(due_date)
    if days < 0:
        ago = -days
        return f"Venció el {shown} · hace {ago} día{'' if ago == 1 else 's'}"
    if days == 0:
        return "Vence hoy"
    return f"Vence en {days} día{'' if days == 1 else 's'} · {shown}"


def parse_id_segment(text: str) -> int | None:
    return int(text) if re.fullmatch(r"[0-9]{1,18}", str(text)) else None


def optional_float(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def optional_day(value) -> int | None:
    if value is None or value == "":
        return None
    try:
        day = int(float(value))
    except (TypeError, ValueError):
        return None
    return day if 1 <= day <= 31 else None


def infer_product(account: str) -> str:
    account_upper = account.upper().replace("É", "E")
    if "TARJETA CREDITO" in account_upper:
        return "Tarjeta de credito"
    if "USD" in account_upper or (account_upper == "BAC" and account_id() is None):
        return "Cuenta ahorro USD"
    if "BANRURAL" in account_upper:
        return "Cuenta ahorro Banrural"
    if "BANCO INDUSTRIAL" in account_upper:
        return "Cuenta ahorro Banco Industrial"
    return "Cuenta ahorro / debito"


def account_for_bank(bank: str, fallback: str = "GYT - Cuenta ahorro sueldo") -> str:
    bank_upper = bank.upper()
    if account_id() is not None:
        accounts = load_catalog()["accounts"]
        own = [name for name in accounts if name.upper().startswith(f"{bank_upper} - ")]
        return next((name for name in own if "Tarjeta" not in name), own[0] if own else fallback)
    if "BANRURAL" in bank_upper:
        return "Banrural - Cuenta ahorro"
    if "INDUSTRIAL" in bank_upper or bank_upper == "BI":
        return "Banco Industrial - Cuenta ahorro"
    if "BAC" in bank_upper:
        return "BAC - Cuenta ahorro USD"
    if "GYT" in bank_upper or "G&T" in bank_upper:
        return "GYT - Cuenta ahorro sueldo"
    return fallback


# Como se reconoce en el nombre de una cuenta cada banco de BANK_CHOICES (y el efectivo).
BANK_PATTERNS = {
    "Banrural": r"BANRURAL", "Banco Industrial": r"INDUSTRIAL|BI", "BAC": r"BAC", "GYT": r"GYT|G&T", "BAM": r"BAM",
    "Banco Promerica": r"PROMERICA", "Bantrab": r"BANTRAB", "Ficohsa": r"FICOHSA", "CHN": r"CHN", "Efectivo": r"EFECTIVO",
}


def bank_from_account(account: str) -> str:
    """Banco de una cuenta segun su nombre; si no es uno conocido, lo que va antes de « - »."""
    text = plain_header(account).upper()
    for bank, pattern in BANK_PATTERNS.items():
        if re.search(rf"(?<![A-Z])(?:{pattern})(?![A-Z])", text):
            return bank
    return account.split(" - ")[0].strip() if " - " in account else "Otro"


# Un pago de tarjeta dice «pago» y «tarjeta» (o la marca) seguidos; «COMPRA VISA WALMART» es una compra.
CARD_FILLER = (
    r"(?:DE|DEL|A|LA|SU|MI|EN|POR|MIN|MINIMO|TOTAL|PARCIAL|LINEA|WEB|APP|MOVIL|INTERNET|BANCA|ELECTRONICO|AUTOMATICO|"
    r"ACH|BANCO|BI|INDUSTRIAL|GYT|G&T|CONTINENTAL|BAC|CREDOMATIC|BANRURAL|PROMERICA|BAM|BANTRAB|FICOHSA|CHN|"
    r"PROPIA|TERCEROS)"
)
CARD_NAME = r"(?:TARJETAS?(?!\s+(?:DE\s+)?DEBITO)|TARJ|TC|TCR|VISA|MASTER\s?CARD)"
CARD_BILL_RE = re.compile(
    rf"\b(?:PAGO|ABONO)S?[\s.:\-]+(?:{CARD_FILLER}[\s.:\-]+)*{CARD_NAME}\b"
    # Solo la marca y el numero, sin comercio: asi lo escriben algunos estados.
    rf"|^\W*(?:TC\s+)?(?:VISA|MASTER\s?CARD)(?:\s+{CARD_FILLER}\b|[\s\d*X.\-])*$"
)
TRANSFER_RE = re.compile(r"\b(TRANSFERENCIA|TRANSF|TRASLADO|TRASPASO|TRANSFER|ENVIO|ACH)\b")
OWN_BANK_RE = re.compile(r"\b(BANRURAL|AHORROS?)\b")
PURCHASE_RE = re.compile(r"\b(COMPRAS?|CONSUMOS?|POS|COMISION(ES)?|SEGUROS?|INTERES(ES)?|RETENCION|ISR|IMPUESTOS?)\b")


def word_pattern(words: str) -> re.Pattern:
    """Busca al inicio de una palabra; con «=» al final la palabra tiene que estar completa (GAS= no es GASEOSA)."""
    parts = [re.escape(word).replace(r"\ ", r"[\s*.\-]*").replace("=", r"(?![A-Z])") for word in words.split("|")]
    return re.compile(rf"(?<![A-Z])(?:{'|'.join(parts)})")


# Categoria de un gasto segun su texto (en mayusculas y sin tildes). Gana la primera que coincide.
EXPENSE_PATTERNS = [
    (category, word_pattern(words))
    for category, words in (
        # Lo que se confunde con un comercio: impuestos, hoteles y retiros.
        ("Otros gastos", "SUPERINTENDENCIA|SAT=|HOTEL|HOSTAL|HOSPEDAJE|RETIRO|CAJERO|ATM=|AGENCIA"),
        ("Entretenimiento", "NETFLIX|SPOTIFY|DISNEY|HBO|PRIME VIDEO|YOUTUBE|CINEPOLIS|CINEMARK|CINE=|CINES=|"
                            "CRUNCHYROLL|MAX.COM|ALBACINEMA|UNIVERSAL STUDIOS|PLAYSTATION|XBOX|NINTENDO"),
        ("Comida fuera", "UBER EATS|PEDIDOS YA|MCDONALD|RESTAUR|CAFE|POLLO|PIZZA|PIZZERIA|DOMINOS|STARBUCKS|"
                         "BURGER|SUBWAY|WENDY|KFC|TACO BELL|LITTLE CAESAR|PANADERIA|HELADERIA|COMEDOR"),
        ("Servicios", "TIGO|CLARO=|EEGSA|ENERGUATE|EMPAGUA|AGUA=|AGUAS=|TROPIGAS|ZETA GAS|GAS PROPANO"),
        ("Supermercado", "SUPER=|SUPERMERCADO|SUPERTIENDA|SUPERPAIZ|UNISUPER|ECONOSUPER|WALMART|DESPENSA|PAIZ|"
                         "PRICESMART|PRICE SMART|LA TORRE=|ABARROTERIA"),
        ("Salud", "GYM|FARMA|MEDIC|HOSPITAL|CLINICA|LABORATORIO|DENTAL|DENTISTA|MEYKOS"),
        ("Educacion", "UDEMY|COURSERA|UNIVERSIDAD|UNIVERSITARI|COLEGI|ESCUELA"),
        ("Transporte", "UBER|INDRIVE|TAXI|GASOLIN|ESTACION DE SERVICIO|GAS=|COMBUSTIBLE|DIESEL|SHELL|TEXACO|PUMA ENERGY|PARQUEO|PEAJE"),
    )
]
# «Uno» es una gasolinera solo al inicio del comercio, no en «Torre Uno».
UNO_STATION_RE = re.compile(r"^(?:(?:COMPRA|CONSUMO|POS|ESTACION)[\s*.:\-]+)*UNO(?![A-Z])")


def suggest_category(description: str, amount: float) -> str:
    desc = plain_header(description).upper()
    if amount > 0:
        return "Sueldo GYT" if SALARY_RE.search(desc) else "Otros ingresos"
    if CARD_BILL_RE.search(desc):
        return "Pago tarjeta"
    for category, pattern in EXPENSE_PATTERNS:
        if pattern.search(desc):
            return category
    return "Transporte" if UNO_STATION_RE.search(desc) else "Otros gastos"


def own_category(catalog: dict, kind: str, category: str) -> str:
    """La categoria sugerida con el nombre que le puso la persona; si la quito de su lista, la general."""
    for name in (category, (catalog.get("renamed") or {}).get(category)):
        if name in catalog[kind]:
            return name
    return "Otros ingresos" if kind == "income" else "Otros gastos"


def suggest_type(description: str, signed_amount: float, product: str = "") -> str:
    if signed_amount > 0:
        return "Ingreso"
    if product == "Tarjeta de credito":
        return "Gasto"  # lo que se carga a una tarjeta es una compra
    desc = plain_header(description).upper()
    if CARD_BILL_RE.search(desc):
        return "Transferencia"
    purchase = PURCHASE_RE.search(desc) or suggest_category(desc, signed_amount) != "Otros gastos"
    if OWN_BANK_RE.search(desc) and (TRANSFER_RE.search(desc) or not purchase):
        # "Ahorro" solo debe crearse desde el modulo de Ahorros (que vincula ahorro_id);
        # clasificar aqui dejaria un movimiento sin cuenta asociada.
        return "Transferencia"
    return "Gasto"


# Pagos de otras secciones que tienen su propio movimiento: (tabla, seccion, tipo y categoria del movimiento).
LINKED_PAYMENTS = (
    ("debt_payments", "Tarjetas y préstamos", "Transferencia", DEBT_PAYMENT_CATEGORY),
    ("house_payments", "Casa", "Gasto", HOUSE_PAYMENT_CATEGORY),
    ("wedding_payments", "Boda", "Gasto", WEDDING_PAYMENT_CATEGORY),
    ("job_payments", "Trabajos", "Ingreso", None),
)


def linked_payment(conn: sqlite3.Connection, transaction_id: int) -> dict | None:
    """El pago de otra seccion que genero este movimiento, si lo hay."""
    for table, section, tx_type, category in LINKED_PAYMENTS:
        row = conn.execute(f"SELECT * FROM {table} WHERE transaction_id=?", (transaction_id,)).fetchone()
        if row:
            return {"table": table, "section": section, "type": tx_type, "category": category, "row": row}
    row = conn.execute(
        """
        SELECT e.* FROM transactions t JOIN project_expenses e ON e.id = t.project_expense_id WHERE t.id=?
        """,
        (transaction_id,),
    ).fetchone()
    if row:
        return {
            "table": "project_expenses", "section": "su proyecto", "type": "Gasto",
            "category": PROJECT_PAYMENT_CATEGORY, "row": row,
        }
    return None


def insert_row(conn: sqlite3.Connection, table: str, values: dict) -> int:
    """Vuelve a insertar una fila archivada; si su id ya esta ocupado, toma uno nuevo."""
    known = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    values = {key: value for key, value in values.items() if key in known}
    if conn.execute(f"SELECT 1 FROM {table} WHERE id=?", (values.get("id"),)).fetchone():
        values.pop("id")
    return conn.execute(
        f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join('?' for _ in values)})", list(values.values())
    ).lastrowid


def wedding_room(conn: sqlite3.Connection, expense_id: int, without_payment: int | None = None) -> float | None:
    """Lo que falta pagar de un gasto de boda, sin contar un abono. None si el gasto ya no existe."""
    row = conn.execute(
        """
        SELECT e.amount - COALESCE((SELECT SUM(amount) FROM wedding_payments WHERE expense_id=e.id AND id IS NOT ?), 0)
        FROM wedding_expenses e WHERE e.id=?
        """,
        (without_payment, expense_id),
    ).fetchone()
    return round(float(row[0]), 2) if row else None


def project_room(conn: sqlite3.Connection, expense_id: int, without_transaction: int | None = None) -> float | None:
    """Lo mismo que wedding_room para el gasto de un proyecto (sus abonos son movimientos)."""
    row = conn.execute(
        """
        SELECT e.amount - COALESCE((SELECT SUM(amount) FROM transactions WHERE project_expense_id=e.id AND id IS NOT ?), 0)
        FROM project_expenses e WHERE e.id=?
        """,
        (without_transaction, expense_id),
    ).fetchone()
    return round(float(row[0]), 2) if row else None


def delete_linked_files(trash_rows) -> None:
    """Borra los comprobantes de los pagos que se eliminan de la Papelera para siempre."""
    cleaners = {
        "house_payments": delete_house_attachment,
        "wedding_payments": delete_wedding_attachment,
        "job_payments": delete_job_attachment,
    }
    for row in trash_rows:
        if row["linked_payment"]:
            linked = json.loads(row["linked_payment"])
            cleaners[linked["table"]](linked["row"].get("attachment_path"))


def suggested_category(tx_type: str, description: str, signed_amount: float) -> str:
    if tx_type == "Transferencia":
        is_card = CARD_BILL_RE.search(plain_header(description).upper())
        return "Pago tarjeta" if is_card else "Transferencia entre cuentas"
    return suggest_category(description, signed_amount)


def category_locked(row: sqlite3.Row) -> bool:
    """Movimientos que nacen en otra seccion (ahorros, casa, boda, proyectos): su categoria la pone el sistema."""
    return (
        any(row[key] is not None for key in ("ahorro_id", "fund_id", "project_expense_id"))
        or row["category"] in (HOUSE_PAYMENT_CATEGORY, WEDDING_PAYMENT_CATEGORY, PROJECT_PAYMENT_CATEGORY)
    )


def default_category_for_type(tx_type: str, account: str = "") -> str:
    if tx_type == "Venta USD":
        return "Venta USD"
    if tx_type == "Ahorro":
        return "Ahorro Banrural" if "Banrural" in account and account_id() is None else "Ahorro extra"
    if tx_type == "Transferencia":
        return "Transferencia entre cuentas"
    if tx_type == "Ingreso":
        catalog = load_catalog()
        salary = "Sueldo BAC USD" if "BAC" in account else "Sueldo GYT" if "GYT" in account else None
        if salary and (own := own_category(catalog, "income", salary)) != "Otros ingresos":
            return own
        return own_category(catalog, "income", "Sueldo") if account == catalog["roles"]["main"] else "Otros ingresos"
    return "Otros gastos"


def parse_gyt_pdf(path: Path, source_name: str, exchange_rate: float = DEFAULT_USD_GTQ_RATE) -> list[dict]:
    if PdfReader is None:
        raise RuntimeError("pypdf no está disponible")

    reader = PdfReader(str(path))
    full_text = "\n".join(page.extract_text() or "" for page in reader.pages)
    if "Cuenta: TCR" in full_text:
        return parse_gyt_credit_card_text(full_text, source_name, exchange_rate)

    raw_entries: list[str] = []
    current = ""
    for page in reader.pages:
        text = page.extract_text() or ""
        for raw_line in text.splitlines():
            line = " ".join(raw_line.strip().split())
            if not line or re.match(r"^\d{1,3}(\s+\d{1,3}){0,4}$", line):
                continue
            if line.startswith(("Nombre cuenta:", "Cuenta:", "Saldo inicial", "No. de", "Valor ", "Fecha Doc")):
                continue
            if "|" in line and re.search(r"\d{2}-\d{2}-\d{4}", line):
                continue
            if re.match(r"^\d{2}-\d{2}-\d{4}$", line) or re.match(r"^\d{2}:\d{2}:\d{2}$", line):
                continue
            complete = AMOUNT_RE.search(current)
            inner = GYT_INNER_DATE_RE.match(line) if complete or not current else None
            if inner:
                # Al cambiar de pagina, parte del nombre del comercio puede quedar antes de la fecha.
                line = f"{inner.group(2)} {inner.group(1)} {inner.group(3)}"
            if DATE_RE.match(line):
                if current:
                    raw_entries.append(current)
                current = line
            elif complete:
                # El resto de la descripcion llega despues de los montos: va antes de ellos.
                if len(line) <= 40:
                    current = f"{current[:complete.start()].rstrip()} {line} {complete.group()}"
            elif current:
                current += " " + line
    if current:
        raw_entries.append(current)

    rows = []
    for entry in raw_entries:
        start = DATE_RE.match(entry)
        amounts = AMOUNT_RE.search(entry)
        if not start or not amounts:
            continue
        fecha, doc, remainder = start.groups()
        amount_text, saldo_text = amounts.groups()
        description = remainder[: amounts.start() - start.end(2) - 1].strip()
        signed_amount = money_to_number(amount_text)
        tipo = suggest_type(description, signed_amount, "Cuenta monetaria / debito")
        rows.append(
            {
                "source_name": source_name,
                "bank": "GYT",
                "product": "Cuenta ahorro / debito",
                "account": "GYT - Cuenta ahorro sueldo",
                "document": doc,
                "date": normalize_date(fecha),
                "description": description,
                "suggested_type": tipo,
                "suggested_category": suggested_category(tipo, description, signed_amount),
                "amount": abs(signed_amount),
                "balance": money_to_number(saldo_text),
                "action": "Pendiente",
                "notes": "Extraido de PDF",
            }
        )
    return rows


def parse_gyt_credit_card_text(
    text: str,
    source_name: str,
    exchange_rate: float = DEFAULT_USD_GTQ_RATE,
) -> list[dict]:
    rows = []
    for raw_line in text.splitlines():
        line = " ".join(raw_line.strip().split())
        if not line or re.match(r"^\d{1,3}(\s+\d{1,3}){0,4}$", line):
            continue
        match = CARD_ENTRY_RE.match(line)
        if not match:
            continue
        fecha, doc, printed, currency, amount_text = match.groups()
        description, address = card_merchant(printed)
        original_amount = money_to_number(amount_text)
        is_usd = currency.endswith("DOL")
        amount = round(original_amount * exchange_rate, 2) if is_usd else original_amount
        desc_upper = description.upper()
        is_adjustment = "AJUSTE" in desc_upper
        signed_amount = -amount if currency.startswith("-") else amount
        tx_type = "Ingreso" if signed_amount > 0 else "Gasto"
        # En una tarjeta, un «PAGO…» a favor es la persona pagando su saldo, no un ingreso.
        is_payment = signed_amount > 0 and (
            CARD_RECEIVED_RE.search(desc_upper) or re.match(r"\W*(?:SU\s+)?PAGO\b", desc_upper)
            or any(token in desc_upper for token in ("MASTER CARD", "VISA"))
        )
        if not is_adjustment and is_payment:
            tx_type = "Transferencia"
        category = "Pago tarjeta" if tx_type == "Transferencia" else suggest_category(description, signed_amount)
        notes = "Extraido de PDF tarjeta GYT" + (f" - {address}" if address else "")
        if is_usd:
            notes += f" - USD {original_amount:.2f} convertido a GTQ con TC {exchange_rate:.4f}"
        rows.append(
            {
                "source_name": source_name,
                "bank": "GYT",
                "product": "Tarjeta de credito",
                "account": "GYT - Tarjeta credito",
                "document": doc,
                "date": normalize_date(fecha),
                "description": description[:120],
                "suggested_type": tx_type,
                "suggested_category": category,
                "amount": abs(signed_amount),
                "usd_amount": original_amount if is_usd else None,
                "balance": None,
                "action": "Pendiente",
                "notes": notes,
            }
        )
    return rows


def card_merchant(printed: str) -> tuple[str, str]:
    """«COMERCIO\\DIRECCION PAIS» -> (comercio, lo demas); «CP001 004/006TIENDA» es la cuota 4 de 6."""
    merchant, _, address = printed.partition("\\")
    if part := re.match(r"CP\d+\s+(\d+)/(\d+)\s*(\S.*)", merchant):
        merchant = f"{part.group(3).strip()} (cuota {int(part.group(1))} de {int(part.group(2))})"
    return merchant.strip() or printed, address.strip()


def check_card_totals(rows: list[dict], text: str, report: dict) -> None:
    """Compara lo leido con los totales por moneda que imprime el estado de tarjeta de GYT."""
    plain = plain_header(text)
    for currency, dollars in (("qtz", False), ("dol", True)):
        for word, income in (("creditos", True), ("debitos", False)):
            printed = re.search(rf"valor {word}:? {currency} ([\d,]+\.\d{{2}})", plain)
            read = sum(
                row["usd_amount"] or row["amount"] for row in rows
                if bool(row["usd_amount"]) == dollars and (row["suggested_type"] != "Gasto") == income
            )
            if printed and abs(money_to_number(printed.group(1)) - read) >= 0.011:
                report["totals_differ"] = True


def extract_pdf_text(path: Path) -> str:
    if PdfReader is None:
        raise RuntimeError("pypdf no está disponible")
    reader = PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def detect_pdf_bank(path: Path, source_name: str) -> str:
    name = source_name.upper()
    if "BANRURAL" in name:
        return "Banrural"
    if "BAC" in name:
        return "BAC"
    if "INDUSTRIAL" in name or re.search(r"(^|[-_\s])BI($|[-_\s.])", name):
        return "Banco Industrial"
    if "GYT" in name or "G&T" in name:
        return "GYT"

    text = extract_pdf_text(path).upper()
    if "BANCO INDUSTRIAL" in text:
        return "Banco Industrial"
    if "BANRURAL" in text or "MOVIMIENTOS DE LA CUENTA" in text:
        return "Banrural"
    if "G&T" in text or "MONETARIO QTZ" in text or "NOMBRE CUENTA:" in text:
        return "GYT"
    if "BAC" in text:
        return "BAC"
    return ""


# Como viene cada estado, para reconocer su banco sin depender del nombre del archivo ni de la cuenta elegida.
CARD_STATEMENT_RE = re.compile(r"Cuenta: TCR\b")
ACCOUNT_STATEMENT_RE = re.compile(r"MOVIMIENTOS DE LA CUENTA|CUENTA: MONET")
STATEMENT_LAYOUTS = (
    ("GYT", r"CUENTA: TCR\b"),
    ("Banrural", r"MOVIMIENTOS DE LA CUENTA[\s\S]{0,600}SALDO CONTABLE"),
    ("Banco Industrial", r"BANCO INDUSTRIAL,? S\.? ?A[\s\S]{0,1500}SALDO ANTERIOR|TIPO DE TRANSACCIONES[\s\S]{0,600}DEBE \(Q"),
    ("GYT", r"NOMBRE CUENTA:[\s\S]{0,600}FECHA DOC|CONSULTA ESTADO DE CUENTA[\s\S]{0,400}CUENTA: MONET"),
)
STATEMENT_HEADS = (
    ("Banco Industrial", r"BANCO INDUSTRIAL"), ("Banrural", r"BANRURAL|BANCO DE DESARROLLO RURAL"),
    ("GYT", r"G&T CONTINENTAL|BANCO G&T"), ("BAC", r"BAC CREDOMATIC|BANCO DE AMERICA CENTRAL"),
    ("BAM", r"BANCO AGROMERCANTIL"), ("Banco Promerica", r"BANCO PROMERICA"), ("Bantrab", r"BANTRAB|BANCO DE LOS TRABAJADORES"),
    ("Ficohsa", r"BANCO FICOHSA"), ("CHN", r"CREDITO HIPOTECARIO NACIONAL"),
)


def statement_bank(text: str) -> str:
    """Banco que emitio el estado, o "" si el texto no lo dice con claridad."""
    text = plain_header(text).upper()
    for bank, pattern in STATEMENT_LAYOUTS:
        if re.search(pattern, text[:3000]):
            return bank
    # Solo el encabezado: mas abajo puede venir el nombre de otro banco en una transferencia.
    head = text[:300]
    if first := re.search(r"\n\s*\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\s+\S*[A-Z0-9]", head):
        head = head[:first.start()]
    return next((bank for bank, pattern in STATEMENT_HEADS if re.search(pattern, head)), "")


def wrong_place(text: str, card: bool, account: str) -> str:
    """Aviso si el estado de una tarjeta se sube a una cuenta, o al reves; "" si va donde corresponde.

    Las compras de la tarjeta quedarian como si hubieran salido de la cuenta."""
    if CARD_STATEMENT_RE.search(text):
        if card or "Tarjeta cr" in account:
            return ""
        return ("Este estado es de una tarjeta de crédito. Súbelo desde la tarjeta, en Tarjetas y préstamos, "
                "con el botón Importar.")
    if card and ACCOUNT_STATEMENT_RE.search(plain_header(text).upper()[:3000]):
        return "Este estado es de una cuenta, no de una tarjeta. Súbelo con «Importar estado de cuenta», en Gastos y deudas."
    return ""


def other_bank_answer(found: str, account: str) -> dict | None:
    """Pregunta para la persona cuando el estado es de un banco distinto al de la cuenta elegida."""
    chosen = bank_from_account(account)
    if not found or chosen == found or chosen not in BANK_PATTERNS:
        return None
    options = [
        name for name in load_catalog()["accounts"]
        if bank_from_account(name) == found and "Tarjeta cr" not in name
    ]
    return {"ok": True, "otherBank": {"bank": found, "account": account, "options": options}}


def check_statement_totals(
    rows: list[dict], text: str, report: dict, strict: bool = True, balances: bool = True
) -> None:
    """Compara lo leido con lo que dice el propio estado, para no perder movimientos en silencio.

    Usa los totales impresos (GYT) o, si no hay, que cada saldo salga del anterior."""
    signed = [
        (row.get("usd_amount") or row["amount"]) * (1 if row["suggested_type"] == "Ingreso" else -1) for row in rows
    ]
    plain = plain_header(text)
    counts = re.search(r"no\. de creditos:?\s*(\d+)\s+no\. de debitos:?\s*(\d+)", plain)
    sums = re.search(r"valor (?:de )?creditos:?\s*q?([\d,]+(?:\.\d+)?)\s+valor (?:de )?debitos:?\s*-?q?([\d,]+(?:\.\d+)?)", plain)
    if counts or sums:
        expected = sum(int(value) for value in counts.groups()) if counts else len(rows)
        same = not sums or all(
            abs(money_to_number(value) - total) < 0.011
            for value, total in zip(
                sums.groups(), (sum(v for v in signed if v > 0), -sum(v for v in signed if v < 0))
            )
        )
        if expected != len(rows):
            report["statement_count"] = (expected, len(rows))
        elif not same:
            report["totals_differ"] = True
        return
    chain = [(row["balance"], amount, row["date"]) for row, amount in zip(rows, signed) if row["balance"] is not None]
    if len(chain) < 2 or not balances:
        return

    def gaps(items) -> list[str]:
        return [
            item[2] for before, item in zip(items, items[1:]) if abs(before[0] + item[1] - item[0]) >= 0.011
        ]

    # Algunos bancos listan lo mas reciente primero.
    if chain[0][2] == chain[-1][2]:
        broken = min(gaps(chain), gaps(chain[::-1]), key=len)
    else:
        broken = gaps(chain if chain[0][2] < chain[-1][2] else chain[::-1])
    # Con el lector general, un saldo que casi nunca cuadra es otra columna, no un faltante.
    if broken and (strict or len(broken) * 4 <= len(chain) - 1):
        report["balance_gaps"] = broken


def pdf_entries_by_date(text: str) -> list[str]:
    entries: list[str] = []
    current = ""
    for raw_line in text.splitlines():
        line = " ".join(raw_line.strip().split())
        if not line:
            continue
        if PDF_DATE_RE.search(line):
            if current:
                entries.append(current)
            current = line
        elif current:
            current += " " + line
    if current:
        entries.append(current)
    return entries


def signed_amount_from_description(amount_text: str, description: str) -> float:
    amount = money_to_number(amount_text)
    if amount < 0:
        return amount
    desc = description.upper()
    negative_tokens = (
        "DEBITO",
        "DÃ‰BITO",
        "RETIRO",
        "COMPRA",
        "CONSUMO",
        "PAGO",
        "CARGO",
        "COMISION",
        "COMISIÃ“N",
    )
    positive_tokens = (
        "CREDITO",
        "CRÃ‰DITO",
        "DEPOSITO",
        "DEPÃ“SITO",
        "ABONO",
        "PLANILLA",
        "TRANSFERENCIA RECIBIDA",
    )
    if any(token in desc for token in positive_tokens):
        return amount
    if any(token in desc for token in negative_tokens):
        return -amount
    return amount


def parse_banrural_pdf(path: Path, source_name: str, account: str) -> list[dict]:
    text = extract_pdf_text(path)
    rows = []
    for entry in pdf_entries_by_date(text):
        date_match = PDF_DATE_RE.search(entry)
        amounts = list(PDF_MONEY_RE.finditer(entry))
        if not date_match or len(amounts) < 4:
            continue

        debit_match, credit_match, balance_match = amounts[-4], amounts[-3], amounts[-2]
        debit = money_to_number(debit_match.group())
        credit = money_to_number(credit_match.group())
        if debit == 0 and credit == 0:
            continue
        signed_amount = credit if credit > 0 else -abs(debit)
        description = entry[date_match.end() : debit_match.start()].strip(" -|")
        description = re.sub(r"\s{2,}", " ", description)
        document = ""
        if parts := BANRURAL_ENTRY_RE.match(description):
            description, document = parts.group(1), parts.group(2) or ""
        description = description or "Movimiento Banrural"
        tipo = suggest_type(description, signed_amount, "Cuenta ahorro Banrural")
        rows.append(
            {
                "source_name": source_name,
                "bank": "Banrural",
                "product": "Cuenta ahorro Banrural",
                "account": account,
                "document": document,
                "date": normalize_date(date_match.group(1)),
                "description": description[:120],
                "suggested_type": tipo,
                "suggested_category": suggested_category(tipo, description, signed_amount),
                "amount": abs(signed_amount),
                "balance": money_to_number(balance_match.group()),
                "action": "Pendiente",
                "notes": "Extraido de PDF Banrural",
            }
        )
    return rows


def parse_bi_pdf(path: Path, source_name: str, account: str, report: dict | None = None) -> list[dict]:
    text = extract_pdf_text(path)
    previous_balance = None
    previous_match = re.search(r"SALDO ANTERIOR\*+\s*([\d,]+\.\d{2})", text, re.IGNORECASE)
    if previous_match:
        previous_balance = money_to_number(previous_match.group(1))

    rows = []
    for entry in pdf_entries_by_date(text):
        date_match = PDF_DATE_RE.search(entry)
        amounts = list(PDF_MONEY_RE.finditer(entry))
        if not date_match or not amounts:
            continue

        balance_match = amounts[1] if len(amounts) > 1 else amounts[0]
        balance = money_to_number(balance_match.group())
        if previous_balance is not None:
            signed_amount = round(balance - previous_balance, 2)
            printed = abs(money_to_number(amounts[0].group()))
            if report is not None and len(amounts) > 1 and abs(abs(signed_amount) - printed) >= 0.011:
                report.setdefault("balance_gaps", []).append(normalize_date(date_match.group(1)))
        else:
            movement_match = amounts[0]
            signed_amount = signed_amount_from_description(movement_match.group(), entry)
        previous_balance = balance
        if signed_amount == 0:
            continue

        movement_start = amounts[0].start()
        description = entry[date_match.end() : movement_start].strip(" -|")
        description = re.sub(r"\s{2,}", " ", description) or "Movimiento Banco Industrial"
        tipo = suggest_type(description, signed_amount, "Cuenta ahorro Banco Industrial")
        rows.append(
            {
                "source_name": source_name,
                "bank": "Banco Industrial",
                "product": "Cuenta ahorro Banco Industrial",
                "account": account,
                "document": "",
                "date": normalize_date(date_match.group(1)),
                "description": description[:120],
                "suggested_type": tipo,
                "suggested_category": suggested_category(tipo, description, signed_amount),
                "amount": abs(signed_amount),
                "balance": balance,
                "action": "Pendiente",
                "notes": "Extraido de PDF Banco Industrial",
            }
        )
    return rows


# --- Importacion generica: PDF por columnas y tablas de Excel o CSV ---

STATEMENT_MONTHS = {
    "ENE": 1, "JAN": 1, "FEB": 2, "MAR": 3, "ABR": 4, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AGO": 8, "AUG": 8, "SEP": 9, "SET": 9, "OCT": 10, "NOV": 11, "DIC": 12, "DEC": 12,
}
STATEMENT_DATE = (
    r"(?:\d{4}[-/]\d{2}[-/]\d{2}|\d{1,2}[/-]\d{1,2}[/-](?:\d{4}|\d{2})|"
    r"\d{1,2}[/ -](?:ENE|JAN|FEB|MAR|ABR|APR|MAY|JUN|JUL|AGO|AUG|SEP|SET|OCT|NOV|DIC|DEC)[A-Z]*\.?[/ -](?:\d{4}|\d{2}))"
    r"(?![\d/])"
)
# Una linea de movimiento empieza con la fecha; antes puede traer el numero de documento.
STATEMENT_LINE_RE = re.compile(
    rf"^(?:(\d{{4,}})\s+)?({STATEMENT_DATE})"
    r"(?:\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[ap]\.?\s?m\.?)?)?(?:\s+(.*))?$",
    re.IGNORECASE,
)
STATEMENT_MONEY = r"\(?-?(?:Q|US\$|\$)?-?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}\)?-?(?:CR)?"
STATEMENT_INTEGER = r"(?:\d{1,3}(?:,\d{3})+|\d+)"
# Cantidad y valor de creditos y debitos al pie del Excel de GYT.
TOTALS_LINE_RE = re.compile(r"(no\.?|numero|cantidad|valor|monto) (de )?(creditos|debitos)\b")
BALANCE_LINE_RE = re.compile(r"(saldo (anterior|inicial|al corte|final|del periodo)|total(es)?\b)")
CARD_PAYMENT_RE = re.compile(r"\b(PAGOS?|ABONOS?|GRACIAS)\b")
# En una tabla sin signos: un abono a la tarjeta, no una compra como «PAGO LUZ EEGSA».
CARD_RECEIVED_RE = re.compile(
    rf"\b(GRACIAS|ABONOS?)\b|\bPAGOS?\s+(RECIBIDO|EFECTUADO|REALIZADO|APLICADO)S?\b"
    rf"|^\W*(?:SU\s+)?PAGOS?(?:\s+{CARD_FILLER}\b|[\s\d*.\-])*$|{CARD_BILL_RE.pattern}"
)
SALARY_RE = re.compile(r"PLANILLA|SALARIO|SUELDO")
MAX_TABLE_ROWS = 5000
MAX_TABLE_XML_BYTES = 20 * 1024 * 1024
MAPPING_SETTING = "import_mappings"
RULES_SETTING = "import_rules"
MAX_IMPORT_RULES = 500
COLUMN_ALIASES = {
    "date": ("fecha", "f. movimiento", "fecha movimiento", "fecha de movimiento", "fecha transaccion",
             "fecha de transaccion", "fecha operacion", "fecha de operacion", "fecha consumo",
             "fecha de consumo", "date"),
    "description": ("descripcion", "descripcion_banco", "detalle", "concepto", "comercio", "establecimiento",
                    "nombre del establecimiento", "transaccion", "movimiento"),
    "debit": ("debito", "debitos", "cargo", "cargos", "retiro", "retiros", "debe"),
    "credit": ("credito", "creditos", "abono", "abonos", "deposito", "depositos", "haber"),
    "amount": ("monto", "amount", "importe", "valor", "quetzales", "monto quetzales", "monto en quetzales"),
    "usd": ("dolares", "monto dolares", "monto en dolares", "us$", "monto us$", "usd", "monto usd"),
    "balance": ("saldo", "balance"),
    "document": ("documento", "no. documento", "no documento", "doc", "referencia", "no. referencia"),
}


def plain_header(name) -> str:
    """Texto en minusculas y sin tildes: "Descripción" y "descripcion" valen igual."""
    text = unicodedata.normalize("NFKD", str(name).strip().lower())
    return "".join(char for char in text if not unicodedata.combining(char))


NUMERIC_DATE_RE = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})(?![\d.])")
OLDEST_STATEMENT_YEAR = 2000


def usable_date(date: str, text: str, report: dict) -> bool:
    """Si la fecha de un movimiento sirve; lo que no se pudo leer o no tiene sentido queda en report."""
    if not date:
        report.setdefault("bad_dates", []).append(text)
        return False
    if not OLDEST_STATEMENT_YEAR <= int(date[:4]) <= datetime.now().year + 1:
        report.setdefault("odd_years", []).append(text)
        return False
    if date > (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d"):
        report["future"] = report.get("future", 0) + 1
    return True


def dates_month_first(values) -> bool:
    """True si las fechas del archivo vienen como mes/dia/año (bancos y programas en ingles).

    Lo dice cualquier fecha con un numero mayor a 12. Si todas sirven de las dos formas, se leen
    dia/mes, salvo que asi queden movimientos en el futuro y al reves no."""
    texts = [str(value).strip() for value in values]
    pairs = [(match, text) for text in texts if (match := NUMERIC_DATE_RE.match(text))]
    if any(int(match.group(1)) > 12 for match, _ in pairs):
        return False
    if any(int(match.group(2)) > 12 for match, _ in pairs):
        return True
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    future = [any(parse_statement_date(text, first) > tomorrow for _, text in pairs) for first in (False, True)]
    return future == [True, False]


def parse_statement_date(value, month_first: bool = False) -> str:
    """Fecha de un estado de cuenta en formato AAAA-MM-DD; "" si no es una fecha."""
    text = str(value).strip()
    year = month = day = 0
    if match := re.match(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", text):
        year, month, day = (int(part) for part in match.groups())
    elif match := NUMERIC_DATE_RE.match(text):
        day, month, year = (int(part) for part in match.groups())
        if month_first:
            day, month = month, day
        if month > 12 >= day:
            day, month = month, day
    elif match := re.match(
        r"(\d{1,2})(?:[/ -]|\s+de\s+)([A-Za-z]{3,})\.?,?(?:[/ -]|\s+del?\s+)(\d{4}|\d{2})(?!\d)", text, re.IGNORECASE
    ):
        day, year = int(match.group(1)), int(match.group(3))
        month = STATEMENT_MONTHS.get(match.group(2)[:3].upper(), 0)
    elif match := re.match(r"([A-Za-z]{3,})\.?\s+(\d{1,2}),?\s+(\d{4})(?!\d)", text):
        day, year = int(match.group(2)), int(match.group(3))
        month = STATEMENT_MONTHS.get(match.group(1)[:3].upper(), 0)
    elif match := re.fullmatch(r"((?:19|20)\d{2})(\d{2})(\d{2})", text):
        year, month, day = (int(part) for part in match.groups())
    elif re.fullmatch(r"\d{5}(\.\d+)?", text) and 30000 <= float(text) <= 80000:
        # Excel guarda las fechas como dias desde 1899-12-30.
        return (datetime(1899, 12, 30) + timedelta(days=int(float(text)))).strftime("%Y-%m-%d")
    if 0 < year < 100:
        year += 2000
    try:
        return datetime(year, month, day).strftime("%Y-%m-%d")
    except ValueError:
        return ""


DOT_THOUSANDS_RE = re.compile(r"\d{1,3}(\.\d{3})+")


def bare_amount(text) -> str:
    """El numero de un monto, sin moneda, signo, espacios ni apostrofos de miles."""
    return re.sub(r"US\$|GTQ|USD|CR|DB|[Q$\s()+\-−–'’]", "", str(text), flags=re.IGNORECASE)


def dots_are_thousands(texts) -> bool:
    """True si en estas columnas «1.234» es mil doscientos: nadie escribe tres decimales.

    Manda lo que digan los demas montos: «12.50» o «1,234» indican que el punto es decimal."""
    numbers = [bare_amount(text) for text in texts]
    if not any(DOT_THOUSANDS_RE.fullmatch(number) and not number.startswith("0") for number in numbers):
        return False
    if any(re.fullmatch(r"[\d.]*\d,\d{1,2}|\d{1,3}(\.\d{3}){2,}", number) for number in numbers):
        return True
    return not any(re.fullmatch(r"[\d,]*\.(\d{1,2}|\d{4,})|\d{1,3}(,\d{3})+(\.\d+)?|0\.\d+", number) for number in numbers)


def statement_amount(text, dot_thousands: bool = False) -> float | None:
    raw = str(text).strip()
    negative = raw.startswith("(") or bool(re.search(r"[-−–]", raw))
    cleaned = bare_amount(raw)
    if cleaned.count(".") > 1 or dot_thousands:
        if DOT_THOUSANDS_RE.fullmatch(cleaned):
            cleaned = cleaned.replace(".", "")
    if re.fullmatch(r"(\d{1,3}(\.\d{3})+|\d+),\d{1,2}", cleaned):
        # Coma decimal ("1.234,50"), como la escriben algunos CSV.
        cleaned = cleaned.replace(".", "").replace(",", ".")
    cleaned = cleaned.replace(",", "")
    try:
        amount = float(cleaned)
    except ValueError:
        return None
    if not math.isfinite(amount):
        return None
    return -amount if negative else amount


def statement_currency(text: str, account: str) -> str:
    match = re.search(r"\bmoneda\s*:?\s*(usd|us\$|dolares|gtq|qtz|quetzales)", plain_header(text))
    if match:
        return "USD" if match.group(1) in ("usd", "us$", "dolares") else "GTQ"
    return "USD" if "USD" in account.upper() else "GTQ"


def currency_account(product: str, account: str) -> str:
    """Al importar una tarjeta, una cuenta de ahorro en dolares no dice la moneda del estado."""
    return "" if product == "Tarjeta de credito" and "Tarjeta" not in account else account


def import_category(tx_type: str, description: str, signed_amount: float, account: str) -> str:
    text = plain_header(description).upper()
    catalog = load_catalog()
    if tx_type == "Transferencia":
        return suggested_category(tx_type, description, signed_amount)
    if tx_type == "Ingreso":
        if not SALARY_RE.search(text):
            return "Otros ingresos"
        category = default_category_for_type("Ingreso", account)
        return own_category(catalog, "income", "Sueldo") if category == "Otros ingresos" else category
    return own_category(catalog, "expense", suggest_category(text, signed_amount))


def statement_row(source_name, bank, product, account, document, date, description, signed_amount, balance, notes) -> dict:
    text = plain_header(description).upper()
    if product == "Tarjeta de credito" and signed_amount > 0 and CARD_PAYMENT_RE.search(text):
        tx_type, category = "Transferencia", "Pago tarjeta"
    else:
        tx_type = suggest_type(text, signed_amount, product)
        category = import_category(tx_type, description, signed_amount, account)
    return {
        "source_name": source_name,
        "bank": bank,
        "product": product,
        "account": account,
        "document": document,
        "date": date,
        "description": description[:120],
        "suggested_type": tx_type,
        "suggested_category": category,
        "amount": round(abs(signed_amount), 2),
        "balance": balance,
        "action": "Pendiente",
        "notes": notes,
    }


def convert_dollars(rows: list[dict], exchange_rate: float) -> list[dict]:
    """Los movimientos se guardan en quetzales; el monto original queda en usd_amount.

    El saldo de la fila se deja como lo trae el estado (en dolares): solo se muestra."""
    for row in rows:
        row["usd_amount"] = row["amount"]
        row["amount"] = round(row["amount"] * exchange_rate, 2)
        row["notes"] += f" - USD convertido con TC {exchange_rate:.4f}"
    return rows


def statement_columns(text: str) -> dict | None:
    """Busca el encabezado de la tabla para saber que columna es debito, credito y saldo."""
    for line in text.splitlines():
        words = plain_header(line)
        debit = re.search(r"\b(debitos?|cargos?|retiros?|debe)\b", words)
        credit = re.search(r"\b(creditos?|abonos?|depositos?|haber)\b", words)
        if debit and credit and re.search(r"fecha|descripcion|concepto|detalle|transaccion|saldo|balance", words):
            return {
                "debit_first": debit.start() < credit.start(),
                "balance": bool(re.search(r"\b(saldo|balance)\b", words)),
            }
    return None


def dual_currency_columns(text: str) -> dict | None:
    """Tarjetas con una columna en quetzales y otra en dolares: cual va de ultima."""
    for line in text.splitlines():
        words = plain_header(line)
        quetzales = re.search(r"\b(quetzales|gtq|monto q)\b", words)
        dollars = re.search(r"\b(dolares|usd|us\$)", words)
        if quetzales and dollars and re.search(r"fecha|descripcion|concepto|detalle|comercio", words):
            return {"dollars_last": dollars.start() > quetzales.start()}
    return None


def split_amounts(text: str, integers: bool) -> tuple[str, list[str]]:
    """Separa los montos del final de la linea de la descripcion."""
    tokens = text.split()
    start = len(tokens)
    while start and re.fullmatch(STATEMENT_MONEY, tokens[start - 1], re.IGNORECASE):
        start -= 1
    if integers and len(tokens) - start < 2 and len(tokens) >= 2:
        # Hay bancos sin decimales ("728 0"); solo se aceptan si una de las dos columnas va en cero.
        last = tokens[-2:]
        number = rf"(?:{STATEMENT_MONEY}|{STATEMENT_INTEGER})"
        if "0" in last and all(re.fullmatch(number, token, re.IGNORECASE) for token in last):
            start = len(tokens) - 2
    return " ".join(tokens[:start]), tokens[start:]


def statement_entries(text: str, integers: bool) -> list[tuple[str, str, str]]:
    """(documento, fecha, resto) de cada movimiento, uniendo descripciones partidas en varias lineas."""
    entries = []
    pending = None
    extra = 0
    for raw_line in text.splitlines():
        line = " ".join(raw_line.split())
        line = re.sub(r"(?<![A-Za-z])(Q|US\$|\$)\s+(?=\d)", r"\1", line)
        line = re.sub(r"(\.\d{2})\s+CR\b", r"\1CR", line)
        if not line:
            continue
        match = STATEMENT_LINE_RE.match(line)
        if match:
            pending = [match.group(1) or "", match.group(2), match.group(3) or ""]
            extra = 0
        elif pending and extra < 3:
            pending[2] = f"{pending[2]} {line}".strip()
            extra += 1
        else:
            pending = None
            continue
        if split_amounts(pending[2], integers)[1]:
            entries.append(tuple(pending))
            pending = None
    return entries


def parse_generic_pdf(
    path: Path,
    source_name: str,
    bank: str,
    product: str,
    account: str,
    exchange_rate: float = DEFAULT_USD_GTQ_RATE,
    report: dict | None = None,
) -> list[dict]:
    report = {} if report is None else report
    text = extract_pdf_text(path)
    columns = statement_columns(text)
    card = product == "Tarjeta de credito"
    opening = re.search(r"saldo\s+(?:anterior|inicial)\D{0,20}?((?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2})", text, re.IGNORECASE)
    previous = statement_amount(opening.group(1)) if opening else None

    movements = []
    found = statement_entries(text, integers=columns is not None)
    month_first = report["month_first"] = dates_month_first(date_text for _, date_text, _ in found)
    for document, date_text, rest in found:
        date = parse_statement_date(date_text, month_first)
        rest = re.sub(rf"^(?:{STATEMENT_DATE})\s+", "", rest, flags=re.IGNORECASE)
        if not document and (match := re.match(r"(\d{4,})\s+", rest)):
            document, rest = match.group(1), rest[match.end():]
        description, amounts = split_amounts(rest, integers=columns is not None)
        description = description.strip(" -|")
        if not amounts:
            continue
        if not date:
            report.setdefault("bad_dates", []).append(date_text)
            continue
        if not BALANCE_LINE_RE.match(plain_header(description)) and not usable_date(date, date_text, report):
            continue
        if BALANCE_LINE_RE.match(plain_header(description)):
            previous = statement_amount(amounts[-1])
            continue
        if not re.search(r"[^\W\d_]", description):
            continue
        movements.append((document, date, description, amounts))

    # Algunos bancos listan lo mas reciente primero; el saldo solo cuadra en orden cronologico.
    if movements and movements[0][1] > movements[-1][1]:
        movements.reverse()

    has_code = any(
        re.search(r"\bcodigo\b", line) and re.search(r"\bdescripcion\b", line)
        for line in plain_header(text).splitlines()
    )
    dual = None if columns else dual_currency_columns(text)
    entries = []
    for document, date, description, amounts in movements:
        if dual and len(amounts) >= 2:
            # Cada columna con monto es un movimiento; la que va en cero no cuenta.
            pair = amounts[-2:] if dual["dollars_last"] else amounts[-2:][::-1]
            entries += [
                (document, date, description, [token], is_dollar)
                for token, is_dollar in zip(pair, (False, True))
                if statement_amount(token)
            ]
        else:
            entries.append((document, date, description, amounts, False))

    rows = []
    dollar_rows = []
    for document, date, description, amounts, is_dollar in entries:
        values = [statement_amount(token) or 0.0 for token in amounts]
        signed = balance = None
        debit = credit = None
        if columns and columns["balance"] and len(values) >= 3:
            debit, credit, balance = values[-3:]
        elif columns and not columns["balance"] and len(values) >= 2:
            debit, credit = values[-2:]
        elif len(values) >= 3 and 0 in values[-3:-1]:
            debit, credit, balance = values[-3:]
        if debit is not None:
            if columns and not columns["debit_first"]:
                debit, credit = credit, debit
            signed = abs(credit) if credit else -abs(debit)
        else:
            index = -2 if len(values) >= 2 else -1
            amount, token = values[index], amounts[index].upper()
            balance = values[-1] if len(values) >= 2 else None
            marked = amount < 0 or token.endswith("CR")
            words = plain_header(description).upper()
            if balance is not None and previous is not None and abs(abs(balance - previous) - abs(amount)) < 0.011:
                signed = round(balance - previous, 2)
            elif card:
                # En una tarjeta todo es consumo, salvo los pagos y lo marcado como abono.
                signed = abs(amount) if marked or CARD_PAYMENT_RE.search(words) else -abs(amount)
            elif amount < 0:
                signed = amount
            else:
                income = token.endswith("CR") or re.search(r"CREDITO|DEPOSITO|ABONO|PLANILLA|RECIBID", words)
                signed = abs(amount) if income else -abs(amount)
        if balance is not None:
            previous = balance
        if not signed:
            continue
        row = statement_row(
            source_name, bank, product, account, document, date, description, signed, balance, "Extraido de PDF"
        )
        code = re.match(r"([A-Z]{2,3})\s+\S", description) if has_code else None
        row["code"] = code.group(1) if code else None
        rows.append(row)
        if is_dollar:
            dollar_rows.append(row)
    if dual:
        convert_dollars(dollar_rows, exchange_rate)
    elif statement_currency(text, currency_account(product, account)) == "USD":
        convert_dollars(rows, exchange_rate)
    return rows


def own_account_rows(rows: list[dict], chosen: str) -> list[dict]:
    """El lector de GYT trae los nombres de cuenta del dueño; a los demas se les pone la suya."""
    if account_id() is None:
        return rows
    accounts = load_catalog()["accounts"]
    for row in rows:
        if row["account"] not in accounts:
            card = "Tarjeta cr" in row["account"]
            same_bank = [name for name in accounts if name.upper().startswith(f"{str(row['bank']).upper()} - ")]
            row["account"] = next((name for name in same_bank if ("Tarjeta cr" in name) == card), chosen)
    return rows


def pdf_needs_password(path: Path) -> bool:
    encrypted = False
    try:
        reader = PdfReader(str(path))
        encrypted = reader.is_encrypted
        return bool(encrypted and not reader.decrypt(""))
    except Exception:
        return encrypted  # cifrado de un tipo que pypdf no puede abrir


def parse_pdf_upload(
    path: Path,
    source_name: str,
    bank: str,
    product: str,
    account: str,
    exchange_rate: float = DEFAULT_USD_GTQ_RATE,
    keep_account: bool = False,
    report: dict | None = None,
) -> list[dict]:
    """keep_account: la persona eligio la cuenta (no viene de una tarjeta), asi que se respeta."""
    if keep_account:
        known = bank_from_account(account)
        if known in ("Otro", "Efectivo"):
            known = account.split(" - ")[0] if " - " in account else detect_pdf_bank(path, source_name) or bank
        detected_bank, detected_account = known, account
        detected_product = infer_product(account)
    else:
        detected_bank = detect_pdf_bank(path, source_name) or bank
        cards = [
            name for name in load_catalog()["accounts"]
            if "Tarjeta cr" in name and name.upper().startswith(f"{detected_bank.upper()} - ")
        ]
        if product == "Tarjeta de credito" and (cards or "Tarjeta cr" in account):
            detected_account = account if account in cards or not cards else cards[0]
        elif account_id() is not None and account.upper().startswith(f"{detected_bank.upper()} - "):
            detected_account = account
        else:
            detected_account = account_for_bank(detected_bank, account)
        if product == "Tarjeta de credito" or detected_account == account:
            detected_product = product
        else:
            detected_product = infer_product(detected_account)

    report = {} if report is None else report
    text = extract_pdf_text(path)
    # Cada formato se lee con el lector de su banco, aunque la cuenta elegida sea de otro: asi no se cambian los montos.
    reader = (statement_bank(text) or detected_bank).upper()
    rows = []
    if reader == "BANRURAL":
        rows = parse_banrural_pdf(path, source_name, detected_account)
    elif "INDUSTRIAL" in reader:
        rows = parse_bi_pdf(path, source_name, detected_account, report)
    elif reader == "GYT":
        rows = own_account_rows(parse_gyt_pdf(path, source_name, exchange_rate), detected_account)
    if rows:
        # Los lectores de Banrural y BI no convierten; el de GYT ya lo hace.
        if reader != "GYT" and statement_currency(
            text, currency_account(detected_product, detected_account)
        ) == "USD":
            convert_dollars(rows, exchange_rate)
        if keep_account:
            for row in rows:
                row["account"] = detected_account
                if reader != detected_bank.upper():
                    row["bank"], row["product"] = detected_bank, detected_product
        if any(row["balance"] is not None for row in rows):
            check_statement_totals(rows, text, report)
        elif CARD_STATEMENT_RE.search(text):
            check_card_totals(rows, text, report)
        return rows
    rows = parse_generic_pdf(path, source_name, detected_bank, detected_product, detected_account, exchange_rate, report)
    if detected_product != "Tarjeta de credito":
        check_statement_totals(rows, text, report, strict=False)
    return rows


class HtmlTableReader(HTMLParser):
    """Varios bancos entregan como ".xls" una pagina HTML con la tabla."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs) -> None:
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag) -> None:
        if tag in ("td", "th") and self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data) -> None:
        if self._cell is not None:
            self._cell.append(data)


def read_xlsx_table(data: bytes) -> list[list[str]]:
    namespace = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        names = set(book.namelist())

        def xml_part(name: str):
            if book.getinfo(name).file_size > MAX_TABLE_XML_BYTES:
                raise ValueError("El archivo de Excel es demasiado grande.")
            return ElementTree.fromstring(book.read(name))

        shared = []
        if "xl/sharedStrings.xml" in names:
            for item in xml_part("xl/sharedStrings.xml").iter(f"{namespace}si"):
                shared.append("".join(node.text or "" for node in item.iter(f"{namespace}t")))
        sheets = sorted(
            (name for name in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)),
            key=lambda name: int(re.search(r"\d+", name.rsplit("/", 1)[-1]).group()),
        )
        if not sheets:
            raise ValueError("El archivo de Excel no tiene hojas.")
        table = []
        for row in xml_part(sheets[0]).iter(f"{namespace}row"):
            cells: list[str] = []
            for cell in row.iter(f"{namespace}c"):
                letters = re.match(r"[A-Z]*", cell.get("r") or "").group()
                column = 0
                for letter in letters:
                    column = column * 26 + ord(letter) - ord("A") + 1
                column = column - 1 if column else len(cells)
                if column > 200:
                    continue
                kind = cell.get("t")
                if kind == "inlineStr":
                    value = "".join(node.text or "" for node in cell.iter(f"{namespace}t"))
                else:
                    value = cell.findtext(f"{namespace}v") or ""
                    if kind == "s" and value.isdigit() and int(value) < len(shared):
                        value = shared[int(value)]
                cells.extend([""] * (column - len(cells) + 1))
                cells[column] = value.strip()
            if any(cells):
                table.append(cells)
            if len(table) > MAX_TABLE_ROWS:
                break
    return table


def unmarked_utf16(data: bytes) -> str:
    """Banco Industrial entrega el CSV en UTF-16 sin la marca inicial: se nota porque uno de cada dos bytes es cero."""
    sample = data[:4000]
    half = len(sample) // 2
    first, second = sample[0::2].count(0), sample[1::2].count(0)
    guess = ""
    if first > half * 0.8 and second < half * 0.05:
        guess = "utf-16-be"
    elif second > half * 0.8 and first < half * 0.05:
        guess = "utf-16-le"
    # Un programa o una imagen tambien traen ceros, pero no se leen como texto.
    text = sample[: half * 2].decode(guess, errors="replace") if guess else ""
    return guess if text and all(char.isprintable() or char in "\r\n\t" for char in text) else ""


def read_statement_table(data: bytes, filename: str) -> list[list[str]]:
    """Filas de un estado de cuenta en Excel (.xlsx), Excel en HTML (.xls) o texto separado."""
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise ValueError(
            "Este es un Excel antiguo (.xls) o con contraseña. Ábrelo y guárdalo como .xlsx sin contraseña o como CSV."
        )
    if data.startswith(b"PK"):
        try:
            table = read_xlsx_table(data)
        except ValueError:
            raise
        except Exception as error:  # zip dañado, cifrado o con partes que faltan
            raise ValueError("No se pudo leer el archivo de Excel: puede estar dañado. Descárgalo otra vez.") from error
    else:
        utf16 = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else unmarked_utf16(data)
        if b"\0" in data and not utf16:
            raise ValueError("Ese archivo no es un estado de cuenta en Excel, CSV o PDF.")
        try:
            text = data.decode(utf16 or "utf-8-sig", errors="replace" if utf16 else "strict")
        except UnicodeDecodeError:
            # Excel en Guatemala suele exportar en Windows-1252; cp1252 es un respaldo seguro.
            text = data.decode("cp1252", errors="replace")
        # El lector de CSV rechaza los saltos de linea de las Mac antiguas.
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if "<table" in text[:20000].lower():
            reader = HtmlTableReader()
            reader.feed(text)
            table = reader.rows
        else:
            sample = text.splitlines()[:40]
            delimiter = max((",", ";", "\t", "|"), key=lambda mark: sum(line.count(mark) for line in sample))
            try:
                table = [[cell.strip() for cell in row] for row in csv.reader(io.StringIO(text), delimiter=delimiter)]
            except csv.Error as error:
                raise ValueError("No se pudo leer el archivo: puede estar dañado. Descárgalo otra vez.") from error
    table = [row for row in table if any(row)]
    if len(table) > MAX_TABLE_ROWS:
        raise ValueError(
            f"El archivo tiene más de {MAX_TABLE_ROWS:,} filas. Descárgalo por períodos más cortos y súbelos uno por uno."
        )
    return table


def guess_columns(headers: list[str]) -> dict:
    cleaned = [re.sub(r"\s*\([^)]*\)", "", plain_header(header)).rstrip(":").strip() for header in headers]
    guess: dict = {}
    used: set[int] = set()
    for exact in (True, False):
        if not exact:
            # "Valor Debito" o "Monto Credito" son de debito o credito, no un monto unico.
            for field, word in (("debit", r"\b(debitos?|cargos?|retiros?)\b"), ("credit", r"\b(creditos?|abonos?|depositos?)\b")):
                if field in guess:
                    continue
                for index, header in enumerate(cleaned):
                    if index not in used and re.search(word, header) and not header.startswith(("fecha", "saldo")):
                        guess[field] = index
                        used.add(index)
                        break
        for field, aliases in COLUMN_ALIASES.items():
            if field in guess:
                continue
            for index, header in enumerate(cleaned):
                if index in used or not header:
                    continue
                if header in aliases if exact else any(header.startswith(f"{alias} ") for alias in aliases):
                    guess[field] = index
                    used.add(index)
                    break
    return guess


def find_header_row(table: list[list[str]]) -> int:
    """Los bancos ponen datos de la cuenta antes de la tabla: se busca la fila de titulos."""
    for index, row in enumerate(table[:40]):
        guess = guess_columns(row)
        if "date" in guess and {"description", "debit", "amount"} & set(guess):
            return index
    candidates = table[:40]
    return max(range(len(candidates)), key=lambda index: sum(1 for cell in candidates[index] if cell))


def table_signature(headers: list[str]) -> str:
    return "|".join(plain_header(header) for header in headers)


def clean_mapping(raw, columns: int) -> dict | None:
    """Valida las columnas elegidas; None si faltan fecha, descripcion o algun monto."""
    if not isinstance(raw, dict):
        return None
    mapping: dict = {}
    for field in COLUMN_ALIASES:
        value = raw.get(field)
        if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < columns:
            mapping[field] = value
    if "date" not in mapping or "description" not in mapping:
        return None
    if not {"debit", "credit", "amount", "usd"} & set(mapping):
        return None
    mapping["positive"] = "expense" if raw.get("positive") == "expense" else "income"
    return mapping


def saved_dict(conn: sqlite3.Connection, setting: str) -> dict:
    try:
        saved = json.loads(get_setting(conn, setting) or "{}")
    except ValueError:
        return {}
    return saved if isinstance(saved, dict) else {}


def mapping_key(signature: str, account: str, debt_id: int | None) -> str:
    """Un mismo encabezado puede traer los signos al reves en una tarjeta y en una cuenta: se recuerda aparte."""
    return f"{signature}\n{f'tarjeta {debt_id}' if debt_id is not None else account}"


def recall_mapping(saved: dict, signature: str, key: str, columns: int) -> tuple[dict | None, dict | None]:
    """(columnas que se usan sin preguntar, columnas que solo se sugieren).

    Lo aprendido con otra cuenta o tarjeta solo se usa directo si no depende del signo del monto."""
    if key in saved:
        return clean_mapping(saved[key], columns), None
    others = [value for name, value in saved.items() if name.split("\n")[0] == signature]
    other = clean_mapping(others[-1], columns) if others else None
    if other and not {"amount", "usd"} & set(other):
        return other, None
    return None, other


def remember_mapping(signature: str, mapping: dict) -> None:
    with db_connection() as conn:
        saved = saved_dict(conn, MAPPING_SETTING)
        saved.pop(signature, None)
        saved[signature] = mapping
        set_setting(conn, MAPPING_SETTING, json.dumps(dict(list(saved.items())[-50:])))


def table_rows(
    table: list[list[str]],
    header_index: int,
    mapping: dict,
    source_name: str,
    bank: str,
    product: str,
    account: str,
    exchange_rate: float = DEFAULT_USD_GTQ_RATE,
    accounts: list[str] | None = None,
    report: dict | None = None,
) -> list[dict]:
    """accounts: cuentas que el archivo puede indicar por fila; report recibe lo que no se pudo leer."""
    report = {} if report is None else report
    headers = [plain_header(header) for header in table[header_index]]
    card = product == "Tarjeta de credito"
    # El formato de CSV de este sistema puede traer estas columnas ademas de las del banco. Solo valen si
    # nombran una cuenta de la persona: en el archivo de un banco «Cuenta» es el numero y manda la elegida.
    extra = {name: headers.index(name) for name in ("cuenta", "banco", "producto", "categoria") if name in headers}
    catalog = load_catalog()
    rows = []
    dollar_rows = []

    def column(field: str) -> list[str]:
        index = mapping.get(field)
        return [cells[index] for cells in table[header_index + 1:] if index is not None and index < len(cells)]

    month_first = report["month_first"] = dates_month_first(column("date"))
    money_fields = ("debit", "credit", "amount", "usd", "balance")
    # En un .xlsx el punto siempre es decimal: el archivo guarda numeros, no texto.
    dot_thousands = not source_name.lower().endswith(".xlsx") and dots_are_thousands(
        text for field in money_fields for text in column(field)
    )
    report["dot_thousands"] = dot_thousands

    def money(text: str) -> float | None:
        return statement_amount(text, dot_thousands)

    # Algunas tarjetas traen todo en positivo: ahi solo la descripcion dice cual es un pago.
    unsigned = not any(
        (money(text) or 0) < 0 or text.strip().upper().endswith(("CR", "DB")) for text in column("amount")
    )
    for cells in table[header_index + 1:]:
        def cell(index):
            return cells[index].strip() if index is not None and index < len(cells) else ""

        date_text = cell(mapping.get("date"))
        date = parse_statement_date(date_text, month_first)
        description = " ".join(cell(mapping.get("description")).split())
        if any(BALANCE_LINE_RE.match(plain_header(text)) for text in (description, date_text)):
            continue
        if not date and (not description or TOTALS_LINE_RE.match(plain_header(date_text))):
            continue
        other_side = 0.0
        if "debit" in mapping or "credit" in mapping:
            debit = money(cell(mapping.get("debit"))) or 0.0
            credit = money(cell(mapping.get("credit"))) or 0.0
            signed = abs(credit) if credit else -abs(debit)
            if debit and credit:
                other_side = -abs(debit)  # la fila trae los dos: son dos movimientos
            if not signed and "amount" in mapping:
                signed = money(cell(mapping["amount"])) or 0.0
        else:
            signed = money(cell(mapping.get("amount"))) or 0.0
            mark = cell(mapping.get("amount")).upper()[-2:]
            if mark in ("CR", "DB"):
                signed = abs(signed) if mark == "CR" else -abs(signed)
            elif card and unsigned and CARD_RECEIVED_RE.search(plain_header(description).upper()):
                signed = abs(signed)
            elif mapping.get("positive") == "expense":
                signed = -signed
        dollars = False
        if not signed and "usd" in mapping:
            signed = money(cell(mapping["usd"])) or 0.0
            if mapping.get("positive") == "expense":
                signed = -signed
            dollars = True
        if not signed:
            texts = [cell(mapping.get(field)) for field in money_fields if field != "balance"]
            if any(re.search(r"\w", text) and money(text) is None for text in texts):
                report["bad_amounts"] = report.get("bad_amounts", 0) + 1
            continue
        if not usable_date(date, date_text, report):
            continue
        description = description or "Sin descripción"
        own = cell(extra.get("cuenta")) in (accounts or [])
        if other_side:
            report["both_sides"] = report.get("both_sides", 0) + 1
        for value in (signed, other_side) if other_side else (signed,):
            row = statement_row(
                source_name,
                (own and cell(extra.get("banco"))) or bank,
                (own and cell(extra.get("producto"))) or product,
                cell(extra["cuenta"]) if own else account,
                cell(mapping.get("document")),
                date,
                description,
                value,
                money(cell(mapping.get("balance"))),
                f"Importado desde archivo: {source_name}",
            )
            names = {"Ingreso": "income", "Gasto": "expense"}.get(row["suggested_type"])
            if cell(extra.get("categoria")) in (catalog[names] if names else TRANSFER_CATEGORIES):
                row["suggested_category"] = cell(extra["categoria"])
            rows.append(row)
            if dollars:
                dollar_rows.append(row)
    preamble = "\n".join(" ".join(row) for row in table[: header_index + 1])
    if "usd" in mapping:
        convert_dollars(dollar_rows, exchange_rate)
    elif statement_currency(preamble, currency_account(product, account)) == "USD":
        convert_dollars(rows, exchange_rate)
    return rows


def import_notices(report: dict) -> list[str]:
    """Lo que la persona debe saber de la lectura del archivo antes de guardar."""
    notices = []
    bad = report.get("bad_dates") or []
    if bad:
        shown = next((text for text in bad if text), "")[:20]
        example = f" (por ejemplo «{shown}»)" if shown else ""
        notices.append(
            f"No se cargó 1 fila porque no se pudo leer su fecha{example}." if len(bad) == 1
            else f"No se cargaron {len(bad)} filas porque no se pudo leer su fecha{example}."
        )
    odd = report.get("odd_years") or []
    if odd:
        example = f" (por ejemplo «{odd[0][:20]}»)"
        notices.append(
            f"No se cargó 1 fila porque el año de su fecha no parece correcto{example}." if len(odd) == 1
            else f"No se cargaron {len(odd)} filas porque el año de su fecha no parece correcto{example}."
        )
    if counts := report.get("statement_count"):
        notices.append(
            f"El estado dice que trae {counts[0]} movimientos y se leyeron {counts[1]}. Compáralo con tu banco antes "
            "de importar, o prueba con el archivo de Excel o CSV."
        )
    if report.get("totals_differ"):
        notices.append("Los totales no coinciden con los que trae el estado. Compara los montos con tu banco antes de importar.")
    if gaps := report.get("balance_gaps"):
        day = "/".join(reversed(gaps[0].split("-")))
        notices.append(
            f"El saldo no cuadra cerca del {day}: puede faltar un movimiento. Compáralo con tu banco antes de importar."
        )
    if count := report.get("bad_amounts"):
        notices.append(
            "No se cargó 1 fila porque no se pudo leer su monto." if count == 1
            else f"No se cargaron {count} filas porque no se pudo leer su monto."
        )
    if count := report.get("future"):
        notices.append(
            "1 movimiento tiene una fecha futura. Revisa que esté bien." if count == 1
            else f"{count} movimientos tienen una fecha futura. Revisa que estén bien."
        )
    if count := report.get("both_sides"):
        notices.append(
            "1 fila traía débito y crédito: se cargó como dos movimientos." if count == 1
            else f"{count} filas traían débito y crédito: cada una se cargó como dos movimientos."
        )
    if report.get("dot_thousands"):
        notices.append("En este archivo el punto se leyó como separador de miles. Revisa que los montos estén bien.")
    if report.get("month_first"):
        notices.append("Las fechas de este archivo se leyeron como mes/día/año. Revisa que estén bien.")
    return notices


def import_rule_key(row) -> str:
    """Identifica "el mismo movimiento" entre estados: la descripcion y si el dinero entra o sale."""
    side = "in" if row["suggested_type"] == "Ingreso" else "out"
    # El numero de cuota cambia cada mes; la compra es la misma.
    name = re.sub(r" \(cuota \d+ de \d+\)$", "", plain_header(row["description"]).strip())
    return f"{side}|{' '.join(name.split())}"


GENERIC_WORDS = set(
    "DEBITO DEBITOS CREDITO CREDITOS CARGO CARGOS ABONO ABONOS DEPOSITO PAGO NOTA MOVIMIENTO OPERACION ACH TEF TIF "
    "TRANSFERENCIA TRANSFERENCIAS TRANSF TRANSFER TRASLADO ELECTRONICA ELECTRONICO BANCARIA BANCARIO BANCA VIRTUAL "
    "LINEA INTERNET MOVIL APP WEB TERCEROS COMPENSACION GUATE GUATEMALA CUENTA CUENTAS CTA CTAS EFECTIVO "
    "N ND NC D C S L NO REF DE DEL A AL LA EL EN POR CON ENTRE".split()
)


def generic_description(key: str) -> bool:
    """«DEBITO ACH» puede ser un pago, un traslado o una compra: el nombre no dice cual.

    Con un numero (la cuenta que recibe) o el nombre de alguien si se distingue."""
    text = key.split("|", 1)[-1].upper()
    return not re.search(r"\d", text) and set(re.findall(r"[^\W\d_]+", text)) <= GENERIC_WORDS


def remember_correction(conn: sqlite3.Connection, key: str, row: sqlite3.Row) -> int:
    """Guarda como quiere la persona este movimiento y lo aplica a las filas iguales sin corregir."""
    rules = saved_dict(conn, RULES_SETTING)
    rules.pop(key, None)
    rules[key] = {"type": row["suggested_type"], "category": row["suggested_category"]}
    set_setting(conn, RULES_SETTING, json.dumps(dict(list(rules.items())[-MAX_IMPORT_RULES:])))
    others = conn.execute(
        """
        SELECT * FROM imports
        WHERE id != ? AND action NOT IN ('Registrado', 'Ignorar / transferencia')
          AND COALESCE(edited, 0) = 0 AND COALESCE(debt_id, 0) = COALESCE(?, 0)
        """,
        (row["id"], row["debt_id"]),
    ).fetchall()
    applied = 0
    for other in others:
        if (other["rule_key"] or import_rule_key(other)) != key:
            continue
        if (other["suggested_type"], other["suggested_category"]) == (row["suggested_type"], row["suggested_category"]):
            continue
        conn.execute(
            "UPDATE imports SET suggested_type=?, suggested_category=?, rule_key=? WHERE id=?",
            (row["suggested_type"], row["suggested_category"], key, other["id"]),
        )
        applied += 1
    return applied


def save_imports(rows: list[dict]) -> int:
    now = datetime.now().isoformat(timespec="seconds")
    inserted = 0
    existing: dict[tuple, int] = {}
    seen: dict[tuple, int] = {}
    catalog = load_catalog()
    # Una categoria que ya no existe en la lista de la persona no se vuelve a usar.
    valid = {"Ingreso": catalog["income"], "Gasto": catalog["expense"], "Transferencia": TRANSFER_CATEGORIES}
    with db_connection() as conn:
        rules = saved_dict(conn, RULES_SETTING)
        for row in rows:
            row["rule_key"] = import_rule_key(row)
            kind = {"Ingreso": "income", "Gasto": "expense"}.get(row["suggested_type"])
            if kind and row["suggested_category"] not in catalog[kind]:
                # Los lectores de PDF de cada banco sugieren con los nombres originales.
                wanted = row["suggested_category"]
                wanted = own_category(catalog, kind, wanted)
                if wanted == "Otros ingresos" and row["suggested_category"].startswith("Sueldo"):
                    wanted = own_category(catalog, kind, "Sueldo")
                row["suggested_category"] = wanted
            rule = None if generic_description(row["rule_key"]) else rules.get(row["rule_key"])
            if rule and rule.get("category") in valid.get(rule.get("type"), []):
                row["suggested_type"], row["suggested_category"] = rule["type"], rule["category"]
            # Con dolares se compara el monto original: el tipo de cambio puede variar entre cargas.
            amount = row.get("usd_amount") or row["amount"]
            key = (row["source_name"], row["date"], row["account"], row["description"], amount, row.get("document") or "")
            if key not in existing:
                # "Registrado" sin transaccion viva (se borro despues) se puede volver a importar.
                existing[key] = conn.execute(
                    """
                    SELECT COUNT(*) FROM imports
                    WHERE source_name=? AND date=? AND account=? AND description=?
                      AND COALESCE(usd_amount, amount)=? AND COALESCE(document, '')=?
                      AND (action != 'Registrado'
                           OR EXISTS (SELECT 1 FROM transactions WHERE source_import_id=imports.id))
                    """,
                    key,
                ).fetchone()[0]
            seen[key] = seen.get(key, 0) + 1
            if seen[key] <= existing[key]:
                continue
            conn.execute(
                """
                INSERT INTO imports
                (source_name, bank, product, account, document, date, description, suggested_type,
                 suggested_category, amount, usd_amount, balance, action, notes, debt_id, rule_key, code, created_at)
                VALUES
                (:source_name, :bank, :product, :account, :document, :date, :description, :suggested_type,
                 :suggested_category, :amount, :usd_amount, :balance, :action, :notes, :debt_id, :rule_key, :code, :created_at)
                """,
                {
                    **row,
                    "usd_amount": row.get("usd_amount"),
                    "code": row.get("code"),
                    "created_at": now,
                    "debt_id": row.get("debt_id"),
                },
            )
            inserted += 1
    return inserted


CARD_PAYMENT_DAYS = 5  # margen entre el dia en que se paga una tarjeta y el que anota el banco


def unlinked_card_payments(
    conn: sqlite3.Connection, debt_id: int, account: str, date: str, amount: float, currency: str
) -> list[sqlite3.Row]:
    """Pagos de tarjeta ya en Movimientos (casi siempre importados) que podrian ser este abono."""
    if currency == "USD":
        condition, values = "ABS(t.usd_amount - ?) < 0.005", (amount,)
    else:
        condition, values = "ABS(t.amount - ?) < 0.005", (amount,)
    return conn.execute(
        f"""
        SELECT t.* FROM transactions t
        WHERE t.type='Transferencia' AND t.category=? AND t.account=? AND {condition}
          AND (t.debt_id IS NULL OR t.debt_id=?)
          AND ABS(julianday(t.date) - julianday(?)) <= {CARD_PAYMENT_DAYS}
          AND NOT EXISTS (SELECT 1 FROM debt_payments p WHERE p.transaction_id = t.id)
        ORDER BY ABS(julianday(t.date) - julianday(?)), t.id
        """,
        (DEBT_PAYMENT_CATEGORY, account, *values, debt_id, date, date),
    ).fetchall()


def mark_duplicates(conn: sqlite3.Connection, rows: list[dict]) -> list[dict]:
    """Marca lo que ya esta registrado con la misma cuenta, fecha y monto (en dolares si aplica).

    Sirve para lo anotado a mano, que tiene otra descripcion; cada registro marca una sola fila."""
    used: set[int] = set()
    for row in rows:
        side = import_side(row)
        debt_id = row.get("debt_id")
        if debt_id is None:
            scope = "NOT (type='Gasto' AND debt_id IS NOT NULL)"  # una compra con tarjeta no sale de la cuenta
        else:
            # Ni lo importado de la cuenta ni lo de otra tarjeta es una compra de esta.
            scope = f"(debt_id={int(debt_id)} OR (debt_id IS NULL AND source_import_id IS NULL))"
        if row.get("usd_amount"):
            # Si lo anotado no tiene dolares, se comparan quetzales con margen por el tipo de cambio.
            condition = "(ABS(usd_amount - ?) < 0.005 OR (usd_amount IS NULL AND ABS(amount - ?) <= ?))"
            values = (row["usd_amount"], row["amount"], row["amount"] * 0.02)
        else:
            condition, values = "ABS(amount - ?) < 0.005", (row["amount"],)
        matches = conn.execute(
            f"""
            SELECT id, type, category, description,
                   (SELECT rule_key FROM imports WHERE imports.id = transactions.source_import_id) AS rule_key
            FROM transactions WHERE account=? AND date=? AND {scope} AND {condition} ORDER BY id
            """,
            (row["account"], row["date"], *values),
        ).fetchall()
        # Lo que entra no es duplicado de lo que sale; entre varios, primero el del mismo nombre.
        matches = sorted(
            (item for item in matches if (transaction_side(item) or side) == side),
            key=lambda item: item["description"] != row["description"],
        )
        match = next((item for item in matches if item["id"] not in used), None)
        if not match and row.get("suggested_category") == DEBT_PAYMENT_CATEGORY and not row.get("usd_amount"):
            # Un pago hecho con «Pagar» suele salir en el banco unos dias despues.
            match = next(
                (
                    item for item in conn.execute(
                        f"""
                        SELECT t.id, t.type, t.category, t.description FROM transactions t
                        JOIN debt_payments p ON p.transaction_id = t.id
                        WHERE t.account=? AND ABS(t.amount - ?) < 0.005
                          AND ABS(julianday(t.date) - julianday(?)) <= {CARD_PAYMENT_DAYS} ORDER BY t.id
                        """,
                        (row["account"], row["amount"], row["date"]),
                    ) if item["id"] not in used
                ),
                None,
            )
        if not match and debt_id is not None and row.get("suggested_category") == DEBT_PAYMENT_CATEGORY:
            # El mismo pago visto desde la cuenta de la que salio; en dolares el banco usa su propio cambio.
            match = next(
                (
                    item for item in conn.execute(
                        f"""
                        SELECT id, type, category, description FROM transactions
                        WHERE type='Transferencia' AND category=? AND (debt_id IS NULL OR debt_id=?)
                          AND ABS(amount - ?) <= ? AND ABS(julianday(date) - julianday(?)) <= {CARD_PAYMENT_DAYS}
                        ORDER BY ABS(amount - ?), id
                        """,
                        (DEBT_PAYMENT_CATEGORY, debt_id, row["amount"],
                         row["amount"] * 0.03 if row.get("usd_amount") else 0.005, row["date"], row["amount"]),
                    ) if item["id"] not in used
                ),
                None,
            )
        if match:
            used.add(match["id"])
            row["duplicate"] = {key: match[key] for key in ("type", "category", "description")}
    return rows


def import_side(row: dict) -> str:
    """"in" si el dinero entra y "out" si sale; una transferencia lo recuerda de como venia en el estado."""
    return money_side(row.get("suggested_type"), row.get("rule_key"))


def transaction_side(row) -> str:
    return money_side(row["type"], row["rule_key"])


def money_side(tx_type: str | None, rule_key: str | None) -> str:
    return {"Ingreso": "in", "Gasto": "out"}.get(tx_type) or str(rule_key or "").split("|")[0]


def mark_repeated_files(rows: list[dict]) -> None:
    """El mismo mes en PDF y en Excel: marca en el segundo archivo lo que ya trae el primero.

    Dentro de un mismo archivo, dos movimientos iguales son dos movimientos."""
    groups: dict[tuple, dict[str, list[dict]]] = {}
    for row in sorted(rows, key=lambda item: item["id"]):
        amount = round(row.get("usd_amount") or row["amount"], 2)
        key = (row["account"], row["date"], amount, bool(row.get("usd_amount")), import_side(row))
        groups.setdefault(key, {}).setdefault(row["source_name"], []).append(row)
    for files in groups.values():
        seen: list[dict] = []
        for found in files.values():
            for first, row in zip(seen, found):
                if not row.get("duplicate"):
                    row["duplicate"] = {
                        "type": first["suggested_type"], "category": first["suggested_category"],
                        "description": first["description"], "file": first["source_name"],
                    }
            if len(found) > len(seen):
                seen = found


# --- Traslados entre cuentas propias ---
OWN_TRANSFER = ("Transferencia", "Transferencia entre cuentas")
UNSURE_CATEGORIES = ("Otros gastos", "Otros ingresos")  # las que se ponen cuando el texto no dice que es
TRANSFER_DAYS = 2  # un ACH puede verse al dia siguiente en la otra cuenta


def free_transaction(conn: sqlite3.Connection, transaction_id: int) -> sqlite3.Row | None:
    """El movimiento, si no pertenece a un ahorro, una tarjeta o a otra seccion."""
    row = conn.execute("SELECT * FROM transactions WHERE id=?", (transaction_id,)).fetchone()
    if row is None or row["debt_id"] is not None or category_locked(row) or linked_payment(conn, transaction_id):
        return None
    return row


def mark_transfers(conn: sqlite3.Connection, rows: list[dict]) -> list[dict]:
    """Sugiere que filas son la mitad de un traslado: el mismo monto sale de una cuenta y entra a otra.

    Solo sugiere; row["transfer"] dice con que cuenta y la persona decide."""
    taken = {row["transfer_match"] for row in rows if row.get("transfer_match")}
    open_rows = [
        row for row in rows
        if row["debt_id"] is None and not row.get("duplicate") and not row.get("usd_amount")
        and row["account"] != CASH_ACCOUNT
        and row["suggested_type"] in ("Ingreso", "Gasto") and row["suggested_category"] in UNSURE_CATEGORIES
    ]
    days = lambda one, other: abs((datetime.fromisoformat(one) - datetime.fromisoformat(other)).days)
    pairs = []
    for index, row in enumerate(open_rows):
        opposite = "Gasto" if row["suggested_type"] == "Ingreso" else "Ingreso"
        for other in open_rows[index + 1:]:
            if (
                other["suggested_type"] == opposite and other["account"] != row["account"]
                and abs(other["amount"] - row["amount"]) < 0.005 and days(row["date"], other["date"]) <= TRANSFER_DAYS
            ):
                pairs.append((days(row["date"], other["date"]), row["id"], 0, other["id"], row, other))
        for item in conn.execute(
            f"""
            SELECT t.*, i.rule_key FROM transactions t LEFT JOIN imports i ON i.id = t.source_import_id
            WHERE t.account NOT IN (?, ?) AND ABS(t.amount - ?) < 0.005 AND t.usd_amount IS NULL
              AND ABS(julianday(t.date) - julianday(?)) <= {TRANSFER_DAYS}
              AND ((t.type=? AND t.category IN (?, ?)) OR (t.type=? AND t.category=?))
            """,
            (row["account"], CASH_ACCOUNT, row["amount"], row["date"], opposite, *UNSURE_CATEGORIES, *OWN_TRANSFER),
        ):
            same_side = item["type"] == OWN_TRANSFER[0] and str(item["rule_key"] or "").startswith(
                "in|" if row["suggested_type"] == "Ingreso" else "out|"
            )
            if item["id"] not in taken and not same_side and free_transaction(conn, item["id"]):
                pairs.append((days(row["date"], item["date"]), row["id"], 1, item["id"], row, item))
    used: set[tuple] = {(1, transaction_id) for transaction_id in taken}
    for _, row_id, kind, other_id, row, other in sorted(pairs, key=lambda pair: pair[:4]):
        if (0, row_id) in used or (kind, other_id) in used:
            continue
        used |= {(0, row_id), (kind, other_id)}
        row["transfer"] = {"account": other["account"], "date": other["date"], "registered": bool(kind), "id": other_id}
        if not kind:
            other["transfer"] = {"account": row["account"], "date": row["date"], "registered": False, "id": row_id}
    return rows


def pending_imports(conn: sqlite3.Connection, scope: str, params: tuple) -> list[dict]:
    """La bandeja, con los posibles duplicados y traslados ya marcados."""
    rows = conn.execute(
        f"SELECT * FROM imports WHERE action NOT IN ('Registrado', 'Ignorar / transferencia'){scope} ORDER BY date, id",
        params,
    ).fetchall()
    pending = mark_duplicates(conn, [rowdict(row) for row in rows])
    mark_repeated_files(pending)
    return mark_transfers(conn, pending)


def import_scope(debt_id) -> tuple[str, tuple]:
    """"none" = solo lo importado desde una cuenta; un numero = solo lo de esa tarjeta."""
    if debt_id == "none":
        return " AND debt_id IS NULL", ()
    if debt_id not in (None, ""):
        if not re.fullmatch(r"\d{1,12}", str(debt_id)):
            raise InputError("Esa tarjeta no existe.")
        return " AND debt_id = ?", (int(debt_id),)
    return "", ()


def rowdict(row: sqlite3.Row) -> dict:
    return dict(row)


def current_month() -> str:
    return datetime.now().strftime("%Y-%m")


def fetch_usd_gtq_rate() -> dict:
    try:
        with urlopen(EXCHANGE_RATE_URL, timeout=8) as response:
            payload = json.loads(response.read().decode("utf-8"))
        rate = float(payload["rates"]["GTQ"])
        return {
            "ok": True,
            "base": "USD",
            "target": "GTQ",
            "rate": rate,
            "updatedAt": payload.get("time_last_update_utc"),
            "provider": payload.get("provider"),
        }
    except Exception as exc:
        return {
            "ok": False,
            "base": "USD",
            "target": "GTQ",
            "rate": None,
            "message": f"No se pudo obtener el tipo de cambio: {exc}",
        }


def serialize_wedding_expense(row: sqlite3.Row) -> dict:
    amount = round(float(row["amount"]), 2)
    # Redondeo a centavos para que sumas como 5965.95 + 1480.24 no dejen 0.0000001 pendiente.
    paid_amount = round(min(float(row["paid_amount"]), amount), 2)
    pending_amount = round(max(amount - paid_amount, 0), 2)
    if paid_amount >= amount and amount > 0:
        status = "Pagado"
    elif paid_amount > 0:
        status = "Abonado"
    else:
        status = "Pendiente"
    return {
        "id": row["id"],
        "date": row["date"],
        "description": row["description"],
        "category": row["category"],
        "vendor": row["vendor"],
        "amount": amount,
        "paid_amount": paid_amount,
        "pending_amount": pending_amount,
        "status": status,
        "attachment_name": row["attachment_name"],
        "attachment_mime": row["attachment_mime"],
        "has_attachment": bool(row["attachment_path"]),
    }


def serialize_wedding_payment(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "date": row["date"],
        "amount": float(row["amount"]),
        "note": row["note"],
        "originAccount": row["origin_account"],
        "attachment_name": row["attachment_name"],
        "attachment_mime": row["attachment_mime"],
        "has_attachment": bool(row["attachment_path"]),
    }


def serialize_house_payment(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "paymentDate": row["payment_date"],
        "description": row["description"],
        "amount": float(row["amount"]),
        "account": row["account"],
        "attachment_name": row["attachment_name"],
        "attachment_mime": row["attachment_mime"],
        "has_attachment": bool(row["attachment_path"]),
        "created_at": row["created_at"],
    }


def build_house_state(month: str) -> dict:
    month = month if re.match(r"^\d{4}-\d{2}$", month or "") else datetime.now().strftime("%Y-%m")
    with db_connection() as conn:
        rows = conn.execute(
            """
            SELECT *
            FROM house_payments
            WHERE substr(payment_date, 1, 7)=?
            ORDER BY payment_date DESC, id DESC
            """,
            (month,),
        ).fetchall()
        due_day_row = conn.execute(
            "SELECT value FROM house_settings WHERE key='due_day'"
        ).fetchone()
    payments = [serialize_house_payment(row) for row in rows]
    total = sum(payment["amount"] for payment in payments)
    return {
        "month": month,
        "total": round(total, 2),
        "count": len(payments),
        "payments": payments,
        "dueDay": int(due_day_row["value"]) if due_day_row else None,
    }


def project_kind(value: object) -> str:
    """Clave del tipo sugerido, o el nombre que la persona escribio. Vacio = otro proyecto."""
    text = " ".join(str(value or "").split())
    if not text:
        return "otro"
    for key, (label, _) in PROJECT_KINDS.items():
        if text == key or text.casefold() == label.casefold():
            return key
    if len(text) > 40:
        raise ValueError("El tipo de proyecto admite hasta 40 caracteres")
    return clean_catalog_name(text)


def list_projects() -> list[dict]:
    with db_connection() as conn:
        rows = conn.execute("SELECT id, name, icon, kind, budget FROM projects ORDER BY id").fetchall()
    return [dict(row) for row in rows]


def build_project_state(project_id: int) -> dict | None:
    """Mismos campos que la boda; los abonos son los movimientos ligados a cada gasto."""
    with db_connection() as conn:
        project = conn.execute("SELECT id, name, icon, kind, budget FROM projects WHERE id=?", (project_id,)).fetchone()
        if not project:
            return None
        rows = conn.execute(
            "SELECT * FROM project_expenses WHERE project_id=? ORDER BY date='', date, id", (project_id,)
        ).fetchall()
        payment_rows = conn.execute(
            """
            SELECT t.* FROM transactions t JOIN project_expenses e ON e.id = t.project_expense_id
            WHERE e.project_id=? ORDER BY t.date DESC, t.id DESC
            """,
            (project_id,),
        ).fetchall()
    payments: dict[int, list[dict]] = {}
    for row in payment_rows:
        payments.setdefault(row["project_expense_id"], []).append(
            {
                "id": row["id"],
                "date": row["date"],
                "amount": round(float(row["amount"]), 2),
                "account": row["account"],
                "description": row["description"],
                "attachment_name": row["attachment_name"],
                "attachment_mime": row["attachment_mime"],
                "has_attachment": bool(row["attachment_path"]),
            }
        )
    expenses = []
    for row in rows:
        amount = round(float(row["amount"]), 2)
        paid = round(sum(payment["amount"] for payment in payments.get(row["id"], [])), 2)
        expenses.append(
            {
                "id": row["id"],
                "date": row["date"],
                "description": row["description"],
                "category": row["category"],
                "vendor": row["vendor"],
                "amount": amount,
                "paid_amount": paid,
                "pending_amount": round(max(amount - paid, 0), 2),
                "status": "Pagado" if paid >= amount else "Abonado" if paid > 0 else "Pendiente",
                "attachment_name": row["attachment_name"],
                "attachment_mime": row["attachment_mime"],
                "has_attachment": bool(row["attachment_path"]),
                "payments": payments.get(row["id"], []),
            }
        )
    budget = round(float(project["budget"]), 2)
    spent = round(sum(expense["amount"] for expense in expenses), 2)
    paid = round(sum(expense["paid_amount"] for expense in expenses), 2)
    categories = list(PROJECT_KINDS.get(project["kind"], PROJECT_KINDS["otro"])[1])
    categories += sorted({expense["category"] for expense in expenses} - set(categories))
    return {
        **dict(project),
        "budget": budget,
        "spent": spent,
        "paid": paid,
        "pending": round(sum(expense["pending_amount"] for expense in expenses), 2),
        "available": round(budget - paid, 2),
        "progress": spent / budget if budget else 0,
        "categories": categories,
        "expenses": expenses,
    }


def build_wedding_state() -> dict:
    with db_connection() as conn:
        budget_row = conn.execute(
            "SELECT value FROM wedding_settings WHERE key='budget'"
        ).fetchone()
        rows = conn.execute(
            """
            SELECT
              e.id,
              e.date,
              e.description,
              e.category,
              e.vendor,
              e.amount,
              e.attachment_name,
              e.attachment_path,
              e.attachment_mime,
              COALESCE(SUM(p.amount), 0) AS paid_amount
            FROM wedding_expenses e
            LEFT JOIN wedding_payments p ON p.expense_id = e.id
            GROUP BY e.id
            ORDER BY e.created_at DESC, e.id DESC
            """
        ).fetchall()
        payment_rows = conn.execute(
            "SELECT * FROM wedding_payments ORDER BY date DESC, id DESC"
        ).fetchall()
    payments_by_expense: dict[int, list[dict]] = {}
    for payment_row in payment_rows:
        payments_by_expense.setdefault(payment_row["expense_id"], []).append(
            serialize_wedding_payment(payment_row)
        )
    expenses = [serialize_wedding_expense(row) for row in rows]
    for expense, row in zip(expenses, rows):
        expense["payments"] = payments_by_expense.get(row["id"], [])
    budget = float(budget_row["value"]) if budget_row else 0
    spent = sum(expense["amount"] for expense in expenses)
    paid = sum(expense["paid_amount"] for expense in expenses)
    pending = sum(expense["pending_amount"] for expense in expenses)
    return {
        "budget": budget,
        "spent": spent,
        "paid": paid,
        "pending": pending,
        # Disponible real = presupuesto menos lo ya pagado; lo que aun se debe ("pending")
        # no se descuenta aqui, se ve aparte.
        "available": round(budget - paid, 2),
        "progress": spent / budget if budget else 0,
        "categories": WEDDING_CATEGORIES,
        "expenses": expenses,
    }


def serialize_job_payment(row: sqlite3.Row, job_name: str = "", currency: str = "GTQ") -> dict:
    return {
        "id": row["id"],
        "jobId": row["job_id"],
        "jobName": job_name,
        "currency": currency,
        "date": row["date"],
        "concept": row["concept"],
        "amount": round(float(row["amount"]), 2),
        "exchangeRate": float(row["exchange_rate"]) if row["exchange_rate"] is not None else None,
        "gtqAmount": round(float(row["gtq_amount"]), 2),
        "account": row["account"],
        "note": row["note"],
        # Ahorro donde se deposito este pago (None si no se deposito en ninguno).
        "ahorroId": row["deposit_ahorro_id"],
        "ahorroName": row["deposit_ahorro_name"],
        "attachment_name": row["attachment_name"],
        "attachment_mime": row["attachment_mime"],
        "has_attachment": bool(row["attachment_path"]),
    }


def job_income_category(concept: str, account: str) -> str:
    # El sueldo usa la misma categoria que ya se asigna a un ingreso segun la cuenta
    # (Sueldo GYT / Sueldo BAC USD); aguinaldo y bono 14 llevan su propio nombre.
    if concept == "Sueldo mensual":
        category = default_category_for_type("Ingreso", account)
        if category == "Otros ingresos" and "Sueldo" in load_catalog()["income"]:
            return "Sueldo"
        return category
    if concept in ("Aguinaldo", "Bono 14"):
        return concept
    return "Otros ingresos"


def build_jobs_state(month: str) -> dict:
    if not re.match(r"^\d{4}-\d{2}$", month or ""):
        month = datetime.now().strftime("%Y-%m")
    year = month[:4]
    months = [f"{year}-{number:02d}" for number in range(1, 13)]
    with db_connection() as conn:
        job_rows = conn.execute("SELECT * FROM jobs ORDER BY name COLLATE NOCASE, id").fetchall()
        # El deposito se lee del movimiento de ahorro real: si alguien lo borra desde Ahorros,
        # el pago deja de mostrarse como depositado en vez de quedar con un dato viejo.
        payment_rows = conn.execute(
            """
            SELECT p.*, t.ahorro_id AS deposit_ahorro_id, a.name AS deposit_ahorro_name
            FROM job_payments p
            LEFT JOIN transactions t ON t.id = p.ahorro_transaction_id AND t.ahorro_id IS NOT NULL
            LEFT JOIN ahorros a ON a.id = t.ahorro_id
            ORDER BY p.date DESC, p.id DESC
            """
        ).fetchall()
        ahorro_rows = conn.execute(
            "SELECT id, name, account FROM ahorros WHERE type='Ahorro' ORDER BY name COLLATE NOCASE, id"
        ).fetchall()
    payments_by_job: dict[int, list[sqlite3.Row]] = {}
    for payment in payment_rows:
        payments_by_job.setdefault(payment["job_id"], []).append(payment)

    jobs = []
    ledger = []
    month_totals = {item: 0.0 for item in months}
    concept_totals = {concept: 0.0 for concept in JOB_CONCEPTS}
    for row in job_rows:
        payments = payments_by_job.get(row["id"], [])
        by_month = {
            item: round(sum(float(p["gtq_amount"]) for p in payments if p["date"][:7] == item), 2)
            for item in months
        }
        by_concept = {
            concept: round(
                sum(
                    float(p["gtq_amount"])
                    for p in payments
                    if p["date"][:4] == year and p["concept"] == concept
                ),
                2,
            )
            for concept in JOB_CONCEPTS
        }
        for item in months:
            month_totals[item] += by_month[item]
        for concept in JOB_CONCEPTS:
            concept_totals[concept] += by_concept[concept]
        month_amount = round(sum(float(p["amount"]) for p in payments if p["date"][:7] == month), 2)
        last = payments[0] if payments else None
        jobs.append(
            {
                "id": row["id"],
                "name": row["name"],
                "currency": row["currency"],
                "note": row["note"],
                "monthAmount": month_amount,
                "monthGtq": by_month[month],
                "receivedThisMonth": month_amount > 0,
                "yearTotal": round(sum(by_month.values()), 2),
                "byMonth": by_month,
                "byConcept": by_concept,
                "paymentsCount": len(payments),
                "lastPayment": (
                    {"date": last["date"], "amount": round(float(last["amount"]), 2), "concept": last["concept"]}
                    if last
                    else None
                ),
                "lastSalary": next(
                    (round(float(p["amount"]), 2) for p in payments if p["concept"] == "Sueldo mensual"), None
                ),
            }
        )
        ledger.extend(serialize_job_payment(p, row["name"], row["currency"]) for p in payments)
    ledger.sort(key=lambda item: (item["date"], item["id"]), reverse=True)
    return {
        "month": month,
        "year": year,
        "months": months,
        "concepts": JOB_CONCEPTS,
        "currencies": JOB_CURRENCIES,
        "accounts": load_catalog()["accounts"],
        "ahorros": [{"id": r["id"], "name": r["name"], "account": r["account"]} for r in ahorro_rows],
        # El ahorro de la cuenta de Banrural es el destino habitual: se ofrece preseleccionado.
        "defaultAhorroId": next((r["id"] for r in ahorro_rows if r["account"] == role_account("savings")), None),
        "jobs": jobs,
        "payments": ledger,
        "count": len(jobs),
        "monthCollected": round(month_totals[month], 2),
        "yearCollected": round(sum(month_totals.values()), 2),
        "bonusYear": round(concept_totals["Aguinaldo"] + concept_totals["Bono 14"], 2),
        "monthTotals": [round(month_totals[item], 2) for item in months],
        "conceptTotals": {concept: round(total, 2) for concept, total in concept_totals.items()},
    }


def card_opening(amounts: dict[str, float], payments: dict[str, float], month: str) -> tuple[float | None, str | None]:
    """Saldo con el que una tarjeta empieza un mes y, si viene de otro, de cual. (None, None) si no se sabe.

    amounts: saldo anotado por mes; payments: abonos por mes. Sin saldo anotado ese mes se arrastra lo
    que falto pagar del ultimo, hasta que se pague o se anote el nuevo."""
    noted = max((key for key in amounts if key <= month), default=None)
    if noted is None:
        return None, None
    if noted == month:
        return amounts[noted], None
    left = round(amounts[noted] - sum(paid for key, paid in payments.items() if noted <= key < month), 2)
    return (left, noted) if left > 0 else (None, None)


def card_ledger(conn: sqlite3.Connection) -> dict[tuple[int, str], tuple[dict, dict]]:
    """(tarjeta, moneda) -> (saldos anotados por mes, abonos por mes)."""
    ledger: dict[tuple[int, str], tuple[dict, dict]] = {}
    for row in conn.execute("SELECT * FROM debt_card_months"):
        for currency, column in (("GTQ", "original_amount"), ("USD", "original_amount_usd")):
            if row[column] is not None:
                ledger.setdefault((row["debt_id"], currency), ({}, {}))[0][row["month"]] = float(row[column])
    for row in conn.execute(
        """
        SELECT debt_id, CASE WHEN currency='USD' THEN 'USD' ELSE 'GTQ' END AS money, substr(date,1,7) AS ym,
               SUM(amount) AS total
        FROM debt_payments GROUP BY debt_id, money, ym
        """
    ):
        ledger.setdefault((row["debt_id"], row["money"]), ({}, {}))[1][row["ym"]] = float(row["total"])
    return ledger


def card_month(ledger: dict, debt_id: int, month: str) -> dict:
    """Saldo inicial y abonos de una tarjeta en un mes, en las dos monedas."""
    gtq, gtq_paid = ledger.get((debt_id, "GTQ"), ({}, {}))
    usd, usd_paid = ledger.get((debt_id, "USD"), ({}, {}))
    original, source = card_opening(gtq, gtq_paid, month)
    original_usd, source_usd = card_opening(usd, usd_paid, month)
    return {
        "original": original, "original_usd": original_usd,
        "paid": gtq_paid.get(month, 0.0), "paid_usd": usd_paid.get(month, 0.0),
        # Mes del que viene el saldo, si no se anoto en este.
        "source": source if original is not None else source_usd,
        # Mes del estado al que pertenece el saldo: de ahi sale su vencimiento.
        "balance_month": None if original is None and original_usd is None
        else (source if original is not None else source_usd) or month,
    }


def serialize_debt(
    row: sqlite3.Row,
    payments_gtq: float = 0.0,
    card: dict | None = None,
) -> dict:
    is_card = row["type"] == "Tarjeta de credito"
    is_other = row["type"] == "Otro pago"
    if is_card:
        # Las tarjetas van por mes: el saldo anotado en el (o el que viene del anterior) menos sus abonos.
        original, original_usd = card["original"], card["original_usd"]
        payments_gtq = card["paid"]
    else:
        original = float(row["original_amount"]) if row["original_amount"] is not None else None
        original_usd = None
    balance = max(float(original or 0) - float(payments_gtq or 0), 0)
    limit = float(row["credit_limit"]) if row["credit_limit"] is not None else None
    limit_usd = float(row["credit_limit_usd"]) if row["credit_limit_usd"] is not None else None
    balance_usd = max(float(original_usd or 0) - card["paid_usd"], 0) if is_card else None
    available = max(limit - balance, 0) if is_card and limit else None
    utilization = min(balance / limit, 1) if is_card and limit else None
    available_usd = max(limit_usd - (balance_usd or 0), 0) if is_card and limit_usd else None
    utilization_usd = min((balance_usd or 0) / limit_usd, 1) if is_card and limit_usd else None
    paid = max(original - balance, 0) if not is_card and original else None
    progress = min(paid / original, 1) if not is_card and original else None
    return {
        "id": row["id"],
        "type": row["type"],
        "name": row["name"],
        "bank": row["bank"],
        "current_balance": balance,
        "credit_limit": limit,
        "credit_limit_usd": limit_usd,
        "original_amount": original,
        "original_amount_usd": original_usd,
        "interest_rate": float(row["interest_rate"]) if row["interest_rate"] is not None else None,
        "statement_day": row["statement_day"],
        "due_day": row["due_day"],
        "min_payment": float(row["min_payment"]) if row["min_payment"] is not None else None,
        "monthly_payment": float(row["monthly_payment"]) if row["monthly_payment"] is not None else None,
        "balance_usd": balance_usd,
        "start_date": row["start_date"],
        "end_date": row["end_date"],
        "available": available,
        "utilization": utilization,
        "available_usd": available_usd,
        "utilization_usd": utilization_usd,
        "paid": paid,
        "progress": progress,
        "is_other": is_other,
        "carried_from": card["source"] if is_card else None,
        "balance_month": card["balance_month"] if is_card else None,
        "month_paid": card["paid"] if is_card else None,
        "month_paid_usd": card["paid_usd"] if is_card else None,
        "created_at": row["created_at"],
    }


def debt_owed(
    conn: sqlite3.Connection, debt: sqlite3.Row, currency: str, month: str, without_payment: int | None = None
) -> float | None:
    """Lo que falta pagar, sin contar un abono si se indica. None si no hay un saldo registrado ese mes.

    Un saldo que viene de otro mes no limita el abono: el estado nuevo suele traer mas compras."""
    if debt["type"] == "Tarjeta de credito":
        # Una tarjeta es un ciclo mensual: cuenta el saldo y los pagos del mes del abono.
        card_month = conn.execute(
            "SELECT * FROM debt_card_months WHERE debt_id=? AND month=?", (debt["id"], month)
        ).fetchone()
        original = card_month["original_amount_usd" if currency == "USD" else "original_amount"] if card_month else None
        condition, params = "AND substr(date,1,7)=?", (month,)
    else:
        original, condition, params = debt["original_amount"], "", ()
    if not original:
        return None
    paid = conn.execute(
        f"""
        SELECT COALESCE(SUM(amount), 0) FROM debt_payments
        WHERE debt_id=? AND (currency = 'USD') = ? AND id IS NOT ? {condition}
        """,
        (debt["id"], int(currency == "USD"), without_payment, *params),
    ).fetchone()[0]
    return round(max(float(original) - float(paid), 0), 2)


def serialize_debt_payment(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "date": row["date"],
        "amount": float(row["amount"]),
        "note": row["note"],
        "origin_account": row["origin_account"],
        "currency": row["currency"],
        "exchangeRate": float(row["exchange_rate"]) if row["exchange_rate"] is not None else None,
        "attachment_name": row["attachment_name"],
        "attachment_mime": row["attachment_mime"],
        "has_attachment": bool(row["attachment_path"]),
    }


def build_debts_state(month: str) -> dict:
    with db_connection() as conn:
        rows = conn.execute("SELECT * FROM debts ORDER BY created_at DESC, id DESC").fetchall()
        payment_rows = conn.execute(
            "SELECT * FROM debt_payments ORDER BY date DESC, id DESC"
        ).fetchall()
        # Prestamos/otros pagos: deuda continua, pagos de siempre (sin filtrar por mes).
        payments_gtq_global_rows = conn.execute(
            """
            SELECT debt_id, SUM(amount) AS total
            FROM debt_payments
            WHERE currency != 'USD'
            GROUP BY debt_id
            """
        ).fetchall()
        ledger = card_ledger(conn)
    payments_by_debt: dict[int, list[dict]] = {}
    for payment_row in payment_rows:
        payments_by_debt.setdefault(payment_row["debt_id"], []).append(
            serialize_debt_payment(payment_row)
        )
    payments_gtq_global_by_debt = {row["debt_id"]: float(row["total"] or 0) for row in payments_gtq_global_rows}
    debts = []
    for row in rows:
        card = card_month(ledger, row["id"], month) if row["type"] == "Tarjeta de credito" else None
        debts.append(serialize_debt(row, payments_gtq_global_by_debt.get(row["id"], 0), card))
    for debt in debts:
        debt["payments"] = payments_by_debt.get(debt["id"], [])
    total_debt = sum(debt["current_balance"] for debt in debts)
    total_available = sum(debt["available"] or 0 for debt in debts if debt["type"] == "Tarjeta de credito")
    min_payment_total = sum(debt["min_payment"] or 0 for debt in debts if debt["type"] == "Tarjeta de credito")
    return {
        "types": DEBT_TYPES,
        "banks": user_banks(),
        "accounts": load_catalog()["accounts"],
        "debts": debts,
        "totalDebt": total_debt,
        "totalAvailable": total_available,
        "minPaymentTotal": min_payment_total,
        "count": len(debts),
    }


def serialize_ahorro(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "type": row["type"],
        "name": row["name"],
        "bank": row["bank"],
        "account": row["account"],
        "initial_balance": float(row["initial_balance"]),
        "monthly_target": float(row["monthly_target"]),
        "current_balance": float(row["initial_balance"]) + float(row["net_movement"]),
        "created_at": row["created_at"],
    }


def ahorro_balances(conn: sqlite3.Connection) -> dict[int, tuple[str, float]]:
    """{id: (nombre, saldo)} de cada ahorro; debe coincidir con net_movement de build_ahorros_state."""
    rows = conn.execute(
        """
        SELECT a.id, a.name, a.initial_balance + COALESCE(SUM(
          CASE
            WHEN a.type='Fondo' AND t.type='Transferencia' THEN t.amount
            WHEN a.type='Ahorro' AND t.type IN ('Ahorro', 'Venta USD') THEN t.amount
            WHEN a.type='Ahorro' AND t.type='Gasto' THEN -t.amount
            ELSE 0
          END
        ), 0) AS balance
        FROM ahorros a LEFT JOIN transactions t ON t.ahorro_id = a.id
        GROUP BY a.id
        """
    ).fetchall()
    return {row["id"]: (row["name"], round(float(row["balance"]), 2)) for row in rows}


def ahorro_balance(conn: sqlite3.Connection, ahorro_id: int) -> float:
    return ahorro_balances(conn).get(ahorro_id, ("", 0.0))[1]


def check_savings(conn: sqlite3.Connection) -> None:
    """Ningun cambio puede dejar un ahorro en negativo, venga de la seccion que venga.

    db_connection() la llama antes de guardar. Un ahorro que ya estaba en negativo si se puede corregir."""
    negative = {key: value for key, value in ahorro_balances(conn).items() if value[1] < 0}
    if not negative:
        return
    saved = connect()  # otra conexion: aun ve los saldos de antes del cambio
    try:
        before = ahorro_balances(saved)
    finally:
        saved.close()
    for ahorro_id, (name, balance) in negative.items():
        previous = before.get(ahorro_id, (name, 0.0))[1]
        if ahorro_id in before and balance < previous:
            raise InputError(f"No se hizo el cambio: el ahorro «{name}» quedaría en negativo. Saldo actual", limit=previous)


def savings_net(rows, funds: set[int]) -> float:
    """Ahorro neto: lo que entro a los ahorros y fondos menos los retiros (la misma regla que su saldo)."""
    total = 0.0
    for row in rows:
        if row["ahorro_id"] is None:
            continue
        if row["ahorro_id"] in funds:
            total += row["amount"] if row["type"] == "Transferencia" else 0
        elif row["type"] in ("Ahorro", "Venta USD"):
            total += row["amount"]
        elif row["type"] == "Gasto":
            total -= row["amount"]
    return round(total, 2)


def fund_ids(conn: sqlite3.Connection) -> set[int]:
    return {row["id"] for row in conn.execute("SELECT id FROM ahorros WHERE type='Fondo'")}


def paying_savings(conn: sqlite3.Connection, account: str, amount: float) -> int | None:
    """Ahorro del que sale un pago de casa, boda o proyecto hecho desde una cuenta; None = gasto del mes.

    Es el primero de la cuenta que alcanza. Si ninguno alcanza, el pago sale del resto del dinero de la
    cuenta cuando ahi tambien entran ingresos o el ahorro esta vacio; en una cuenta que solo guarda el
    ahorro se devuelve el mayor, y check_savings lo rechaza."""
    balances = ahorro_balances(conn)
    savings = [
        (row["id"], balances[row["id"]][1])
        for row in conn.execute("SELECT id FROM ahorros WHERE type='Ahorro' AND account=? ORDER BY id", (account,))
    ]
    if not savings:
        return None
    enough = next((key for key, balance in savings if balance >= round(amount, 2)), None)
    if enough is not None:
        return enough
    largest, balance = max(savings, key=lambda item: item[1])
    shared = conn.execute(
        "SELECT 1 FROM transactions WHERE account=? AND type='Ingreso' AND ahorro_id IS NULL LIMIT 1", (account,)
    ).fetchone()
    return None if shared or balance <= 0 else largest


def build_ahorros_state() -> dict:
    with db_connection() as conn:
        rows = conn.execute(
            """
            SELECT a.*, COALESCE(SUM(
              CASE
                WHEN a.type='Fondo' AND t.type='Transferencia' THEN t.amount
                WHEN a.type='Ahorro' AND t.type='Ahorro' THEN t.amount
                WHEN a.type='Ahorro' AND t.type='Venta USD' THEN t.amount
                WHEN a.type='Ahorro' AND t.type='Gasto' THEN -t.amount
                ELSE 0
              END
            ), 0) AS net_movement
            FROM ahorros a
            LEFT JOIN transactions t ON t.ahorro_id = a.id
            GROUP BY a.id
            ORDER BY a.created_at DESC, a.id DESC
            """
        ).fetchall()
        tx_rows = conn.execute(
            "SELECT * FROM transactions WHERE ahorro_id IS NOT NULL ORDER BY date DESC, id DESC"
        ).fetchall()
    movements_by_ahorro: dict[int, list[dict]] = {}
    for tx in tx_rows:
        movements_by_ahorro.setdefault(tx["ahorro_id"], []).append(rowdict(tx))
    ahorros = [serialize_ahorro(row) for row in rows]
    for ahorro in ahorros:
        ahorro["movements"] = movements_by_ahorro.get(ahorro["id"], [])
    return {
        "types": AHORRO_TYPES,
        "banks": user_banks(),
        "accounts": load_catalog()["accounts"],
        "ahorros": ahorros,
        "totalBalance": sum(ahorro["current_balance"] for ahorro in ahorros),
        "count": len(ahorros),
    }


def build_papelera_state() -> dict:
    with db_connection() as conn:
        tx_rows = conn.execute(
            "SELECT * FROM transactions_trash ORDER BY deleted_at DESC, trash_id DESC"
        ).fetchall()
        debt_rows = conn.execute(
            "SELECT * FROM debts_trash ORDER BY deleted_at DESC, trash_id DESC"
        ).fetchall()
        ahorro_rows = conn.execute(
            "SELECT * FROM ahorros_trash ORDER BY deleted_at DESC, trash_id DESC"
        ).fetchall()

    debt_name_by_trash_id = {row["trash_id"]: row["name"] for row in debt_rows}
    ahorro_name_by_trash_id = {row["trash_id"]: row["name"] for row in ahorro_rows}

    transactions = []
    for row in tx_rows:
        item = rowdict(row)
        item.pop("linked_payment", None)
        item["cascadeLabel"] = None
        if row["source_debt_trash_id"] in debt_name_by_trash_id:
            item["cascadeLabel"] = f'Eliminado junto con la deuda "{debt_name_by_trash_id[row["source_debt_trash_id"]]}"'
        elif row["source_ahorro_trash_id"] in ahorro_name_by_trash_id:
            item["cascadeLabel"] = f'Eliminado junto con el ahorro "{ahorro_name_by_trash_id[row["source_ahorro_trash_id"]]}"'
        transactions.append(item)

    debts = [rowdict(row) for row in debt_rows]
    for item in debts:
        item.pop("extras", None)
    ahorros = [rowdict(row) for row in ahorro_rows]

    return {
        "transactions": transactions,
        "debts": debts,
        "ahorros": ahorros,
        "counts": {
            "transactions": len(transactions),
            "debts": len(debts),
            "ahorros": len(ahorros),
            "total": len(transactions) + len(debts) + len(ahorros),
        },
    }


def build_due_soon_state(days: int = 15, today: datetime | None = None) -> dict:
    """Próximos pagos de todos los módulos.

    Incluye lo vencido (siempre) y lo que vence dentro de `days` días. Lo que ya está pagado
    en su mes (tarjeta saldada, cuota abonada, casa pagada, gasto recurrente marcado) no aparece.
    """
    days = max(1, min(int(days), 90))
    today = (today or datetime.now()).replace(hour=0, minute=0, second=0, microsecond=0)
    items: list[dict] = []

    def add(source, source_label, item_id, title, subtitle, amount, amount_note, due, view, usd_balance=None):
        days_left = (due - today).days
        if days_left > days:
            return
        due_date = due.strftime("%Y-%m-%d")
        items.append(
            {
                "source": source,
                "sourceLabel": source_label,
                "id": item_id,
                "title": title,
                "subtitle": subtitle,
                "amount": round(float(amount), 2) if amount is not None else None,
                "amountNote": amount_note,
                "usdBalance": round(usd_balance, 2) if usd_balance else None,
                "view": view,
                "due_date": due_date,
                "days": days_left,
                "overdue": days_left < 0,
                "label": due_label(days_left, due_date),
            }
        )

    def parse_day(value):
        try:
            return datetime.strptime(str(value)[:10], "%Y-%m-%d")
        except (TypeError, ValueError):
            return None

    with db_connection() as conn:
        debt_rows = conn.execute("SELECT * FROM debts").fetchall()
        payment_rows = conn.execute(
            """
            SELECT debt_id, substr(date,1,7) AS ym, SUM(amount) AS total
            FROM debt_payments
            WHERE currency != 'USD'
            GROUP BY debt_id, ym
            """
        ).fetchall()
        ledger = card_ledger(conn)
        house_due_row = conn.execute("SELECT value FROM house_settings WHERE key='due_day'").fetchone()
        house_paid_months = {
            row["ym"]
            for row in conn.execute(
                "SELECT DISTINCT substr(payment_date,1,7) AS ym FROM house_payments"
            ).fetchall()
        }
        recurring_rows = conn.execute(
            """
            SELECT r.*,
                   (SELECT group_concat(p.month) FROM recurring_payments p
                     WHERE p.recurring_expense_id = r.id) AS paid_months
            FROM recurring_expenses r
            WHERE r.active = 1 AND r.next_due_date IS NOT NULL
            """
        ).fetchall()

    paid_gtq: dict[tuple, float] = {}
    paid_total_gtq: dict[int, float] = {}
    for row in payment_rows:
        key = (row["debt_id"], row["ym"])
        paid_gtq[key] = float(row["total"] or 0)
        paid_total_gtq[row["debt_id"]] = paid_total_gtq.get(row["debt_id"], 0) + paid_gtq[key]

    for row in debt_rows:
        debt_id = row["id"]
        is_card = row["type"] == "Tarjeta de credito"
        title = row["name"]
        subtitle = f'{row["type"]} · {row["bank"]}' if row["bank"] else row["type"]
        end_day = parse_day(row["end_date"])
        start_day = parse_day(row["start_date"])

        if is_card:
            if not row["due_day"]:
                continue
            this_month = today.strftime("%Y-%m")
            for due in due_dates_for_day(row["due_day"], today):
                ym = due.strftime("%Y-%m")
                card = card_month(ledger, debt_id, ym)
                if card["source"] and ym != this_month:
                    # El saldo pendiente ya sale en el mes en curso; del siguiente aun no se sabe.
                    card = {**card, "source": None, "original": None, "original_usd": None}
                usd_left = max(float(card["original_usd"] or 0) - card["paid_usd"], 0)
                usd_left = usd_left if usd_left > 0.005 else None
                known = card["original"] is not None or bool(card["source"])
                if known:
                    balance = max(float(card["original"] or 0) - card["paid"], 0)
                    if balance <= 0.005 and not usd_left:
                        continue  # tarjeta saldada ese mes
                    amount, note = balance if balance > 0.005 else None, "saldo del mes"
                    if card["source"]:
                        # Vencio en el mes de donde viene el saldo.
                        due = due_date_in(row["due_day"], *map(int, card["source"].split("-")))
                        note = "saldo pendiente"
                else:
                    minimum = float(row["min_payment"]) if row["min_payment"] else None
                    if minimum and card["paid"] >= minimum:
                        continue
                    amount, note = minimum, ("pago mínimo" if minimum else None)
                if due < today and not known:
                    continue  # sin saldo registrado no se puede afirmar que esté vencida
                add(
                    "debt", "Tarjeta", debt_id, title, subtitle, amount, note, due, "movementsView",
                    usd_balance=usd_left,
                )
            continue

        original = float(row["original_amount"]) if row["original_amount"] is not None else None
        balance = max(original - paid_total_gtq.get(debt_id, 0), 0) if original is not None else None
        if original and balance is not None and balance <= 0.005:
            continue  # préstamo ya liquidado
        label = "Préstamo" if row["type"] == "Prestamo" else "Otro pago"
        monthly = float(row["monthly_payment"]) if row["monthly_payment"] else None
        if row["due_day"]:
            covered = {
                ym for (paid_id, ym), total in paid_gtq.items()
                if paid_id == debt_id and total >= (monthly or 0) - 0.005
            }
            missed = missed_due_dates(row["due_day"], covered, today)
            for due in missed + due_dates_for_day(row["due_day"], today):
                if (start_day and due < start_day) or (end_day and due > end_day):
                    continue
                paid = paid_gtq.get((debt_id, due.strftime("%Y-%m")), 0)
                if monthly:
                    if paid >= monthly - 0.005:
                        continue
                    amount = min(monthly, balance) if balance is not None else monthly
                    note = "cuota mensual"
                else:
                    if paid > 0:
                        continue
                    amount = balance
                    note = "saldo" if balance is not None else None
                add("debt", label, debt_id, title, subtitle, amount, note, due, "movementsView")
        elif end_day:
            add("debt", label, debt_id, title, subtitle, balance, "saldo" if balance is not None else None, end_day, "movementsView")

    if house_due_row:
        house_day = int(house_due_row["value"])
        for due in missed_due_dates(house_day, house_paid_months, today) + due_dates_for_day(house_day, today):
            if due.strftime("%Y-%m") in house_paid_months:
                continue
            add("house", "Casa", None, "Pago de la casa", "Gastos de la casa", None, None, due, "houseView")

    for row in recurring_rows:
        first = parse_day(row["next_due_date"])
        if not first:
            continue
        paid_months = set((row["paid_months"] or "").split(","))
        # La fecha guardada es el primer vencimiento: antes de ella no se debe nada.
        if row["frequency"] == "Mensual":
            candidates = [due for due in due_dates_for_day(first.day, today) if due >= first]
        else:
            years = sorted({max(first.year, today.year + offset) for offset in (-1, 0, 1)})
            yearly = [due_date_in(first.day, year, first.month) for year in years]
            # Solo el ultimo que ya vencio y el siguiente.
            candidates = [due for due in yearly if due < today][-1:] + [due for due in yearly if due >= today][:1]
        for due in candidates:
            if due.strftime("%Y-%m") in paid_months:
                continue
            add(
                "recurring", "Recurrente", row["id"], row["name"],
                f'{row["frequency"]} · {row["category"]}', row["amount"], None, due, None,
            )

    for expense in build_wedding_state()["expenses"]:
        if expense["status"] == "Pagado":
            continue
        due = parse_day(expense["date"])
        if not due:
            continue
        add(
            "wedding", "Boda", expense["id"], expense["description"], expense["category"],
            expense["pending_amount"], "pendiente", due, "weddingView",
        )

    for project in list_projects():
        for expense in build_project_state(project["id"])["expenses"]:
            due = parse_day(expense["date"]) if expense["date"] else None
            if expense["status"] == "Pagado" or not due:
                continue
            add(
                "project", project["name"], expense["id"], expense["description"], expense["category"],
                expense["pending_amount"], "pendiente", due, f'project-{project["id"]}',
            )

    items.sort(key=lambda item: (item["days"], item["title"].lower()))
    return {"today": today.strftime("%Y-%m-%d"), "windowDays": days, "items": items}


def build_recurring_state(month: str) -> dict:
    month = month if re.match(r"^\d{4}-\d{2}$", month or "") else datetime.now().strftime("%Y-%m")
    with db_connection() as conn:
        rows = conn.execute(
            """
            SELECT r.*,
                   CASE WHEN p.id IS NULL THEN 0 ELSE 1 END AS paid
            FROM recurring_expenses r
            LEFT JOIN recurring_payments p
              ON p.recurring_expense_id = r.id AND p.month = ?
            ORDER BY r.active DESC, r.category, r.name
            """,
            (month,),
        ).fetchall()

    items = []
    monthly_equivalent = 0.0
    annual_provision = 0.0
    due_this_month = 0.0
    paid_this_month = 0.0
    for row in rows:
        item = rowdict(row)
        amount = float(item["amount"])
        equivalent = amount if item["frequency"] == "Mensual" else amount / 12
        first_month = (item.get("next_due_date") or "")[:7]
        is_due = first_month <= month and (
            item["frequency"] == "Mensual" or (bool(first_month) and first_month[5:] == month[5:])
        )
        item["monthly_equivalent"] = round(equivalent, 2)
        item["is_due"] = bool(is_due and item["active"])
        item["paid"] = bool(item["paid"])
        items.append(item)
        if not item["active"]:
            continue
        monthly_equivalent += equivalent
        if item["frequency"] == "Anual":
            annual_provision += equivalent
        if is_due:
            due_this_month += amount
            if item["paid"]:
                paid_this_month += amount

    return {
        "month": month,
        "items": items,
        "categories": RECURRING_CATEGORIES,
        "accounts": RECURRING_PAYMENT_METHODS,
        "summary": {
            "monthlyEquivalent": round(monthly_equivalent, 2),
            "annualProvision": round(annual_provision, 2),
            "dueThisMonth": round(due_this_month, 2),
            "paidThisMonth": round(paid_this_month, 2),
            "pendingThisMonth": round(max(0, due_this_month - paid_this_month), 2),
        },
    }


def safe_filename(value: str) -> str:
    name = Path(value).name.strip() or "archivo"
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name)[:120]


ATTACHMENT_EXTENSIONS = {
    ".pdf", ".png", ".jpg", ".jpeg", ".jfif", ".webp",
    ".gif", ".bmp", ".tif", ".tiff", ".heic", ".heif",
}
MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024
# Topes del cuerpo de la solicitud para no cargar bloques enormes en memoria.
MAX_JSON_BYTES = 1 * 1024 * 1024
MAX_UPLOAD_BYTES = MAX_ATTACHMENT_BYTES + 5 * 1024 * 1024  # margen para overhead multipart


def check_attachment(file: dict | None) -> dict | None:
    """Rechaza el comprobante antes de guardar el movimiento al que acompaña. Sin archivo devuelve None."""
    if not file or not file.get("filename"):
        return None
    if Path(safe_filename(file["filename"])).suffix.lower() not in ATTACHMENT_EXTENSIONS:
        raise InputError("Solo se permiten archivos PDF o imágenes. No se guardó nada.")
    if len(file.get("data", b"")) > MAX_ATTACHMENT_BYTES:
        raise InputError("El archivo supera el límite de 15 MB. No se guardó nada.")
    return file


def save_attachment(base_dir: Path, prefix: str, file: dict) -> tuple[str, Path, str]:
    original_name = safe_filename(file.get("filename", "archivo"))
    suffix = Path(original_name).suffix.lower()
    if suffix not in ATTACHMENT_EXTENSIONS:
        raise ValueError("Solo se permiten archivos PDF o imágenes.")
    data = file.get("data", b"")
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise ValueError("El archivo supera el límite de 15 MB.")
    mime = mimetypes.guess_type(original_name)[0] or "application/octet-stream"
    if suffix == ".pdf":
        mime = "application/pdf"
    elif not mime.startswith("image/"):
        mime = "image/jpeg"
    file_path = base_dir / f"{prefix}{original_name}"
    written = _written_files.get()
    if written is not None:  # si el cambio no se guarda, db_connection() lo deshace
        written.append((file_path, file_path.read_bytes() if file_path.is_file() else None))
    file_path.write_bytes(data)
    return original_name, file_path, mime


def stored_path(file_path: Path) -> str:
    """Ruta relativa a DATA para guardar en la base, siempre con "/" (funciona igual en Windows y Linux)."""
    return file_path.relative_to(data_dir()).as_posix()


def attachment_file(relative_path: str) -> Path:
    """Archivo real de una ruta guardada; acepta las rutas con "\\" que se guardaron en Windows."""
    base = data_dir()
    candidate = base / relative_path.replace("\\", "/")
    try:
        inside = candidate.resolve().relative_to(base.resolve())
    except ValueError:
        return base / "_ruta_no_permitida"
    # La cuenta del dueño contiene las carpetas de las demas: tampoco puede entrar en ellas.
    if account_id() is None and inside.parts and inside.parts[0].lower() == "users":
        return base / "_ruta_no_permitida"
    return candidate


def delete_attachment(base_dir: Path, relative_path: str | None) -> None:
    if not relative_path:
        return
    file_path = attachment_file(relative_path).resolve()
    try:
        file_path.relative_to(base_dir.resolve())
    except ValueError:
        return
    file_path.unlink(missing_ok=True)


def save_wedding_attachment(expense_id: int, file: dict) -> tuple[str, Path, str]:
    return save_attachment(user_path(WEDDING_FILES), f"{expense_id}_", file)


def save_wedding_payment_attachment(payment_id: int, file: dict) -> tuple[str, Path, str]:
    return save_attachment(user_path(WEDDING_FILES), f"payment_{payment_id}_", file)


def save_project_attachment(expense_id: int, file: dict) -> tuple[str, Path, str]:
    return save_attachment(user_path(PROJECT_FILES), f"{expense_id}_", file)


def save_house_attachment(payment_id: int, file: dict) -> tuple[str, Path, str]:
    return save_attachment(user_path(HOUSE_FILES), f"{payment_id}_", file)


def save_transaction_attachment(transaction_id: int, file: dict) -> tuple[str, Path, str]:
    return save_attachment(user_path(TRANSACTION_FILES), f"{transaction_id}_", file)


def save_debt_payment_attachment(payment_id: int, file: dict) -> tuple[str, Path, str]:
    return save_attachment(user_path(DEBT_FILES), f"payment_{payment_id}_", file)


def save_job_payment_attachment(payment_id: int, file: dict) -> tuple[str, Path, str]:
    return save_attachment(user_path(JOB_FILES), f"payment_{payment_id}_", file)


def delete_job_attachment(relative_path: str | None) -> None:
    delete_attachment(user_path(JOB_FILES), relative_path)


def delete_wedding_attachment(relative_path: str | None) -> None:
    delete_attachment(user_path(WEDDING_FILES), relative_path)


def delete_house_attachment(relative_path: str | None) -> None:
    delete_attachment(user_path(HOUSE_FILES), relative_path)


def delete_transaction_attachment(relative_path: str | None) -> None:
    delete_attachment(user_path(TRANSACTION_FILES), relative_path)


def delete_debt_attachment(relative_path: str | None) -> None:
    delete_attachment(user_path(DEBT_FILES), relative_path)


# ---------------------------------------------------------------------------
# Perfil del usuario, marca (logo y color) y credenciales de acceso
# ---------------------------------------------------------------------------
PASSWORD_ITERATIONS = 240_000
DEFAULT_BRAND_COLOR = "#1d5bbf"
BRAND_COLORS = [
    {"name": "Azul bancario", "hex": "#1d5bbf"},
    {"name": "Violeta", "hex": "#4f46e5"},
    {"name": "Verde", "hex": "#15803d"},
    {"name": "Petróleo", "hex": "#0f766e"},
    {"name": "Vino", "hex": "#9f1239"},
    {"name": "Naranja", "hex": "#c2410c"},
    {"name": "Rosa", "hex": "#be185d"},
    {"name": "Grafito", "hex": "#374151"},
]
BRAND_COLOR_KEY = "brand_color"
BRAND_LOGO_KEY = "brand_logo"
IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
MAX_PHOTO_BYTES = 3 * 1024 * 1024
MAX_LOGO_BYTES = 2 * 1024 * 1024
USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,40}$")
# nombre@dominio.ext: sin espacios, sin puntos al inicio, al final o seguidos, y con extension de letras.
EMAIL_RE = re.compile(
    r"^(?=[^@]{1,64}@)[A-Za-z0-9_%+'-]+(?:\.[A-Za-z0-9_%+'-]+)*"
    r"@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}$"
)
PHONE_RE = re.compile(r"^\+?[\d\s()-]{8,20}$")
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
NAME_PARTICLES = {"de", "del", "la", "las", "los", "y", "san", "santa"}


def hash_password(password: str) -> str:
    """Hash con sal para la contraseña que se cambia desde la app (PBKDF2-SHA256)."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), PASSWORD_ITERATIONS
    ).hex()
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt}${digest}"


def verify_password_hash(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt, expected = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt), int(iterations)
        ).hex()
        return hmac.compare_digest(digest, expected)
    except Exception:
        return False


def load_profile() -> dict:
    """Fila unica del perfil; si aun no existe devuelve valores vacios."""
    empty = {
        "first_name": "", "last_name": "", "phone": None, "dpi": None, "email": None,
        "username": None, "password_hash": None, "session_version": 1, "photo": None,
    }
    try:
        with db_connection() as conn:
            row = conn.execute("SELECT * FROM profile WHERE id=1").fetchone()
    except sqlite3.Error:
        return empty
    return {**empty, **dict(row)} if row else empty


def profile_username(profile: dict) -> str:
    """Usuario de acceso: el que se guardo en el perfil o, mientras no se cambie, el de la configuracion."""
    return (profile.get("username") or AUTH_USER).strip()


def check_password(password: str, profile: dict) -> bool:
    """Con contraseña guardada en el perfil manda esa; si no, la de la configuracion (variables de entorno)."""
    stored = profile.get("password_hash")
    if stored:
        return verify_password_hash(password, stored)
    # La contraseña de las variables de entorno solo abre la cuenta del dueño.
    return account_id() is None and password_matches(password)


def short_name(first: str, last: str) -> str:
    """Primer nombre + primer apellido ('de León' cuenta como uno): 'Mildred Alejandra' + 'de León Ochoa' -> 'Mildred de León'."""
    first_word = (first or "").split()[:1]
    surname: list[str] = []
    for part in (last or "").split():
        surname.append(part)
        if part.lower() not in NAME_PARTICLES:
            break
    return " ".join(first_word + surname)


def profile_initials(profile: dict) -> str:
    letters = "".join(part.strip()[:1] for part in (profile.get("first_name"), profile.get("last_name")) if part)
    return (letters or profile_username(profile)[:2]).upper()[:2]


def validate_profile_data(body: dict) -> tuple[dict, dict]:
    errors: dict[str, str] = {}
    first = str(body.get("firstName", "")).strip()
    last = str(body.get("lastName", "")).strip()
    phone = str(body.get("phone", "")).strip()
    if not 2 <= len(first) <= 80:
        errors["firstName"] = "Escribe tu nombre"
    if not 2 <= len(last) <= 80:
        errors["lastName"] = "Escribe tu apellido"
    if phone and not PHONE_RE.match(phone):
        errors["phone"] = "Teléfono no válido (ej. 5555 1234 o +502 5555 1234)"
    clean = {"first_name": first, "last_name": last, "phone": phone or None}
    return clean, errors


def image_matches_type(data: bytes, suffix: str) -> bool:
    """Comprueba la firma real del archivo: la extension sola se puede falsificar."""
    if suffix == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if suffix in {".jpg", ".jpeg"}:
        return data.startswith(b"\xff\xd8\xff")
    if suffix == ".webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def save_profile_image(prefix: str, file: dict | None, max_bytes: int, label: str) -> str:
    """Guarda una imagen de perfil/logo y devuelve su ruta relativa a DATA. Lanza ValueError si no sirve."""
    if not file or not file.get("data"):
        raise ValueError("Elige una imagen")
    suffix = Path(safe_filename(file.get("filename", ""))).suffix.lower()
    if suffix not in IMAGE_TYPES:
        raise ValueError(f"{label} debe ser JPG, PNG o WebP")
    data = file["data"]
    if len(data) > max_bytes:
        raise ValueError(f"{label} pesa más de {max_bytes // (1024 * 1024)} MB")
    if not image_matches_type(data, suffix):
        raise ValueError("El archivo no es una imagen válida")
    user_path(PROFILE_FILES).mkdir(parents=True, exist_ok=True)
    name = f"{prefix}_{secrets.token_hex(8)}{suffix}"
    (user_path(PROFILE_FILES) / name).write_bytes(data)
    return f"{PROFILE_FILES.name}/{name}"


# --- Color de la marca -------------------------------------------------------
def _rgb(hex_color: str) -> list[int]:
    return [int(hex_color[i:i + 2], 16) for i in (1, 3, 5)]


def _hex(rgb: list[float]) -> str:
    return "#" + "".join(f"{max(0, min(255, round(v))):02x}" for v in rgb)


def _luminance(hex_color: str) -> float:
    channels = []
    for value in _rgb(hex_color):
        c = value / 255
        channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _mix(hex_color: str, target: int, amount: float) -> str:
    return _hex([v + (target - v) * amount for v in _rgb(hex_color)])


def text_on(hex_color: str) -> str:
    """Texto que se lee mejor encima del color: blanco o casi negro."""
    return "#ffffff" if _contrast(hex_color, "#ffffff") >= _contrast(hex_color, "#111318") else "#111318"


def accent_for_dark(hex_color: str) -> str:
    """Se aclara hasta destacar sobre los paneles del modo oscuro."""
    for step in range(21):
        candidate = _mix(hex_color, 255, step * 0.05)
        if _contrast(candidate, "#19263c") >= 4:
            return candidate
    return "#ffffff"


def accent_for_light(hex_color: str) -> str:
    """Se oscurece lo justo para que se vea sobre fondo blanco."""
    for step in range(21):
        candidate = _mix(hex_color, 0, step * 0.05)
        if _contrast(candidate, "#ffffff") >= 3:
            return candidate
    return "#000000"


def _accent_vars(color: str, soft_alpha: float, active_text: str) -> str:
    r, g, b = _rgb(color)
    return (
        f"--violet:{color};--violet-soft:rgba({r},{g},{b},{soft_alpha});"
        f"--accent-1:{_mix(color, 255, 0.18)};--accent-2:{color};--accent-3:{_mix(color, 0, 0.15)};"
        f"--accent-4:{_mix(color, 0, 0.45)};--accent-ring:{_mix(color, 255, 0.35)};"
        f"--accent-hover:{_mix(color, 255, 0.1)};--accent-active-text:{active_text};"
        f"--accent-contrast:{text_on(color)};"
    )


def brand_css(color: str, logo: str | None) -> str:
    """Hoja de estilo que aplica el color y el logo elegidos. Con el color original no cambia nada."""
    parts: list[str] = []
    if HEX_COLOR_RE.match(color or "") and color.lower() != DEFAULT_BRAND_COLOR:
        dark = accent_for_dark(color.lower())
        light = accent_for_light(color.lower())
        # html:root pesa mas que el :root de styles.css, asi gana sin importar el orden de carga.
        parts.append("html:root{" + _accent_vars(dark, 0.2, _mix(dark, 255, 0.4)) + "}")
        parts.append('html[data-theme="light"]{' + _accent_vars(light, 0.12, light) + "}")
    if logo:
        version = Path(logo).name
        parts.append(
            "html .brand::before,html .login-brand span{"
            f'content:"";background:#fff url("/api/brand/logo?v={version}") center/contain no-repeat;'
            "background-origin:content-box;padding:3px;color:transparent;font-size:0}"
        )
    return "".join(parts)


def get_setting(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else None


def set_setting(conn: sqlite3.Connection, key: str, value: str | None) -> None:
    if value is None:
        conn.execute("DELETE FROM app_settings WHERE key=?", (key,))
    else:
        conn.execute(
            "INSERT INTO app_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def build_brand_state() -> dict:
    with db_connection() as conn:
        color = get_setting(conn, BRAND_COLOR_KEY)
        logo = get_setting(conn, BRAND_LOGO_KEY)
    if not HEX_COLOR_RE.match(color or ""):
        color = DEFAULT_BRAND_COLOR
    return {
        "color": color.lower(),
        "defaultColor": DEFAULT_BRAND_COLOR,
        "colors": BRAND_COLORS,
        "hasLogo": bool(logo),
        "logoVersion": Path(logo).name if logo else "",
        "css": brand_css(color, logo),
    }


# ---------------------------------------------------------------------------
# Cuentas y categorias de cada usuario
# ---------------------------------------------------------------------------
# Cada cuenta guarda su lista en app_settings ("catalog"). Los movimientos guardan el nombre como texto:
# quitar algo de la lista no los toca, y renombrar los actualiza. El dueño parte de las listas de
# arriba (ACCOUNTS, *_CATEGORIES); los demas eligen sus bancos la primera vez.
CASH_ACCOUNT = "Efectivo"
BANK_CHOICES = [
    "Banco Industrial", "Banrural", "GYT", "BAC", "BAM", "Banco Promerica", "Bantrab", "Ficohsa", "CHN",
]
OTHER_BANK = "Otro banco"
# Una cuenta nueva se llama «Banco - Cuenta» (con « USD» al final si es en dolares) o «Banco - Tarjeta crédito»;
# ahorro y monetaria se llevan igual. Los nombres viejos («Cuenta ahorro», «Cuenta monetaria») siguen valiendo.
ACCOUNT_NAME_MAX = 80
CATALOG_KINDS = ("accounts", "income", "expense")
ROLE_KEYS = ("main", "savings", "usd")
# El sistema depende de estos nombres: no se pueden quitar ni renombrar.
FIXED_NAMES = (CASH_ACCOUNT, "Venta USD", "Otros ingresos", "Otros gastos")
STARTER_INCOME = ["Sueldo", "Venta USD", "Trabajo extra", "Otros ingresos"]
ACCOUNT_COLUMNS = (
    ("transactions", "account"), ("transactions_trash", "account"), ("ahorros", "account"),
    ("ahorros_trash", "account"), ("fondos", "account"), ("debt_payments", "origin_account"),
    ("debt_payments_trash", "origin_account"), ("house_payments", "account"), ("imports", "account"),
    ("job_payments", "account"), ("recurring_expenses", "account"), ("wedding_payments", "origin_account"),
)
CATEGORY_COLUMNS = (("transactions", "category"), ("transactions_trash", "category"), ("imports", "suggested_category"))


def unique_names(names) -> list[str]:
    return list(dict.fromkeys(name for name in names if name))


def pick_roles(accounts: list[str], wanted: dict | None = None) -> dict:
    """Cuenta del sueldo, de ahorro y en dolares: la elegida si sigue en la lista, o la mas parecida."""
    wanted = wanted or {}
    # Una tarjeta no recibe el sueldo ni guarda ahorros.
    banks = [name for name in accounts if name != CASH_ACCOUNT and "Tarjeta cr" not in name]
    local = [name for name in banks if "USD" not in name.upper()]

    def first(names: list[str], word: str, fallback: str) -> str:
        return next((name for name in names if word in name.upper()), fallback)

    main = first(local, "CUENTA MONETARIA", (local or banks or [CASH_ACCOUNT])[0])
    guess = {"main": main, "savings": first(local, "AHORRO", main), "usd": first(banks, "USD", main)}
    return {role: wanted.get(role) if wanted.get(role) in accounts else guess[role] for role in ROLE_KEYS}


def read_catalog(conn: sqlite3.Connection) -> dict:
    raw = get_setting(conn, "catalog")
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        data = None
    if not data:
        if account_id() is None:
            data = {
                "accounts": list(ACCOUNTS),
                "income": list(INCOME_CATEGORIES),
                "expense": list(EXPENSE_CATEGORIES),
                "roles": {"main": FUND_ACCOUNT, "savings": SAVINGS_ACCOUNT, "usd": "BAC - Cuenta ahorro USD"},
                "setupDone": True,
            }
        else:
            # Si ya registro movimientos antes de elegir sus bancos, esas cuentas no se pierden de la lista.
            used = [
                row[0]
                for table in ("transactions", "ahorros")
                for row in conn.execute(f"SELECT DISTINCT account FROM {table}").fetchall()
            ]
            data = {
                "accounts": unique_names([CASH_ACCOUNT, *used]),
                "income": list(STARTER_INCOME),
                "expense": list(EXPENSE_CATEGORIES),
                "roles": {},
                "setupDone": False,
            }
    data["roles"] = pick_roles(data["accounts"], data.get("roles"))
    return data


def load_catalog() -> dict:
    with db_connection() as conn:
        return read_catalog(conn)


def role_account(role: str) -> str:
    return load_catalog()["roles"][role]


def user_banks(catalog: dict | None = None) -> list[str]:
    """Todos los bancos definidos, para cualquier usuario: primero los de sus cuentas."""
    catalog = catalog or load_catalog()
    own = [name.split(" - ")[0] for name in catalog["accounts"] if " - " in name]
    return unique_names([*own, *BANK_CHOICES, OTHER_BANK])


def savings_categories() -> list[str]:
    # "Ahorro Banrural" es del banco del dueño; los demas no la ven.
    return [name for name in SAVINGS_CATEGORIES if account_id() is None or name != "Ahorro Banrural"]


def build_catalog_state() -> dict:
    catalog = load_catalog()
    return {
        **{key: catalog[key] for key in ("accounts", "income", "expense", "roles", "setupDone")},
        "fixed": list(FIXED_NAMES),
        "banks": BANK_CHOICES,
    }


def clean_catalog_name(value: object, longest: int = 60) -> str:
    name = " ".join(str(value or "").split())
    if not 2 <= len(name) <= longest or any(char in name for char in "<>") or not name.isprintable():
        raise ValueError(f"Escribe un nombre de 2 a {longest} caracteres, sin los signos < >")
    return name


def name_taken(catalog: dict, kind: str, name: str, ignore: str = "") -> bool:
    if kind == "accounts":
        others = catalog["accounts"]
    else:
        # Una categoria no puede repetirse entre ingresos y gastos ni usar las del sistema.
        others = [*catalog["income"], *catalog["expense"], *SAVINGS_CATEGORIES, *TRANSFER_CATEGORIES,
                  DEBT_PAYMENT_CATEGORY, HOUSE_PAYMENT_CATEGORY, WEDDING_PAYMENT_CATEGORY, PROJECT_PAYMENT_CATEGORY]
    return any(other.casefold() == name.casefold() for other in others if other != ignore)


def rename_everywhere(conn: sqlite3.Connection, columns, old: str, new: str) -> None:
    for table, column in columns:
        if column in {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"UPDATE {table} SET {column}=? WHERE {column}=?", (new, old))


def change_catalog(body: dict) -> None:
    """Aplica un cambio a la lista del usuario. Lanza ValueError con el mensaje para mostrar."""
    action = body.get("action")
    kind = body.get("kind")
    with db_connection() as conn:
        catalog = read_catalog(conn)
        if action in {"add", "rename", "remove"}:
            if kind not in CATALOG_KINDS:
                raise ValueError("Lista no válida")
            names = catalog[kind]
        if action == "add":
            # Una cuenta en quetzales y otra en dolares se agregan juntas: entran las dos o ninguna.
            wanted = body.get("names") if kind == "accounts" and body.get("names") else [body.get("name")]
            if not isinstance(wanted, list) or len(wanted) > 40:
                raise ValueError("Selección no válida")
            had_bank = any(name != CASH_ACCOUNT and "Tarjeta cr" not in name for name in catalog["accounts"])
            for value in wanted:
                name = clean_catalog_name(value, ACCOUNT_NAME_MAX if kind == "accounts" else 60)
                if name_taken(catalog, kind, name):
                    raise ValueError(f"Ya tienes «{name}»" if kind == "accounts" else "Ese nombre ya existe")
                if len(names) >= 60:
                    raise ValueError("La lista ya está llena")
                names.append(name)
            if kind == "accounts":
                # Lo que se habia elegido solo por no haber otra cosa se vuelve a elegir con las cuentas nuevas.
                roles = catalog["roles"]
                if not had_bank:
                    roles.clear()
                elif "USD" not in roles["usd"].upper():
                    del roles["usd"]
        elif action in {"rename", "remove"}:
            old = body.get("name")
            if old not in names:
                raise ValueError("Eso ya no está en la lista")
            if old in FIXED_NAMES:
                raise ValueError(f"«{old}» lo usa el sistema y no se puede cambiar")
            if action == "remove":
                names.remove(old)
            else:
                new = clean_catalog_name(body.get("newName"), ACCOUNT_NAME_MAX if kind == "accounts" else 60)
                if name_taken(catalog, kind, new, ignore=old):
                    raise ValueError("Ese nombre ya existe")
                names[names.index(old)] = new
                if kind == "accounts":
                    catalog["roles"] = {role: new if value == old else value for role, value in catalog["roles"].items()}
                rename_everywhere(conn, ACCOUNT_COLUMNS if kind == "accounts" else CATEGORY_COLUMNS, old, new)
                if kind != "accounts":
                    # Lo que se sugiere al importar, y lo que la persona ya corrigio, sigue al nombre nuevo.
                    renamed = {key: new if value == old else value for key, value in (catalog.get("renamed") or {}).items()}
                    if old not in (catalog.get("renamed") or {}).values():
                        renamed[old] = new
                    catalog["renamed"] = {key: value for key, value in renamed.items() if key != value}
                    rules = saved_dict(conn, RULES_SETTING)
                    for rule in rules.values():
                        if rule.get("category") == old:
                            rule["category"] = new
                    set_setting(conn, RULES_SETTING, json.dumps(rules))
        elif action == "roles":
            roles = body.get("roles")
            if not isinstance(roles, dict) or any(roles.get(role) not in catalog["accounts"] for role in ROLE_KEYS):
                raise ValueError("Elige una cuenta de tu lista")
            catalog["roles"] = roles
        elif action == "setup":
            chosen = body.get("accounts")
            if not isinstance(chosen, list) or len(chosen) > 40:
                raise ValueError("Selección no válida")
            chosen = [clean_catalog_name(name, ACCOUNT_NAME_MAX) for name in chosen]
            catalog["accounts"] = unique_names([*catalog["accounts"], *chosen])
            # La unica pregunta que el nombre no responde: donde guarda sus ahorros. Sin respuesta, se sugiere.
            catalog["roles"] = {"savings": body.get("savings")}
            catalog["setupDone"] = True
        else:
            raise ValueError("Acción no válida")
        catalog["roles"] = pick_roles(catalog["accounts"], catalog["roles"])
        set_setting(conn, "catalog", json.dumps(catalog, ensure_ascii=False))


UI_THEMES = ("dark", "light")
NAV_VIEW_RE = re.compile(r"^[A-Za-z]{1,40}(-\d{1,12})?$")
PROJECT_VIEW_RE = re.compile(r"^project-\d{1,12}$")


def hideable_view(view: object) -> bool:
    return view in HIDEABLE_VIEWS or (isinstance(view, str) and bool(PROJECT_VIEW_RE.match(view)))


def valid_nav_order(order: object) -> bool:
    return (
        isinstance(order, list)
        and len(order) <= 30
        and all(isinstance(view, str) and NAV_VIEW_RE.match(view) for view in order)
        and len(set(order)) == len(order)
    )


# Secciones del menu que cada quien puede ocultar; el Dashboard siempre se ve.
# Dashboard, Gastos y deudas y Reportes son fijos: no se ocultan ni se editan.
HIDEABLE_VIEWS = ("savingsAccountView", "savingsView", "jobsView", "houseView")


def build_preferences() -> dict:
    """Tema, orden, secciones ocultas y nombres propios del menu; None = sin elegir (se usa el normal)."""
    with db_connection() as conn:
        theme = get_setting(conn, "ui_theme")
        saved = get_setting(conn, "ui_nav_order")
        hidden = saved_dict(conn, "ui_hidden_views").get("views", [])
        labels = saved_dict(conn, "ui_view_labels")
        absent = saved_dict(conn, "ui_absent_views").get("views", [])
    try:
        order = json.loads(saved) if saved else None
    except ValueError:
        order = None
    return {
        "theme": theme if theme in UI_THEMES else None,
        "navOrder": order if valid_nav_order(order) else None,
        "hiddenViews": [view for view in hidden if hideable_view(view)],
        "viewLabels": {view: label for view, label in labels.items() if view in HIDEABLE_VIEWS},
        "absentViews": [view for view in absent if view in HIDEABLE_VIEWS],
    }


def build_profile_state() -> dict:
    profile = load_profile()
    first, last = profile["first_name"] or "", profile["last_name"] or ""
    return {
        "firstName": first,
        "lastName": last,
        "displayName": short_name(first, last) or profile_username(profile),
        "fullName": " ".join(part for part in (first, last) if part),
        "initials": profile_initials(profile),
        "phone": profile["phone"] or "",
        "email": profile["email"] or "",
        "username": profile_username(profile),
        "hasPhoto": bool(profile["photo"]),
        "photoVersion": Path(profile["photo"]).name if profile["photo"] else "",
        "brand": build_brand_state(),
        "mail": {"enabled": smtp_configured(), "publicUrl": bool(PUBLIC_URL)},
        "isOwner": account_id() is None,
        "preferences": build_preferences(),
    }


# ---------------------------------------------------------------------------
# Recuperacion de contrasena por correo
# ---------------------------------------------------------------------------
# El enlace lleva un token aleatorio de un solo uso; en la base solo se guarda su hash. Vence a los
# RESET_TOKEN_MINUTES y se pide siempre al correo guardado en el Perfil (nunca a uno que escriba quien pide).
RESET_TOKEN_MINUTES = 30
RESET_MAX_PER_HOUR = 3
PUBLIC_URL = os.environ.get("FINANZAS_PUBLIC_URL", "").strip().rstrip("/")
SMTP_HOST = os.environ.get("FINANZAS_SMTP_HOST", "").strip()
SMTP_PORT = int(os.environ.get("FINANZAS_SMTP_PORT", "587") or 587)
SMTP_USER = os.environ.get("FINANZAS_SMTP_USER", "").strip()
SMTP_PASSWORD = os.environ.get("FINANZAS_SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("FINANZAS_SMTP_FROM", "").strip() or SMTP_USER
SMTP_SECURITY = os.environ.get("FINANZAS_SMTP_SECURITY", "starttls").strip().lower()  # starttls | ssl | none

_reset_hits: dict[str, list[float]] = {}
_reset_hits_lock = threading.Lock()


def smtp_configured() -> bool:
    return bool(SMTP_HOST and SMTP_FROM)


def send_email(to: str, subject: str, body: str) -> None:
    if not smtp_configured():
        raise RuntimeError("El envío de correos no está configurado en el servidor (faltan FINANZAS_SMTP_HOST y FINANZAS_SMTP_FROM).")
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = SMTP_FROM
    message["To"] = to
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid()
    message.set_content(body)
    context = ssl.create_default_context()
    if SMTP_SECURITY == "ssl":
        client = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=15, context=context)
    else:
        client = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15)
    with client:
        if SMTP_SECURITY == "starttls":
            client.starttls(context=context)
        if SMTP_USER:
            client.login(SMTP_USER, SMTP_PASSWORD)
        client.send_message(message)


LOGIN_MAX_FAILURES = 10  # por IP cada 10 minutos
TRUST_PROXY = os.environ.get("FINANZAS_TRUST_PROXY", "1" if "PYTHONANYWHERE_DOMAIN" in os.environ else "").lower() in {"1", "true", "yes"}


def recent_attempts(key: str, window: int = 600) -> int:
    now = time.time()
    with _reset_hits_lock:
        return sum(1 for moment in _reset_hits.get(key, []) if now - moment < window)


def account_for_token(token: str) -> tuple[bool, str | None]:
    """Cuenta a la que pertenece un enlace de recuperacion vigente."""
    for account in list_accounts():
        if not account_active(account):
            continue
        with use_account(account), db_connection() as conn:
            if find_reset_token(conn, token) is not None:
                return True, account
    return False, None


def too_many_reset_attempts(key: str, limit: int, window: int = 600) -> bool:
    now = time.time()
    with _reset_hits_lock:
        hits = [moment for moment in _reset_hits.get(key, []) if now - moment < window]
        blocked = len(hits) >= limit
        if not blocked:
            hits.append(now)
        _reset_hits[key] = hits
        if len(_reset_hits) > 2000:
            for stale in [name for name, moments in _reset_hits.items() if not any(now - m < window for m in moments)]:
                _reset_hits.pop(stale, None)
    return blocked


def reset_base_url(host_header: str) -> str | None:
    """Direccion publica para armar el enlace. Con FINANZAS_PUBLIC_URL manda esa; si no, solo se acepta
    una direccion local (si se confiara en la cabecera Host, un atacante podria apuntar el enlace a su sitio)."""
    if PUBLIC_URL:
        return PUBLIC_URL
    hostname = urlparse("//" + host_header).hostname or ""
    if hostname in {"127.0.0.1", "localhost", "::1"}:
        return f"http://{host_header}"
    return None


PASSWORD_MIN = 9
PASSWORD_OBVIOUS = ("12345", "qwerty", "password", "contraseña")


def new_password_error(new: str, current: str | None = None, personal: tuple[str, ...] = ()) -> str | None:
    """Reglas de contraseña fuerte. Debe coincidir con PASSWORD_RULES en static/app.js.

    Solo se aplican al crear o cambiar una contraseña: las que ya existen siguen sirviendo para entrar.
    """
    if len(new) < PASSWORD_MIN:
        return f"Mínimo {PASSWORD_MIN} caracteres"
    if len(new) > 128:
        return "Máximo 128 caracteres"
    if not any(char.islower() for char in new):
        return "Debe incluir al menos una letra minúscula"
    if not any(char.isupper() for char in new):
        return "Debe incluir al menos una letra mayúscula"
    if not any(char.isdigit() for char in new):
        return "Debe incluir al menos un número"
    if not any(not char.isalnum() and not char.isspace() for char in new):
        return "Debe incluir al menos un carácter especial (por ejemplo ! @ # $ %)"
    lowered = new.lower()
    # Del correo solo se compara lo que va antes de la arroba.
    own = [value.split("@")[0].lower() for value in personal if value]
    if any(len(value) >= 3 and value in lowered for value in own):
        return "No uses tu usuario ni tu correo dentro de la contraseña"
    if any(word in lowered for word in PASSWORD_OBVIOUS):
        return "Evita secuencias fáciles de adivinar como 12345, qwerty o password"
    if current is not None and new == current:
        return "La nueva contraseña debe ser distinta de la actual"
    return None


def reset_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_reset_token(conn: sqlite3.Connection) -> str | None:
    """Crea un token nuevo (y anula los anteriores). None si ya se pidieron demasiados en la ultima hora."""
    now = int(time.time())
    conn.execute("DELETE FROM password_resets WHERE expires_at < ?", (now - 86400,))
    recent = conn.execute("SELECT COUNT(*) FROM password_resets WHERE created_at > ?", (now - 3600,)).fetchone()[0]
    if recent >= RESET_MAX_PER_HOUR:
        return None
    conn.execute("UPDATE password_resets SET used_at=? WHERE used_at IS NULL", (now,))
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO password_resets (token_hash, created_at, expires_at) VALUES (?, ?, ?)",
        (reset_token_hash(token), now, now + RESET_TOKEN_MINUTES * 60),
    )
    return token


def find_reset_token(conn: sqlite3.Connection, token: str):
    if not token or len(token) > 200:
        return None
    return conn.execute(
        "SELECT id FROM password_resets WHERE token_hash=? AND used_at IS NULL AND expires_at > ?",
        (reset_token_hash(token), int(time.time())),
    ).fetchone()


def deliver_reset_email(email: str, name: str, link: str) -> None:
    body = (
        f"Hola {name},\n\n"
        "Recibimos una solicitud para cambiar la contraseña de Finanzas Local.\n\n"
        f"Abre este enlace para elegir una nueva (vence en {RESET_TOKEN_MINUTES} minutos y solo se puede usar una vez):\n"
        f"{link}\n\n"
        "Si no fuiste tú, ignora este correo: tu contraseña actual sigue funcionando.\n"
    )
    try:
        send_email(email, "Cambia tu contraseña de Finanzas Local", body)
    except Exception as error:  # no se escribe el enlace en ningun registro
        print(f"No se pudo enviar el correo de recuperacion: {error}")


# ---------------------------------------------------------------------------
# Respaldo y restauracion
# ---------------------------------------------------------------------------
# Un respaldo es un .zip con finanzas.db (copia consistente via la API de backup de SQLite),
# las carpetas de adjuntos y un manifest.json con el conteo de filas por tabla.
BACKUP_DIR = Path(os.environ.get("FINANZAS_BACKUP_DIR", ROOT / ("backups_demo" if DEMO_MODE else "backups")))
BACKUP_KEEP = max(1, int(os.environ.get("FINANZAS_BACKUP_KEEP", "30") or 30))
AUTO_BACKUP = os.environ.get("FINANZAS_AUTO_BACKUP", "1").lower() not in {"0", "false", "no"} and not DEMO_MODE
AUTO_BACKUP_HOURS = 24
BACKUP_FORMAT = 1
MAX_RESTORE_BYTES = 100 * 1024 * 1024
MAX_RESTORE_UNCOMPRESSED = 400 * 1024 * 1024
MAX_RESTORE_FILES = 5000
BACKUP_NAME_RE = re.compile(r"^finanzas-backup-\d{4}-\d{2}-\d{2}_\d{6}(-[a-z-]+)?\.zip$")

_auto_backup_lock = threading.Lock()
_auto_backup_checked: dict[str | None, float] = {}
BACKUP_KEEP_USERS = int(os.environ.get("FINANZAS_BACKUP_KEEP_USERS", "7") or 7)
_restore_lock = threading.Lock()


class RestoreError(Exception):
    """Error que se le puede mostrar tal cual al usuario al restaurar un respaldo."""


def attachment_folders() -> list[Path]:
    return [user_path(folder) for folder in (WEDDING_FILES, HOUSE_FILES, TRANSACTION_FILES, DEBT_FILES, JOB_FILES, PROFILE_FILES, PROJECT_FILES)]


def snapshot_database(dest: Path) -> None:
    if not db_path().exists():
        sqlite3.connect(dest).close()
        return
    source = sqlite3.connect(db_path())
    try:
        target = sqlite3.connect(dest)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()


def table_counts(db_path: Path) -> dict[str, int]:
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        counts = {name: con.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0] for name in sorted(names)}
    finally:
        con.close()
    return {name: count for name, count in counts.items() if count}


def write_backup_zip(target) -> dict:
    """Escribe un respaldo completo en `target` (ruta o archivo) y devuelve su manifest."""
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / "finanzas.db"
        snapshot_database(snapshot)
        attachments = 0
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(snapshot, "finanzas.db")
            for folder in attachment_folders():
                if not folder.is_dir():
                    continue
                for file_path in sorted(folder.rglob("*")):
                    if file_path.is_file():
                        archive.write(file_path, f"{folder.name}/{file_path.relative_to(folder).as_posix()}")
                        attachments += 1
            manifest = {
                "app": "finanzas-local",
                "format": BACKUP_FORMAT,
                "createdAt": datetime.now().isoformat(timespec="seconds"),
                "tables": table_counts(snapshot),
                "attachments": attachments,
            }
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return manifest


def list_backups() -> list[dict]:
    if not backup_dir().is_dir():
        return []
    items = []
    for path in backup_dir().glob("finanzas-backup-*.zip"):
        if not BACKUP_NAME_RE.match(path.name):
            continue
        stat = path.stat()
        items.append(
            {
                "name": path.name,
                "size": stat.st_size,
                "createdAt": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
                "kind": "antes-de-restaurar" if "-antes-" in path.name else "respaldo",
            }
        )
    items.sort(key=lambda item: item["name"], reverse=True)
    return items


def create_backup_file(label: str = "") -> dict:
    backup_dir().mkdir(parents=True, exist_ok=True)
    suffix = f"-{label}" if label else ""
    name = f"finanzas-backup-{datetime.now():%Y-%m-%d_%H%M%S}{suffix}.zip"
    path = backup_dir() / name
    partial = backup_dir() / (name + ".part")
    try:
        write_backup_zip(partial)
        partial.replace(path)
    except Exception:
        partial.unlink(missing_ok=True)
        raise
    keep = BACKUP_KEEP if account_id() is None else BACKUP_KEEP_USERS
    for old in list_backups()[keep:]:
        (backup_dir() / old["name"]).unlink(missing_ok=True)
    return next(item for item in list_backups() if item["name"] == name)


def maybe_auto_backup() -> None:
    """Crea un respaldo en segundo plano si el ultimo tiene mas de AUTO_BACKUP_HOURS horas."""
    if not AUTO_BACKUP:
        return
    now = time.time()
    if now - _auto_backup_checked.get(account_id(), 0.0) < 600:
        return
    _auto_backup_checked[account_id()] = now
    latest = list_backups()
    if latest and now - datetime.fromisoformat(latest[0]["createdAt"]).timestamp() < AUTO_BACKUP_HOURS * 3600:
        return
    if not _auto_backup_lock.acquire(blocking=False):
        return

    def job() -> None:
        try:
            create_backup_file()
        except Exception as error:  # pragma: no cover - no debe tumbar el servidor
            print(f"Respaldo automatico fallido: {error}")
        finally:
            _auto_backup_lock.release()

    # Los hilos no heredan la cuenta actual: se copia el contexto.
    threading.Thread(target=contextvars.copy_context().run, args=(job,), daemon=True).start()


def build_backup_state() -> dict:
    return {
        "backups": list_backups(),
        "keep": BACKUP_KEEP,
        "auto": AUTO_BACKUP,
        "autoEveryHours": AUTO_BACKUP_HOURS,
        "maxRestoreMb": MAX_RESTORE_BYTES // (1024 * 1024),
    }


def restore_member_name(raw_name: str) -> str | None:
    name = raw_name.replace("\\", "/")
    if name.endswith("/"):
        return None
    parts = name.split("/")
    if name.startswith("/") or ":" in parts[0] or any(part in ("", ".", "..") for part in parts):
        raise RestoreError("El respaldo contiene rutas no permitidas.")
    return name


def extract_backup(zip_path: Path, staging: Path) -> int:
    """Extrae solo lo que un respaldo puede traer (base + carpetas de adjuntos) y devuelve cuantos adjuntos."""
    allowed_dirs = {folder.name for folder in attachment_folders()}
    attachments = 0
    total = 0
    with zipfile.ZipFile(zip_path) as archive:
        members = archive.infolist()
        if len(members) > MAX_RESTORE_FILES:
            raise RestoreError("El respaldo trae demasiados archivos.")
        if sum(member.file_size for member in members) > MAX_RESTORE_UNCOMPRESSED:
            raise RestoreError("El respaldo descomprimido es demasiado grande.")
        for member in members:
            name = restore_member_name(member.filename)
            if name is None:
                continue
            top = name.split("/")[0]
            if name not in ("finanzas.db", "manifest.json") and top not in allowed_dirs:
                continue  # cualquier otra cosa (scripts, notas) se ignora
            target = (staging / name).resolve()
            target.relative_to(staging.resolve())
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, open(target, "wb") as out:
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_RESTORE_UNCOMPRESSED:
                        raise RestoreError("El respaldo descomprimido es demasiado grande.")
                    out.write(chunk)
            if top in allowed_dirs:
                attachments += 1
    return attachments


def check_restorable_db(db_path: Path) -> None:
    try:
        con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        try:
            integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            con.close()
    except sqlite3.DatabaseError:
        raise RestoreError("La base de datos del respaldo está dañada o no es válida.") from None
    if integrity != "ok":
        raise RestoreError("La base de datos del respaldo no paso la verificacion de integridad.")
    if "transactions" not in tables:
        raise RestoreError("El archivo no parece un respaldo de Finanzas Local.")


def restore_from_zip(zip_path: Path, keep_profile: bool = True) -> dict:
    """Reemplaza los datos actuales por los de un respaldo.

    Antes de tocar nada valida el zip y deja un respaldo de seguridad de lo actual; si algo falla
    a mitad del cambio, vuelve a poner lo anterior. Con keep_profile se conservan el perfil,
    la foto, el logo/color y el acceso del equipo donde se restaura.
    """
    if not _restore_lock.acquire(blocking=False):
        raise RestoreError("Ya hay una restauración en curso.")
    stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    staging = data_dir() / f"_restore_staging_{stamp}"
    old_dir = data_dir() / f"_restore_old_{stamp}"
    swapped: list[tuple[Path, Path | None]] = []  # (ruta nueva en su lugar, donde quedo lo anterior)
    try:
        if not zipfile.is_zipfile(zip_path):
            raise RestoreError("El archivo no es un respaldo .zip válido.")
        staging.mkdir(parents=True)
        attachments = extract_backup(zip_path, staging)
        staged_db = staging / "finanzas.db"
        if not staged_db.is_file():
            raise RestoreError("El .zip no trae finanzas.db: no parece un respaldo de Finanzas Local.")
        check_restorable_db(staged_db)

        saved_profile: dict = {}
        saved_settings: list[tuple] = []
        if keep_profile:
            with db_connection() as conn:
                row = conn.execute("SELECT * FROM profile WHERE id=1").fetchone()
                saved_profile = dict(row) if row else {}
                saved_settings = [(r["key"], r["value"]) for r in conn.execute("SELECT key, value FROM app_settings")]

        with db_connection() as conn:
            closed_sessions = [tuple(r) for r in conn.execute("SELECT nonce, expires_at FROM revoked_sessions")]

        safety = create_backup_file("antes-de-restaurar")

        old_dir.mkdir(parents=True)
        try:
            for suffix in ("", "-wal", "-shm"):
                current = db_path().with_name(db_path().name + suffix)
                if current.exists():
                    os.replace(current, old_dir / current.name)
                    swapped.append((current, old_dir / current.name))
            os.replace(staged_db, db_path())
            swapped.append((db_path(), None))
            for folder in attachment_folders():
                if keep_profile and folder == user_path(PROFILE_FILES):
                    continue
                kept = None
                if folder.exists():
                    kept = old_dir / folder.name
                    os.replace(folder, kept)
                swapped.append((folder, kept))
                staged_folder = staging / folder.name
                if staged_folder.is_dir():
                    os.replace(staged_folder, folder)
                else:
                    folder.mkdir(parents=True, exist_ok=True)
            init_db()  # migra respaldos de versiones anteriores
            with db_connection() as conn:  # restaurar no revive una sesion ya cerrada
                conn.executemany("INSERT OR IGNORE INTO revoked_sessions VALUES (?, ?)", closed_sessions)
            if keep_profile:
                with db_connection() as conn:
                    columns = {r["name"] for r in conn.execute("PRAGMA table_info(profile)")}
                    values = {k: v for k, v in saved_profile.items() if k in columns and k != "id"}
                    if values:
                        assignments = ", ".join(f'"{key}"=?' for key in values)
                        conn.execute(f"UPDATE profile SET {assignments} WHERE id=1", list(values.values()))
                    # La lista de cuentas y categorias va con los movimientos: si el respaldo la trae, manda esa.
                    restored_catalog = get_setting(conn, "catalog")
                    conn.execute("DELETE FROM app_settings")
                    conn.executemany("INSERT INTO app_settings (key, value) VALUES (?, ?)", saved_settings)
                    if restored_catalog:
                        set_setting(conn, "catalog", restored_catalog)
        except Exception:
            try:
                for placed, previous in reversed(swapped):
                    if placed.is_dir():
                        shutil.rmtree(placed, ignore_errors=True)
                    else:
                        placed.unlink(missing_ok=True)
                    if previous is not None and previous.exists():
                        os.replace(previous, placed)
            except Exception:
                raise RestoreError(
                    f"La restauración falló y no se pudo volver atrás sola. Tus datos anteriores están en la carpeta "
                    f"{old_dir.name} y en el respaldo {safety['name']}."
                ) from None
            shutil.rmtree(old_dir, ignore_errors=True)
            raise
        shutil.rmtree(old_dir, ignore_errors=True)
        return {
            "tables": table_counts(db_path()),
            "attachments": attachments,
            "safetyBackup": safety["name"],
            "keptProfile": keep_profile,
        }
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        _restore_lock.release()


# ---------------------------------------------------------------------------
# Cuentas de usuario
# ---------------------------------------------------------------------------
# Cada persona tiene su propia carpeta con su base y sus adjuntos. La cuenta original (la del
# dueño del sistema) sigue en DATA; las demas viven en DATA/users/<id>. Cada peticion fija en
# _current_account la cuenta de la cookie de sesion, y TODA ruta de datos se obtiene con las
# funciones de abajo: nunca uses DB, DATA o *_FILES directamente para leer o escribir datos.
_current_account: contextvars.ContextVar[str | None] = contextvars.ContextVar("finanzas_account", default=None)
ACCOUNT_ID_RE = re.compile(r"^u[0-9a-f]{16}$")
ACCOUNT_SEP = "\x1f"  # separa la cuenta del usuario dentro del token de sesion
DISABLED_MARK = "desactivada"


def account_id() -> str | None:
    """None = cuenta del dueño."""
    return _current_account.get()


@contextmanager
def use_account(account: str | None):
    token = _current_account.set(account)
    try:
        yield
    finally:
        _current_account.reset(token)


def accounts_root() -> Path:
    return DATA / "users"


def data_dir() -> Path:
    account = account_id()
    return DATA if account is None else accounts_root() / account


def db_path() -> Path:
    return DB if account_id() is None else data_dir() / "finanzas.db"


def user_path(owner_path: Path) -> Path:
    """Carpeta de adjuntos de la cuenta actual, a partir de la del dueño (WEDDING_FILES, etc.)."""
    return owner_path if account_id() is None else data_dir() / owner_path.name


def backup_dir() -> Path:
    account = account_id()
    return BACKUP_DIR if account is None else BACKUP_DIR / "users" / account


def account_exists(account: str) -> bool:
    return bool(ACCOUNT_ID_RE.match(account)) and (accounts_root() / account / "finanzas.db").is_file()


def account_active(account: str | None) -> bool:
    return account is None or (account_exists(account) and not (accounts_root() / account / DISABLED_MARK).exists())


def list_accounts() -> list[str | None]:
    found: list[str | None] = [None]
    if accounts_root().is_dir():
        found += sorted(path.name for path in accounts_root().iterdir() if account_exists(path.name))
    return found


def find_account(identifier: str) -> tuple[bool, str | None]:
    """Cuenta activa cuyo usuario o correo es identifier. Devuelve (encontrada, cuenta)."""
    if not identifier:
        return False, None
    for account in list_accounts():
        if not account_active(account):
            continue
        with use_account(account):
            profile = load_profile()
            email = (profile["email"] or "").lower()
            if identifier == profile_username(profile) or (email and identifier.lower() == email):
                return True, account
    return False, None


def login_taken(username: str, email: str, exclude: str | None | bool = False) -> dict:
    """Errores si el usuario o el correo ya son de otra cuenta (exclude = la cuenta que se edita)."""
    errors: dict[str, str] = {}
    for account in list_accounts():
        if exclude is not False and account == exclude:
            continue
        with use_account(account):
            profile = load_profile()
            if username and username.lower() == profile_username(profile).lower():
                errors["username"] = "Ese usuario ya existe"
            if email and email.lower() == (profile["email"] or "").lower():
                errors["email"] = "Ese correo ya tiene una cuenta"
    return errors


def init_all_accounts() -> None:
    """Aplica las migraciones de esquema a las cuentas que ya existen."""
    for account in list_accounts():
        with use_account(account):
            init_db()


# --- Registro -----------------------------------------------------------------
SIGNUP_MODES = ("abierto", "cerrado")
MAX_ACCOUNTS = int(os.environ.get("FINANZAS_MAX_ACCOUNTS", "20") or 20)
_signup_lock = threading.Lock()


def signup_mode() -> str:
    """"abierto" o "cerrado". Se guarda en la base del dueño."""
    if not AUTH_ENABLED:
        return "cerrado"
    with use_account(None), db_connection() as conn:
        mode = get_setting(conn, "signup_mode")
    return mode if mode in SIGNUP_MODES else "abierto"


def create_account(first_name: str, last_name: str, email: str, username: str, password: str) -> str:
    account = "u" + secrets.token_hex(8)
    with use_account(account):
        try:
            init_db()
            with db_connection() as conn:
                conn.execute(
                    "UPDATE profile SET first_name=?, last_name=?, email=?, username=?, password_hash=?, updated_at=? WHERE id=1",
                    (first_name, last_name, email, username, hash_password(password),
                     datetime.now().isoformat(timespec="seconds")),
                )
                # Empieza solo con las secciones fijas: las demas no existen para esta cuenta.
                set_setting(conn, "ui_absent_views", json.dumps({"views": list(HIDEABLE_VIEWS)}))
        except Exception:
            shutil.rmtree(data_dir(), ignore_errors=True)
            raise
    return account


def build_accounts_state() -> dict:
    accounts = []
    for account in list_accounts():
        if account is None:
            continue
        with use_account(account):
            profile = load_profile()
            accounts.append(
                {
                    "id": account,
                    "name": f"{profile['first_name']} {profile['last_name']}".strip(),
                    "username": profile_username(profile),
                    "email": profile["email"] or "",
                    "createdAt": datetime.fromtimestamp((data_dir()).stat().st_ctime).isoformat(timespec="seconds"),
                    "active": account_active(account),
                }
            )
    return {"mode": signup_mode(), "maxAccounts": MAX_ACCOUNTS, "accounts": accounts}


def header_text(value) -> str:
    """Texto seguro para una cabecera: sin saltos de linea (nadie puede agregar otra) y en latin-1."""
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(value)).encode("latin-1", "replace").decode("latin-1")


INTERNAL_ERROR = "Algo falló en el sistema y no se completó. Revisa los datos e inténtalo de nuevo."


def with_session_account(method):
    """Cada peticion trabaja sobre la cuenta de su cookie (nunca hereda la de la peticion anterior)."""

    @functools.wraps(method)
    def wrapper(self):
        with use_account(self.cookie_account()):
            token = _guard_savings.set(True)
            try:
                for month in parse_qs(urlparse(self.path).query).get("month", []):
                    valid_month(month)
                return method(self)
            except InputError as error:
                self.send_json({"ok": False, "message": str(error), **error.extra}, status=error.status)
            except ConnectionError:
                raise  # la persona cerro la pagina: no hay a quien responder
            except Exception:
                # El detalle queda en la consola del servidor; a la persona solo se le avisa.
                traceback.print_exc()
                self._headers_buffer = []
                self.close_connection = True
                self.send_json({"ok": False, "message": INTERNAL_ERROR}, status=500)
            finally:
                _guard_savings.reset(token)

    return wrapper


class SafeCsvWriter:
    """CSV para abrir en Excel: un texto que empieza como formula se guarda como texto."""

    def __init__(self, output) -> None:
        self.writer = csv.writer(output)

    def writerow(self, row) -> None:
        self.writer.writerow(
            [f"'{cell}" if isinstance(cell, str) and cell.lstrip().startswith(("=", "+", "-", "@")) else cell for cell in row]
        )

    def writerows(self, rows) -> None:
        for row in rows:
            self.writerow(row)


class App(BaseHTTPRequestHandler):
    server_version = "FinanzasLocal"
    sys_version = ""  # no anunciar la version de Python

    def send_response(self, code: int, message: str | None = None) -> None:
        super().send_response(code, message and header_text(message))

    def send_header(self, keyword: str, value) -> None:
        super().send_header(keyword, header_text(value))

    def end_headers(self) -> None:
        for name, value in security_headers():
            self.send_header(name, value)
        super().end_headers()

    # /api/brand/logo es publico: la pantalla de inicio de sesion tambien muestra el logo.
    PUBLIC_API_PATHS = {
        "/api/login",
        "/api/logout",
        "/api/session",
        "/api/brand/logo",
        "/api/password-reset/status",
        "/api/password-reset/check",
        "/api/password-reset/request",
        "/api/password-reset/confirm",
        "/api/register",
        "/api/register/status",
    }

    def read_session(self) -> tuple[str | None, str, int, str, int] | None:
        """(cuenta, usuario, version, identificador, vencimiento) de la cookie, si su firma es valida y no vencio."""
        jar = cookies.SimpleCookie(self.headers.get("Cookie", ""))
        morsel = jar.get(SESSION_COOKIE)
        session = read_session_token(morsel.value if morsel else None)
        if not session:
            return None
        subject, version, nonce, expires_at = session
        account, _, username = subject.rpartition(ACCOUNT_SEP)
        return (account or None), username, version, nonce, expires_at

    def cookie_account(self) -> str | None:
        session = self.read_session() if AUTH_ENABLED else None
        if session and session[0] and account_active(session[0]):
            return session[0]
        return None

    def current_user(self) -> str | None:
        profile = load_profile()
        if not AUTH_ENABLED:
            return profile_username(profile)
        session = self.read_session()
        if not session:
            return None
        account, username, version, nonce, _ = session
        # Si la cuenta de la cookie ya no existe o esta desactivada, la sesion no vale.
        if account != account_id():
            return None
        # Cambiar la contraseña sube la version: las sesiones anteriores dejan de valer.
        if username != profile_username(profile) or version != int(profile["session_version"]):
            return None
        with db_connection() as conn:
            if conn.execute("SELECT 1 FROM revoked_sessions WHERE nonce=?", (nonce,)).fetchone():
                return None
        return username

    def client_ip(self) -> str:
        # Detras de un proxy (PythonAnywhere) la IP real llega en X-Real-IP; sin proxy no se confia en ella.
        if TRUST_PROXY:
            forwarded = self.headers.get("X-Real-IP", "").strip()
            if forwarded:
                return forwarded[:64]
        return self.client_address[0]

    def require_auth(self, path: str) -> bool:
        if not AUTH_ENABLED or path in self.PUBLIC_API_PATHS:
            return True
        if self.current_user():
            return True
        self.send_json({"ok": False, "message": "No autorizado"}, status=401)
        return False

    def send_auth_cookie(self, username: str, version: int = 1) -> None:
        account = account_id()
        token = make_session_token(f"{account}{ACCOUNT_SEP}{username}" if account else username, version)
        cookie = cookies.SimpleCookie()
        cookie[SESSION_COOKIE] = token
        cookie[SESSION_COOKIE]["path"] = "/"
        cookie[SESSION_COOKIE]["max-age"] = str(SESSION_TTL_SECONDS)
        cookie[SESSION_COOKIE]["httponly"] = True
        cookie[SESSION_COOKIE]["samesite"] = "Lax"
        if SECURE_COOKIE:
            cookie[SESSION_COOKIE]["secure"] = True
        self.send_header("Set-Cookie", cookie.output(header="").strip())

    def clear_auth_cookie(self) -> None:
        cookie = cookies.SimpleCookie()
        cookie[SESSION_COOKIE] = ""
        cookie[SESSION_COOKIE]["path"] = "/"
        cookie[SESSION_COOKIE]["max-age"] = "0"
        cookie[SESSION_COOKIE]["httponly"] = True
        cookie[SESSION_COOKIE]["samesite"] = "Lax"
        if SECURE_COOKIE:
            cookie[SESSION_COOKIE]["secure"] = True
        self.send_header("Set-Cookie", cookie.output(header="").strip())

    def handle_login(self) -> None:
        body = self.read_json()
        identifier = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        key = f"login:{self.client_ip()}"
        if recent_attempts(key) >= LOGIN_MAX_FAILURES:
            self.send_json({"ok": False, "message": "Demasiados intentos fallidos. Espera unos minutos."}, status=429)
            return
        # Se entra con el usuario o con el correo del perfil.
        found, account = find_account(identifier)
        with use_account(account):
            profile = load_profile()
            username = profile_username(profile)
            if not check_password(password, profile) or not found:
                too_many_reset_attempts(key, LOGIN_MAX_FAILURES)  # anota el fallo
                self.send_json({"ok": False, "message": "Usuario o contraseña incorrectos"}, status=401)
                return
            self.send_session_json({"ok": True, "user": username}, username, int(profile["session_version"]))

    def confirm_password(self, password: str, profile: dict) -> bool:
        """Contraseña actual al cambiar el acceso. El limite es por cuenta: quien use una sesion ajena no puede
        adivinarla probando desde varias conexiones."""
        key = f"confirm-password:{account_id() or ''}"
        if recent_attempts(key) >= LOGIN_MAX_FAILURES:
            raise InputError("Demasiados intentos fallidos. Espera 10 minutos e inténtalo de nuevo.", status=429)
        if check_password(password, profile):
            return True
        too_many_reset_attempts(key, LOGIN_MAX_FAILURES)  # anota el fallo
        return False

    def handle_logout(self) -> None:
        # Borrar la cookie solo la quita de este navegador: ademas se anula en el servidor.
        session = self.read_session()
        if session and session[0] == account_id():
            with db_connection() as conn:
                conn.execute("DELETE FROM revoked_sessions WHERE expires_at < ?", (int(time.time()),))
                conn.execute("INSERT OR IGNORE INTO revoked_sessions VALUES (?, ?)", session[3:])
        payload = json.dumps({"ok": True}, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.clear_auth_cookie()
        self.end_headers()
        self.wfile.write(payload)

    # --- Perfil del usuario -------------------------------------------------
    def send_session_json(self, data: dict, username: str, version: int) -> None:
        """Responde JSON y renueva la cookie de sesion (cambio de usuario o de contraseña)."""
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_auth_cookie(username, version)
        self.end_headers()
        self.wfile.write(payload)

    def send_validation_error(self, errors: dict, message: str = "Revisa los datos") -> None:
        self.send_json({"ok": False, "message": message, "errors": errors}, status=400)

    def serve_profile_file(self, relative_path: str | None) -> None:
        """Foto de perfil o logo. El nombre del archivo cambia con cada subida, asi que se puede cachear."""
        if not relative_path:
            self.send_error(404, "Sin imagen")
            return
        file_path = attachment_file(relative_path).resolve()
        try:
            file_path.relative_to(user_path(PROFILE_FILES).resolve())
        except ValueError:
            self.send_error(404, "Sin imagen")
            return
        if not file_path.is_file():
            self.send_error(404, "Sin imagen")
            return
        payload = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", IMAGE_TYPES.get(file_path.suffix.lower(), "application/octet-stream"))
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "private, max-age=31536000, immutable")
        self.end_headers()
        self.wfile.write(payload)

    def update_profile(self, body: dict) -> None:
        clean, errors = validate_profile_data(body)
        if errors:
            self.send_validation_error(errors)
            return
        with db_connection() as conn:
            conn.execute(
                "UPDATE profile SET first_name=?, last_name=?, phone=?, updated_at=? WHERE id=1",
                (clean["first_name"], clean["last_name"], clean["phone"],
                 datetime.now().isoformat(timespec="seconds")),
            )
        self.send_json({"ok": True, "message": "Datos guardados.", "profile": build_profile_state()})

    def upload_profile_photo(self) -> None:
        try:
            _, files = parse_multipart(self)
            relative = save_profile_image("foto", files.get("photo"), MAX_PHOTO_BYTES, "La foto")
        except ValueError as error:
            self.send_validation_error({"photo": str(error)}, str(error))
            return
        with db_connection() as conn:
            old = conn.execute("SELECT photo FROM profile WHERE id=1").fetchone()
            conn.execute("UPDATE profile SET photo=? WHERE id=1", (relative,))
        delete_attachment(user_path(PROFILE_FILES), old["photo"] if old else None)
        self.send_json({"ok": True, "message": "Foto actualizada.", "profile": build_profile_state()})

    def delete_profile_photo(self) -> None:
        with db_connection() as conn:
            old = conn.execute("SELECT photo FROM profile WHERE id=1").fetchone()
            conn.execute("UPDATE profile SET photo=NULL WHERE id=1")
        delete_attachment(user_path(PROFILE_FILES), old["photo"] if old else None)
        self.send_json({"ok": True, "message": "Foto quitada.", "profile": build_profile_state()})

    def update_catalog(self, body: dict) -> None:
        try:
            change_catalog(body)
        except ValueError as error:
            self.send_validation_error({"form": str(error)}, str(error))
            return
        self.send_json({"ok": True, **build_catalog_state()})

    def update_preferences(self, body: dict) -> None:
        """Cambia solo lo que venga. navOrder vacio o null vuelve al orden normal."""
        hidden = body.get("hiddenViews")
        if "hiddenViews" in body and not (isinstance(hidden, list) and all(hideable_view(view) for view in hidden)):
            self.send_validation_error({"hiddenViews": "Sección del menú no válida"})
            return
        theme = body.get("theme")
        order = body.get("navOrder")
        if "theme" in body and theme not in UI_THEMES:
            self.send_validation_error({"theme": "Tema no válido"})
            return
        if "navOrder" in body and order and not valid_nav_order(order):
            self.send_validation_error({"navOrder": "Orden del menú no válido"})
            return
        labels: dict = {}
        if "viewLabels" in body:
            # Nombre e icono propios de las secciones que vienen con el sistema; vacio = el original.
            given = body.get("viewLabels")
            try:
                if not isinstance(given, dict):
                    raise ValueError("Nombre de sección no válido")
                for view, label in given.items():
                    if view not in HIDEABLE_VIEWS or not isinstance(label, dict):
                        raise ValueError("Sección del menú no válida")
                    entry = {}
                    if label.get("name"):
                        entry["name"] = clean_catalog_name(label["name"])
                        if len(entry["name"]) > 30:
                            raise ValueError("Usa un nombre de hasta 30 caracteres")
                    if label.get("icon"):
                        if label["icon"] not in PROJECT_ICONS:
                            raise ValueError("Elige un icono de la lista")
                        entry["icon"] = label["icon"]
                    if entry:
                        labels[view] = entry
            except ValueError as exc:
                self.send_validation_error({"viewLabels": str(exc)})
                return
        with db_connection() as conn:
            if "viewLabels" in body:
                set_setting(conn, "ui_view_labels", json.dumps(labels, ensure_ascii=False) if labels else None)
            if "theme" in body:
                set_setting(conn, "ui_theme", theme)
            if "navOrder" in body:
                set_setting(conn, "ui_nav_order", json.dumps(order) if order else None)
            if "hiddenViews" in body:
                views = list(dict.fromkeys(hidden))
                set_setting(conn, "ui_hidden_views", json.dumps({"views": views}) if views else None)
        self.send_json({"ok": True, "preferences": build_preferences()})

    def update_profile_login(self, body: dict) -> None:
        """Usuario y correo de inicio de sesion; se confirma con la contraseña actual."""
        profile = load_profile()
        username = str(body.get("username", "")).strip()
        email = str(body.get("email", "")).strip().lower()
        password = str(body.get("password", ""))
        errors: dict[str, str] = {}
        if not USERNAME_RE.match(username):
            errors["username"] = "Entre 3 y 40 caracteres: letras, números, punto, guion o guion bajo"
        if email and (len(email) > 120 or not EMAIL_RE.match(email)):
            errors["email"] = "Correo no válido"
        if not password:
            errors["password"] = "Confirma con tu contraseña actual"
        elif not errors and not self.confirm_password(password, profile):
            errors["password"] = "Contraseña incorrecta"
        if not errors and username == profile_username(profile) and email == (profile["email"] or ""):
            errors["form"] = "No cambiaste ni el usuario ni el correo."
        if not errors:
            errors = login_taken(username, email, exclude=account_id())
        if errors:
            self.send_validation_error(errors)
            return
        with db_connection() as conn:
            conn.execute(
                "UPDATE profile SET username=?, email=?, updated_at=? WHERE id=1",
                (username, email or None, datetime.now().isoformat(timespec="seconds")),
            )
        # El usuario va dentro de la cookie: se renueva para que esta sesion siga abierta.
        self.send_session_json(
            {"ok": True, "message": "Acceso actualizado. Úsalo la próxima vez que inicies sesión."},
            username,
            profile["session_version"],
        )

    def update_profile_password(self, body: dict) -> None:
        profile = load_profile()
        current = str(body.get("current", ""))
        new = str(body.get("new", ""))
        confirm = str(body.get("confirm", ""))
        errors: dict[str, str] = {}
        if not current:
            errors["current"] = "Escribe tu contraseña actual"
        elif not self.confirm_password(current, profile):
            errors["current"] = "Contraseña incorrecta"
        problem = new_password_error(new, current, (profile_username(profile), profile["email"] or ""))
        if problem:
            errors["new"] = problem
        if new != confirm:
            errors["confirm"] = "Las contraseñas no coinciden"
        if errors:
            self.send_validation_error(errors)
            return
        # Nueva version de sesion: las sesiones abiertas en otros equipos dejan de valer.
        version = int(profile["session_version"]) + 1
        with db_connection() as conn:
            conn.execute(
                "UPDATE profile SET password_hash=?, session_version=?, updated_at=? WHERE id=1",
                (hash_password(new), version, datetime.now().isoformat(timespec="seconds")),
            )
        self.send_session_json(
            {"ok": True, "message": "Contraseña actualizada. Las demás sesiones se cerraron."},
            profile_username(profile),
            version,
        )

    # --- Recuperacion de contraseña por correo ------------------------------
    def request_password_reset(self, body: dict) -> None:
        if too_many_reset_attempts(f"request:{self.client_ip()}", 5):
            self.send_json({"ok": False, "message": "Demasiados intentos. Espera unos minutos e inténtalo de nuevo."}, status=429)
            return
        identifier = str(body.get("identifier", "")).strip()[:120]
        found, account = find_account(identifier)
        with use_account(account):
            self.send_reset_link(found)
        # Misma respuesta siempre: no revela si el usuario o el correo existen.
        self.send_json(
            {
                "ok": True,
                "message": "Si los datos coinciden con tu cuenta y tiene un correo registrado, te enviamos un enlace para "
                f"cambiar la contraseña. Revisa tu bandeja y el spam. Vence en {RESET_TOKEN_MINUTES} minutos.",
            }
        )

    def send_reset_link(self, found: bool) -> None:
        profile = load_profile()
        email = (profile["email"] or "").strip()
        if found and EMAIL_RE.match(email):
            base = reset_base_url(self.headers.get("Host", ""))
            if not smtp_configured():
                print("Recuperacion de contraseña pedida, pero el envio de correos no esta configurado.")
            elif not base:
                print("Recuperacion de contraseña pedida, pero falta FINANZAS_PUBLIC_URL.")
            else:
                with db_connection() as conn:
                    token = create_reset_token(conn)
                if token:
                    name = profile["first_name"] or profile_username(profile)
                    # En segundo plano para que la respuesta tarde igual exista o no el usuario.
                    threading.Thread(
                        target=deliver_reset_email, args=(email, name, f"{base}/#reset={token}"), daemon=True
                    ).start()

    def check_password_reset(self, query: dict) -> None:
        token = (query.get("token") or [""])[0]
        self.send_json({"valid": account_for_token(token)[0]})

    def confirm_password_reset(self, body: dict) -> None:
        if too_many_reset_attempts(f"confirm:{self.client_ip()}", 20):
            self.send_json({"ok": False, "message": "Demasiados intentos. Espera unos minutos e inténtalo de nuevo."}, status=429)
            return
        token = str(body.get("token", ""))
        new = str(body.get("new", ""))
        confirm = str(body.get("confirm", ""))
        errors: dict[str, str] = {}
        found, account = account_for_token(token)
        with use_account(account):
            personal: tuple[str, ...] = ()
            if found:
                profile = load_profile()
                personal = (profile_username(profile), profile["email"] or "")
            problem = new_password_error(new, personal=personal)
            if problem:
                errors["new"] = problem
            if new != confirm:
                errors["confirm"] = "Las contraseñas no coinciden"
            if errors:
                self.send_validation_error(errors)
                return
            self.save_reset_password(token, new)

    def save_reset_password(self, token: str, new: str) -> None:
        profile = load_profile()
        with db_connection() as conn:
            row = find_reset_token(conn, token)
            if not row:
                self.send_json({"ok": False, "message": "El enlace no es válido o ya venció. Pide uno nuevo."}, status=400)
                return
            now = int(time.time())
            conn.execute("UPDATE password_resets SET used_at=? WHERE used_at IS NULL", (now,))
            # Nueva version de sesion: se cierran todas las sesiones abiertas.
            conn.execute(
                "UPDATE profile SET password_hash=?, session_version=?, updated_at=? WHERE id=1",
                (hash_password(new), int(profile["session_version"]) + 1, datetime.now().isoformat(timespec="seconds")),
            )
        self.send_json({"ok": True, "message": "Contraseña actualizada. Ya puedes iniciar sesión."})

    # --- Cuentas -----------------------------------------------------------
    def require_owner(self) -> bool:
        if account_id() is None:
            return True
        self.send_json({"ok": False, "message": "Solo el administrador puede hacer esto."}, status=403)
        return False

    def register_account(self, body: dict) -> None:
        if signup_mode() == "cerrado":
            self.send_json({"ok": False, "message": "El registro de cuentas está cerrado."}, status=403)
            return
        if too_many_reset_attempts(f"register:{self.client_ip()}", 8):
            self.send_json({"ok": False, "message": "Demasiados intentos. Espera unos minutos e inténtalo de nuevo."}, status=429)
            return
        first = " ".join(str(body.get("firstName", "")).split())[:60]
        last = " ".join(str(body.get("lastName", "")).split())[:60]
        email = str(body.get("email", "")).strip().lower()
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        errors: dict[str, str] = {}
        # Mismas reglas que "Mis datos": nombre y apellido son obligatorios.
        if len(first) < 2:
            errors["firstName"] = "Escribe tu nombre"
        if len(last) < 2:
            errors["lastName"] = "Escribe tu apellido"
        if len(email) > 120 or not EMAIL_RE.match(email):
            errors["email"] = "Escribe un correo válido, por ejemplo nombre@dominio.com"
        if not USERNAME_RE.match(username):
            errors["username"] = "Entre 3 y 40 caracteres: letras, números, punto, guion o guion bajo"
        problem = new_password_error(password, personal=(username, email))
        if problem:
            errors["password"] = problem
        if password != str(body.get("confirm", "")):
            errors["confirm"] = "Las contraseñas no coinciden"
        with _signup_lock:
            if not errors:
                errors = login_taken(username, email)
            if errors:
                self.send_validation_error(errors)
                return
            if len(list_accounts()) - 1 >= MAX_ACCOUNTS:
                self.send_json({"ok": False, "message": "Ya no hay cupo para más cuentas."}, status=403)
                return
            account = create_account(first, last, email, username, password)
        with use_account(account):
            self.send_session_json({"ok": True, "message": "Cuenta creada."}, username, 1)

    def update_signup_settings(self, body: dict) -> None:
        mode = body.get("mode")
        with db_connection() as conn:
            if mode is not None:
                if mode not in SIGNUP_MODES:
                    self.send_validation_error({"mode": "Opción no válida"})
                    return
                set_setting(conn, "signup_mode", mode)
        self.send_json({"ok": True, **build_accounts_state()})

    def update_account_status(self, body: dict) -> None:
        account = str(body.get("id", ""))
        if not account_exists(account):
            self.send_json({"ok": False, "message": "Esa cuenta no existe."}, status=404)
            return
        mark = accounts_root() / account / DISABLED_MARK
        if body.get("active"):
            mark.unlink(missing_ok=True)
        else:
            mark.write_text("", encoding="utf-8")
        self.send_json({"ok": True, **build_accounts_state()})

    def send_test_email(self) -> None:
        email = (load_profile()["email"] or "").strip()
        if not EMAIL_RE.match(email):
            self.send_json({"ok": False, "message": "Primero guarda tu correo en esta página."}, status=400)
            return
        try:
            send_email(
                email,
                "Correo de prueba de Finanzas Local",
                "Este es un correo de prueba. Si lo recibiste, la recuperación de contraseña por correo funciona.\n",
            )
        except Exception as error:
            self.send_json({"ok": False, "message": f"No se pudo enviar el correo: {error}"}, status=400)
            return
        self.send_json({"ok": True, "message": "Correo de prueba enviado. Revisa tu bandeja y el spam."})

    # --- Logo y color -------------------------------------------------------
    def update_brand_color(self, body: dict) -> None:
        color = str(body.get("color", "")).strip().lower()
        if not HEX_COLOR_RE.match(color):
            self.send_validation_error({"color": "Elige un color válido"})
            return
        with db_connection() as conn:
            set_setting(conn, BRAND_COLOR_KEY, color)
        self.send_json({"ok": True, "message": "Color guardado.", "brand": build_brand_state()})

    def upload_brand_logo(self) -> None:
        try:
            _, files = parse_multipart(self)
            relative = save_profile_image("logo", files.get("logo"), MAX_LOGO_BYTES, "El logo")
        except ValueError as error:
            self.send_validation_error({"logo": str(error)}, str(error))
            return
        with db_connection() as conn:
            old = get_setting(conn, BRAND_LOGO_KEY)
            set_setting(conn, BRAND_LOGO_KEY, relative)
        delete_attachment(user_path(PROFILE_FILES), old)
        self.send_json({"ok": True, "message": "Logo guardado.", "brand": build_brand_state()})

    def delete_brand_logo(self) -> None:
        with db_connection() as conn:
            old = get_setting(conn, BRAND_LOGO_KEY)
            set_setting(conn, BRAND_LOGO_KEY, None)
        delete_attachment(user_path(PROFILE_FILES), old)
        self.send_json({"ok": True, "message": "Logo quitado.", "brand": build_brand_state()})

    @with_session_account
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            if not self.require_auth(parsed.path):
                return
            maybe_auto_backup()
            self.handle_api_get(parsed.path, parse_qs(parsed.query))
            return
        self.serve_static(parsed.path)

    def reject_oversized_body(self) -> bool:
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            length = 0
        content_type = self.headers.get("Content-Type", "")
        if urlparse(self.path).path == "/api/backup/restore":
            limit = MAX_RESTORE_BYTES
        else:
            limit = MAX_UPLOAD_BYTES if content_type.startswith("multipart/form-data") else MAX_JSON_BYTES
        if length > limit:
            self.send_error(413, "El cuerpo de la solicitud es demasiado grande")
            return True
        return False

    @with_session_account
    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if not self.require_auth(parsed.path):
            return
        if self.reject_oversized_body():
            return
        if parsed.path == "/api/login":
            self.handle_login()
        elif parsed.path == "/api/logout":
            self.handle_logout()
        elif parsed.path == "/api/register":
            self.register_account(self.read_json())
        elif parsed.path == "/api/catalog":
            self.update_catalog(self.read_json())
        elif parsed.path == "/api/accounts/settings":
            if self.require_owner():
                self.update_signup_settings(self.read_json())
        elif parsed.path == "/api/accounts/status":
            if self.require_owner():
                self.update_account_status(self.read_json())
        elif parsed.path == "/api/profile/photo":
            self.upload_profile_photo()
        elif parsed.path == "/api/password-reset/request":
            self.request_password_reset(self.read_json())
        elif parsed.path == "/api/password-reset/confirm":
            self.confirm_password_reset(self.read_json())
        elif parsed.path == "/api/profile/test-email":
            self.send_test_email()
        elif parsed.path == "/api/backup/create":
            self.create_backup()
        elif parsed.path == "/api/backup/restore":
            self.restore_backup(parse_qs(parsed.query))
        elif parsed.path == "/api/brand/logo":
            self.upload_brand_logo()
        elif parsed.path == "/api/import":
            self.handle_import()
        elif parsed.path == "/api/monthly-control":
            self.update_monthly_control(self.read_json())
        elif parsed.path == "/api/imports/update":
            body = self.read_json()
            self.update_import(body)
        elif parsed.path == "/api/imports/skip-duplicates":
            self.skip_duplicates(self.read_json())
        elif parsed.path == "/api/imports/transfers":
            self.confirm_transfers(self.read_json())
        elif parsed.path == "/api/imports/account":
            self.move_imports(self.read_json())
        elif parsed.path == "/api/imports/commit":
            self.commit_imports(self.read_json())
        elif parsed.path == "/api/transactions":
            body, file = self.read_transaction_payload()
            self.create_transaction(body, file)
        elif parsed.path == "/api/transactions/delete":
            body = self.read_json()
            ids = body.get("ids")
            if not isinstance(ids, list):
                raise InputError("Elige al menos un movimiento para eliminar.")
            self.delete_transactions(ids)
        elif parsed.path.startswith("/api/transactions/") and parsed.path.endswith("/attachment"):
            transaction_id = parse_id_segment(parsed.path.split("/")[3])
            if transaction_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            _, file = self.read_transaction_payload()
            self.update_transaction_attachment(transaction_id, file)
        elif parsed.path == "/api/projects" or parsed.path.startswith("/api/projects/"):
            self.handle_projects("POST", parsed.path)
        elif parsed.path == "/api/wedding/expenses":
            body, file, initial_payment_file = self.read_wedding_expense_create_payload()
            self.create_wedding_expense(body, file, initial_payment_file)
        elif parsed.path == "/api/wedding/sample-data":
            self.load_wedding_sample_data()
        elif parsed.path.startswith("/api/wedding/expenses/") and parsed.path.endswith("/payments"):
            expense_id = parse_id_segment(parsed.path.split("/")[4])
            if expense_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            body, file = self.read_wedding_expense_payload()
            self.create_wedding_payment(expense_id, body, file)
        elif parsed.path.startswith("/api/wedding/expenses/") and parsed.path.endswith("/attachment"):
            expense_id = parse_id_segment(parsed.path.split("/")[4])
            if expense_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            _, file = self.read_wedding_expense_payload()
            self.update_wedding_attachment(expense_id, file)
        elif parsed.path.startswith("/api/wedding/payments/") and parsed.path.endswith("/attachment"):
            payment_id = parse_id_segment(parsed.path.split("/")[4])
            if payment_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            _, file = self.read_wedding_expense_payload()
            self.update_wedding_payment_attachment(payment_id, file)
        elif parsed.path == "/api/jobs":
            self.create_job(self.read_json())
        elif parsed.path.startswith("/api/jobs/payments/") and parsed.path.endswith("/attachment"):
            payment_id = parse_id_segment(parsed.path.split("/")[4])
            if payment_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            fields, file = self.read_wedding_expense_payload()
            self.update_job_payment_attachment(payment_id, fields, file)
        elif parsed.path.startswith("/api/jobs/payments/") and parsed.path.endswith("/deposit"):
            payment_id = parse_id_segment(parsed.path.split("/")[4])
            if payment_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.deposit_job_payment(payment_id, self.read_json())
        elif parsed.path.startswith("/api/jobs/") and parsed.path.endswith("/payments"):
            job_id = parse_id_segment(parsed.path.split("/")[3])
            if job_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            body, file = self.read_wedding_expense_payload()
            self.create_job_payment(job_id, body, file)
        elif parsed.path == "/api/debts":
            self.create_debt(self.read_json())
        elif parsed.path.startswith("/api/debts/payments/") and parsed.path.endswith("/attachment"):
            payment_id = parse_id_segment(parsed.path.split("/")[4])
            if payment_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            fields, file = self.read_wedding_expense_payload()
            self.update_debt_payment_attachment(payment_id, fields, file)
        elif parsed.path.startswith("/api/debts/") and parsed.path.endswith("/payments"):
            debt_id = parse_id_segment(parsed.path.split("/")[3])
            if debt_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            body, file = self.read_wedding_expense_payload()
            self.create_debt_payment(debt_id, body, file)
        elif parsed.path == "/api/ahorros":
            self.create_ahorro(self.read_json())
        elif parsed.path.startswith("/api/ahorros/") and parsed.path.endswith("/movements"):
            ahorro_id = parse_id_segment(parsed.path.split("/")[3])
            if ahorro_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            body, file = self.read_wedding_expense_payload()
            self.create_ahorro_movement(ahorro_id, body, file)
        elif parsed.path == "/api/house/payments":
            body, file = self.read_wedding_expense_payload()
            self.create_house_payment(body, file)
        elif parsed.path.startswith("/api/house/payments/") and parsed.path.endswith("/attachment"):
            payment_id = parse_id_segment(parsed.path.split("/")[4])
            if payment_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            _, file = self.read_wedding_expense_payload()
            self.update_house_attachment(payment_id, file)
        elif parsed.path == "/api/recurring/expenses":
            self.create_recurring_expense(self.read_json())
        elif parsed.path.startswith("/api/recurring/expenses/") and parsed.path.endswith("/toggle-paid"):
            expense_id = parse_id_segment(parsed.path.split("/")[4])
            if expense_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.toggle_recurring_paid(expense_id, self.read_json())
        elif parsed.path.startswith("/api/papelera/transactions/") and parsed.path.endswith("/restore"):
            trash_id = parse_id_segment(parsed.path.split("/")[4])
            if trash_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.restore_transaction_trash(trash_id)
        elif parsed.path.startswith("/api/papelera/debts/") and parsed.path.endswith("/restore"):
            trash_id = parse_id_segment(parsed.path.split("/")[4])
            if trash_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.restore_debt_trash(trash_id)
        elif parsed.path.startswith("/api/papelera/ahorros/") and parsed.path.endswith("/restore"):
            trash_id = parse_id_segment(parsed.path.split("/")[4])
            if trash_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.restore_ahorro_trash(trash_id)
        else:
            self.send_error(404)

    @with_session_account
    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        if not self.require_auth(parsed.path):
            return
        if self.reject_oversized_body():
            return
        if parsed.path == "/api/profile":
            self.update_profile(self.read_json())
        elif parsed.path == "/api/preferences":
            self.update_preferences(self.read_json())
        elif parsed.path == "/api/profile/login":
            self.update_profile_login(self.read_json())
        elif parsed.path == "/api/profile/password":
            self.update_profile_password(self.read_json())
        elif parsed.path == "/api/brand":
            self.update_brand_color(self.read_json())
        elif parsed.path == "/api/monthly-control":
            self.update_monthly_control(self.read_json())
        elif parsed.path.startswith("/api/transactions/"):
            transaction_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if transaction_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            body = self.read_json()
            self.update_transaction(transaction_id, body)
        elif parsed.path.startswith("/api/projects/"):
            self.handle_projects("PUT", parsed.path)
        elif parsed.path == "/api/wedding/budget":
            body = self.read_json()
            self.update_wedding_budget(body)
        elif parsed.path == "/api/house/settings":
            body = self.read_json()
            self.update_house_settings(body)
        elif parsed.path.startswith("/api/wedding/payments/"):
            payment_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if payment_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.update_wedding_payment(payment_id, self.read_json())
        elif parsed.path.startswith("/api/wedding/expenses/"):
            expense_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if expense_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.update_wedding_expense(expense_id, self.read_json())
        elif parsed.path.startswith("/api/jobs/payments/"):
            payment_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if payment_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.update_job_payment(payment_id, self.read_json())
        elif parsed.path.startswith("/api/jobs/"):
            job_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if job_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.update_job(job_id, self.read_json())
        elif parsed.path.startswith("/api/debts/"):
            debt_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if debt_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.update_debt(debt_id, self.read_json())
        elif parsed.path.startswith("/api/ahorros/"):
            ahorro_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if ahorro_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.update_ahorro(ahorro_id, self.read_json())
        elif parsed.path.startswith("/api/recurring/expenses/"):
            expense_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if expense_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.update_recurring_expense(expense_id, self.read_json())
        else:
            self.send_error(404)

    @with_session_account
    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        if not self.require_auth(parsed.path):
            return
        if parsed.path == "/api/profile/photo":
            self.delete_profile_photo()
        elif parsed.path == "/api/backup/file":
            self.delete_backup_file(parse_qs(parsed.query))
        elif parsed.path == "/api/brand/logo":
            self.delete_brand_logo()
        elif parsed.path.startswith("/api/imports/"):
            import_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if import_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.delete_import(import_id)
        elif parsed.path == "/api/imports":
            scope, params = import_scope(parse_qs(parsed.query).get("debtId", [None])[0])
            with db_connection() as conn:
                conn.execute(
                    f"DELETE FROM imports WHERE action NOT IN ('Registrado', 'Ignorar / transferencia'){scope}",
                    params,
                )
            self.send_json({"ok": True})
        elif parsed.path.startswith("/api/transactions/"):
            transaction_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if transaction_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.delete_transaction(transaction_id)
        elif parsed.path.startswith("/api/wedding/payments/"):
            payment_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if payment_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.delete_wedding_payment(payment_id)
        elif parsed.path.startswith("/api/wedding/expenses/"):
            expense_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if expense_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.delete_wedding_expense(expense_id)
        elif parsed.path.startswith("/api/jobs/payments/"):
            payment_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if payment_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            month = parse_qs(parsed.query).get("month", [current_month()])[0]
            self.delete_job_payment(payment_id, month)
        elif parsed.path.startswith("/api/projects/"):
            self.handle_projects("DELETE", parsed.path)
        elif parsed.path.startswith("/api/jobs/"):
            job_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if job_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            month = parse_qs(parsed.query).get("month", [current_month()])[0]
            self.delete_job(job_id, month)
        elif parsed.path.startswith("/api/debts/"):
            # Solo /api/debts/{id}: el numero de otra ruta no es el de una deuda.
            debt_id = parse_id_segment(parsed.path.removeprefix("/api/debts/"))
            if debt_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.delete_debt(debt_id)
        elif parsed.path.startswith("/api/ahorros/"):
            ahorro_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if ahorro_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.delete_ahorro(ahorro_id)
        elif parsed.path.startswith("/api/house/payments/"):
            payment_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if payment_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.delete_house_payment(payment_id)
        elif parsed.path.startswith("/api/recurring/expenses/"):
            expense_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if expense_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.delete_recurring_expense(expense_id)
        elif parsed.path == "/api/papelera":
            self.empty_papelera()
        elif parsed.path.startswith("/api/papelera/transactions/"):
            trash_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if trash_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.purge_transaction_trash(trash_id)
        elif parsed.path.startswith("/api/papelera/debts/"):
            trash_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if trash_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.purge_debt_trash(trash_id)
        elif parsed.path.startswith("/api/papelera/ahorros/"):
            trash_id = parse_id_segment(parsed.path.rsplit("/", 1)[-1])
            if trash_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.purge_ahorro_trash(trash_id)
        else:
            self.send_error(404)

    def handle_api_get(self, path: str, query: dict) -> None:
        if path == "/api/session":
            user = self.current_user()
            self.send_json({"authenticated": bool(user), "user": user})
        elif path == "/api/profile":
            self.send_json(build_profile_state())
        elif path == "/api/profile/photo":
            self.serve_profile_file(load_profile()["photo"])
        elif path == "/api/catalog":
            self.send_json(build_catalog_state())
        elif path == "/api/register/status":
            self.send_json({"mode": signup_mode()})
        elif path == "/api/accounts":
            if self.require_owner():
                self.send_json(build_accounts_state())
        elif path == "/api/password-reset/status":
            self.send_json({"enabled": smtp_configured()})
        elif path == "/api/password-reset/check":
            self.check_password_reset(query)
        elif path == "/api/backup/status":
            self.send_json(build_backup_state())
        elif path == "/api/backup/export":
            self.export_backup()
        elif path == "/api/backup/file":
            self.serve_backup_file(query)
        elif path == "/api/brand":
            self.send_json(build_brand_state())
        elif path == "/api/brand/logo":
            with db_connection() as conn:
                self.serve_profile_file(get_setting(conn, BRAND_LOGO_KEY))
        elif path == "/api/meta":
            catalog = load_catalog()
            self.send_json(
                {
                    "accounts": catalog["accounts"],
                    "roles": catalog["roles"],
                    "banks": user_banks(catalog),
                    "setupDone": catalog["setupDone"],
                    "incomeCategories": catalog["income"],
                    "expenseCategories": catalog["expense"],
                    "savingsCategories": savings_categories(),
                    "transferCategories": TRANSFER_CATEGORIES,
                    "categories": CATEGORIES,
                    "transactionTypes": TRANSACTION_TYPES,
                    "latestMonth": current_month(),
                }
            )
        elif path == "/api/imports":
            scope, params = import_scope(query.get("debtId", [None])[0])
            with db_connection() as conn:
                pending = pending_imports(conn, scope, params)
                rules = saved_dict(conn, RULES_SETTING)
            for row in pending:
                key = row["rule_key"] or import_rule_key(row)
                rule = None if generic_description(key) else rules.get(key)
                current = {"type": row["suggested_type"], "category": row["suggested_category"]}
                row["remembered"] = not row["edited"] and rule == current
            self.send_json(pending)
        elif path == "/api/transactions":
            with db_connection() as conn:
                rows = conn.execute("SELECT * FROM transactions ORDER BY date DESC, id DESC").fetchall()
            self.send_json([rowdict(row) for row in rows])
        elif path == "/api/transactions/export":
            month = query.get("month", [datetime.now().strftime("%Y-%m")])[0]
            self.serve_transactions_export(month)
        elif path.startswith("/api/transactions/"):
            if path.endswith("/attachment"):
                transaction_id = int(path.split("/")[3])
                self.serve_attachment("transactions", transaction_id)
            else:
                transaction_id = int(path.rsplit("/", 1)[-1])
                with db_connection() as conn:
                    row = conn.execute("SELECT * FROM transactions WHERE id=?", (transaction_id,)).fetchone()
                    linked = linked_payment(conn, transaction_id)
                if row is None:
                    self.send_error(404, "Movimiento no encontrado")
                else:
                    self.send_json({
                        **rowdict(row),
                        "category_locked": bool(linked) or category_locked(row),
                        "type_locked": bool(linked) and linked["type"] == row["type"],
                        "linked_section": linked["section"] if linked else None,
                    })
        elif path == "/api/monthly-control":
            month = query.get("month", [datetime.now().strftime("%Y-%m")])[0]
            self.send_json(build_monthly_control(month))
        elif path == "/api/dashboard":
            month = query.get("month", [datetime.now().strftime("%Y-%m")])[0]
            self.send_json(build_dashboard(month))
        elif path == "/api/sales/export":
            month = query.get("month", [datetime.now().strftime("%Y-%m")])[0]
            self.serve_sales_export(month)
        elif path == "/api/exchange-rate":
            self.send_json(fetch_usd_gtq_rate())
        elif path == "/api/projects" or path.startswith("/api/projects/"):
            self.handle_projects("GET", path)
        elif path == "/api/wedding/state":
            self.send_json(build_wedding_state())
        elif path == "/api/wedding/export":
            self.serve_wedding_export()
        elif path.startswith("/api/wedding/expenses/") and path.endswith("/attachment"):
            expense_id = int(path.split("/")[4])
            self.serve_attachment("wedding_expenses", expense_id)
        elif path.startswith("/api/wedding/payments/") and path.endswith("/attachment"):
            payment_id = int(path.split("/")[4])
            self.serve_attachment("wedding_payments", payment_id)
        elif path == "/api/jobs/state":
            self.send_json(build_jobs_state(query.get("month", [current_month()])[0]))
        elif path == "/api/jobs/export":
            self.serve_jobs_export(query.get("month", [current_month()])[0])
        elif path.startswith("/api/jobs/payments/") and path.endswith("/attachment"):
            payment_id = parse_id_segment(path.split("/")[4])
            if payment_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.serve_attachment("job_payments", payment_id)
        elif path == "/api/debts/state":
            month = query.get("month", [current_month()])[0]
            self.send_json(build_debts_state(month))
        elif path == "/api/debts/export":
            month = query.get("month", [current_month()])[0]
            self.serve_debts_export(month)
        elif path.startswith("/api/debts/payments/") and path.endswith("/attachment"):
            payment_id = int(path.split("/")[4])
            self.serve_attachment("debt_payments", payment_id)
        elif path.startswith("/api/debts/") and path.endswith("/transactions"):
            debt_id = int(path.split("/")[3])
            self.serve_debt_transactions(debt_id)
        elif path == "/api/ahorros/state":
            self.send_json(build_ahorros_state())
        elif path == "/api/ahorros/export":
            self.serve_ahorros_export()
        elif path.startswith("/api/ahorros/") and path.endswith("/export"):
            ahorro_id = parse_id_segment(path.split("/")[3])
            if ahorro_id is None:
                self.send_error(400, "Identificador invalido en la URL")
                return
            self.serve_ahorro_movements_export(ahorro_id)
        elif path == "/api/papelera":
            self.send_json(build_papelera_state())
        elif path == "/api/house/state":
            month = query.get("month", [datetime.now().strftime("%Y-%m")])[0]
            self.send_json(build_house_state(month))
        elif path == "/api/house/export":
            month = query.get("month", [datetime.now().strftime("%Y-%m")])[0]
            self.serve_house_export(month)
        elif path.startswith("/api/house/payments/") and path.endswith("/attachment"):
            payment_id = int(path.split("/")[4])
            self.serve_attachment("house_payments", payment_id)
        elif path == "/api/recurring/state":
            month = query.get("month", [datetime.now().strftime("%Y-%m")])[0]
            self.send_json(build_recurring_state(month))
        elif path == "/api/dashboard/due-soon":
            try:
                window_days = int(query.get("days", ["15"])[0])
            except ValueError:
                window_days = 15
            self.send_json(build_due_soon_state(window_days))
        elif path == "/api/reports":
            self.send_json(build_reports(**report_filters(query)))
        elif path == "/api/reports/export":
            file_format = query.get("format", ["csv"])[0].lower()
            self.serve_report_export(build_reports(**report_filters(query)), file_format)
        else:
            self.send_error(404)

    def skip_duplicates(self, body: dict) -> None:
        """Quita de la bandeja lo marcado como posible duplicado; lo ya registrado no se toca."""
        scope, params = import_scope(body.get("debtId"))
        with db_connection() as conn:
            repeated = [row["id"] for row in pending_imports(conn, scope, params) if row.get("duplicate")]
            conn.executemany("DELETE FROM imports WHERE id=?", [(import_id,) for import_id in repeated])
        self.send_json({"ok": True, "count": len(repeated)})

    def confirm_transfers(self, body: dict) -> None:
        """La persona confirmo que esas filas son traslados. Lo ya registrado cambia hasta que se importe."""
        wanted = {str(value) for value in body.get("ids") or []}
        marked: set[int] = set()
        with db_connection() as conn:
            for row in pending_imports(conn, " AND debt_id IS NULL", ()):
                match = row.get("transfer")
                if not match or str(row["id"]) not in wanted or row["id"] in marked:
                    continue
                both = [(row["id"], match["id"] if match["registered"] else None)]
                if not match["registered"]:
                    both.append((match["id"], None))
                for import_id, transaction_id in both:
                    conn.execute(
                        "UPDATE imports SET suggested_type=?, suggested_category=?, transfer_match=?, edited=1 WHERE id=?",
                        (*OWN_TRANSFER, transaction_id, import_id),
                    )
                    marked.add(import_id)
        self.send_json({"ok": True, "count": len(marked)})

    def move_imports(self, body: dict) -> None:
        """Pasa lo pendiente de la bandeja de cuentas a otra cuenta, sin volver a subir el archivo."""
        account = str((body or {}).get("account") or "")
        if account not in load_catalog()["accounts"]:
            self.send_json({"ok": False, "message": "Elige una de tus cuentas."}, status=400)
            return
        scope, params = import_scope("none")
        with db_connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM imports WHERE action NOT IN ('Registrado', 'Ignorar / transferencia'){scope}",
                params,
            ).fetchall()
        if "USD" in account.upper() and any(row["usd_amount"] is None for row in rows):
            message = "Para una cuenta en dólares, limpia la bandeja y vuelve a subir el archivo."
            self.send_json({"ok": False, "message": message}, status=400)
            return
        bank = account.split(" - ")[0] if " - " in account else bank_from_account(account)
        product = infer_product(account)
        changes = []
        for row in rows:
            category = row["suggested_category"]
            # La categoria del sueldo depende de la cuenta; lo demas se deja como esta.
            if row["suggested_type"] == "Ingreso" and SALARY_RE.search(plain_header(row["description"]).upper()):
                category = import_category("Ingreso", row["description"], row["amount"], account)
            changes.append((account, bank, product, category, row["id"]))
        with db_connection() as conn:
            conn.executemany(
                "UPDATE imports SET account=?, bank=?, product=?, suggested_category=? WHERE id=?", changes
            )
        self.send_json({"ok": True, "count": len(changes)})

    def handle_import(self) -> None:
        fields, files = parse_multipart(self)
        bank = fields.get("bank", "GYT")
        account = valid_account(fields.get("account") or role_account("main"))
        product = fields.get("product") or infer_product(account)
        debt_id_raw = fields.get("debtId") or fields.get("debt_id")
        try:
            debt_id = int(debt_id_raw) if debt_id_raw not in (None, "") else None
        except (TypeError, ValueError):
            debt_id = None
        if debt_id is not None:
            product = "Tarjeta de credito"
            with db_connection() as conn:
                if not conn.execute("SELECT 1 FROM debts WHERE id=?", (debt_id,)).fetchone():
                    raise InputError("Esa tarjeta ya no existe.")
        try:
            exchange_rate = float(fields.get("exchangeRate") or DEFAULT_USD_GTQ_RATE)
        except (TypeError, ValueError):
            exchange_rate = DEFAULT_USD_GTQ_RATE
        if exchange_rate <= 0:
            exchange_rate = DEFAULT_USD_GTQ_RATE
        if "file" not in files:
            self.send_error(400, "Falta archivo")
            return
        file = files["file"]
        name = file["filename"]
        data = file["data"]

        def refuse(message: str, status: int = 422) -> None:
            self.send_json({"ok": False, "message": message}, status=status)

        report: dict = {}
        is_table = Path(name).suffix.lower() != ".pdf"
        if not is_table:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
                tmp.write(data)
                tmp_path = Path(tmp.name)
            try:
                printed = extract_pdf_text(tmp_path)
                if message := wrong_place(printed, debt_id is not None, account):
                    refuse(message)
                    return
                if debt_id is None and not fields.get("anyBank"):
                    if question := other_bank_answer(statement_bank(printed), account):
                        self.send_json(question)
                        return
                rows = parse_pdf_upload(
                    tmp_path, name, bank, product, account, exchange_rate, keep_account=debt_id is None, report=report
                )
            except Exception as error:
                # Sin esto la conexion se cortaba y la pantalla no decia por que.
                print(f"No se pudo leer un PDF de estado de cuenta: {type(error).__name__}: {error}")
                if pdf_needs_password(tmp_path):
                    refuse("Este PDF tiene contraseña. Ábrelo con tu clave, guárdalo sin contraseña "
                           "(Imprimir > Guardar como PDF) y súbelo de nuevo.")
                else:
                    refuse("No se pudo leer este PDF: puede estar dañado o incompleto. Descárgalo otra vez "
                           "de tu banco o prueba con Excel o CSV.")
                return
            finally:
                tmp_path.unlink(missing_ok=True)
        else:
            try:
                table = read_statement_table(data, name)
            except ValueError as error:
                refuse(str(error))
                return
            if not table:
                refuse("El archivo está vacío.")
                return
            header_index = find_header_row(table)
            headers = table[header_index]
            if debt_id is None and not fields.get("anyBank"):
                top = "\n".join(" ".join(row) for row in table[: header_index + 1])
                if question := other_bank_answer(statement_bank(top), account):
                    self.send_json(question)
                    return
            if not table[header_index + 1 :]:
                refuse("El archivo no tiene movimientos. Revisa el período que elegiste al descargarlo.")
                return
            signature = table_signature(headers)
            scope_key = mapping_key(signature, account, debt_id)
            chosen = fields.get("mapping")
            mapping = suggested = None
            if chosen:
                try:
                    mapping = clean_mapping(json.loads(chosen), len(headers))
                except ValueError:
                    mapping = None
                if not mapping:
                    refuse("Marca al menos la fecha, la descripción y el monto.", 400)
                    return
            elif not fields.get("remap"):
                with db_connection() as conn:
                    saved = saved_dict(conn, MAPPING_SETTING)
                mapping, suggested = recall_mapping(saved, signature, scope_key, len(headers))
            rows = []
            if mapping:
                bank_name = account.split(" - ")[0] if " - " in account else bank_from_account(account)
                rows = table_rows(
                    table, header_index, mapping, name, bank_name, product, account, exchange_rate,
                    accounts=load_catalog()["accounts"] if debt_id is None else None, report=report,
                )
                if rows and debt_id is None:
                    printed = "\n".join(" ".join(row) for row in table[header_index + 1:] if not row[0][:1].isdigit())
                    check_statement_totals(rows, printed, report, balances=False)
            if not rows and not chosen:
                guess = suggested or guess_columns(headers)
                guess["positive"] = "expense" if product == "Tarjeta de credito" else "income"
                self.send_json(
                    {
                        "ok": True,
                        "needsMapping": True,
                        "columns": headers,
                        "sample": table[header_index + 1 : header_index + 6],
                        "guess": mapping or guess,
                    }
                )
                return
            if not rows:
                refuse("Con esas columnas no se encontró ningún movimiento. Revisa cuál es la fecha y cuál el monto.")
                return
            if chosen:
                remember_mapping(scope_key, mapping)
        if not rows:
            refuse("No se detectaron movimientos en el PDF. Si tu banco permite descargar Excel o CSV, prueba con ese archivo.")
            return
        for row in rows:
            row["debt_id"] = debt_id
        count = save_imports(rows)
        self.send_json({"ok": True, "count": count, "table": is_table, "notices": import_notices(report)})

    def read_wedding_expense_payload(self) -> tuple[dict, dict | None]:
        content_type = self.headers.get("Content-Type", "")
        if content_type.startswith("multipart/form-data"):
            fields, files = parse_multipart(self)
            return check_input(fields), check_attachment(files.get("attachment"))
        return self.read_json(), None

    def read_wedding_expense_create_payload(self) -> tuple[dict, dict | None, dict | None]:
        content_type = self.headers.get("Content-Type", "")
        if content_type.startswith("multipart/form-data"):
            fields, files = parse_multipart(self)
            return (
                check_input(fields),
                check_attachment(files.get("attachment")),
                check_attachment(files.get("initialPaymentAttachment")),
            )
        return self.read_json(), None, None

    def read_transaction_payload(self) -> tuple[dict, dict | None]:
        content_type = self.headers.get("Content-Type", "")
        if content_type.startswith("multipart/form-data"):
            fields, files = parse_multipart(self)
            return check_input(fields), check_attachment(files.get("attachment"))
        return self.read_json(), None

    def update_monthly_control(self, body: dict) -> None:
        month = str(body.get("month") or datetime.now().strftime("%Y-%m"))
        if not re.match(r"^\d{4}-\d{2}$", month):
            self.send_error(400, "Mes invalido")
            return
        try:
            amount = float(body.get("amount") or 0)
        except (TypeError, ValueError):
            self.send_error(400, "Monto invalido")
            return
        if amount < 0:
            self.send_error(400, "El monto no puede ser negativo")
            return
        updated_at = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            updated = conn.execute(
                "UPDATE monthly_budgets SET amount = ?, updated_at = ? WHERE month = ?",
                (amount, updated_at, month),
            ).rowcount
            if not updated:
                conn.execute(
                    "INSERT INTO monthly_budgets (month, amount, updated_at) VALUES (?, ?, ?)",
                    (month, amount, updated_at),
                )
        self.send_json(build_monthly_control(month))
    def update_import(self, body: dict) -> None:
        allowed = {"suggested_type", "suggested_category", "account", "action", "notes"}
        updates = {k: v for k, v in body.items() if k in allowed}
        if not re.fullmatch(r"\d{1,12}", str(body.get("id"))):
            raise InputError("Ese movimiento ya no está en la bandeja.")
        import_id = int(body["id"])
        if updates.get("suggested_type", "Gasto") not in TRANSACTION_TYPES:
            raise InputError("Elige un tipo de movimiento de la lista.")
        if "account" in updates and updates["account"] not in load_catalog()["accounts"]:
            raise InputError("Elige una de tus cuentas.")
        rate = optional_float(body.get("exchange_rate"))
        with db_connection() as conn:
            row = conn.execute("SELECT * FROM imports WHERE id=?", (import_id,)).fetchone()
            usd_amount = row["usd_amount"] if row else None
            if updates.get("suggested_type") == "Venta USD" and not (usd_amount and rate and rate > 0):
                self.send_json(
                    {"ok": False, "message": "Una venta necesita el monto en dólares y el tipo de cambio."}, status=400
                )
                return
            # En movimientos en dolares, el tipo de cambio decide los quetzales.
            if usd_amount and rate and rate > 0:
                updates["amount"] = round(usd_amount * rate, 2)
            if updates:
                assignments = ", ".join(f"{key}=?" for key in updates)
                conn.execute(f"UPDATE imports SET {assignments} WHERE id=?", [*updates.values(), import_id])
            also, remembered, alone = 0, False, False
            if row and {"suggested_type", "suggested_category"} & set(updates):
                # La clave sale de como venia la fila, antes de la correccion.
                key = row["rule_key"] or import_rule_key(row)
                conn.execute("UPDATE imports SET rule_key=?, edited=1, transfer_match=NULL WHERE id=?", (key, import_id))
                changed = conn.execute("SELECT * FROM imports WHERE id=?", (import_id,)).fetchone()
                # Una venta no se repite sola: cada una tiene su propio tipo de cambio.
                if generic_description(key):
                    alone = True
                elif changed["suggested_type"] != "Venta USD":
                    also, remembered = remember_correction(conn, key, changed), True
        self.send_json({"ok": True, "amount": updates.get("amount"), "also": also, "remembered": remembered, "alone": alone})

    def delete_import(self, import_id: int) -> None:
        with db_connection() as conn:
            cursor = conn.execute("DELETE FROM imports WHERE id=?", (import_id,))
        if cursor.rowcount == 0:
            self.send_error(404, "Registro no encontrado")
        else:
            self.send_json({"ok": True})

    def delete_transaction(self, transaction_id: int) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            row = conn.execute(
                "SELECT * FROM transactions WHERE id=?",
                (transaction_id,),
            ).fetchone()
            payment_row = conn.execute(
                "SELECT * FROM debt_payments WHERE transaction_id=?",
                (transaction_id,),
            ).fetchone()
            if row is None:
                self.send_error(404, "Movimiento no encontrado")
                return
            self._remove_job_deposits(conn, [transaction_id], now)
            tx_trash_ids = self._archive_transactions(conn, [row], now)
            if payment_row:
                self._archive_debt_payments(
                    conn, [payment_row], now, tx_trash_id_by_original=tx_trash_ids
                )
            conn.execute("DELETE FROM transactions WHERE id=?", (transaction_id,))
            deltas: dict[int, float] = {}
            usd_deltas: dict[int, float] = {}
            if row["debt_id"] is not None:
                deltas[row["debt_id"]] = deltas.get(row["debt_id"], 0) - self._debt_delta(row["type"], row["amount"])
            if payment_row:
                if payment_row["currency"] == "USD":
                    usd_deltas[payment_row["debt_id"]] = usd_deltas.get(payment_row["debt_id"], 0) + payment_row["amount"]
                else:
                    deltas[payment_row["debt_id"]] = deltas.get(payment_row["debt_id"], 0) + payment_row["amount"]
                conn.execute("DELETE FROM debt_payments WHERE id=?", (payment_row["id"],))
            self._adjust_debt_balances(conn, deltas)
            self._adjust_debt_usd_balances(conn, usd_deltas)
        # Deshacer devuelve tambien el pago de Casa, Boda o Trabajos que venia con el movimiento.
        self.send_json({"ok": True, "undo": {"kind": "transactions", "trashIds": list(tx_trash_ids.values())}})

    def _remove_job_deposits(self, conn: sqlite3.Connection, payment_tx_ids: list[int], now: str) -> None:
        """Al quitar el ingreso de un pago de Trabajos, su deposito al ahorro se va a la Papelera tambien."""
        placeholders = ",".join("?" * len(payment_tx_ids))
        deposit_ids = [
            row["ahorro_transaction_id"]
            for row in conn.execute(
                f"""
                SELECT ahorro_transaction_id FROM job_payments
                WHERE transaction_id IN ({placeholders}) AND ahorro_transaction_id IS NOT NULL
                """,
                payment_tx_ids,
            ).fetchall()
        ]
        if not deposit_ids:
            return
        deposit_placeholders = ",".join("?" * len(deposit_ids))
        rows = conn.execute(
            f"SELECT * FROM transactions WHERE id IN ({deposit_placeholders})", deposit_ids
        ).fetchall()
        if rows:
            self._archive_transactions(conn, rows, now)
            conn.execute(f"DELETE FROM transactions WHERE id IN ({deposit_placeholders})", deposit_ids)

    def delete_transactions(self, transaction_ids: list) -> None:
        ids = [int(item) for item in transaction_ids if str(item).isdigit()]
        if not ids:
            self.send_error(400, "No hay movimientos seleccionados")
            return
        now = datetime.now().isoformat(timespec="seconds")
        placeholders = ",".join("?" for _ in ids)
        with db_connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM transactions WHERE id IN ({placeholders})",
                ids,
            ).fetchall()
            payment_rows = conn.execute(
                f"SELECT * FROM debt_payments WHERE transaction_id IN ({placeholders})",
                ids,
            ).fetchall()
            count = len(rows)
            self._remove_job_deposits(conn, ids, now)
            # Un deposito elegido junto con su ingreso ya se archivo en la linea anterior.
            rows = [row for row in rows if conn.execute("SELECT 1 FROM transactions WHERE id=?", (row["id"],)).fetchone()]
            tx_trash_ids = self._archive_transactions(conn, rows, now)
            if payment_rows:
                self._archive_debt_payments(
                    conn, payment_rows, now, tx_trash_id_by_original=tx_trash_ids
                )
            conn.execute(f"DELETE FROM transactions WHERE id IN ({placeholders})", ids)
            debt_deltas: dict[int, float] = {}
            debt_usd_deltas: dict[int, float] = {}
            for row in rows:
                if row["debt_id"] is None:
                    continue
                debt_deltas[row["debt_id"]] = debt_deltas.get(row["debt_id"], 0) - self._debt_delta(
                    row["type"], row["amount"]
                )
            for payment_row in payment_rows:
                if payment_row["currency"] == "USD":
                    debt_usd_deltas[payment_row["debt_id"]] = (
                        debt_usd_deltas.get(payment_row["debt_id"], 0) + payment_row["amount"]
                    )
                else:
                    debt_deltas[payment_row["debt_id"]] = (
                        debt_deltas.get(payment_row["debt_id"], 0) + payment_row["amount"]
                    )
            if payment_rows:
                payment_placeholders = ",".join("?" for _ in payment_rows)
                conn.execute(
                    f"DELETE FROM debt_payments WHERE id IN ({payment_placeholders})",
                    [p["id"] for p in payment_rows],
                )
            self._adjust_debt_balances(conn, debt_deltas)
            self._adjust_debt_usd_balances(conn, debt_usd_deltas)
        self.send_json(
            {"ok": True, "count": count, "undo": {"kind": "transactions", "trashIds": list(tx_trash_ids.values())}}
        )

    @staticmethod
    def _debt_delta(tx_type: str, amount: float) -> float:
        """Effect on a debt's current_balance from adding this transaction."""
        amount = float(amount or 0)
        if tx_type == "Gasto":
            return amount
        if tx_type in ("Transferencia", "Ingreso"):
            return -amount
        return 0

    @staticmethod
    def _adjust_debt_balances(conn: sqlite3.Connection, deltas: dict[int, float]) -> None:
        for debt_id, delta in deltas.items():
            if not delta:
                continue
            debt = conn.execute("SELECT current_balance FROM debts WHERE id=?", (debt_id,)).fetchone()
            if debt:
                new_balance = max(float(debt["current_balance"] or 0) + delta, 0)
                conn.execute("UPDATE debts SET current_balance=? WHERE id=?", (new_balance, debt_id))

    @staticmethod
    def _adjust_debt_usd_balances(conn: sqlite3.Connection, deltas: dict[int, float]) -> None:
        for debt_id, delta in deltas.items():
            if not delta:
                continue
            debt = conn.execute("SELECT balance_usd FROM debts WHERE id=?", (debt_id,)).fetchone()
            if debt:
                new_balance = max(float(debt["balance_usd"] or 0) + delta, 0)
                conn.execute("UPDATE debts SET balance_usd=? WHERE id=?", (new_balance, debt_id))

    @staticmethod
    def _archive_transactions(
        conn: sqlite3.Connection,
        rows,
        deleted_at: str,
        reason: str = "manual",
        source_debt_trash_id: int | None = None,
        source_ahorro_trash_id: int | None = None,
    ) -> dict[int, int]:
        """Copy full transaction rows into transactions_trash before deleting them.

        El pago de Casa, Boda o Trabajos que genero el movimiento se quita de su seccion y se
        guarda con el, para que la Papelera devuelva los dos. Al eliminar un ahorro completo no:
        ese pago si se hizo, solo deja de existir la cuenta de donde salio.

        Returns {original_id: trash_id} so callers can link archived debt_payments
        (and, for cascade deletes, know which trash rows belong to this batch).
        """
        trash_id_by_original: dict[int, int] = {}
        for row in rows:
            linked = linked_payment(conn, row["id"]) if source_ahorro_trash_id is None else None
            if linked and linked["table"] in ("debt_payments", "project_expenses"):
                linked = None  # el abono de una deuda va en debt_payments_trash; el de un proyecto es el movimiento
            cursor = conn.execute(
                """
                INSERT INTO transactions_trash
                (original_id, date, type, category, description, account, amount,
                 source_import_id, created_at, attachment_name, attachment_path, attachment_mime,
                 usd_amount, debt_id, ahorro_id, fund_id, deleted_at, delete_reason,
                 source_debt_trash_id, source_ahorro_trash_id, project_expense_id, linked_payment)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["id"],
                    row["date"],
                    row["type"],
                    row["category"],
                    row["description"],
                    row["account"],
                    row["amount"],
                    row["source_import_id"],
                    row["created_at"],
                    row["attachment_name"],
                    row["attachment_path"],
                    row["attachment_mime"],
                    row["usd_amount"],
                    row["debt_id"],
                    row["ahorro_id"],
                    row["fund_id"],
                    deleted_at,
                    reason,
                    source_debt_trash_id,
                    source_ahorro_trash_id,
                    row["project_expense_id"],
                    json.dumps({"table": linked["table"], "row": dict(linked["row"])}, ensure_ascii=False)
                    if linked else None,
                ),
            )
            if linked:
                conn.execute(f"DELETE FROM {linked['table']} WHERE id=?", (linked["row"]["id"],))
            trash_id_by_original[row["id"]] = cursor.lastrowid
        return trash_id_by_original

    @staticmethod
    def _archive_debt_payments(
        conn: sqlite3.Connection,
        rows,
        deleted_at: str,
        reason: str = "manual",
        source_debt_trash_id: int | None = None,
        tx_trash_id_by_original: dict[int, int] | None = None,
    ) -> None:
        tx_trash_id_by_original = tx_trash_id_by_original or {}
        for row in rows:
            source_transaction_trash_id = None
            if row["transaction_id"] is not None:
                source_transaction_trash_id = tx_trash_id_by_original.get(row["transaction_id"])
            conn.execute(
                """
                INSERT INTO debt_payments_trash
                (original_id, debt_id, date, amount, note, origin_account, original_transaction_id,
                 source_transaction_trash_id, created_at, attachment_name, attachment_path, attachment_mime,
                 currency, exchange_rate, deleted_at, delete_reason, source_debt_trash_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["id"],
                    row["debt_id"],
                    row["date"],
                    row["amount"],
                    row["note"],
                    row["origin_account"],
                    row["transaction_id"],
                    source_transaction_trash_id,
                    row["created_at"],
                    row["attachment_name"],
                    row["attachment_path"],
                    row["attachment_mime"],
                    row["currency"],
                    row["exchange_rate"],
                    deleted_at,
                    reason,
                    source_debt_trash_id,
                ),
            )

    @staticmethod
    def _archive_debt(conn: sqlite3.Connection, row, deleted_at: str) -> int:
        extras = {
            table: [dict(item) for item in conn.execute(f"SELECT * FROM {table} WHERE debt_id=?", (row["id"],))]
            for table in ("debt_card_months", "imports")
        }
        cursor = conn.execute(
            """
            INSERT INTO debts_trash
            (original_id, type, name, bank, current_balance, credit_limit, credit_limit_usd,
             original_amount, interest_rate, statement_day, due_day, min_payment, monthly_payment,
             balance_usd, start_date, end_date, original_amount_usd, created_at, deleted_at, extras)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["type"],
                row["name"],
                row["bank"],
                row["current_balance"],
                row["credit_limit"],
                row["credit_limit_usd"],
                row["original_amount"],
                row["interest_rate"],
                row["statement_day"],
                row["due_day"],
                row["min_payment"],
                row["monthly_payment"],
                row["balance_usd"],
                row["start_date"],
                row["end_date"],
                row["original_amount_usd"],
                row["created_at"],
                deleted_at,
                json.dumps(extras, ensure_ascii=False),
            ),
        )
        return cursor.lastrowid

    @staticmethod
    def _archive_ahorro(conn: sqlite3.Connection, row, deleted_at: str) -> int:
        cursor = conn.execute(
            """
            INSERT INTO ahorros_trash
            (original_id, type, name, bank, account, initial_balance, monthly_target, created_at, deleted_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["type"],
                row["name"],
                row["bank"],
                row["account"],
                row["initial_balance"],
                row["monthly_target"],
                row["created_at"],
                deleted_at,
            ),
        )
        return cursor.lastrowid

    @staticmethod
    def _restore_transaction_row(
        conn: sqlite3.Connection, row, debt_id: int | None = None, ahorro_id: int | None = None
    ) -> tuple[int, bool]:
        """Re-insert an archived transaction. Returns (id, id_changed)."""
        columns = [
            "date", "type", "category", "description", "account", "amount",
            "source_import_id", "created_at", "attachment_name", "attachment_path",
            "attachment_mime", "usd_amount", "debt_id", "ahorro_id", "fund_id", "project_expense_id",
        ]
        values = {
            "date": row["date"],
            "type": row["type"],
            "category": row["category"],
            "description": row["description"],
            "account": row["account"],
            "amount": row["amount"],
            "source_import_id": row["source_import_id"],
            "created_at": row["created_at"],
            "attachment_name": row["attachment_name"],
            "attachment_path": row["attachment_path"],
            "attachment_mime": row["attachment_mime"],
            "usd_amount": row["usd_amount"],
            "debt_id": debt_id if debt_id is not None else row["debt_id"],
            "ahorro_id": ahorro_id if ahorro_id is not None else row["ahorro_id"],
            "fund_id": row["fund_id"],
            "project_expense_id": row["project_expense_id"],
        }
        ordered = [values[col] for col in columns]
        try:
            conn.execute(
                f"INSERT INTO transactions (id, {', '.join(columns)}) "
                f"VALUES (?, {', '.join('?' for _ in columns)})",
                [row["original_id"], *ordered],
            )
            return row["original_id"], False
        except sqlite3.IntegrityError:
            cursor = conn.execute(
                f"INSERT INTO transactions ({', '.join(columns)}) "
                f"VALUES ({', '.join('?' for _ in columns)})",
                ordered,
            )
            return cursor.lastrowid, True

    def _restore_linked_payment(self, conn: sqlite3.Connection, trash_row, transaction_id: int) -> None:
        """Devuelve a Casa, Boda o Trabajos el pago que se elimino junto con el movimiento."""
        if not trash_row["linked_payment"]:
            return
        linked = json.loads(trash_row["linked_payment"])
        table, payment = linked["table"], {**linked["row"], "transaction_id": transaction_id}
        # La cuenta pudo cambiar de nombre mientras estaba en la Papelera.
        payment["origin_account" if table == "wedding_payments" else "account"] = trash_row["account"]
        if table == "wedding_payments":
            room = wedding_room(conn, payment["expense_id"])
            if room is not None and round(payment["amount"], 2) > room:
                raise InputError("No se puede restaurar: ese gasto de la boda ya tiene otros abonos y se pasaría de su monto.")
            exists = room is not None
        elif table == "job_payments":
            exists = conn.execute("SELECT 1 FROM jobs WHERE id=?", (payment["job_id"],)).fetchone()
            payment["ahorro_transaction_id"] = self._restore_job_deposit(conn, payment["ahorro_transaction_id"]) if exists else None
        else:
            exists = True
        if exists:
            insert_row(conn, table, payment)
        else:
            # Su gasto o trabajo ya no existe: vuelve solo el movimiento.
            delete_linked_files([trash_row])

    def _restore_job_deposit(self, conn: sqlite3.Connection, deposit_id: int | None) -> int | None:
        """El deposito al ahorro se fue a la Papelera con el pago del trabajo: vuelve con el."""
        if deposit_id is None or conn.execute("SELECT 1 FROM transactions WHERE id=?", (deposit_id,)).fetchone():
            return deposit_id
        row = conn.execute(
            """
            SELECT * FROM transactions_trash
            WHERE original_id=? AND source_ahorro_trash_id IS NULL AND ahorro_id IN (SELECT id FROM ahorros)
            """,
            (deposit_id,),
        ).fetchone()
        if row is None:
            return None
        new_id, _ = self._restore_transaction_row(conn, row)
        conn.execute("DELETE FROM transactions_trash WHERE trash_id=?", (row["trash_id"],))
        return new_id

    @staticmethod
    def _restore_debt_payment_row(
        conn: sqlite3.Connection, row, debt_id: int | None = None, transaction_id: int | None = None
    ) -> tuple[int, bool]:
        resolved_debt_id = debt_id if debt_id is not None else row["debt_id"]
        try:
            conn.execute(
                """
                INSERT INTO debt_payments
                (id, debt_id, date, amount, note, origin_account, transaction_id, created_at,
                 attachment_name, attachment_path, attachment_mime, currency, exchange_rate)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["original_id"], resolved_debt_id, row["date"], row["amount"], row["note"],
                    row["origin_account"], transaction_id, row["created_at"],
                    row["attachment_name"], row["attachment_path"], row["attachment_mime"],
                    row["currency"], row["exchange_rate"],
                ),
            )
            return row["original_id"], False
        except sqlite3.IntegrityError:
            cursor = conn.execute(
                """
                INSERT INTO debt_payments
                (debt_id, date, amount, note, origin_account, transaction_id, created_at,
                 attachment_name, attachment_path, attachment_mime, currency, exchange_rate)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    resolved_debt_id, row["date"], row["amount"], row["note"],
                    row["origin_account"], transaction_id, row["created_at"],
                    row["attachment_name"], row["attachment_path"], row["attachment_mime"],
                    row["currency"], row["exchange_rate"],
                ),
            )
            return cursor.lastrowid, True

    @staticmethod
    def _restore_debt_row(conn: sqlite3.Connection, row) -> tuple[int, bool]:
        columns = [
            "type", "name", "bank", "current_balance", "credit_limit", "credit_limit_usd",
            "original_amount", "interest_rate", "statement_day", "due_day", "min_payment",
            "monthly_payment", "balance_usd", "start_date", "end_date", "original_amount_usd", "created_at",
        ]
        values = [row[col] for col in columns]
        try:
            conn.execute(
                f"INSERT INTO debts (id, {', '.join(columns)}) VALUES (?, {', '.join('?' for _ in columns)})",
                [row["original_id"], *values],
            )
            return row["original_id"], False
        except sqlite3.IntegrityError:
            cursor = conn.execute(
                f"INSERT INTO debts ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
                values,
            )
            return cursor.lastrowid, True

    @staticmethod
    def _restore_ahorro_row(conn: sqlite3.Connection, row) -> tuple[int, bool]:
        columns = ["type", "name", "bank", "account", "initial_balance", "monthly_target", "created_at"]
        values = [row[col] for col in columns]
        try:
            conn.execute(
                f"INSERT INTO ahorros (id, {', '.join(columns)}) VALUES (?, {', '.join('?' for _ in columns)})",
                [row["original_id"], *values],
            )
            return row["original_id"], False
        except sqlite3.IntegrityError:
            cursor = conn.execute(
                f"INSERT INTO ahorros ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
                values,
            )
            return cursor.lastrowid, True

    def restore_transaction_trash(self, trash_id: int) -> None:
        with db_connection() as conn:
            row = conn.execute(
                "SELECT * FROM transactions_trash WHERE trash_id=?", (trash_id,)
            ).fetchone()
            if row is None:
                self.send_error(404, "Elemento no encontrado en la papelera")
                return
            if row["source_debt_trash_id"] is not None:
                parent = conn.execute(
                    "SELECT 1 FROM debts_trash WHERE trash_id=?", (row["source_debt_trash_id"],)
                ).fetchone()
                if parent:
                    self.send_error(
                        409,
                        "Este movimiento se elimino junto con una deuda que sigue en la papelera. "
                        "Restaura la deuda para recuperarlo.",
                    )
                    return
            if row["source_ahorro_trash_id"] is not None:
                parent = conn.execute(
                    "SELECT 1 FROM ahorros_trash WHERE trash_id=?", (row["source_ahorro_trash_id"],)
                ).fetchone()
                if parent:
                    self.send_error(
                        409,
                        "Este movimiento se elimino junto con un ahorro que sigue en la papelera. "
                        "Restaura el ahorro para recuperarlo.",
                    )
                    return

            if row["ahorro_id"] is not None and not conn.execute(
                "SELECT 1 FROM ahorros WHERE id=?", (row["ahorro_id"],)
            ).fetchone():
                if conn.execute("SELECT 1 FROM ahorros_trash WHERE original_id=?", (row["ahorro_id"],)).fetchone():
                    raise InputError("El ahorro de este movimiento está en la Papelera. Restaura primero el ahorro.")
                if row["type"] in ("Ahorro", "Transferencia") or row["category"] == AHORRO_CATEGORY_OUT:
                    raise InputError("No se puede restaurar: el ahorro de este movimiento ya no existe.")
                # Un pago o una venta tiene sentido por si solo: vuelve sin ahorro.
                row = {**rowdict(row), "ahorro_id": None}
            if row["project_expense_id"] is not None:
                room = project_room(conn, row["project_expense_id"])
                if room is not None and round(row["amount"], 2) > room:
                    raise InputError("No se puede restaurar: ese gasto del proyecto ya tiene otros abonos y se pasaría de su monto.")
            new_tx_id, _ = self._restore_transaction_row(conn, row)
            self._restore_linked_payment(conn, row, new_tx_id)

            payment_row = conn.execute(
                "SELECT * FROM debt_payments_trash WHERE source_transaction_trash_id=?", (trash_id,)
            ).fetchone()
            if payment_row:
                self._restore_debt_payment_row(conn, payment_row, transaction_id=new_tx_id)
                conn.execute(
                    "DELETE FROM debt_payments_trash WHERE trash_id=?", (payment_row["trash_id"],)
                )

            deltas: dict[int, float] = {}
            usd_deltas: dict[int, float] = {}
            if row["debt_id"] is not None:
                deltas[row["debt_id"]] = deltas.get(row["debt_id"], 0) + self._debt_delta(
                    row["type"], row["amount"]
                )
            if payment_row:
                if payment_row["currency"] == "USD":
                    usd_deltas[payment_row["debt_id"]] = usd_deltas.get(payment_row["debt_id"], 0) - payment_row["amount"]
                else:
                    deltas[payment_row["debt_id"]] = deltas.get(payment_row["debt_id"], 0) - payment_row["amount"]
            self._adjust_debt_balances(conn, deltas)
            self._adjust_debt_usd_balances(conn, usd_deltas)

            conn.execute("DELETE FROM transactions_trash WHERE trash_id=?", (trash_id,))
            release_fund_payments(conn)
        self.send_json({"ok": True})

    def restore_debt_trash(self, trash_id: int) -> None:
        with db_connection() as conn:
            debt_row = conn.execute(
                "SELECT * FROM debts_trash WHERE trash_id=?", (trash_id,)
            ).fetchone()
            if debt_row is None:
                self.send_error(404, "Deuda no encontrada en la papelera")
                return
            new_debt_id, _ = self._restore_debt_row(conn, debt_row)
            for table, items in json.loads(debt_row["extras"] or "{}").items():
                for item in items:
                    insert_row(conn, table, {**item, "debt_id": new_debt_id})

            tx_rows = conn.execute(
                "SELECT * FROM transactions_trash WHERE source_debt_trash_id=?", (trash_id,)
            ).fetchall()
            payment_rows = conn.execute(
                "SELECT * FROM debt_payments_trash WHERE source_debt_trash_id=?", (trash_id,)
            ).fetchall()

            tx_id_by_trash_id: dict[int, int] = {}
            for tx_row in tx_rows:
                new_tx_id, _ = self._restore_transaction_row(conn, tx_row, debt_id=new_debt_id)
                tx_id_by_trash_id[tx_row["trash_id"]] = new_tx_id
                conn.execute("DELETE FROM transactions_trash WHERE trash_id=?", (tx_row["trash_id"],))

            for payment_row in payment_rows:
                tx_id = None
                if payment_row["source_transaction_trash_id"] is not None:
                    tx_id = tx_id_by_trash_id.get(payment_row["source_transaction_trash_id"])
                self._restore_debt_payment_row(conn, payment_row, debt_id=new_debt_id, transaction_id=tx_id)
                conn.execute("DELETE FROM debt_payments_trash WHERE trash_id=?", (payment_row["trash_id"],))

            conn.execute("DELETE FROM debts_trash WHERE trash_id=?", (trash_id,))
        self.send_json({"ok": True})

    def restore_ahorro_trash(self, trash_id: int) -> None:
        with db_connection() as conn:
            ahorro_row = conn.execute(
                "SELECT * FROM ahorros_trash WHERE trash_id=?", (trash_id,)
            ).fetchone()
            if ahorro_row is None:
                self.send_error(404, "Ahorro no encontrado en la papelera")
                return
            new_ahorro_id, _ = self._restore_ahorro_row(conn, ahorro_row)

            tx_rows = conn.execute(
                "SELECT * FROM transactions_trash WHERE source_ahorro_trash_id=?", (trash_id,)
            ).fetchall()
            for tx_row in tx_rows:
                self._restore_transaction_row(conn, tx_row, ahorro_id=new_ahorro_id)
                conn.execute("DELETE FROM transactions_trash WHERE trash_id=?", (tx_row["trash_id"],))

            conn.execute("DELETE FROM ahorros_trash WHERE trash_id=?", (trash_id,))
            release_fund_payments(conn)
        self.send_json({"ok": True})

    def purge_transaction_trash(self, trash_id: int) -> None:
        with db_connection() as conn:
            row = conn.execute(
                "SELECT * FROM transactions_trash WHERE trash_id=?", (trash_id,)
            ).fetchone()
            if row is None:
                self.send_error(404, "Elemento no encontrado en la papelera")
                return
            payment_rows = conn.execute(
                "SELECT * FROM debt_payments_trash WHERE source_transaction_trash_id=?", (trash_id,)
            ).fetchall()
            conn.execute(
                "DELETE FROM debt_payments_trash WHERE source_transaction_trash_id=?", (trash_id,)
            )
            conn.execute("DELETE FROM transactions_trash WHERE trash_id=?", (trash_id,))
        delete_transaction_attachment(row["attachment_path"])
        delete_linked_files([row])
        for payment_row in payment_rows:
            delete_debt_attachment(payment_row["attachment_path"])
        self.send_json({"ok": True})

    def purge_debt_trash(self, trash_id: int) -> None:
        with db_connection() as conn:
            debt_row = conn.execute(
                "SELECT * FROM debts_trash WHERE trash_id=?", (trash_id,)
            ).fetchone()
            if debt_row is None:
                self.send_error(404, "Deuda no encontrada en la papelera")
                return
            tx_rows = conn.execute(
                "SELECT * FROM transactions_trash WHERE source_debt_trash_id=?", (trash_id,)
            ).fetchall()
            payment_rows = conn.execute(
                "SELECT * FROM debt_payments_trash WHERE source_debt_trash_id=?", (trash_id,)
            ).fetchall()
            conn.execute("DELETE FROM debt_payments_trash WHERE source_debt_trash_id=?", (trash_id,))
            conn.execute("DELETE FROM transactions_trash WHERE source_debt_trash_id=?", (trash_id,))
            conn.execute("DELETE FROM debts_trash WHERE trash_id=?", (trash_id,))
        for row in tx_rows:
            delete_transaction_attachment(row["attachment_path"])
        for row in payment_rows:
            delete_debt_attachment(row["attachment_path"])
        self.send_json({"ok": True})

    def purge_ahorro_trash(self, trash_id: int) -> None:
        with db_connection() as conn:
            ahorro_row = conn.execute(
                "SELECT * FROM ahorros_trash WHERE trash_id=?", (trash_id,)
            ).fetchone()
            if ahorro_row is None:
                self.send_error(404, "Ahorro no encontrado en la papelera")
                return
            tx_rows = conn.execute(
                "SELECT * FROM transactions_trash WHERE source_ahorro_trash_id=?", (trash_id,)
            ).fetchall()
            conn.execute("DELETE FROM transactions_trash WHERE source_ahorro_trash_id=?", (trash_id,))
            conn.execute("DELETE FROM ahorros_trash WHERE trash_id=?", (trash_id,))
        for row in tx_rows:
            delete_transaction_attachment(row["attachment_path"])
        self.send_json({"ok": True})

    def empty_papelera(self) -> None:
        with db_connection() as conn:
            tx_rows = conn.execute("SELECT attachment_path, linked_payment FROM transactions_trash").fetchall()
            payment_rows = conn.execute("SELECT attachment_path FROM debt_payments_trash").fetchall()
            conn.execute("DELETE FROM debt_payments_trash")
            conn.execute("DELETE FROM transactions_trash")
            conn.execute("DELETE FROM debts_trash")
            conn.execute("DELETE FROM ahorros_trash")
        delete_linked_files(tx_rows)
        for row in tx_rows:
            delete_transaction_attachment(row["attachment_path"])
        for row in payment_rows:
            delete_debt_attachment(row["attachment_path"])
        self.send_json({"ok": True})

    def _sync_linked_payment(
        self, conn, linked: dict, old_row, date: str, account: str, amount: float, usd_amount: float | None, description: str
    ) -> None:
        """Lleva a su seccion lo que se corrigio en Movimientos (o lo rechaza si alli no cabe)."""
        payment, table = linked["row"], linked["table"]
        same_amount = round(amount, 2) == round(old_row["amount"], 2)
        if table == "job_payments":
            # Un pago de trabajo lleva concepto, moneda y a veces un deposito: solo se cambia alla.
            if not same_amount or (date, account) != (old_row["date"], old_row["account"]):
                raise InputError("Este ingreso viene de Trabajos: cambia ahí su fecha, cuenta o monto.")
        elif table == "house_payments":
            if description == old_row["description"][:75]:
                description = payment["description"]
            conn.execute(
                "UPDATE house_payments SET payment_date=?, amount=?, account=?, description=? WHERE id=?",
                (date, amount, account, description, payment["id"]),
            )
        elif table == "debt_payments":
            in_usd = payment["currency"] == "USD"
            # En un pago en dolares el monto en quetzales es la conversion: a la tarjeta se abonan los dolares.
            paid = (usd_amount or payment["amount"]) if in_usd else payment["amount"] if same_amount else amount
            changed = in_usd and not (same_amount and paid == payment["amount"])
            rate = round(amount / paid, 6) if changed else payment["exchange_rate"]
            debt = conn.execute("SELECT * FROM debts WHERE id=?", (payment["debt_id"],)).fetchone()
            if debt and (paid > payment["amount"] or date[:7] != payment["date"][:7]):
                owed = debt_owed(conn, debt, payment["currency"], date[:7], without_payment=payment["id"])
                if owed is not None and round(paid, 2) > owed:
                    raise InputError(
                        "El abono es mayor a lo que debes. Saldo pendiente", limit=owed, currency=payment["currency"]
                    )
            conn.execute(
                "UPDATE debt_payments SET date=?, amount=?, origin_account=?, exchange_rate=? WHERE id=?",
                (date, paid, account, rate, payment["id"]),
            )
            if not in_usd:
                self._adjust_debt_balances(conn, {payment["debt_id"]: payment["amount"] - paid})
        else:
            is_wedding = table == "wedding_payments"
            if amount > old_row["amount"]:
                room = (
                    wedding_room(conn, payment["expense_id"], payment["id"])
                    if is_wedding
                    else project_room(conn, payment["id"], old_row["id"])
                )
                if room is not None and round(amount, 2) > room:
                    raise InputError("El abono es mayor a lo que falta pagar de ese gasto. Saldo pendiente", limit=room)
            if is_wedding:
                conn.execute(
                    "UPDATE wedding_payments SET date=?, amount=?, origin_account=? WHERE id=?",
                    (date, amount, account, payment["id"]),
                )

    def update_transaction(self, transaction_id: int, body: dict) -> None:
        tx_type = body.get("type")
        if tx_type is not None and tx_type not in TRANSACTION_TYPES:
            raise InputError("Elige un tipo de movimiento de la lista.")
        amount = float(body.get("amount") or 0)
        if amount <= 0:
            self.send_error(400, "El monto debe ser mayor a cero")
            return
        with db_connection() as conn:
            old_row = conn.execute(
                "SELECT * FROM transactions WHERE id=?",
                (transaction_id,),
            ).fetchone()
            if old_row is None:
                self.send_error(404, "Movimiento no encontrado")
                return
            tx_type = tx_type or old_row["type"]
            linked = linked_payment(conn, transaction_id)
            if linked and tx_type not in (old_row["type"], linked["type"]):
                raise InputError(f"Este movimiento viene de {linked['section']}: no se puede cambiar su tipo.")
            if not linked and old_row["ahorro_id"] is not None and tx_type != old_row["type"]:
                raise InputError(
                    "Este movimiento pertenece a un ahorro: no se puede cambiar su tipo. Elimínalo y regístralo de nuevo."
                )
            if tx_type == "Ahorro" and not (old_row and old_row["ahorro_id"] is not None):
                # "Ahorro" solo es valido si la transaccion ya esta vinculada a un ahorro
                # (creada desde ese modulo); de lo contrario se reclasifica para no dejar
                # un movimiento "ahorrado" que no aparece en ninguna cuenta de Ahorros.
                tx_type = "Transferencia"
            account = valid_account(body.get("account") or old_row["account"], old_row["account"])
            # Sin categoria en el envio, se conserva mientras no cambie el tipo.
            same_type = old_row["type"] == tx_type
            wanted = None if linked or category_locked(old_row) else body.get("category")
            category = wanted or (
                old_row["category"]
                if same_type
                else (linked and linked["category"]) or default_category_for_type(tx_type, account)
            )
            description = (body.get("description", "").strip() or "Movimiento manual")[:75]
            date = normalize_date(body.get("date") or old_row["date"])
            usd_amount = body.get("usdAmount")
            exchange_rate = body.get("exchangeRate")
            # Si el formulario no manda los dolares se conservan; vacios, se quitan.
            if "usdAmount" in body:
                usd_amount_value = optional_float(usd_amount) or None
            else:
                usd_amount_value = old_row["usd_amount"]
            if tx_type == "Venta USD":
                details = []
                if usd_amount:
                    details.append(f"USD {usd_amount}")
                if exchange_rate:
                    details.append(f"TC {exchange_rate}")
                if details and "(" not in description:
                    description = f"{description} ({', '.join(details)})"
                if not usd_amount:
                    usd_amount_value = old_row["usd_amount"]
            description = description[:75]
            if linked:
                self._sync_linked_payment(
                    conn, linked, old_row, date, account, amount, usd_amount_value, description
                )
            withdrawal = bool(old_row["ahorro_id"] is not None and category == AHORRO_CATEGORY_OUT)
            balance_before = ahorro_balance(conn, old_row["ahorro_id"]) if withdrawal else 0
            if linked and linked["table"] == "debt_payments" and linked["row"]["currency"] == "USD":
                usd_amount_value = usd_amount_value or linked["row"]["amount"]
            conn.execute(
                """
                UPDATE transactions
                SET date=?, type=?, category=?, description=?, account=?, amount=?, usd_amount=?
                WHERE id=?
                """,
                (date, tx_type, category, description, account, amount, usd_amount_value, transaction_id),
            )
            if withdrawal:
                balance = ahorro_balance(conn, old_row["ahorro_id"])
                if balance < 0 and balance < balance_before:
                    raise InputError("Ese retiro es mayor a lo que tienes en el ahorro.")
            follows_account = linked and linked["table"] in ("project_expenses", "house_payments", "wedding_payments")
            if follows_account and account != old_row["account"]:
                # Un pago hecho desde un ahorro sigue a la cuenta elegida.
                conn.execute(
                    "UPDATE transactions SET ahorro_id=? WHERE id=?",
                    (paying_savings(conn, account, amount), transaction_id),
                )
            if old_row["debt_id"] is not None:
                old_delta = self._debt_delta(old_row["type"], old_row["amount"])
                new_delta = self._debt_delta(tx_type, amount)
                self._adjust_debt_balances(conn, {old_row["debt_id"]: new_delta - old_delta})
        self.send_json({"ok": True})

    def create_transaction(self, body: dict, file: dict | None = None) -> None:
        tx_type = body.get("type", "Gasto")
        if tx_type not in TRANSACTION_TYPES:
            raise InputError("Elige un tipo de movimiento de la lista.")
        if tx_type == "Ahorro":
            # "Ahorro" solo se crea desde el modulo de Ahorros (vincula ahorro_id);
            # por este endpoint generico se reclasifica para no dejar un movimiento huerfano.
            tx_type = "Transferencia"
        account = valid_account(body.get("account") or role_account("main"))
        category = body.get("category") or default_category_for_type(tx_type, account)
        description = (body.get("description", "").strip() or "Movimiento manual")[:75]
        amount = float(body.get("amount") or 0)
        date = normalize_date(body.get("date", datetime.now().strftime("%Y-%m-%d")))
        if amount <= 0:
            self.send_error(400, "El monto debe ser mayor a cero")
            return
        usd_amount = body.get("usdAmount")
        exchange_rate = body.get("exchangeRate")
        usd_amount_value = optional_float(usd_amount) or None
        if tx_type == "Venta USD":
            details = []
            if usd_amount:
                details.append(f"USD {usd_amount}")
            if exchange_rate:
                details.append(f"TC {exchange_rate}")
            if details:
                description = f"{description} ({', '.join(details)})"
        description = description[:75]
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            ahorro_id = None
            if tx_type == "Venta USD":
                # El dolar se vende desde la cuenta USD (BAC), pero el monto en Quetzales
                # siempre cae a la cuenta de ahorro Banrural: se vincula ahi sin importar
                # que cuenta de venta se haya elegido, para que build_dashboard/build_reports
                # la excluyan de los totales y quede junto al resto de savingsTransactions.
                ahorro = conn.execute(
                    "SELECT id FROM ahorros WHERE type='Ahorro' AND account=?", (role_account("savings"),)
                ).fetchone()
                if ahorro:
                    ahorro_id = ahorro["id"]
            cursor = conn.execute(
                """
                INSERT INTO transactions
                (date, type, category, description, account, amount, usd_amount, source_import_id, ahorro_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (date, tx_type, category, description, account, amount, usd_amount_value, ahorro_id, now),
            )
            transaction_id = cursor.lastrowid
            if file:
                try:
                    filename, file_path, mime = save_transaction_attachment(transaction_id, file)
                except ValueError as exc:
                    self.send_error(400, str(exc))
                    return
                conn.execute(
                    """
                    UPDATE transactions
                    SET attachment_name=?, attachment_path=?, attachment_mime=?
                    WHERE id=?
                    """,
                    (filename, stored_path(file_path), mime, transaction_id),
                )
        self.send_json({"ok": True, "id": transaction_id})

    def commit_imports(self, body: dict | None = None) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        scope, params = import_scope((body or {}).get("debtId"))
        savings_account = role_account("savings")
        with db_connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM imports WHERE action NOT IN ('Registrado', 'Ignorar / transferencia'){scope} ORDER BY date, id",
                params,
            ).fetchall()
            debt_balance_deltas: dict[int, float] = {}
            existing_counts: dict[tuple, int] = {}
            seen_counts: dict[tuple, int] = {}
            repeated = card_payments = 0
            for row in rows:
                tx_type = row["suggested_type"]
                if row["transfer_match"] and (tx_type, row["suggested_category"]) == OWN_TRANSFER:
                    # La otra mitad ya estaba registrada como ingreso o gasto: tambien pasa a ser traslado.
                    other = free_transaction(conn, row["transfer_match"])
                    if (
                        other and other["type"] in ("Ingreso", "Gasto") and other["account"] != row["account"]
                        and abs(other["amount"] - row["amount"]) < 0.005
                    ):
                        conn.execute("UPDATE transactions SET type=?, category=? WHERE id=?", (*OWN_TRANSFER, other["id"]))
                if tx_type == "Ahorro":
                    # Los movimientos importados nunca quedan vinculados a un ahorro_id;
                    # reclasificar para no dejar un "Ahorro" fantasma fuera del modulo de Ahorros.
                    tx_type = "Transferencia"
                amount_key = row["usd_amount"] or row["amount"]
                description = row["description"]
                ahorro_id = None
                if tx_type == "Venta USD":
                    rate = round(row["amount"] / row["usd_amount"], 4)
                    detail = f" (USD {row['usd_amount']:g}, TC {rate:g})"
                    description = description[: 75 - len(detail)] + detail
                    # Los quetzales de la venta caen al ahorro, como en el registro manual.
                    ahorro = conn.execute(
                        "SELECT id FROM ahorros WHERE type='Ahorro' AND account=?", (savings_account,)
                    ).fetchone()
                    ahorro_id = ahorro["id"] if ahorro else None
                key = (row["date"], tx_type, row["suggested_category"], row["account"], description, amount_key)
                if key not in existing_counts:
                    # Cuantas transacciones con esta misma forma ya existian ANTES de este commit.
                    # Solo esas cuentan como duplicado real; dos filas nuevas identicas en el mismo
                    # lote (ej. dos "DEBITO ACH" del mismo dia y monto) son movimientos distintos.
                    count_row = conn.execute(
                        """
                        SELECT COUNT(*) FROM transactions
                        WHERE date=? AND type=? AND category=? AND account=? AND description=?
                          AND COALESCE(usd_amount, amount)=?
                        """,
                        key,
                    ).fetchone()
                    existing_counts[key] = count_row[0]
                seen_counts[key] = seen_counts.get(key, 0) + 1
                if seen_counts[key] <= existing_counts[key]:
                    repeated += 1
                    conn.execute("UPDATE imports SET action='Registrado' WHERE id=?", (row["id"],))
                    continue
                conn.execute(
                    """
                    INSERT INTO transactions
                    (date, type, category, description, account, amount, usd_amount, source_import_id, debt_id,
                     ahorro_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        row["date"],
                        tx_type,
                        row["suggested_category"],
                        description,
                        row["account"],
                        row["amount"],
                        row["usd_amount"],
                        row["id"],
                        row["debt_id"],
                        ahorro_id,
                        now,
                    ),
                )
                conn.execute("UPDATE imports SET action='Registrado' WHERE id=?", (row["id"],))
                if row["debt_id"] is None and (tx_type, row["suggested_category"]) == ("Transferencia", DEBT_PAYMENT_CATEGORY):
                    card_payments += 1
                if row["debt_id"] is not None:
                    delta = self._debt_delta(tx_type, row["amount"])
                    debt_balance_deltas[row["debt_id"]] = debt_balance_deltas.get(row["debt_id"], 0) + delta
            self._adjust_debt_balances(conn, debt_balance_deltas)
        month = rows[0]["date"][:7] if rows else None
        self.send_json(
            {
                "ok": True, "count": len(rows) - repeated, "repeated": repeated, "month": month,
                "cardPayments": card_payments,
            }
        )

    def recurring_values(self, body: dict) -> tuple:
        name = (body.get("name", "").strip())[:90]
        category = body.get("category") or "Otro"
        account = body.get("account") or "Otro"
        amount = float(body.get("amount") or 0)
        frequency = body.get("frequency") or "Mensual"
        next_due_date = body.get("nextDueDate") or None
        active = 1 if str(body.get("active", "1")).lower() in ("1", "true", "activo", "on") else 0
        if not name:
            raise ValueError("Escribe el nombre del gasto")
        if amount <= 0:
            raise ValueError("El monto debe ser mayor a cero")
        if frequency not in ("Mensual", "Anual"):
            raise ValueError("La frecuencia debe ser mensual o anual")
        if next_due_date:
            next_due_date = normalize_date(next_due_date)
        return name, category, account, amount, frequency, next_due_date, active

    def create_recurring_expense(self, body: dict) -> None:
        try:
            values = self.recurring_values(body)
        except ValueError as exc:
            self.send_error(400, str(exc))
            return
        with db_connection() as conn:
            conn.execute(
                """
                INSERT INTO recurring_expenses
                (name, category, account, amount, frequency, next_due_date, active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (*values, datetime.now().isoformat(timespec="seconds")),
            )
        self.send_json(build_recurring_state(body.get("month", "")), status=201)

    def update_recurring_expense(self, expense_id: int, body: dict) -> None:
        try:
            values = self.recurring_values(body)
        except ValueError as exc:
            self.send_error(400, str(exc))
            return
        with db_connection() as conn:
            cursor = conn.execute(
                """
                UPDATE recurring_expenses
                SET name=?, category=?, account=?, amount=?, frequency=?, next_due_date=?, active=?
                WHERE id=?
                """,
                (*values, expense_id),
            )
        if cursor.rowcount == 0:
            self.send_error(404, "Gasto recurrente no encontrado")
            return
        self.send_json(build_recurring_state(body.get("month", "")))

    def toggle_recurring_paid(self, expense_id: int, body: dict) -> None:
        month = body.get("month") or datetime.now().strftime("%Y-%m")
        if not re.match(r"^\d{4}-\d{2}$", month):
            self.send_error(400, "Mes invalido")
            return
        with db_connection() as conn:
            exists = conn.execute(
                "SELECT id FROM recurring_expenses WHERE id=?",
                (expense_id,),
            ).fetchone()
            if not exists:
                self.send_error(404, "Gasto recurrente no encontrado")
                return
            paid = conn.execute(
                "SELECT id FROM recurring_payments WHERE recurring_expense_id=? AND month=?",
                (expense_id, month),
            ).fetchone()
            if paid:
                conn.execute("DELETE FROM recurring_payments WHERE id=?", (paid["id"],))
            else:
                conn.execute(
                    "INSERT INTO recurring_payments (recurring_expense_id, month) VALUES (?, ?)",
                    (expense_id, month),
                )
        self.send_json(build_recurring_state(month))

    def delete_recurring_expense(self, expense_id: int) -> None:
        with db_connection() as conn:
            conn.execute("DELETE FROM recurring_payments WHERE recurring_expense_id=?", (expense_id,))
            cursor = conn.execute("DELETE FROM recurring_expenses WHERE id=?", (expense_id,))
        if cursor.rowcount == 0:
            self.send_error(404, "Gasto recurrente no encontrado")
            return
        self.send_json({"ok": True})

    def update_wedding_budget(self, body: dict) -> None:
        budget = float(body.get("budget") or 0)
        with db_connection() as conn:
            conn.execute(
                """
                INSERT INTO wedding_settings (key, value)
                VALUES ('budget', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (str(budget),),
            )
        self.send_json(build_wedding_state())

    def update_house_settings(self, body: dict) -> None:
        due_day = optional_day(body.get("dueDay"))
        with db_connection() as conn:
            if due_day is None:
                conn.execute("DELETE FROM house_settings WHERE key='due_day'")
            else:
                conn.execute(
                    """
                    INSERT INTO house_settings (key, value)
                    VALUES ('due_day', ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (str(due_day),),
                )
        month = body.get("month") or datetime.now().strftime("%Y-%m")
        self.send_json(build_house_state(month))

    @staticmethod
    def _job_fields_from_body(body: dict) -> dict:
        name = str(body.get("name") or "").strip()[:90]
        if not name:
            raise ValueError("Escribe el nombre de la empresa o trabajo")
        currency = body.get("currency") if body.get("currency") in JOB_CURRENCIES else JOB_CURRENCIES[0]
        return {"name": name, "currency": currency, "note": str(body.get("note") or "").strip()[:200]}

    def create_job(self, body: dict) -> None:
        try:
            fields = self._job_fields_from_body(body)
        except ValueError as exc:
            self.send_error(400, str(exc))
            return
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            conn.execute(
                "INSERT INTO jobs (name, currency, note, created_at) VALUES (?, ?, ?, ?)",
                (fields["name"], fields["currency"], fields["note"], now),
            )
        self.send_json(build_jobs_state(body.get("month") or current_month()), status=201)

    def update_job(self, job_id: int, body: dict) -> None:
        try:
            fields = self._job_fields_from_body(body)
        except ValueError as exc:
            self.send_error(400, str(exc))
            return
        with db_connection() as conn:
            existing = conn.execute("SELECT currency FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not existing:
                self.send_error(404, "Trabajo no encontrado")
                return
            has_payments = conn.execute(
                "SELECT 1 FROM job_payments WHERE job_id=? LIMIT 1", (job_id,)
            ).fetchone()
            if has_payments and fields["currency"] != existing["currency"]:
                self.send_error(400, "No se puede cambiar la moneda de un trabajo que ya tiene pagos registrados")
                return
            conn.execute(
                "UPDATE jobs SET name=?, currency=?, note=? WHERE id=?",
                (fields["name"], fields["currency"], fields["note"], job_id),
            )
        self.send_json(build_jobs_state(body.get("month") or current_month()))

    @staticmethod
    def _resolve_job_ahorro(conn: sqlite3.Connection, raw) -> sqlite3.Row | None:
        """Ahorro elegido para depositar un pago; None si no se quiere depositar."""
        if raw is None or str(raw).strip() in ("", "0"):
            return None
        if not str(raw).strip().isdigit():
            raise ValueError("El ahorro elegido no es válido")
        row = conn.execute("SELECT id, name, type, account FROM ahorros WHERE id=?", (int(raw),)).fetchone()
        if not row:
            raise ValueError("El ahorro elegido ya no existe")
        if row["type"] != "Ahorro":
            raise ValueError("Solo se puede depositar en una cuenta de ahorro, no en un fondo")
        return row

    def _sync_job_deposit(
        self,
        conn: sqlite3.Connection,
        existing_tx_id: int | None,
        ahorro: sqlite3.Row | None,
        job_name: str,
        concept: str,
        new_date: str,
        gtq_amount: float,
        now: str,
        follow_dates: tuple[str, str] | None = None,
    ) -> int | None:
        """Crea, actualiza o quita el deposito al ahorro de un pago; devuelve el id del movimiento.

        new_date es la fecha de un deposito nuevo. Un deposito que ya existe conserva su fecha,
        salvo que siga a la del pago: con follow_dates=(fecha_anterior, fecha_nueva) cambia de
        fecha solo si coincidia con la fecha anterior del pago (se hicieron juntos).
        """
        existing = None
        if existing_tx_id is not None:
            existing = conn.execute("SELECT * FROM transactions WHERE id=?", (existing_tx_id,)).fetchone()
        if ahorro is None:
            if existing:
                self._archive_transactions(conn, [existing], now)
                conn.execute("DELETE FROM transactions WHERE id=?", (existing["id"],))
            return None
        description = f"{concept} {job_name}"[:75]
        if existing:
            tx_date = existing["date"]
            if follow_dates and existing["date"] == follow_dates[0]:
                tx_date = follow_dates[1]
            conn.execute(
                """
                UPDATE transactions
                SET date=?, description=?, account=?, amount=?, ahorro_id=?
                WHERE id=?
                """,
                (tx_date, description, ahorro["account"], gtq_amount, ahorro["id"], existing["id"]),
            )
            return existing["id"]
        cursor = conn.execute(
            """
            INSERT INTO transactions
            (date, type, category, description, account, amount, source_import_id, ahorro_id, created_at)
            VALUES (?, 'Ahorro', ?, ?, ?, ?, NULL, ?, ?)
            """,
            (new_date, AHORRO_CATEGORY_IN, description, ahorro["account"], gtq_amount, ahorro["id"], now),
        )
        return cursor.lastrowid

    def delete_job(self, job_id: int, month: str) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            job = conn.execute("SELECT id FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not job:
                self.send_error(404, "Trabajo no encontrado")
                return
            payments = conn.execute("SELECT * FROM job_payments WHERE job_id=?", (job_id,)).fetchall()
            transaction_ids = [
                tx_id
                for p in payments
                for tx_id in (p["transaction_id"], p["ahorro_transaction_id"])
                if tx_id is not None
            ]
            if transaction_ids:
                placeholders = ",".join("?" * len(transaction_ids))
                tx_rows = conn.execute(
                    f"SELECT * FROM transactions WHERE id IN ({placeholders})", transaction_ids
                ).fetchall()
                self._archive_transactions(conn, tx_rows, now)
                conn.execute(f"DELETE FROM transactions WHERE id IN ({placeholders})", transaction_ids)
            conn.execute("DELETE FROM job_payments WHERE job_id=?", (job_id,))
            conn.execute("DELETE FROM jobs WHERE id=?", (job_id,))
        for payment in payments:
            delete_job_attachment(payment["attachment_path"])
        self.send_json(build_jobs_state(month))

    def create_job_payment(self, job_id: int, body: dict, file: dict | None = None) -> None:
        amount = round(optional_float(body.get("amount")) or 0, 2)
        if amount <= 0:
            self.send_error(400, "El monto debe ser mayor a cero")
            return
        concept = body.get("concept") if body.get("concept") in JOB_CONCEPTS else JOB_CONCEPTS[0]
        date = normalize_date(body.get("date") or datetime.now().strftime("%Y-%m-%d"))
        note = str(body.get("note") or "").strip()[:90]
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            job = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not job:
                self.send_error(404, "Trabajo no encontrado")
                return
            is_usd = job["currency"] == "USD"
            exchange_rate = None
            gtq_amount = amount
            if is_usd:
                exchange_rate = optional_float(body.get("exchangeRate"))
                if not exchange_rate or exchange_rate <= 0:
                    rate_info = fetch_usd_gtq_rate()
                    if not rate_info.get("ok") or not rate_info.get("rate"):
                        self.send_error(
                            400,
                            "No se pudo obtener el tipo de cambio del día. Escríbelo manualmente e intenta de nuevo.",
                        )
                        return
                    exchange_rate = float(rate_info["rate"])
                gtq_amount = round(amount * exchange_rate, 2)
            account = valid_account(body.get("account") or role_account("usd" if is_usd else "main"))
            try:
                ahorro = self._resolve_job_ahorro(conn, body.get("ahorroId"))
            except ValueError as exc:
                self.send_error(400, str(exc))
                return
            cursor = conn.execute(
                """
                INSERT INTO job_payments
                (job_id, date, concept, amount, exchange_rate, gtq_amount, account, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (job_id, date, concept, amount, exchange_rate, gtq_amount, account, note, now),
            )
            payment_id = cursor.lastrowid
            tx_cursor = conn.execute(
                """
                INSERT INTO transactions
                (date, type, category, description, account, amount, usd_amount, source_import_id, created_at)
                VALUES (?, 'Ingreso', ?, ?, ?, ?, ?, NULL, ?)
                """,
                (
                    date,
                    job_income_category(concept, account),
                    f"{concept} {job['name']}"[:75],
                    account,
                    gtq_amount,
                    amount if is_usd else None,
                    now,
                ),
            )
            # Al registrar el pago, el deposito lleva la misma fecha del pago.
            deposit_tx_id = self._sync_job_deposit(
                conn, None, ahorro, job["name"], concept, date, gtq_amount, now
            )
            conn.execute(
                "UPDATE job_payments SET transaction_id=?, ahorro_transaction_id=? WHERE id=?",
                (tx_cursor.lastrowid, deposit_tx_id, payment_id),
            )
            if file:
                try:
                    filename, file_path, mime = save_job_payment_attachment(payment_id, file)
                except ValueError as exc:
                    conn.rollback()
                    self.send_error(400, str(exc))
                    return
                conn.execute(
                    """
                    UPDATE job_payments
                    SET attachment_name=?, attachment_path=?, attachment_mime=?
                    WHERE id=?
                    """,
                    (filename, stored_path(file_path), mime, payment_id),
                )
        self.send_json(build_jobs_state(body.get("month") or current_month()), status=201)

    def update_job_payment(self, payment_id: int, body: dict) -> None:
        amount = round(optional_float(body.get("amount")) or 0, 2)
        if amount <= 0:
            self.send_error(400, "El monto debe ser mayor a cero")
            return
        concept = body.get("concept") if body.get("concept") in JOB_CONCEPTS else JOB_CONCEPTS[0]
        date = normalize_date(body.get("date") or datetime.now().strftime("%Y-%m-%d"))
        note = str(body.get("note") or "").strip()[:90]
        with db_connection() as conn:
            payment = conn.execute("SELECT * FROM job_payments WHERE id=?", (payment_id,)).fetchone()
            if not payment:
                self.send_error(404, "Pago no encontrado")
                return
            job = conn.execute("SELECT * FROM jobs WHERE id=?", (payment["job_id"],)).fetchone()
            is_usd = job["currency"] == "USD"
            exchange_rate = None
            gtq_amount = amount
            if is_usd:
                # Sin tipo de cambio nuevo se conserva el que ya tenia el pago.
                exchange_rate = optional_float(body.get("exchangeRate")) or payment["exchange_rate"]
                if not exchange_rate or exchange_rate <= 0:
                    rate_info = fetch_usd_gtq_rate()
                    if not rate_info.get("ok") or not rate_info.get("rate"):
                        self.send_error(
                            400,
                            "No se pudo obtener el tipo de cambio del día. Escríbelo manualmente e intenta de nuevo.",
                        )
                        return
                    exchange_rate = float(rate_info["rate"])
                gtq_amount = round(amount * exchange_rate, 2)
            account = valid_account(
                body.get("account") or payment["account"] or role_account("usd" if is_usd else "main"), payment["account"]
            )
            try:
                if "ahorroId" in body:
                    ahorro = self._resolve_job_ahorro(conn, body.get("ahorroId"))
                else:
                    # Sin indicarlo, se conserva el ahorro donde ya estaba depositado (si sigue existiendo).
                    current = (
                        conn.execute(
                            "SELECT ahorro_id FROM transactions WHERE id=? AND ahorro_id IS NOT NULL",
                            (payment["ahorro_transaction_id"],),
                        ).fetchone()
                        if payment["ahorro_transaction_id"] is not None
                        else None
                    )
                    ahorro = self._resolve_job_ahorro(conn, current["ahorro_id"] if current else None)
            except ValueError as exc:
                self.send_error(400, str(exc))
                return
            now = datetime.now().isoformat(timespec="seconds")
            # Un deposito que se agrega al editar lleva la fecha de hoy (cuando se hace la accion);
            # uno que ya existia solo cambia de fecha si iba junto con la fecha del pago.
            deposit_tx_id = self._sync_job_deposit(
                conn,
                payment["ahorro_transaction_id"],
                ahorro,
                job["name"],
                concept,
                datetime.now().strftime("%Y-%m-%d"),
                gtq_amount,
                now,
                follow_dates=(payment["date"], date),
            )
            conn.execute(
                """
                UPDATE job_payments
                SET date=?, concept=?, amount=?, exchange_rate=?, gtq_amount=?, account=?, note=?,
                    ahorro_transaction_id=?
                WHERE id=?
                """,
                (date, concept, amount, exchange_rate, gtq_amount, account, note, deposit_tx_id, payment_id),
            )
            if payment["transaction_id"] is not None:
                # El ingreso de Movimientos refleja el pago: se mantiene en sincronia.
                conn.execute(
                    """
                    UPDATE transactions
                    SET date=?, category=?, description=?, account=?, amount=?, usd_amount=?
                    WHERE id=?
                    """,
                    (
                        date,
                        job_income_category(concept, account),
                        f"{concept} {job['name']}"[:75],
                        account,
                        gtq_amount,
                        amount if is_usd else None,
                        payment["transaction_id"],
                    ),
                )
        self.send_json(build_jobs_state(body.get("month") or current_month()))

    def deposit_job_payment(self, payment_id: int, body: dict) -> None:
        """Deposita en un ahorro un pago que ya estaba registrado (o cambia el ahorro donde estaba)."""
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            payment = conn.execute("SELECT * FROM job_payments WHERE id=?", (payment_id,)).fetchone()
            if not payment:
                self.send_error(404, "Pago no encontrado")
                return
            try:
                ahorro = self._resolve_job_ahorro(conn, body.get("ahorroId"))
            except ValueError as exc:
                self.send_error(400, str(exc))
                return
            if ahorro is None:
                self.send_error(400, "Elige el ahorro donde quieres depositar el pago")
                return
            job = conn.execute("SELECT name FROM jobs WHERE id=?", (payment["job_id"],)).fetchone()
            # Con el boton, el deposito lleva la fecha de hoy (cuando se hace la accion), no la del pago.
            # Si el pago ya estaba depositado y solo se cambia de ahorro, conserva su fecha.
            deposit_tx_id = self._sync_job_deposit(
                conn,
                payment["ahorro_transaction_id"],
                ahorro,
                job["name"],
                payment["concept"],
                datetime.now().strftime("%Y-%m-%d"),
                float(payment["gtq_amount"]),
                now,
            )
            conn.execute(
                "UPDATE job_payments SET ahorro_transaction_id=? WHERE id=?", (deposit_tx_id, payment_id)
            )
        self.send_json(build_jobs_state(body.get("month") or current_month()))

    def delete_job_payment(self, payment_id: int, month: str) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            payment = conn.execute("SELECT * FROM job_payments WHERE id=?", (payment_id,)).fetchone()
            if not payment:
                self.send_error(404, "Cobro no encontrado")
                return
            linked_ids = [
                tx_id for tx_id in (payment["transaction_id"], payment["ahorro_transaction_id"]) if tx_id is not None
            ]
            if linked_ids:
                placeholders = ",".join("?" * len(linked_ids))
                tx_rows = conn.execute(
                    f"SELECT * FROM transactions WHERE id IN ({placeholders})", linked_ids
                ).fetchall()
                if tx_rows:
                    self._archive_transactions(conn, tx_rows, now)
                    conn.execute(f"DELETE FROM transactions WHERE id IN ({placeholders})", linked_ids)
            archived = conn.execute("DELETE FROM job_payments WHERE id=?", (payment_id,)).rowcount == 0
        if not archived:  # si fue a la Papelera, su comprobante se conserva hasta vaciarla
            delete_job_attachment(payment["attachment_path"])
        self.send_json(build_jobs_state(month))

    def update_job_payment_attachment(self, payment_id: int, fields: dict, file: dict | None) -> None:
        if not file:
            self.send_error(400, "Debes seleccionar un archivo PDF o imagen")
            return
        with db_connection() as conn:
            existing = conn.execute(
                "SELECT attachment_path FROM job_payments WHERE id=?", (payment_id,)
            ).fetchone()
            if not existing:
                self.send_error(404, "Cobro no encontrado")
                return
            try:
                filename, file_path, mime = save_job_payment_attachment(payment_id, file)
            except ValueError as exc:
                self.send_error(400, str(exc))
                return
            relative_path = stored_path(file_path)
            conn.execute(
                """
                UPDATE job_payments
                SET attachment_name=?, attachment_path=?, attachment_mime=?
                WHERE id=?
                """,
                (filename, relative_path, mime, payment_id),
            )
        if existing["attachment_path"] != relative_path:
            delete_job_attachment(existing["attachment_path"])
        self.send_json(build_jobs_state(fields.get("month") or current_month()))

    def serve_jobs_export(self, month: str) -> None:
        state = build_jobs_state(month)
        self.send_file_bytes(
            build_jobs_xlsx(state),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            f'trabajos-{state["month"]}.xlsx',
        )

    def create_house_payment(self, body: dict, file: dict | None = None) -> None:
        amount = float(body.get("amount") or 0)
        if amount <= 0:
            self.send_error(400, "El monto debe ser mayor a cero")
            return
        description = (body.get("description", "").strip() or "Pago de la casa")[:90]
        payment_date = normalize_date(body.get("paymentDate") or body.get("date") or datetime.now().strftime("%Y-%m-%d"))
        account = valid_account(body.get("account") or role_account("savings"))
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO house_payments
                (payment_date, description, amount, account, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (payment_date, description, amount, account, now),
            )
            payment_id = cursor.lastrowid
            ahorro_id = paying_savings(conn, account, amount)
            tx_cursor = conn.execute(
                """
                INSERT INTO transactions
                (date, type, category, description, account, amount, source_import_id, ahorro_id, created_at)
                VALUES (?, 'Gasto', ?, ?, ?, ?, NULL, ?, ?)
                """,
                (
                    payment_date,
                    HOUSE_PAYMENT_CATEGORY,
                    description,
                    account,
                    amount,
                    ahorro_id,
                    now,
                ),
            )
            conn.execute(
                "UPDATE house_payments SET transaction_id=? WHERE id=?",
                (tx_cursor.lastrowid, payment_id),
            )
            if file:
                try:
                    filename, file_path, mime = save_house_attachment(payment_id, file)
                except ValueError as exc:
                    conn.rollback()
                    self.send_error(400, str(exc))
                    return
                conn.execute(
                    """
                    UPDATE house_payments
                    SET attachment_name=?, attachment_path=?, attachment_mime=?
                    WHERE id=?
                    """,
                    (filename, stored_path(file_path), mime, payment_id),
                )
        self.send_json(build_house_state(payment_date[:7]), status=201)

    def update_house_attachment(self, payment_id: int, file: dict | None) -> None:
        if not file:
            self.send_error(400, "Debes seleccionar un archivo PDF o imagen")
            return
        with db_connection() as conn:
            existing = conn.execute(
                "SELECT payment_date, attachment_path FROM house_payments WHERE id=?",
                (payment_id,),
            ).fetchone()
            if not existing:
                self.send_error(404, "Pago de casa no encontrado")
                return
            try:
                filename, file_path, mime = save_house_attachment(payment_id, file)
            except ValueError as exc:
                self.send_error(400, str(exc))
                return
            relative_path = stored_path(file_path)
            conn.execute(
                """
                UPDATE house_payments
                SET attachment_name=?, attachment_path=?, attachment_mime=?
                WHERE id=?
                """,
                (filename, relative_path, mime, payment_id),
            )
        if existing["attachment_path"] != relative_path:
            delete_house_attachment(existing["attachment_path"])
        self.send_json(build_house_state(existing["payment_date"][:7]))

    def delete_house_payment(self, payment_id: int) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            row = conn.execute("SELECT * FROM house_payments WHERE id=?", (payment_id,)).fetchone()
            if row is None:
                self.send_error(404, "Pago de casa no encontrado")
                return
            tx_rows = conn.execute("SELECT * FROM transactions WHERE id=?", (row["transaction_id"],)).fetchall()
            self._archive_transactions(conn, tx_rows, now)
            conn.execute("DELETE FROM transactions WHERE id=?", (row["transaction_id"],))
            conn.execute("DELETE FROM house_payments WHERE id=?", (payment_id,))
        if not tx_rows:  # si fue a la Papelera, su comprobante se conserva hasta vaciarla
            delete_house_attachment(row["attachment_path"])
        self.send_json({"ok": True})

    def handle_projects(self, method: str, path: str) -> None:
        number = r"(\d{1,12})"
        if path == "/api/projects":
            if method == "GET":
                kinds = [{"key": key, "label": label} for key, (label, _) in PROJECT_KINDS.items()]
                self.send_json({"projects": list_projects(), "kinds": kinds})
            elif method == "POST":
                self.save_project(None, self.read_json())
            else:
                self.send_error(404, "No encontrado")
        elif match := re.fullmatch(f"/api/projects/{number}", path):
            if method == "GET":
                self.send_project(int(match[1]))
            elif method == "PUT":
                self.save_project(int(match[1]), self.read_json())
            elif method == "DELETE":
                self.delete_project(int(match[1]))
            else:
                self.send_error(404, "No encontrado")
        elif method == "GET" and (match := re.fullmatch(f"/api/projects/{number}/export", path)):
            self.serve_project_export(int(match[1]))
        elif method == "POST" and (match := re.fullmatch(f"/api/projects/{number}/expenses", path)):
            body, file, payment_file = self.read_wedding_expense_create_payload()
            self.save_project_expense(int(match[1]), None, body, file, payment_file)
        elif method == "PUT" and (match := re.fullmatch(f"/api/projects/expenses/{number}", path)):
            self.save_project_expense(None, int(match[1]), self.read_json())
        elif method == "DELETE" and (match := re.fullmatch(f"/api/projects/expenses/{number}", path)):
            self.delete_project_expense(int(match[1]))
        elif method == "POST" and (match := re.fullmatch(f"/api/projects/expenses/{number}/payments", path)):
            body, file = self.read_wedding_expense_payload()
            self.create_project_payment(int(match[1]), body, file)
        elif method == "POST" and (match := re.fullmatch(f"/api/projects/expenses/{number}/attachment", path)):
            _, file = self.read_wedding_expense_payload()
            self.update_project_attachment(int(match[1]), file)
        elif method == "GET" and (match := re.fullmatch(f"/api/projects/expenses/{number}/attachment", path)):
            self.serve_attachment("project_expenses", int(match[1]))
        else:
            self.send_error(404, "No encontrado")

    def send_project(self, project_id: int, status: int = 200) -> None:
        state = build_project_state(project_id)
        if state is None:
            self.send_error(404, "Sección no encontrada")
            return
        self.send_json(state, status=status)

    def save_project(self, project_id: int | None, body: dict) -> None:
        try:
            name = clean_catalog_name(body.get("name"))
            kind = project_kind(body.get("kind"))
        except ValueError as exc:
            self.send_error(400, str(exc))
            return
        icon = body.get("icon")
        budget = optional_float(body.get("budget")) or 0
        if len(name) > 30:
            self.send_error(400, "Usa un nombre de hasta 30 caracteres")
        elif icon not in PROJECT_ICONS:
            self.send_error(400, "Elige un icono de la lista")
        elif not 0 <= budget < 1e12:
            self.send_error(400, "El presupuesto no es válido")
        else:
            with db_connection() as conn:
                others = conn.execute("SELECT id, name FROM projects").fetchall()
                if any(row["name"].casefold() == name.casefold() and row["id"] != project_id for row in others):
                    self.send_error(400, "Ya tienes una sección con ese nombre")
                    return
                if project_id is None:
                    if len(others) >= MAX_PROJECTS:
                        self.send_error(400, f"Puedes tener hasta {MAX_PROJECTS} secciones")
                        return
                    project_id = conn.execute(
                        "INSERT INTO projects (name, icon, kind, budget, created_at) VALUES (?, ?, ?, ?, ?)",
                        (name, icon, kind, budget, datetime.now().isoformat(timespec="seconds")),
                    ).lastrowid
                elif not conn.execute(
                    "UPDATE projects SET name=?, icon=?, kind=?, budget=? WHERE id=?",
                    (name, icon, kind, budget, project_id),
                ).rowcount:
                    self.send_error(404, "Sección no encontrada")
                    return
            self.send_json({"ok": True, "id": project_id, "projects": list_projects()})

    def delete_project(self, project_id: int) -> None:
        """Quita la seccion; los abonos ya anotados se quedan en Movimientos porque ese dinero si se gasto."""
        with db_connection() as conn:
            paths = [
                row["attachment_path"]
                for row in conn.execute("SELECT attachment_path FROM project_expenses WHERE project_id=?", (project_id,))
            ]
            for table in ("transactions", "transactions_trash"):
                conn.execute(
                    f"UPDATE {table} SET project_expense_id=NULL "
                    "WHERE project_expense_id IN (SELECT id FROM project_expenses WHERE project_id=?)",
                    (project_id,),
                )
            conn.execute("DELETE FROM project_expenses WHERE project_id=?", (project_id,))
            found = conn.execute("DELETE FROM projects WHERE id=?", (project_id,)).rowcount
        if not found:
            self.send_error(404, "Sección no encontrada")
            return
        for relative_path in paths:
            delete_attachment(user_path(PROJECT_FILES), relative_path)
        self.send_json({"ok": True, "projects": list_projects()})

    def _insert_project_payment(
        self, conn: sqlite3.Connection, expense_id: int, date: str, amount: float, account: str, note: str
    ) -> int:
        expense = conn.execute(
            "SELECT e.description, p.name FROM project_expenses e JOIN projects p ON p.id = e.project_id WHERE e.id=?",
            (expense_id,),
        ).fetchone()
        description = f"{expense['name']}: {expense['description']}" + (f" - {note}" if note else "")
        return conn.execute(
            """
            INSERT INTO transactions
            (date, type, category, description, account, amount, ahorro_id, project_expense_id, created_at)
            VALUES (?, 'Gasto', ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                date, PROJECT_PAYMENT_CATEGORY, description[:75], account, amount,
                paying_savings(conn, account, amount), expense_id, datetime.now().isoformat(timespec="seconds"),
            ),
        ).lastrowid

    def _attach_to(self, conn: sqlite3.Connection, table: str, row_id: int, save, file: dict) -> str:
        filename, file_path, mime = save(row_id, file)
        relative_path = stored_path(file_path)
        conn.execute(
            f"UPDATE {table} SET attachment_name=?, attachment_path=?, attachment_mime=? WHERE id=?",
            (filename, relative_path, mime, row_id),
        )
        return relative_path

    def save_project_expense(
        self, project_id: int | None, expense_id: int | None, body: dict,
        file: dict | None = None, payment_file: dict | None = None,
    ) -> None:
        amount = round(optional_float(body.get("amount")) or 0, 2)
        initial = round(optional_float(body.get("initialPayment")) or 0, 2)
        description = str(body.get("description") or "").strip()[:90]
        category = str(body.get("category") or "").strip()[:40] or "Otro"
        vendor = str(body.get("vendor") or "").strip()[:90]
        date = normalize_date(body["date"]) if body.get("date") else ""
        account = valid_account(body.get("originAccount") or role_account("main"))
        if not description:
            self.send_error(400, "Escribe el concepto del gasto")
            return
        if not 0 < amount < 1e12:
            self.send_error(400, "El monto debe ser mayor a cero")
            return
        if not 0 <= initial <= amount:
            self.send_error(400, "El abono inicial no puede ser mayor al monto del gasto")
            return
        if initial and account not in load_catalog()["accounts"]:
            self.send_error(400, "Elige la cuenta de la que salió el abono")
            return
        with db_connection() as conn:
            if expense_id is None:
                if not conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
                    self.send_error(404, "Sección no encontrada")
                    return
                expense_id = conn.execute(
                    """
                    INSERT INTO project_expenses (project_id, date, description, category, vendor, amount, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (project_id, date, description, category, vendor, amount, datetime.now().isoformat(timespec="seconds")),
                ).lastrowid
                try:
                    if file:
                        self._attach_to(conn, "project_expenses", expense_id, save_project_attachment, file)
                    if initial:
                        payment_date = normalize_date(body.get("paymentDate") or datetime.now().strftime("%Y-%m-%d"))
                        tx_id = self._insert_project_payment(conn, expense_id, payment_date, initial, account, "")
                        if payment_file:
                            self._attach_to(conn, "transactions", tx_id, save_transaction_attachment, payment_file)
                except ValueError as exc:
                    conn.rollback()
                    self.send_error(400, str(exc))
                    return
                status = 201
            else:
                row = conn.execute("SELECT project_id FROM project_expenses WHERE id=?", (expense_id,)).fetchone()
                if not row:
                    self.send_error(404, "Gasto no encontrado")
                    return
                project_id = row["project_id"]
                paid = conn.execute(
                    "SELECT COALESCE(SUM(amount), 0) FROM transactions WHERE project_expense_id=?", (expense_id,)
                ).fetchone()[0]
                if amount < round(paid, 2):
                    self.send_error(400, f"El monto no puede ser menor a lo ya abonado (Q{paid:.2f})")
                    return
                conn.execute(
                    "UPDATE project_expenses SET date=?, description=?, category=?, vendor=?, amount=? WHERE id=?",
                    (date, description, category, vendor, amount, expense_id),
                )
                status = 200
        self.send_project(project_id, status=status)

    def create_project_payment(self, expense_id: int, body: dict, file: dict | None = None) -> None:
        amount = round(optional_float(body.get("amount")) or 0, 2)
        date = normalize_date(body.get("date") or datetime.now().strftime("%Y-%m-%d"))
        note = str(body.get("note") or "").strip()[:40]
        account = valid_account(body.get("originAccount") or role_account("main"))
        if not 0 < amount < 1e12:
            self.send_error(400, "El abono debe ser mayor a cero")
            return
        if account not in load_catalog()["accounts"]:
            self.send_error(400, "Elige la cuenta de la que salió el abono")
            return
        with db_connection() as conn:
            expense = conn.execute(
                "SELECT project_id, amount FROM project_expenses WHERE id=?", (expense_id,)
            ).fetchone()
            if not expense:
                self.send_error(404, "Gasto no encontrado")
                return
            paid = conn.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM transactions WHERE project_expense_id=?", (expense_id,)
            ).fetchone()[0]
            pending = round(float(expense["amount"]) - float(paid), 2)
            if amount > pending:
                self.send_error(400, f"El abono excede el monto pendiente (Q{max(pending, 0):.2f})")
                return
            tx_id = self._insert_project_payment(conn, expense_id, date, amount, account, note)
            if file:
                try:
                    self._attach_to(conn, "transactions", tx_id, save_transaction_attachment, file)
                except ValueError as exc:
                    conn.rollback()
                    self.send_error(400, str(exc))
                    return
        self.send_project(expense["project_id"], status=201)

    def update_project_attachment(self, expense_id: int, file: dict | None) -> None:
        if not file:
            self.send_error(400, "Debes seleccionar un archivo PDF o imagen")
            return
        with db_connection() as conn:
            existing = conn.execute(
                "SELECT project_id, attachment_path FROM project_expenses WHERE id=?", (expense_id,)
            ).fetchone()
            if not existing:
                self.send_error(404, "Gasto no encontrado")
                return
            try:
                relative_path = self._attach_to(conn, "project_expenses", expense_id, save_project_attachment, file)
            except ValueError as exc:
                self.send_error(400, str(exc))
                return
        if existing["attachment_path"] != relative_path:
            delete_attachment(user_path(PROJECT_FILES), existing["attachment_path"])
        self.send_project(existing["project_id"])

    def delete_project_expense(self, expense_id: int) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            expense = conn.execute(
                "SELECT project_id, attachment_path FROM project_expenses WHERE id=?", (expense_id,)
            ).fetchone()
            if not expense:
                self.send_error(404, "Gasto no encontrado")
                return
            # Los abonos van a la Papelera, igual que al eliminar un gasto de boda.
            rows = conn.execute("SELECT * FROM transactions WHERE project_expense_id=?", (expense_id,)).fetchall()
            self._archive_transactions(conn, rows, now)
            conn.execute("DELETE FROM transactions WHERE project_expense_id=?", (expense_id,))
            conn.execute("DELETE FROM project_expenses WHERE id=?", (expense_id,))
        delete_attachment(user_path(PROJECT_FILES), expense["attachment_path"])
        self.send_project(expense["project_id"])

    def serve_project_export(self, project_id: int) -> None:
        state = build_project_state(project_id)
        if state is None:
            self.send_error(404, "Sección no encontrada")
            return
        # Sin presupuesto no hay disponible que mostrar, igual que en la pantalla.
        shown = state if state["budget"] else {**state, "budget": "Sin definir", "available": "-"}
        payload = build_wedding_xlsx(shown, title=state["name"], sheet="Proyecto")
        filename = f'{safe_filename(state["name"])}-{datetime.now().strftime("%Y-%m-%d")}.xlsx'
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def create_wedding_expense(
        self, body: dict, file: dict | None = None, initial_payment_file: dict | None = None
    ) -> None:
        amount = float(body.get("amount") or 0)
        initial_payment = float(body.get("initialPayment") or 0)
        if amount <= 0:
            self.send_error(400, "El monto debe ser mayor a cero")
            return
        if round(initial_payment, 2) > round(amount, 2):
            self.send_error(400, "El abono inicial no puede ser mayor al monto del gasto")
            return
        description = (body.get("description", "").strip() or "Gasto de boda")[:90]
        category = body.get("category") or "Otro"
        vendor = (body.get("vendor", "").strip())[:90]
        date = normalize_date(body.get("date") or datetime.now().strftime("%Y-%m-%d"))
        payment_date = normalize_date(body.get("paymentDate") or date)
        origin_account = valid_account(body.get("originAccount") or role_account("savings"))
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO wedding_expenses
                (date, description, category, vendor, amount, legacy_id, created_at)
                VALUES (?, ?, ?, ?, ?, NULL, ?)
                """,
                (date, description, category, vendor, amount, now),
            )
            expense_id = cursor.lastrowid
            if file:
                try:
                    filename, file_path, mime = save_wedding_attachment(expense_id, file)
                except ValueError as exc:
                    conn.rollback()
                    self.send_error(400, str(exc))
                    return
                conn.execute(
                    """
                    UPDATE wedding_expenses
                    SET attachment_name=?, attachment_path=?, attachment_mime=?
                    WHERE id=?
                    """,
                    (filename, stored_path(file_path), mime, expense_id),
                )
            if initial_payment > 0:
                payment_amount = min(initial_payment, amount)
                payment_cursor = conn.execute(
                    """
                    INSERT INTO wedding_payments
                    (expense_id, date, amount, note, legacy_id, origin_account, created_at)
                    VALUES (?, ?, ?, ?, NULL, ?, ?)
                    """,
                    (
                        expense_id,
                        payment_date,
                        payment_amount,
                        "Abono inicial",
                        origin_account,
                        now,
                    ),
                )
                payment_id = payment_cursor.lastrowid
                ahorro_id = paying_savings(conn, origin_account, payment_amount)
                tx_cursor = conn.execute(
                    """
                    INSERT INTO transactions
                    (date, type, category, description, account, amount, source_import_id, ahorro_id, created_at)
                    VALUES (?, 'Gasto', ?, ?, ?, ?, NULL, ?, ?)
                    """,
                    (
                        payment_date,
                        WEDDING_PAYMENT_CATEGORY,
                        f"Abono {description}"[:75],
                        origin_account,
                        payment_amount,
                        ahorro_id,
                        now,
                    ),
                )
                conn.execute(
                    "UPDATE wedding_payments SET transaction_id=? WHERE id=?",
                    (tx_cursor.lastrowid, payment_id),
                )
                if initial_payment_file:
                    try:
                        payment_filename, payment_file_path, payment_mime = save_wedding_payment_attachment(
                            payment_id, initial_payment_file
                        )
                    except ValueError as exc:
                        conn.rollback()
                        self.send_error(400, str(exc))
                        return
                    conn.execute(
                        """
                        UPDATE wedding_payments
                        SET attachment_name=?, attachment_path=?, attachment_mime=?
                        WHERE id=?
                        """,
                        (payment_filename, stored_path(payment_file_path), payment_mime, payment_id),
                    )
        self.send_json(build_wedding_state(), status=201)

    def update_wedding_expense(self, expense_id: int, body: dict) -> None:
        amount = float(body.get("amount") or 0)
        if amount <= 0:
            self.send_error(400, "El monto debe ser mayor a cero")
            return
        description = (body.get("description", "").strip() or "Gasto de boda")[:90]
        category = body.get("category") or "Otro"
        vendor = (body.get("vendor", "").strip())[:90]
        date = normalize_date(body.get("date") or datetime.now().strftime("%Y-%m-%d"))
        with db_connection() as conn:
            paid_so_far = conn.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM wedding_payments WHERE expense_id=?",
                (expense_id,),
            ).fetchone()[0]
            if round(amount, 2) < round(paid_so_far, 2):
                self.send_error(
                    400,
                    f"El monto no puede ser menor a lo ya abonado (Q{paid_so_far:.2f})",
                )
                return
            cursor = conn.execute(
                """
                UPDATE wedding_expenses
                SET date=?, description=?, category=?, vendor=?, amount=?
                WHERE id=?
                """,
                (date, description, category, vendor, amount, expense_id),
            )
        if cursor.rowcount == 0:
            self.send_error(404, "Gasto de boda no encontrado")
            return
        self.send_json(build_wedding_state())

    def create_wedding_payment(self, expense_id: int, body: dict, file: dict | None = None) -> None:
        amount = float(body.get("amount") or 0)
        if amount <= 0:
            self.send_error(400, "El abono debe ser mayor a cero")
            return
        date = normalize_date(body.get("date", datetime.now().strftime("%Y-%m-%d")))
        note = (body.get("note", "").strip())[:90]
        origin_account = valid_account(body.get("originAccount") or role_account("savings"))
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            expense = conn.execute(
                "SELECT amount, description FROM wedding_expenses WHERE id=?", (expense_id,)
            ).fetchone()
            if not expense:
                self.send_error(404, "Gasto de boda no encontrado")
                return
            paid_so_far = conn.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM wedding_payments WHERE expense_id=?",
                (expense_id,),
            ).fetchone()[0]
            # Se redondea a centavos: 7446.19 - 5965.95 da 1480.2399999999998 en flotante y
            # rechazaba un abono de exactamente 1480.24.
            pending = round(float(expense["amount"]) - float(paid_so_far), 2)
            if round(amount, 2) > pending:
                self.send_error(400, f"El abono excede el monto pendiente (Q{max(pending, 0):.2f})")
                return
            cursor = conn.execute(
                """
                INSERT INTO wedding_payments
                (expense_id, date, amount, note, legacy_id, origin_account, created_at)
                VALUES (?, ?, ?, ?, NULL, ?, ?)
                """,
                (expense_id, date, amount, note, origin_account, now),
            )
            payment_id = cursor.lastrowid
            ahorro_id = paying_savings(conn, origin_account, amount)
            tx_cursor = conn.execute(
                """
                INSERT INTO transactions
                (date, type, category, description, account, amount, source_import_id, ahorro_id, created_at)
                VALUES (?, 'Gasto', ?, ?, ?, ?, NULL, ?, ?)
                """,
                (
                    date,
                    WEDDING_PAYMENT_CATEGORY,
                    f"Abono {expense['description']}"[:75],
                    origin_account,
                    amount,
                    ahorro_id,
                    now,
                ),
            )
            conn.execute(
                "UPDATE wedding_payments SET transaction_id=? WHERE id=?",
                (tx_cursor.lastrowid, payment_id),
            )
            if file:
                try:
                    filename, file_path, mime = save_wedding_payment_attachment(payment_id, file)
                except ValueError as exc:
                    conn.rollback()
                    self.send_error(400, str(exc))
                    return
                conn.execute(
                    """
                    UPDATE wedding_payments
                    SET attachment_name=?, attachment_path=?, attachment_mime=?
                    WHERE id=?
                    """,
                    (filename, stored_path(file_path), mime, payment_id),
                )
        self.send_json(build_wedding_state(), status=201)

    def update_wedding_payment(self, payment_id: int, body: dict) -> None:
        amount = round(optional_float(body.get("amount")) or 0, 2)
        if amount <= 0:
            self.send_error(400, "El abono debe ser mayor a cero")
            return
        date = normalize_date(body.get("date") or datetime.now().strftime("%Y-%m-%d"))
        note = str(body.get("note") or "").strip()[:90]
        with db_connection() as conn:
            payment = conn.execute("SELECT * FROM wedding_payments WHERE id=?", (payment_id,)).fetchone()
            if not payment:
                self.send_error(404, "Abono no encontrado")
                return
            expense = conn.execute(
                "SELECT amount FROM wedding_expenses WHERE id=?", (payment["expense_id"],)
            ).fetchone()
            paid_others = conn.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM wedding_payments WHERE expense_id=? AND id<>?",
                (payment["expense_id"], payment_id),
            ).fetchone()[0]
            # Lo que este abono puede valer como maximo: el total del gasto menos los otros abonos.
            # Se compara en centavos para evitar errores de redondeo en flotante.
            allowed = round(float(expense["amount"]) - float(paid_others), 2)
            if amount > allowed:
                self.send_error(400, f"El abono excede el monto pendiente (Q{max(allowed, 0):.2f})")
                return
            origin_account = valid_account(
                body.get("originAccount") or payment["origin_account"] or role_account("savings"), payment["origin_account"]
            )
            conn.execute(
                "UPDATE wedding_payments SET date=?, amount=?, note=?, origin_account=? WHERE id=?",
                (date, amount, note, origin_account, payment_id),
            )
            if payment["transaction_id"] is not None:
                # El gasto vinculado en Movimientos (y el saldo del ahorro de origen) sigue al abono.
                conn.execute(
                    "UPDATE transactions SET date=?, account=?, amount=? WHERE id=?",
                    (date, origin_account, amount, payment["transaction_id"]),
                )
                if origin_account != payment["origin_account"]:
                    conn.execute(
                        "UPDATE transactions SET ahorro_id=? WHERE id=?",
                        (paying_savings(conn, origin_account, amount), payment["transaction_id"]),
                    )
        self.send_json(build_wedding_state())

    def delete_wedding_payment(self, payment_id: int) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            payment = conn.execute("SELECT * FROM wedding_payments WHERE id=?", (payment_id,)).fetchone()
            if not payment:
                self.send_error(404, "Abono no encontrado")
                return
            # El gasto vinculado va a la Papelera, igual que al eliminar el gasto de boda completo.
            tx_rows = conn.execute("SELECT * FROM transactions WHERE id=?", (payment["transaction_id"],)).fetchall()
            self._archive_transactions(conn, tx_rows, now)
            conn.execute("DELETE FROM transactions WHERE id=?", (payment["transaction_id"],))
            conn.execute("DELETE FROM wedding_payments WHERE id=?", (payment_id,))
        if not tx_rows:  # si fue a la Papelera, su comprobante se conserva hasta vaciarla
            delete_wedding_attachment(payment["attachment_path"])
        self.send_json(build_wedding_state())

    def update_wedding_payment_attachment(self, payment_id: int, file: dict | None) -> None:
        if not file:
            self.send_error(400, "Debes seleccionar un archivo PDF o imagen")
            return
        with db_connection() as conn:
            existing = conn.execute(
                "SELECT attachment_path FROM wedding_payments WHERE id=?",
                (payment_id,),
            ).fetchone()
            if not existing:
                self.send_error(404, "Abono no encontrado")
                return
            try:
                filename, file_path, mime = save_wedding_payment_attachment(payment_id, file)
            except ValueError as exc:
                self.send_error(400, str(exc))
                return
            relative_path = stored_path(file_path)
            conn.execute(
                """
                UPDATE wedding_payments
                SET attachment_name=?, attachment_path=?, attachment_mime=?
                WHERE id=?
                """,
                (filename, relative_path, mime, payment_id),
            )
        if existing["attachment_path"] != relative_path:
            delete_wedding_attachment(existing["attachment_path"])
        self.send_json(build_wedding_state())

    def update_wedding_attachment(self, expense_id: int, file: dict | None) -> None:
        if not file:
            self.send_error(400, "Debes seleccionar un archivo PDF o imagen")
            return
        with db_connection() as conn:
            existing = conn.execute(
                "SELECT attachment_path FROM wedding_expenses WHERE id=?",
                (expense_id,),
            ).fetchone()
            if not existing:
                self.send_error(404, "Gasto de boda no encontrado")
                return
            try:
                filename, file_path, mime = save_wedding_attachment(expense_id, file)
            except ValueError as exc:
                self.send_error(400, str(exc))
                return
            relative_path = stored_path(file_path)
            conn.execute(
                """
                UPDATE wedding_expenses
                SET attachment_name=?, attachment_path=?, attachment_mime=?
                WHERE id=?
                """,
                (filename, relative_path, mime, expense_id),
            )
        if existing["attachment_path"] != relative_path:
            delete_wedding_attachment(existing["attachment_path"])
        self.send_json(build_wedding_state())

    def update_transaction_attachment(self, transaction_id: int, file: dict | None) -> None:
        if not file:
            self.send_error(400, "Debes seleccionar un archivo PDF o imagen")
            return
        with db_connection() as conn:
            existing = conn.execute(
                "SELECT attachment_path FROM transactions WHERE id=?",
                (transaction_id,),
            ).fetchone()
            if not existing:
                self.send_error(404, "Movimiento no encontrado")
                return
            try:
                filename, file_path, mime = save_transaction_attachment(transaction_id, file)
            except ValueError as exc:
                self.send_error(400, str(exc))
                return
            relative_path = stored_path(file_path)
            conn.execute(
                """
                UPDATE transactions
                SET attachment_name=?, attachment_path=?, attachment_mime=?
                WHERE id=?
                """,
                (filename, relative_path, mime, transaction_id),
            )
        if existing["attachment_path"] != relative_path:
            delete_transaction_attachment(existing["attachment_path"])
        self.send_json({"ok": True})

    def delete_wedding_expense(self, expense_id: int) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            row = conn.execute(
                "SELECT attachment_path FROM wedding_expenses WHERE id=?",
                (expense_id,),
            ).fetchone()
            payment_rows = conn.execute(
                "SELECT attachment_path, transaction_id FROM wedding_payments WHERE expense_id=?",
                (expense_id,),
            ).fetchall()
            transaction_ids = [p["transaction_id"] for p in payment_rows if p["transaction_id"] is not None]
            if transaction_ids:
                placeholders = ",".join("?" * len(transaction_ids))
                tx_rows = conn.execute(
                    f"SELECT * FROM transactions WHERE id IN ({placeholders})", transaction_ids
                ).fetchall()
                self._archive_transactions(conn, tx_rows, now)
                conn.execute(f"DELETE FROM transactions WHERE id IN ({placeholders})", transaction_ids)
            conn.execute("DELETE FROM wedding_payments WHERE expense_id=?", (expense_id,))
            cursor = conn.execute("DELETE FROM wedding_expenses WHERE id=?", (expense_id,))
        if cursor.rowcount == 0:
            self.send_error(404, "Gasto de boda no encontrado")
        else:
            delete_wedding_attachment(row["attachment_path"] if row else None)
            for payment_row in payment_rows:
                delete_wedding_attachment(payment_row["attachment_path"])
            self.send_json({"ok": True})

    def _debt_fields_from_body(self, body: dict) -> dict:
        debt_type = body.get("type") or DEBT_TYPES[0]
        if debt_type not in DEBT_TYPES:
            debt_type = DEBT_TYPES[0]
        name = (body.get("name", "").strip() or "Deuda")[:90]
        is_card = debt_type == "Tarjeta de credito"
        is_loan = debt_type == "Prestamo"
        is_other = debt_type == "Otro pago"
        bank = (body.get("bank") or user_banks()[0]) if (is_card or is_loan) else ""
        start_date_raw = body.get("startDate")
        end_date_raw = body.get("endDate")
        return {
            "type": debt_type,
            "name": name,
            "bank": bank,
            "credit_limit": optional_float(body.get("creditLimit")) if is_card else None,
            "credit_limit_usd": optional_float(body.get("creditLimitUsd")) if is_card else None,
            "original_amount": optional_float(body.get("originalAmount")),
            "original_amount_usd": optional_float(body.get("originalAmountUsd")) if is_card else None,
            "interest_rate": optional_float(body.get("interestRate")) if is_loan else None,
            "statement_day": optional_day(body.get("statementDay")) if is_card else None,
            "due_day": optional_day(body.get("dueDay")) if (is_card or is_loan) else None,
            "monthly_payment": optional_float(body.get("monthlyPayment")) if is_loan else None,
            "start_date": normalize_date(start_date_raw) if (is_loan and start_date_raw) else None,
            "end_date": normalize_date(end_date_raw) if ((is_loan or is_other) and end_date_raw) else None,
        }

    @staticmethod
    def _upsert_debt_card_month(conn: sqlite3.Connection, debt_id: int, month: str, fields: dict) -> None:
        current = card_month(card_ledger(conn), debt_id, month)
        amounts = [
            # Vaciar el campo cuando habia un saldo es decir que ya no se debe nada.
            0.0 if fields[column] is None and current[key] else fields[column]
            for column, key in (("original_amount", "original"), ("original_amount_usd", "original_usd"))
        ]
        if current["source"] and amounts == [current["original"], current["original_usd"]]:
            return  # solo se corrigio otro dato: el saldo sigue viniendo del mes anterior
        conn.execute(
            """
            INSERT INTO debt_card_months (debt_id, month, original_amount, original_amount_usd)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(debt_id, month) DO UPDATE SET
              original_amount=excluded.original_amount, original_amount_usd=excluded.original_amount_usd
            """,
            (debt_id, month, *amounts),
        )

    def create_debt(self, body: dict) -> None:
        fields = self._debt_fields_from_body(body)
        is_card = fields["type"] == "Tarjeta de credito"
        month = body.get("month") or current_month()
        initial_balance = 0.0 if is_card else (fields["original_amount"] or 0.0)
        initial_balance_usd = 0.0 if is_card else None
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO debts
                (type, name, bank, current_balance, credit_limit, credit_limit_usd, original_amount,
                 original_amount_usd, interest_rate, statement_day, due_day, monthly_payment, balance_usd,
                 start_date, end_date, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fields["type"], fields["name"], fields["bank"], initial_balance,
                    fields["credit_limit"], fields["credit_limit_usd"],
                    None if is_card else fields["original_amount"],
                    None if is_card else fields["original_amount_usd"],
                    fields["interest_rate"], fields["statement_day"],
                    fields["due_day"], fields["monthly_payment"], initial_balance_usd,
                    fields["start_date"], fields["end_date"], now,
                ),
            )
            if is_card:
                self._upsert_debt_card_month(conn, cursor.lastrowid, month, fields)
        self.send_json(build_debts_state(month), status=201)

    def update_debt(self, debt_id: int, body: dict) -> None:
        fields = self._debt_fields_from_body(body)
        is_card = fields["type"] == "Tarjeta de credito"
        month = body.get("month") or current_month()
        with db_connection() as conn:
            cursor = conn.execute(
                """
                UPDATE debts SET type=?, name=?, bank=?, credit_limit=?, credit_limit_usd=?,
                  original_amount=?, original_amount_usd=?, interest_rate=?, statement_day=?, due_day=?,
                  monthly_payment=?, start_date=?, end_date=?
                WHERE id=?
                """,
                (
                    fields["type"], fields["name"], fields["bank"], fields["credit_limit"], fields["credit_limit_usd"],
                    None if is_card else fields["original_amount"],
                    None if is_card else fields["original_amount_usd"],
                    fields["interest_rate"],
                    fields["statement_day"], fields["due_day"], fields["monthly_payment"],
                    fields["start_date"], fields["end_date"], debt_id,
                ),
            )
            if cursor.rowcount and is_card:
                self._upsert_debt_card_month(conn, debt_id, month, fields)
        if cursor.rowcount == 0:
            self.send_error(404, "Deuda no encontrada")
            return
        self.send_json(build_debts_state(month))

    def delete_debt(self, debt_id: int) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            debt_row = conn.execute("SELECT * FROM debts WHERE id=?", (debt_id,)).fetchone()
            if debt_row is None:
                self.send_error(404, "Deuda no encontrada")
                return
            payment_rows = conn.execute(
                "SELECT * FROM debt_payments WHERE debt_id=?",
                (debt_id,),
            ).fetchall()
            transaction_ids = [row["transaction_id"] for row in payment_rows if row["transaction_id"] is not None]
            tx_rows_map = {}
            if transaction_ids:
                placeholders = ",".join("?" * len(transaction_ids))
                for row in conn.execute(
                    f"SELECT * FROM transactions WHERE id IN ({placeholders})", transaction_ids
                ).fetchall():
                    tx_rows_map[row["id"]] = row
            for row in conn.execute("SELECT * FROM transactions WHERE debt_id=?", (debt_id,)).fetchall():
                tx_rows_map[row["id"]] = row
            tx_rows = list(tx_rows_map.values())

            debt_trash_id = self._archive_debt(conn, debt_row, now)
            tx_trash_ids = self._archive_transactions(
                conn, tx_rows, now, reason="debt_cascade", source_debt_trash_id=debt_trash_id
            )
            if payment_rows:
                self._archive_debt_payments(
                    conn,
                    payment_rows,
                    now,
                    reason="debt_cascade",
                    source_debt_trash_id=debt_trash_id,
                    tx_trash_id_by_original=tx_trash_ids,
                )

            if transaction_ids:
                placeholders = ",".join("?" * len(transaction_ids))
                conn.execute(f"DELETE FROM transactions WHERE id IN ({placeholders})", transaction_ids)
            conn.execute("DELETE FROM transactions WHERE debt_id=?", (debt_id,))
            conn.execute("DELETE FROM imports WHERE debt_id=?", (debt_id,))
            conn.execute("DELETE FROM debt_payments WHERE debt_id=?", (debt_id,))
            conn.execute("DELETE FROM debt_card_months WHERE debt_id=?", (debt_id,))
            conn.execute("DELETE FROM debts WHERE id=?", (debt_id,))
        self.send_json({"ok": True})

    def create_debt_payment(self, debt_id: int, body: dict, file: dict | None = None) -> None:
        amount = optional_float(body.get("amount")) or 0
        if amount <= 0:
            self.send_error(400, "El abono debe ser mayor a cero")
            return
        date = normalize_date(body.get("date", datetime.now().strftime("%Y-%m-%d")))
        note = (body.get("note", "").strip())[:90]
        origin_account = valid_account(body["originAccount"]) if body.get("originAccount") else None
        currency = body.get("currency") or "GTQ"
        if currency not in ("GTQ", "USD"):
            currency = "GTQ"
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            debt = conn.execute(
                "SELECT id, type, name, current_balance, balance_usd, original_amount FROM debts WHERE id=?", (debt_id,)
            ).fetchone()
            if not debt:
                self.send_error(404, "Deuda no encontrada")
                return
            if currency == "USD" and debt["type"] != "Tarjeta de credito":
                # El pago en dolares solo aplica a tarjetas de credito; cualquier otra
                # deuda solo maneja saldo en Quetzales.
                currency = "GTQ"

            existing = None
            choice = str(body.get("linkTransaction") or "")  # id del movimiento que ya es este pago, o "new"
            if origin_account and debt["type"] == "Tarjeta de credito" and choice != "new":
                found = unlinked_card_payments(conn, debt_id, origin_account, date, amount, currency)
                existing = next((row for row in found if str(row["id"]) == choice), None)
                if found and not existing:
                    raise InputError(
                        "Ya hay un pago de tarjeta igual en Movimientos.", status=409,
                        match={key: found[0][key] for key in ("id", "date", "description", "account")},
                    )
                if existing:
                    date = existing["date"]  # el abono y su movimiento llevan siempre la misma fecha

            owed = debt_owed(conn, debt, currency, date[:7])
            if owed is not None and round(amount, 2) > owed:
                if owed <= 0:
                    raise InputError("Esta deuda ya está pagada: no tiene saldo pendiente.")
                raise InputError("El abono es mayor a lo que debes. Saldo pendiente", limit=owed, currency=currency)

            exchange_rate = None
            gtq_amount = amount
            if currency == "USD" and existing:
                exchange_rate = round(existing["amount"] / amount, 6)
            elif currency == "USD":
                rate_info = fetch_usd_gtq_rate()
                if rate_info.get("ok") and rate_info.get("rate"):
                    exchange_rate = float(rate_info["rate"])
                    gtq_amount = round(amount * exchange_rate, 2)
                elif origin_account:
                    self.send_error(
                        400,
                        "No se pudo obtener el tipo de cambio del día para registrar el movimiento "
                        "vinculado. Intenta de nuevo.",
                    )
                    return

            transaction_id = existing["id"] if existing else None
            if origin_account and not existing:
                tx_cursor = conn.execute(
                    """
                    INSERT INTO transactions
                    (date, type, category, description, account, amount, usd_amount, source_import_id, created_at)
                    VALUES (?, 'Transferencia', ?, ?, ?, ?, ?, NULL, ?)
                    """,
                    (
                        date,
                        DEBT_PAYMENT_CATEGORY,
                        f"Pago {debt['name']}"[:75],
                        origin_account,
                        gtq_amount,
                        amount if currency == "USD" else None,
                        now,
                    ),
                )
                transaction_id = tx_cursor.lastrowid
            cursor = conn.execute(
                """
                INSERT INTO debt_payments
                (debt_id, date, amount, note, origin_account, transaction_id, currency, exchange_rate, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (debt_id, date, amount, note, origin_account, transaction_id, currency, exchange_rate, now),
            )
            if currency == "USD":
                new_balance = max(float(debt["balance_usd"] or 0) - amount, 0)
                conn.execute("UPDATE debts SET balance_usd=? WHERE id=?", (new_balance, debt_id))
            else:
                new_balance = max(float(debt["current_balance"] or 0) - amount, 0)
                conn.execute("UPDATE debts SET current_balance=? WHERE id=?", (new_balance, debt_id))
            if file:
                payment_id = cursor.lastrowid
                try:
                    filename, file_path, mime = save_debt_payment_attachment(payment_id, file)
                except ValueError as exc:
                    self.send_error(400, str(exc))
                    return
                conn.execute(
                    """
                    UPDATE debt_payments
                    SET attachment_name=?, attachment_path=?, attachment_mime=?
                    WHERE id=?
                    """,
                    (filename, stored_path(file_path), mime, payment_id),
                )
        self.send_json(build_debts_state(body.get("month") or current_month()), status=201)

    def _ahorro_fields_from_body(self, body: dict, saved_account: str | None = None) -> dict:
        ahorro_type = body.get("type") or AHORRO_TYPES[0]
        if ahorro_type not in AHORRO_TYPES:
            ahorro_type = AHORRO_TYPES[0]
        name = (body.get("name", "").strip() or "Ahorro")[:90]
        bank = body.get("bank") or user_banks()[0]
        account = valid_account(body.get("account") or role_account("main"), saved_account)
        initial_balance = optional_float(body.get("initialBalance")) or 0
        monthly_target = optional_float(body.get("monthlyTarget")) or 0
        return {
            "type": ahorro_type, "name": name, "bank": bank, "account": account,
            "initial_balance": initial_balance, "monthly_target": monthly_target,
        }

    def create_ahorro(self, body: dict) -> None:
        fields = self._ahorro_fields_from_body(body)
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            conn.execute(
                """
                INSERT INTO ahorros (type, name, bank, account, initial_balance, monthly_target, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fields["type"], fields["name"], fields["bank"], fields["account"],
                    fields["initial_balance"], fields["monthly_target"], now,
                ),
            )
        self.send_json(build_ahorros_state(), status=201)

    def update_ahorro(self, ahorro_id: int, body: dict) -> None:
        with db_connection() as conn:
            saved = conn.execute("SELECT account FROM ahorros WHERE id=?", (ahorro_id,)).fetchone()
        fields = self._ahorro_fields_from_body(body, saved and saved["account"])
        with db_connection() as conn:
            existing = conn.execute("SELECT type FROM ahorros WHERE id=?", (ahorro_id,)).fetchone()
            if not existing:
                self.send_error(404, "Ahorro no encontrado")
                return
            if existing["type"] != fields["type"]:
                has_movements = conn.execute(
                    "SELECT 1 FROM transactions WHERE ahorro_id=? LIMIT 1", (ahorro_id,)
                ).fetchone()
                if has_movements:
                    self.send_error(
                        400,
                        "No se puede cambiar el tipo de un ahorro que ya tiene movimientos registrados",
                    )
                    return
            cursor = conn.execute(
                "UPDATE ahorros SET type=?, name=?, bank=?, account=?, initial_balance=?, monthly_target=? WHERE id=?",
                (
                    fields["type"], fields["name"], fields["bank"], fields["account"],
                    fields["initial_balance"], fields["monthly_target"], ahorro_id,
                ),
            )
        if cursor.rowcount == 0:
            self.send_error(404, "Ahorro no encontrado")
            return
        self.send_json(build_ahorros_state())

    def delete_ahorro(self, ahorro_id: int) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            ahorro_row = conn.execute("SELECT * FROM ahorros WHERE id=?", (ahorro_id,)).fetchone()
            if ahorro_row is None:
                self.send_error(404, "Ahorro no encontrado")
                return
            tx_rows = conn.execute(
                "SELECT * FROM transactions WHERE ahorro_id=?", (ahorro_id,)
            ).fetchall()

            ahorro_trash_id = self._archive_ahorro(conn, ahorro_row, now)
            self._archive_transactions(
                conn, tx_rows, now, reason="ahorro_cascade", source_ahorro_trash_id=ahorro_trash_id
            )

            conn.execute("DELETE FROM transactions WHERE ahorro_id=?", (ahorro_id,))
            conn.execute("DELETE FROM ahorros WHERE id=?", (ahorro_id,))
        self.send_json({"ok": True, "undo": {"kind": "ahorros", "trashIds": [ahorro_trash_id]}})

    def create_ahorro_movement(self, ahorro_id: int, body: dict, file: dict | None = None) -> None:
        amount = optional_float(body.get("amount")) or 0
        if amount <= 0:
            self.send_error(400, "El monto debe ser mayor a cero")
            return
        direction = body.get("direction") or "Entrada"
        date = normalize_date(body.get("date", datetime.now().strftime("%Y-%m-%d")))
        now = datetime.now().isoformat(timespec="seconds")
        with db_connection() as conn:
            ahorro = conn.execute("SELECT id, type, account FROM ahorros WHERE id=?", (ahorro_id,)).fetchone()
            if not ahorro:
                self.send_error(404, "Ahorro no encontrado")
                return
            if ahorro["type"] == "Fondo":
                tx_type = "Transferencia"
                category = FUND_CATEGORY
                description = (body.get("description", "").strip() or "Aporte a fondo")[:75]
            else:
                tx_type = "Ahorro" if direction == "Entrada" else "Gasto"
                category = AHORRO_CATEGORY_IN if direction == "Entrada" else AHORRO_CATEGORY_OUT
                description = (body.get("description", "").strip() or "Movimiento de ahorro")[:75]
                if tx_type == "Gasto":
                    balance = ahorro_balance(conn, ahorro_id)
                    if round(amount, 2) > balance:
                        raise InputError(
                            "No puedes retirar más de lo que tienes en este ahorro. Saldo", limit=max(balance, 0)
                        )
            cursor = conn.execute(
                """
                INSERT INTO transactions
                (date, type, category, description, account, amount, source_import_id, ahorro_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (date, tx_type, category, description, ahorro["account"], amount, ahorro_id, now),
            )
            if file:
                transaction_id = cursor.lastrowid
                try:
                    filename, file_path, mime = save_transaction_attachment(transaction_id, file)
                except ValueError as exc:
                    self.send_error(400, str(exc))
                    return
                conn.execute(
                    """
                    UPDATE transactions
                    SET attachment_name=?, attachment_path=?, attachment_mime=?
                    WHERE id=?
                    """,
                    (filename, stored_path(file_path), mime, transaction_id),
                )
        self.send_json(build_ahorros_state(), status=201)

    def update_debt_payment_attachment(self, payment_id: int, fields: dict, file: dict | None) -> None:
        if not file:
            self.send_error(400, "Debes seleccionar un archivo PDF o imagen")
            return
        with db_connection() as conn:
            existing = conn.execute(
                "SELECT attachment_path FROM debt_payments WHERE id=?",
                (payment_id,),
            ).fetchone()
            if not existing:
                self.send_error(404, "Abono no encontrado")
                return
            try:
                filename, file_path, mime = save_debt_payment_attachment(payment_id, file)
            except ValueError as exc:
                self.send_error(400, str(exc))
                return
            relative_path = stored_path(file_path)
            conn.execute(
                """
                UPDATE debt_payments
                SET attachment_name=?, attachment_path=?, attachment_mime=?
                WHERE id=?
                """,
                (filename, relative_path, mime, payment_id),
            )
        if existing["attachment_path"] != relative_path:
            delete_debt_attachment(existing["attachment_path"])
        self.send_json(build_debts_state(fields.get("month") or current_month()))

    def serve_debt_transactions(self, debt_id: int) -> None:
        with db_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM transactions WHERE debt_id=? ORDER BY date DESC, id DESC",
                (debt_id,),
            ).fetchall()
        self.send_json([rowdict(row) for row in rows])

    def serve_debts_export(self, month: str) -> None:
        debts_state = build_debts_state(month)
        payload = build_debts_xlsx(debts_state, month)
        filename = f"deudas-{month}.xlsx"
        self.send_file_bytes(
            payload,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename,
        )

    def serve_ahorro_movements_export(self, ahorro_id: int) -> None:
        ahorro = next((a for a in build_ahorros_state()["ahorros"] if a["id"] == ahorro_id), None)
        if ahorro is None:
            self.send_error(404, "Ahorro no encontrado")
            return
        safe_name = re.sub(r"[^A-Za-z0-9_-]+", "-", ahorro["name"]).strip("-") or "ahorro"
        filename = f'movimientos-{safe_name}-{datetime.now().strftime("%Y-%m-%d")}.xlsx'
        self.send_file_bytes(
            build_ahorro_movements_xlsx(ahorro),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename,
        )

    def serve_ahorros_export(self) -> None:
        payload = build_ahorros_xlsx(build_ahorros_state())
        filename = f'ahorros-{datetime.now().strftime("%Y-%m-%d")}.xlsx'
        self.send_file_bytes(
            payload,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename,
        )

    def load_wedding_sample_data(self) -> None:
        if not DEMO_MODE:
            self.send_error(403, "Solo disponible en modo demo")
            return
        with db_connection() as conn:
            expense_rows = conn.execute("SELECT attachment_path FROM wedding_expenses").fetchall()
            payment_rows = conn.execute("SELECT attachment_path FROM wedding_payments").fetchall()
            conn.execute("DELETE FROM wedding_payments")
            conn.execute("DELETE FROM wedding_expenses")
            conn.execute(
                """
                INSERT INTO wedding_settings (key, value)
                VALUES ('budget', '60000')
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """
            )
            now = datetime.now().isoformat(timespec="seconds")
            for expense in WEDDING_SAMPLE_EXPENSES:
                cursor = conn.execute(
                    """
                    INSERT INTO wedding_expenses
                    (date, description, category, vendor, amount, legacy_id, created_at)
                    VALUES (?, ?, ?, ?, ?, NULL, ?)
                    """,
                    (
                        expense["date"],
                        expense["description"],
                        expense["category"],
                        expense["vendor"],
                        float(expense["amount"]),
                        now,
                    ),
                )
                initial_payment = float(expense.get("initialPayment") or 0)
                if initial_payment > 0:
                    conn.execute(
                        """
                        INSERT INTO wedding_payments
                        (expense_id, date, amount, note, legacy_id, created_at)
                        VALUES (?, ?, ?, ?, NULL, ?)
                        """,
                        (
                            cursor.lastrowid,
                            expense.get("paymentDate") or expense["date"],
                            min(initial_payment, float(expense["amount"])),
                            "Abono inicial",
                            now,
                        ),
                    )
        for row in expense_rows:
            delete_wedding_attachment(row["attachment_path"])
        for row in payment_rows:
            delete_wedding_attachment(row["attachment_path"])
        self.send_json(build_wedding_state(), status=201)

    def serve_attachment(self, table: str, row_id: int) -> None:
        with db_connection() as conn:
            row = conn.execute(
                f"SELECT attachment_name, attachment_path, attachment_mime FROM {table} WHERE id=?", (row_id,)
            ).fetchone()
        file_path = attachment_file(row["attachment_path"]) if row and row["attachment_path"] else None
        if not file_path or not file_path.is_file():
            self.send_error(404, "Archivo no encontrado")
            return
        name = (row["attachment_name"] or "archivo").replace('"', "'")
        self.send_response(200)
        self.send_header("Content-Type", row["attachment_mime"] or "application/octet-stream")
        self.send_header("Content-Disposition", f'inline; filename="{name}"')
        self.send_header("Content-Length", str(file_path.stat().st_size))
        self.end_headers()
        self.wfile.write(file_path.read_bytes())

    def serve_wedding_export(self) -> None:
        wedding = build_wedding_state()
        payload = build_wedding_xlsx(wedding)
        filename = f'gastos-boda-{datetime.now().strftime("%Y-%m-%d")}.xlsx'
        self.send_file_bytes(
            payload,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename,
        )

    def serve_transactions_export(self, month: str) -> None:
        dashboard = build_dashboard(month)
        payload = build_transactions_xlsx(dashboard, month)
        self.send_file_bytes(
            payload,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            f"movimientos-{month}.xlsx",
        )

    def serve_sales_export(self, month: str) -> None:
        dashboard = build_dashboard(month)
        payload = build_sales_xlsx(dashboard, month)
        self.send_file_bytes(
            payload,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            f"ventas-usd-{month}.xlsx",
        )

    def serve_house_export(self, month: str) -> None:
        house = build_house_state(month)
        payload = build_house_xlsx(house, month)
        self.send_file_bytes(
            payload,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            f"pago-casa-{month}.xlsx",
        )

    def serve_report_export(self, report: dict, file_format: str) -> None:
        if file_format in ("xlsx", "excel"):
            payload = build_report_xlsx(report)
            filename = f"{report_file_name(report)}.xlsx"
            self.send_file_bytes(
                payload,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                filename,
            )
            return
        if file_format == "pdf":
            payload = build_report_pdf(report)
            filename = f"{report_file_name(report)}.pdf"
            self.send_file_bytes(payload, "application/pdf", filename)
            return
        self.serve_report_csv(report)

    def export_backup(self) -> None:
        buffer = io.BytesIO()
        write_backup_zip(buffer)
        self.send_file_bytes(buffer.getvalue(), "application/zip", f"finanzas-respaldo-{datetime.now():%Y-%m-%d_%H%M%S}.zip")

    def backup_name_from(self, query: dict) -> str | None:
        name = (query.get("name") or [""])[0]
        if not BACKUP_NAME_RE.match(name) or not (backup_dir() / name).is_file():
            return None
        return name

    def serve_backup_file(self, query: dict) -> None:
        name = self.backup_name_from(query)
        if not name:
            self.send_error(404, "Respaldo no encontrado")
            return
        self.send_file_bytes((backup_dir() / name).read_bytes(), "application/zip", name)

    def create_backup(self) -> None:
        try:
            backup = create_backup_file()
        except Exception as error:
            self.send_json({"ok": False, "message": f"No se pudo crear el respaldo: {error}"}, status=500)
            return
        self.send_json({"ok": True, "message": "Respaldo creado.", "backup": backup, **build_backup_state()})

    def delete_backup_file(self, query: dict) -> None:
        name = self.backup_name_from(query)
        if not name:
            self.send_json({"ok": False, "message": "Respaldo no encontrado."}, status=404)
            return
        (backup_dir() / name).unlink(missing_ok=True)
        self.send_json({"ok": True, "message": "Respaldo eliminado.", **build_backup_state()})

    def restore_backup(self, query: dict) -> None:
        # Reemplaza todos los datos: exige una cabecera explicita (protege de envios cruzados desde otras paginas).
        if self.headers.get("X-Restore-Confirm") != "RESTAURAR":
            self.send_json({"ok": False, "message": "Falta la confirmación de la restauración."}, status=400)
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self.send_json({"ok": False, "message": "No se recibió ningún archivo."}, status=400)
            return
        # Solo el dueño puede traer el acceso de otro equipo; las demas cuentas conservan siempre el suyo.
        keep_profile = account_id() is not None or (query.get("keepProfile") or ["1"])[0] != "0"
        data_dir().mkdir(parents=True, exist_ok=True)
        upload = data_dir() / f"_restore_upload_{secrets.token_hex(6)}.zip"
        try:
            remaining = length
            with open(upload, "wb") as out:
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    out.write(chunk)
                    remaining -= len(chunk)
            result = restore_from_zip(upload, keep_profile=keep_profile)
        except RestoreError as error:
            self.send_json({"ok": False, "message": str(error)}, status=400)
            return
        except Exception:
            traceback.print_exc()
            self.send_json({"ok": False, "message": "No se pudo restaurar ese respaldo. Tus datos anteriores se conservaron."}, status=500)
            return
        finally:
            upload.unlink(missing_ok=True)
        self.send_json({"ok": True, "message": "Respaldo restaurado.", **result})

    def send_file_bytes(self, payload: bytes, content_type: str, filename: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def serve_report_csv(self, report: dict) -> None:
        output = io.StringIO()
        writer = SafeCsvWriter(output)
        writer.writerow(["Reporte financiero", report["periodText"], report_scope(report)])
        writer.writerow([])
        writer.writerow(["Resumen", "Monto Q"])
        writer.writerow(["Ingresos", report["summary"]["income"]])
        writer.writerow(["Gastos", report["summary"]["expenses"]])
        writer.writerow(["Ahorro", report["summary"]["savings"]])
        writer.writerow(["Resultado", report["summary"]["balance"]])
        writer.writerow([])
        writer.writerow([f"Comparado con {report['comparison']['periodText']}", "Actual Q", "Anterior Q", "Diferencia Q", "Cambio %"])
        for label, key in (
            ("Ingresos", "income"),
            ("Gastos", "expenses"),
            ("Ahorro", "savings"),
            ("Resultado", "balance"),
        ):
            metric = report["comparison"][key]
            writer.writerow(
                [
                    label,
                    metric["current"],
                    metric["previous"],
                    metric["delta"],
                    "" if metric["percent"] is None else round(metric["percent"] * 100, 2),
                ]
            )
        writer.writerow([])
        writer.writerow(
            [
                "Resumen por banco",
                "Ingresos Q",
                "Gastos Q",
                "Ahorro Q",
                "Transferencias Q",
                "Neto Q",
                "Movimientos",
            ]
        )
        for row in report["byBank"]:
            writer.writerow(
                [
                    row["bank"],
                    row["income"],
                    row["expenses"],
                    row["savings"],
                    row["transfers"],
                    row["net"],
                    row["count"],
                ]
            )
        writer.writerow([])
        writer.writerow(["Comparación mensual", "Ingresos", "Gastos", "Ahorro", "Resultado"])
        for row in report["trend"]:
            writer.writerow(
                [row["month"], row["income"], row["expenses"], row["savings"], row["balance"]]
            )
        writer.writerow([])
        writer.writerow(["Gastos por categoría", "Monto Q"])
        writer.writerows(report["byCategory"])
        writer.writerow([])
        writer.writerow(["Métodos de pago recurrentes", "Mensual equivalente Q"])
        writer.writerows(report["byPaymentMethod"])
        writer.writerow([])
        writer.writerow(["Gastos", "Fecha", "Categoría", "Cuenta", "Monto Q"])
        for row in report["expenses"]:
            writer.writerow(
                [row["description"], row["date"], row["category"], row["account"], row["amount"]]
            )
        payload = ("\ufeff" + output.getvalue()).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header(
            "Content-Disposition",
            f'attachment; filename="{report_file_name(report)}.csv"',
        )
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def serve_static(self, path: str) -> None:
        requested = "index.html" if path in ("", "/") else path.lstrip("/")
        file_path = (STATIC / requested).resolve()
        try:
            file_path.relative_to(STATIC.resolve())
        except ValueError:
            self.send_error(404)
            return
        if not file_path.exists() or not file_path.is_file():
            self.send_error(404)
            return
        content_type = {
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".png": "image/png",
            ".ico": "image/x-icon",
        }.get(file_path.suffix, "text/html; charset=utf-8")
        payload = file_path.read_bytes()
        if file_path.name == "index.html":
            try:
                css = build_brand_state()["css"]
            except Exception:
                css = ""
            payload = payload.replace(b"<!--BRAND_CSS-->", f'<style id="brandStyle">{css}</style>'.encode("utf-8"))
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        if file_path.name == "index.html":
            self.send_header("Content-Security-Policy", PAGE_CSP)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            raise InputError("Los datos enviados no son válidos.") from None
        return check_input(body)

    def send_json(self, data, status: int = 200) -> None:
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt: str, *args) -> None:
        print(f"{self.address_string()} - {fmt % args}")


def parse_multipart(handler: BaseHTTPRequestHandler) -> tuple[dict, dict]:
    content_type = handler.headers.get("Content-Type", "")
    match = re.search(r"boundary=(.+)", content_type)
    if not match:
        raise ValueError("Content-Type multipart invalido")
    boundary = ("--" + match.group(1)).encode()
    length = int(handler.headers.get("Content-Length", "0"))
    body = handler.rfile.read(length)
    fields: dict[str, str] = {}
    files: dict[str, dict] = {}
    for part in body.split(boundary):
        # Solo el salto que separa las partes: los del propio archivo le pertenecen (en UTF-16 recortarlos lo daña).
        part = part.removeprefix(b"\r\n").removesuffix(b"\r\n")
        if not part or part == b"--":
            continue
        header_blob, _, content = part.partition(b"\r\n\r\n")
        headers = header_blob.decode("utf-8", errors="replace")
        name_match = re.search(r'name="([^"]+)"', headers)
        if not name_match:
            continue
        name = name_match.group(1)
        filename_match = re.search(r'filename="([^"]*)"', headers)
        if filename_match:
            files[name] = {"filename": Path(filename_match.group(1)).name, "data": content}
        else:
            fields[name] = content.rstrip(b"\r\n").decode("utf-8", errors="replace")
    return fields, files


def month_available(budget: float, expenses: float) -> float | None:
    """Lo que queda del monto que la persona aparto para gastar en el mes.

    Los ingresos no suman (el monto ya sale de ellos) y las transferencias, como el pago de una tarjeta,
    no restan: ese gasto ya se conto al comprar. None si el mes no tiene monto.
    """
    return round(budget - expenses, 2) if budget > 0 else None


def build_monthly_control(month: str) -> dict:
    if not re.match(r"^\d{4}-\d{2}$", month or ""):
        month = datetime.now().strftime("%Y-%m")
    with db_connection() as conn:
        budget_row = conn.execute(
            "SELECT amount FROM monthly_budgets WHERE month = ?",
            (month,),
        ).fetchone()
        # Mes sin monto: se ofrece el ultimo que la persona uso. Solo es una sugerencia, no se guarda sola.
        last_budget = conn.execute(
            "SELECT month, amount FROM monthly_budgets WHERE month < ? AND amount > 0 ORDER BY month DESC LIMIT 1",
            (month,),
        ).fetchone()
        all_rows = conn.execute(
            "SELECT type, account, amount, source_import_id, ahorro_id, fund_id FROM transactions WHERE substr(date, 1, 7) = ?",
            (month,),
        ).fetchall()

    # Los movimientos vinculados a Ahorros/Fondos se contabilizan aparte en ese modulo;
    # incluirlos aqui tambien duplicaria el gasto contra el presupuesto mensual.
    rows = [row for row in all_rows if row["ahorro_id"] is None and row["fund_id"] is None]

    budget = float(budget_row["amount"]) if budget_row else 0.0
    imported_credits = 0.0
    imported_debits = 0.0
    manual_cash_expenses = 0.0
    total_credits = 0.0
    total_debits = 0.0
    expenses = 0.0

    for row in rows:
        amount = float(row["amount"] or 0)
        row_type = row["type"]
        is_imported = row["source_import_id"] is not None
        if row_type in {"Ingreso", "Ahorro", "Venta USD"}:
            total_credits += amount
            if is_imported:
                imported_credits += amount
        elif row_type in {"Gasto", "Transferencia"}:
            total_debits += amount
            if row_type == "Gasto":
                expenses += amount
            if is_imported:
                imported_debits += amount
            elif row_type == "Gasto" and row["account"] == "Efectivo":
                manual_cash_expenses += amount

    return {
        "month": month,
        "budget": round(budget, 2),
        "suggestedBudget": rowdict(last_budget) if last_budget and budget <= 0 else None,
        "importedCredits": round(imported_credits, 2),
        "importedDebits": round(imported_debits, 2),
        "manualCashExpenses": round(manual_cash_expenses, 2),
        "totalCredits": round(total_credits, 2),
        "totalDebits": round(total_debits, 2),
        "expenses": round(expenses, 2),
        "available": month_available(budget, expenses),
        "recordCount": len(rows),
    }

def build_dashboard(month: str) -> dict:
    with db_connection() as conn:
        all_txs = conn.execute("SELECT * FROM transactions WHERE substr(date,1,7)=? ORDER BY date", (month,)).fetchall()
        budget_row = conn.execute(
            "SELECT amount FROM monthly_budgets WHERE month = ?",
            (month,),
        ).fetchone()
        # Ingresos que nacieron de un pago registrado en Trabajos: cuentan en los totales,
        # pero se administran desde esa seccion y no se listan con los movimientos del mes.
        job_transaction_ids = {
            row["transaction_id"]
            for row in conn.execute("SELECT transaction_id FROM job_payments WHERE transaction_id IS NOT NULL")
        }
        funds = fund_ids(conn)
    initial_balance = float(budget_row["amount"]) if budget_row else 0.0
    savings_txs = [row for row in all_txs if row["ahorro_id"] is not None]
    fund_txs = [row for row in all_txs if row["fund_id"] is not None]
    txs = [row for row in all_txs if row["ahorro_id"] is None and row["fund_id"] is None]
    base_income = sum(row["amount"] for row in txs if row["type"] == "Ingreso")
    usd_sales = sum(row["amount"] for row in txs if row["type"] == "Venta USD")
    income = base_income
    expenses = sum(row["amount"] for row in txs if row["type"] == "Gasto")
    savings = sum(row["amount"] for row in txs if row["type"] == "Ahorro")
    transfers = sum(row["amount"] for row in txs if row["type"] == "Transferencia")
    by_category: dict[str, float] = {}
    by_account: dict[str, float] = {}
    by_bank: dict[str, dict[str, float]] = {}
    for row in txs:
        if row["type"] == "Gasto":
            by_category[row["category"]] = by_category.get(row["category"], 0) + row["amount"]
        if row["type"] == "Venta USD":
            continue
        account_delta = row["amount"] if row["type"] in ("Ingreso", "Ahorro") else -row["amount"]
        by_account[row["account"]] = by_account.get(row["account"], 0) + account_delta
        bank_name = bank_from_account(row["account"])
        bank_row = by_bank.setdefault(
            bank_name,
            {
                "income": 0,
                "expenses": 0,
                "savings": 0,
                "usdSales": 0,
                "transfers": 0,
                "net": 0,
            },
        )
        if row["type"] == "Ingreso":
            bank_row["income"] += row["amount"]
            bank_row["net"] += row["amount"]
        elif row["type"] == "Ahorro":
            bank_row["savings"] += row["amount"]
            bank_row["net"] += row["amount"]
        elif row["type"] == "Transferencia":
            bank_row["transfers"] += row["amount"]
            bank_row["net"] -= row["amount"]
        else:
            bank_row["expenses"] += row["amount"]
            bank_row["net"] -= row["amount"]
    return {
        **dashboard_contents(),
        "month": month,
        "baseIncome": base_income,
        "usdSales": usd_sales,
        "income": income,
        "expenses": expenses,
        "savings": savings,
        "savingsNet": savings_net(savings_txs, funds),
        "transfers": transfers,
        "initialBalance": round(initial_balance, 2),
        "balance": income - expenses - savings,
        "available": month_available(initial_balance, expenses),
        "savingsRate": savings / income if income else 0,
        "byCategory": sorted(by_category.items(), key=lambda x: x[1], reverse=True),
        "byAccount": sorted(by_account.items(), key=lambda x: x[0]),
        "byBank": [{"bank": bank, **values} for bank, values in sorted(by_bank.items(), key=lambda x: x[0])],
        "transactions": [{**rowdict(row), "from_job": row["id"] in job_transaction_ids} for row in txs],
        "savingsTransactions": [rowdict(row) for row in savings_txs],
        "fundTransactions": [rowdict(row) for row in fund_txs],
    }


def dashboard_contents() -> dict:
    """Que usa esta cuenta (el Dashboard solo muestra eso) y el avance de sus secciones."""
    with db_connection() as conn:
        row = conn.execute(
            """
            SELECT
              EXISTS(SELECT 1 FROM transactions) AS movements,
              EXISTS(SELECT 1 FROM transactions
                     WHERE type IN ('Ingreso','Venta USD') AND ahorro_id IS NULL AND fund_id IS NULL) AS income,
              (EXISTS(SELECT 1 FROM transactions WHERE ahorro_id IS NOT NULL OR fund_id IS NOT NULL OR type='Ahorro')
               OR EXISTS(SELECT 1 FROM ahorros)) AS savings,
              EXISTS(SELECT 1 FROM monthly_budgets WHERE amount > 0) AS budget,
              EXISTS(SELECT 1 FROM debts) AS debts
            """
        ).fetchone()
    projects = []
    for item in list_projects():
        project = build_project_state(item["id"])
        if project:
            keys = ("id", "name", "icon", "budget", "spent", "paid", "pending", "progress")
            projects.append({key: project[key] for key in keys})
    return {"usage": {key: bool(row[key]) for key in row.keys()}, "projects": projects}


def month_sequence(end_month: str, count: int = 6) -> list[str]:
    if not re.match(r"^\d{4}-\d{2}$", end_month or ""):
        end_month = datetime.now().strftime("%Y-%m")
    year, month = map(int, end_month.split("-"))
    months = []
    for offset in range(count - 1, -1, -1):
        absolute = year * 12 + (month - 1) - offset
        item_year, item_month = divmod(absolute, 12)
        months.append(f"{item_year:04d}-{item_month + 1:02d}")
    return months


def report_filters(query: dict) -> dict:
    """Periodo, cuenta y categoría que se eligieron en Reportes. Sin fechas vale el mes."""
    def value(key: str) -> str:
        return str(query.get(key, [""])[0]).strip()

    filters = {"account": value("account")[:MAX_CHOICE_LENGTH], "category": value("category")[:MAX_CHOICE_LENGTH]}
    days = []
    if value("from") or value("to"):
        for key, label in (("from", "inicial"), ("to", "final")):
            try:
                day = datetime.strptime(value(key), "%Y-%m-%d")
            except ValueError:
                raise InputError(f"Elige una fecha {label} válida.") from None
            if not 1950 <= day.year <= 2100:
                raise InputError("Revisa el año de la fecha.")
            days.append(day.strftime("%Y-%m-%d"))
        if days[0] > days[1]:
            raise InputError("La fecha inicial no puede ser después de la final.")
    else:
        days = month_days(value("month") or datetime.now().strftime("%Y-%m"))
    return {**filters, "start": days[0], "end": days[1]}


def month_days(month: str) -> list[str]:
    """Primer y último día del mes."""
    year, number = map(int, month.split("-"))
    return [f"{month}-01", f"{month}-{calendar.monthrange(year, number)[1]:02d}"]


def previous_period(start: str, end: str) -> tuple[str, str]:
    """Lo que se compara: los mismos meses completos, o la misma cantidad de días, justo antes."""
    first, last = datetime.strptime(start, "%Y-%m-%d"), datetime.strptime(end, "%Y-%m-%d")
    before = first - timedelta(days=1)
    if first.day == 1 and month_days(end[:7])[1] == end:
        count = (last.year - first.year) * 12 + last.month - first.month + 1
        return month_sequence(before.strftime("%Y-%m"), count)[0] + "-01", before.strftime("%Y-%m-%d")
    return (first - (last - first) - timedelta(days=1)).strftime("%Y-%m-%d"), before.strftime("%Y-%m-%d")


def period_text(start: str, end: str) -> str:
    """«diciembre de 2026» si es un mes completo; si no, «Del 05/12/2026 al 20/12/2026»."""
    if month_days(start[:7]) == [start, end]:
        return report_month_name(start[:7])
    return "Del {} al {}".format(*("/".join(reversed(day.split("-"))) for day in (start, end)))


def report_headline(summary: dict, by_category: list, account: str, category: str, count: int) -> list:
    """El reporte en una frase, en partes: los números se escriben como dinero donde se muestren
    (en la pantalla pasan por fmtMoney, para respetar el modo privacidad)."""
    income, expenses, savings, balance = (summary[key] for key in ("income", "expenses", "savings", "balance"))
    if not count:
        return ["No hay movimientos en este periodo" + (" con estos filtros." if account or category else ".")]
    parts: list = []
    if category:
        for verb, amount in (("Recibiste ", income), ("Gastaste ", expenses), ("Ahorraste ", savings)):
            if amount > 0:
                parts += [f" {verb}" if parts else verb, amount, f" en {category}."]
        return parts or [f"No hay ingresos ni gastos en {category}."]
    if income and expenses:
        parts = ["Recibiste ", income, " y gastaste ", expenses, "."]
        # De una sola cuenta no se sabe cuánto quedó: pudo moverse a otra.
        if not account:
            if balance > 0:
                parts += [" Te quedaron ", balance, "."]
            elif balance < 0:
                parts += [" Gastaste ", -balance, " más de lo que recibiste."]
            else:
                parts += [" Gastaste lo mismo que recibiste."]
    elif income:
        parts = ["Recibiste ", income, " y no hay gastos registrados."]
    elif expenses:
        parts = ["Gastaste ", expenses, " y no hay ingresos registrados."]
    else:
        parts = ["No hay ingresos ni gastos en este periodo."]
    if len(by_category) > 1:
        parts += [f" En lo que más gastaste fue {by_category[0][0]}: ", by_category[0][1], "."]
    return parts


def build_reports(month: str = "", start: str = "", end: str = "", account: str = "", category: str = "") -> dict:
    """Reporte de un mes (Dashboard) o del periodo, la cuenta y la categoría elegidos en Reportes."""
    if not start:
        start, end = month_days(month_sequence(month, 1)[0])
    last_month = end[:7]
    single_month = [start, end] == month_days(last_month)
    before_start, before_end = previous_period(start, end)
    span = (int(end[:4]) - int(start[:4])) * 12 + int(end[5:7]) - int(start[5:7]) + 1
    months = month_sequence(last_month, min(24, max(6, span)))
    with db_connection() as conn:
        where, values = "", []
        for column, value in (("account", account), ("category", category)):
            if value:
                where += f" AND {column}=?"
                values.append(value)
        all_rows = conn.execute(
            f"SELECT * FROM transactions WHERE date BETWEEN ? AND ?{where} ORDER BY date, id",
            (min(before_start, months[0] + "-01"), month_days(last_month)[1], *values),
        ).fetchall()
        recurring_rows = conn.execute(
            """
            SELECT account, amount, frequency
            FROM recurring_expenses
            WHERE active=1
            """
        ).fetchall()
        funds = fund_ids(conn)
        options = {
            key: [row[0] for row in conn.execute(f"SELECT DISTINCT {column} FROM transactions WHERE {column}<>''")]
            for key, column in (("accounts", "account"), ("categories", "category"))
        }
        house_paid = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total, COUNT(*) AS count FROM house_payments WHERE payment_date BETWEEN ? AND ?",
            (start, end),
        ).fetchone()
        house_ever = conn.execute("SELECT 1 FROM house_payments LIMIT 1").fetchone()

    def totals(first: str, last: str) -> dict:
        period = [row for row in all_rows if first <= row["date"] <= last]
        plain = [row for row in period if row["ahorro_id"] is None and row["fund_id"] is None]
        income = sum(row["amount"] for row in plain if row["type"] == "Ingreso")
        expenses = sum(row["amount"] for row in plain if row["type"] == "Gasto")
        return {
            "income": round(income, 2),
            "expenses": round(expenses, 2),
            "savings": round(savings_net(period, funds), 2),
            "balance": round(income - expenses, 2),
        }

    trend = [{"month": item, **totals(*month_days(item))} for item in months]
    selected = totals(start, end)
    previous = totals(before_start, before_end)
    period_rows = [row for row in all_rows if start <= row["date"] <= end]
    selected_rows = [row for row in period_rows if row["ahorro_id"] is None and row["fund_id"] is None]

    by_category: dict[str, float] = {}
    by_account: dict[str, float] = {}
    by_bank: dict[str, dict[str, float | int]] = {}
    for row in selected_rows:
        if row["type"] == "Gasto":
            by_category[row["category"]] = by_category.get(row["category"], 0) + row["amount"]
        if row["type"] == "Venta USD":
            continue
        delta = row["amount"] if row["type"] in ("Ingreso", "Ahorro") else -row["amount"]
        by_account[row["account"]] = by_account.get(row["account"], 0) + delta
        bank_name = bank_from_account(row["account"])
        bank_row = by_bank.setdefault(
            bank_name,
            {
                "income": 0.0,
                "expenses": 0.0,
                "savings": 0.0,
                "transfers": 0.0,
                "net": 0.0,
                "count": 0,
            },
        )
        bank_row["count"] += 1
        if row["type"] == "Ingreso":
            bank_row["income"] += row["amount"]
            bank_row["net"] += row["amount"]
        elif row["type"] == "Gasto":
            bank_row["expenses"] += row["amount"]
            bank_row["net"] -= row["amount"]
        elif row["type"] == "Ahorro":
            bank_row["savings"] += row["amount"]
            bank_row["net"] += row["amount"]
        elif row["type"] == "Transferencia":
            bank_row["transfers"] += row["amount"]
            bank_row["net"] -= row["amount"]

    by_payment_method: dict[str, float] = {}
    for row in recurring_rows:
        equivalent = row["amount"] if row["frequency"] == "Mensual" else row["amount"] / 12
        by_payment_method[row["account"]] = by_payment_method.get(row["account"], 0) + equivalent

    def compare_metric(key: str) -> dict:
        current = float(selected.get(key, 0) or 0)
        previous_value = float(previous.get(key, 0) or 0)
        delta = current - previous_value
        # Con base negativa o cero el porcentaje sale invertido/enganoso (ej. una mejora de
        # -699 a 0 daria "-100%"), asi que solo se calcula con una base positiva real.
        percent = delta / previous_value if previous_value > 0 else None
        return {
            "current": round(current, 2),
            "previous": round(previous_value, 2),
            "delta": round(delta, 2),
            "percent": percent,
        }

    categories = [(name, round(amount, 2)) for name, amount in sorted(by_category.items(), key=lambda item: item[1], reverse=True)]
    expenses = sorted(
        (
            {key: row[key] for key in ("date", "description", "category", "account", "amount")}
            for row in selected_rows
            if row["type"] == "Gasto"
        ),
        key=lambda item: item["amount"],
        reverse=True,
    )
    comparison = {key: compare_metric(key) for key in ("income", "expenses", "savings", "balance")}
    metrics = ["income", "expenses", "savings", "balance"]
    if category:
        # De una sola categoría solo interesan las cifras que tiene.
        metrics = [key for key in metrics[:3] if selected[key] or previous[key]] or ["expenses"]

    # Boda y casa no son de una cuenta ni de una categoría: con un filtro no se mezclan.
    filtered = bool(account or category)
    wedding_state = build_wedding_state()
    wedding = {
        "hasData": not filtered and len(wedding_state["expenses"]) > 0,
        **{key: wedding_state[key] for key in ("budget", "spent", "paid", "pending", "available", "progress")},
    }
    house = {
        "hasData": not filtered and house_ever is not None,
        "total": round(house_paid["total"], 2),
        "count": house_paid["count"],
    }

    return {
        "month": last_month,
        "start": start,
        "end": end,
        "singleMonth": single_month,
        "periodText": period_text(start, end),
        "account": account,
        "category": category,
        "filtered": filtered,
        "options": options,
        "metrics": metrics,
        "headline": report_headline(selected, categories, account, category, len(period_rows)),
        "summary": {
            **selected,
            "savingsRate": selected["savings"] / selected["income"] if selected["income"] else 0,
        },
        "trend": trend,
        "comparison": {
            "currentMonth": last_month,
            "previousMonth": before_end[:7],
            "start": before_start,
            "end": before_end,
            "periodText": period_text(before_start, before_end),
            "hasData": any(before_start <= row["date"] <= before_end for row in all_rows),
            **comparison,
        },
        "byCategory": categories,
        "byAccount": [] if account else sorted(by_account.items(), key=lambda item: item[0]),
        "byBank": [] if account else [
            {"bank": bank, **values}
            for bank, values in sorted(
                by_bank.items(), key=lambda item: abs(float(item[1]["net"])), reverse=True
            )
        ],
        "byPaymentMethod": sorted(
            by_payment_method.items(), key=lambda item: item[1], reverse=True
        ),
        "recurringSummary": build_recurring_state(last_month)["summary"],
        "wedding": wedding,
        "house": house,
        "expenses": expenses,
    }


REPORT_METRICS = {"income": "Ingresos", "expenses": "Gastos", "savings": "Ahorro", "balance": "Resultado"}


def report_scope(report: dict) -> str:
    """Filtros del reporte en palabras, para el PDF y el Excel."""
    return f"{report['account'] or 'Todas las cuentas'} · {report['category'] or 'Todas las categorías'}"


def report_sentence(report: dict) -> str:
    return "".join(part if isinstance(part, str) else report_money(part) for part in report["headline"])


def report_file_name(report: dict) -> str:
    period = report["month"] if report["singleMonth"] else f"{report['start']}_{report['end']}"
    return f"reporte-financiero-{period}{'-filtrado' if report['filtered'] else ''}"


def report_money(value: float | int | None) -> str:
    amount = float(value or 0)
    sign = "-" if amount < 0 else ""
    return f"{sign}Q {abs(amount):,.2f}"


def report_percent(value: float | int | None) -> str:
    if value is None:
        return "N/A"
    return f"{float(value) * 100:.1f}%"


def report_month_name(month: str) -> str:
    names = [
        "enero",
        "febrero",
        "marzo",
        "abril",
        "mayo",
        "junio",
        "julio",
        "agosto",
        "septiembre",
        "octubre",
        "noviembre",
        "diciembre",
    ]
    try:
        year, month_number = month.split("-")
        return f"{names[int(month_number) - 1]} de {year}"
    except Exception:
        return month


def xlsx_col(index: int) -> str:
    letters = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def xlsx_cell(value, row: int, col: int, style: int = 0) -> str:
    ref = f"{xlsx_col(col)}{row}"
    style_attr = f' s="{style}"' if style else ""
    if isinstance(value, dict):
        # Celda con formula: {"formula": "SUM(E7:E9)", "value": 123.4}; el valor queda
        # en cache para visores que no recalculan al abrir.
        return (
            f'<c r="{ref}"{style_attr}><f>{xml_escape(value["formula"])}</f>'
            f'<v>{float(value["value"]):.2f}</v></c>'
        )
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'<c r="{ref}"{style_attr}><v>{float(value):.2f}</v></c>'
    # Excel rechaza el archivo completo si trae un caracter de control.
    text = xml_escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", "" if value is None else str(value)))
    return f'<c r="{ref}" t="inlineStr"{style_attr}><is><t>{text}</t></is></c>'


def xlsx_sheet(rows: list[dict], widths: list[int]) -> str:
    cols = "".join(
        f'<col min="{idx}" max="{idx}" width="{width}" customWidth="1"/>'
        for idx, width in enumerate(widths, start=1)
    )
    sheet_rows = []
    for row_idx, row in enumerate(rows, start=1):
        values = row.get("values", [])
        styles = row.get("styles", [])
        height = row.get("height")
        height_attr = f' ht="{height}" customHeight="1"' if height else ""
        cells = []
        for col_idx, value in enumerate(values, start=1):
            style = styles[col_idx - 1] if col_idx <= len(styles) else row.get("style", 0)
            cells.append(xlsx_cell(value, row_idx, col_idx, style))
        sheet_rows.append(f'<row r="{row_idx}"{height_attr}>{"".join(cells)}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<cols>{cols}</cols><sheetData>{''.join(sheet_rows)}</sheetData>"
        "</worksheet>"
    )


def report_rows(report: dict) -> dict[str, list[dict]]:
    """Las mismas cifras y secciones que la pantalla de Reportes con los filtros elegidos."""
    summary, comparison, period = report["summary"], report["comparison"], report["periodText"]
    tones = {"income": 4, "expenses": 5, "savings": 3, "balance": 3}

    def sheet(title: str, headers: list[str]) -> list[dict]:
        return [
            {"values": [title, period], "style": 1, "height": 24},
            {"values": [report_scope(report)]},
            {"values": headers, "style": 2},
        ]

    resumen = sheet("Reporte financiero", ["Resumen", "Monto"])
    resumen += [
        {"values": [REPORT_METRICS[key], summary[key]], "styles": [0, tones[key]]} for key in report["metrics"]
    ]
    if not report["filtered"]:
        resumen.append({"values": ["Tasa de ahorro", report_percent(summary["savingsRate"])], "styles": [0, 0]})
    resumen += [
        {"values": []},
        {"values": [report_sentence(report)]},
        {"values": []},
        {"values": [f"Comparado con {comparison['periodText']}", "Actual", "Anterior", "Diferencia", "Cambio %"], "style": 2},
    ]
    for key in report["metrics"]:
        metric = comparison[key]
        resumen.append(
            {
                "values": [
                    REPORT_METRICS[key],
                    metric["current"],
                    metric["previous"],
                    metric["delta"],
                    report_percent(metric["percent"]),
                ],
                "styles": [0, 3, 3, 3, 0],
            }
        )
    rows = {"Resumen": resumen}

    rows["Categorías"] = sheet("Gastos por categoría", ["Categoría", "Monto", "Del total"]) + [
        {"values": [name, amount, report_percent(amount / summary["expenses"])], "styles": [0, 5, 0]}
        for name, amount in report["byCategory"]
    ]
    if not report["account"]:
        rows["Bancos"] = sheet(
            "Resumen por banco", ["Banco", "Ingresos", "Gastos", "Ahorro", "Transferencias", "Neto", "Movimientos"]
        ) + [
            {
                "values": [bank[key] for key in ("bank", "income", "expenses", "savings", "transfers", "net", "count")],
                "styles": [0, 4, 5, 3, 3, 3, 0],
            }
            for bank in report["byBank"]
        ]
        rows["Cuentas"] = sheet("Flujo por cuenta", ["Cuenta", "Neto"]) + [
            {"values": [name, amount], "styles": [0, 3]} for name, amount in report["byAccount"]
        ]
    rows["Tendencia"] = sheet(
        f"Tendencia de {len(report['trend'])} meses", ["Mes", "Ingresos", "Gastos", "Ahorro", "Resultado"]
    ) + [
        {
            "values": [report_month_name(item["month"]), *(item[key] for key in REPORT_METRICS)],
            "styles": [0, 4, 5, 3, 3],
        }
        for item in report["trend"]
    ]
    rows["Gastos"] = sheet("Gastos, del mayor al menor", ["Fecha", "Descripción", "Categoría", "Cuenta", "Monto"]) + [
        {
            "values": [expense[key] for key in ("date", "description", "category", "account", "amount")],
            "styles": [0, 0, 0, 0, 5],
        }
        for expense in report["expenses"]
    ]
    for title, items in report_extras(report):
        rows[title] = sheet(title, ["Concepto", "Monto"]) + [
            {"values": [label, value], "styles": [0, 3 if money else 0]} for label, value, money in items
        ]
    return rows


def report_extras(report: dict) -> list[tuple[str, list[tuple]]]:
    """Compromisos, boda y casa: (título, [(concepto, valor, es dinero)]). Con filtros no salen."""
    extras = []
    if report["singleMonth"] and not report["filtered"]:
        recurring = report["recurringSummary"]
        extras.append(("Compromisos fijos del mes", [
            (label, recurring.get(key, 0), True)
            for label, key in (
                ("Debido este mes", "dueThisMonth"),
                ("Pagado este mes", "paidThisMonth"),
                ("Pendiente este mes", "pendingThisMonth"),
                ("Equivalente mensual", "monthlyEquivalent"),
                ("Provisión anual", "annualProvision"),
            )
        ]))
    wedding, house = report["wedding"], report["house"]
    if wedding["hasData"]:
        extras.append(("Presupuesto de boda", [
            ("Presupuesto", wedding["budget"], True),
            ("Gastado", wedding["spent"], True),
            ("Pagado", wedding["paid"], True),
            ("Pendiente", wedding["pending"], True),
            ("Disponible", wedding["available"], True),
            ("Ejecutado", report_percent(wedding["progress"]), False),
        ]))
    if house["hasData"]:
        extras.append(("Pago de la casa", [
            ("Pagado en el periodo", house["total"], True),
            ("Cantidad de pagos", str(house["count"]), False),
        ]))
    return extras


def build_xlsx_workbook(sheets: dict[str, list[dict]], widths: dict[str, list[int]]) -> bytes:
    styles = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <numFmts count="2"><numFmt numFmtId="164" formatCode="Q #,##0.00"/><numFmt numFmtId="165" formatCode="$ #,##0.00"/></numFmts>
  <fonts count="4">
    <font><sz val="11"/><color rgb="FF111827"/><name val="Calibri"/></font>
    <font><b/><sz val="16"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
    <font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
    <font><b/><sz val="11"/><color rgb="FF111827"/><name val="Calibri"/></font>
  </fonts>
  <fills count="5">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FF173A5E"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFEAFBF5"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFFEFEF"/></patternFill></fill>
  </fills>
  <borders count="2">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border><left style="thin"><color rgb="FFD7E0ED"/></left><right style="thin"><color rgb="FFD7E0ED"/></right><top style="thin"><color rgb="FFD7E0ED"/></top><bottom style="thin"><color rgb="FFD7E0ED"/></bottom><diagonal/></border>
  </borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="9">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0"/>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFill="1" applyFont="1"/>
    <xf numFmtId="0" fontId="2" fillId="2" borderId="1" xfId="0" applyFill="1" applyFont="1"/>
    <xf numFmtId="164" fontId="3" fillId="0" borderId="1" xfId="0" applyNumberFormat="1"/>
    <xf numFmtId="164" fontId="3" fillId="3" borderId="1" xfId="0" applyNumberFormat="1" applyFill="1"/>
    <xf numFmtId="164" fontId="3" fillId="4" borderId="1" xfId="0" applyNumberFormat="1" applyFill="1"/>
    <xf numFmtId="165" fontId="3" fillId="0" borderId="1" xfId="0" applyNumberFormat="1"/>
    <xf numFmtId="165" fontId="3" fillId="3" borderId="1" xfId="0" applyNumberFormat="1" applyFill="1"/>
    <xf numFmtId="165" fontId="3" fillId="4" borderId="1" xfId="0" applyNumberFormat="1" applyFill="1"/>
  </cellXfs>
  <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""
    sheet_names = list(sheets.keys())
    workbook_sheets = "".join(
        f'<sheet name="{xml_escape(name)}" sheetId="{idx}" r:id="rId{idx}"/>'
        for idx, name in enumerate(sheet_names, start=1)
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<sheets>{workbook_sheets}</sheets></workbook>"
    )
    rels = "".join(
        f'<Relationship Id="rId{idx}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{idx}.xml"/>'
        for idx in range(1, len(sheet_names) + 1)
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'{rels}<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        "</Relationships>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        + "".join(
            f'<Override PartName="/xl/worksheets/sheet{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for idx in range(1, len(sheet_names) + 1)
        )
        + "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml", content_types)
        package.writestr("_rels/.rels", root_rels)
        package.writestr("xl/workbook.xml", workbook)
        package.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        package.writestr("xl/styles.xml", styles)
        for idx, name in enumerate(sheet_names, start=1):
            package.writestr(f"xl/worksheets/sheet{idx}.xml", xlsx_sheet(sheets[name], widths[name]))
    return output.getvalue()


def build_report_xlsx(report: dict) -> bytes:
    sheets = report_rows(report)
    widths = {
        "Resumen": [40, 18, 18, 18, 14],
        "Bancos": [28, 16, 16, 16, 18, 16, 14],
        "Tendencia": [22, 16, 16, 16, 16],
        "Cuentas": [34, 18],
        "Categorías": [34, 18, 12],
        "Gastos": [14, 45, 22, 30, 16],
        **{title: [28, 18] for title, _ in report_extras(report)},
    }
    return build_xlsx_workbook(sheets, widths)


def build_wedding_xlsx(wedding: dict, title: str = "Gastos de boda", sheet: str = "Gastos de boda") -> bytes:
    today = datetime.now().strftime("%d/%m/%Y")
    rows = [
        {"values": [title, today], "style": 1, "height": 24},
        {"values": []},
        {"values": ["Presupuesto", "Gastado", "Pagado", "Pendiente", "Disponible"], "style": 2},
        {
            "values": [
                wedding["budget"],
                wedding["spent"],
                wedding["paid"],
                wedding["pending"],
                wedding["available"],
            ],
            "styles": [3, 5, 4, 5, 3],
        },
        {"values": []},
        {
            "values": [
                "Vencimiento",
                "Concepto",
                "Categoría",
                "Proveedor",
                "Total",
                "Abonado",
                "Pendiente",
                "Estado",
            ],
            "style": 2,
        },
    ]
    for expense in wedding["expenses"]:
        rows.append(
            {
                "values": [
                    expense["date"],
                    expense["description"],
                    expense["category"],
                    expense["vendor"] or "-",
                    expense["amount"],
                    expense["paid_amount"],
                    expense["pending_amount"],
                    expense["status"],
                ],
                "styles": [0, 0, 0, 0, 3, 4, 5, 0],
            }
        )
    expenses = wedding["expenses"]
    if expenses:
        # Los gastos ocupan desde la fila siguiente al encabezado hasta la ultima agregada.
        last_row = len(rows)
        first_row = last_row - len(expenses) + 1

        def column_total(letter: str, key: str) -> dict:
            # SUBTOTAL(109) respeta filtros aplicados en Excel; sin filtros equivale a SUM.
            return {
                "formula": f"SUBTOTAL(109,{letter}{first_row}:{letter}{last_row})",
                "value": sum(expense[key] for expense in expenses),
            }

        total_values = [
            "Totales", "", "", "",
            column_total("E", "amount"),
            column_total("F", "paid_amount"),
            column_total("G", "pending_amount"),
            "",
        ]
    else:
        total_values = ["Totales", "", "", "", 0, 0, 0, ""]
    rows.append({"values": total_values, "styles": [2, 2, 2, 2, 3, 4, 5, 2]})
    widths = {sheet: [14, 34, 16, 26, 14, 14, 14, 14]}
    return build_xlsx_workbook({sheet: rows}, widths)


def build_jobs_xlsx(state: dict) -> bytes:
    today = datetime.now().strftime("%d/%m/%Y")
    year = state["year"]
    jobs = state["jobs"]
    payments = state["payments"]
    short_months = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]

    # --- Hoja 1: todos los pagos recibidos (estilos 7 = dolares, 4 = quetzales) ---
    ledger = [
        {"values": ["Pagos recibidos por trabajo", today], "style": 1, "height": 24},
        {"values": []},
        {
            "values": [
                "Fecha", "Empresa", "Concepto", "Monto", "Moneda", "Tipo de cambio", "Equivalente Q", "Cuenta",
                "Depositado en ahorro", "Nota",
            ],
            "style": 2,
        },
    ]
    for payment in payments:
        usd = payment["currency"] == "USD"
        ledger.append(
            {
                "values": [
                    payment["date"], payment["jobName"], payment["concept"], payment["amount"], payment["currency"],
                    f'{payment["exchangeRate"]:.4f}' if payment["exchangeRate"] else "-",
                    payment["gtqAmount"], payment["account"] or "-", payment["ahorroName"] or "-",
                    payment["note"] or "",
                ],
                "styles": [0, 0, 0, 7 if usd else 4, 0, 0, 4, 0, 0, 0],
            }
        )
    if payments:
        # SUBTOTAL respeta los filtros que apliques en Excel (por empresa, concepto, fecha...).
        ledger.append(
            {
                "values": [
                    "Total en Q", "", "", "", "", "",
                    {
                        "formula": f"SUBTOTAL(109,G4:G{3 + len(payments)})",
                        "value": sum(p["gtqAmount"] for p in payments),
                    },
                    "", "", "",
                ],
                "styles": [2, 2, 2, 2, 2, 2, 4, 2, 2, 2],
            }
        )

    def matrix(title: str, headers: list[str], key: str, columns: list[str]) -> list[dict]:
        rows = [
            {"values": [title, f"Año {year}"], "style": 1, "height": 24},
            {"values": []},
            {"values": ["Empresa", *headers, "Total"], "style": 2},
        ]
        for job in jobs:
            values = [job[key][column] for column in columns]
            row_number = len(rows) + 1
            rows.append(
                {
                    "values": [
                        job["name"], *values,
                        {
                            "formula": f"SUM({xlsx_col(2)}{row_number}:{xlsx_col(1 + len(columns))}{row_number})",
                            "value": sum(values),
                        },
                    ],
                    "styles": [0] + [4] * len(columns) + [3],
                }
            )
        if jobs:
            first_data, last_data = 4, 3 + len(jobs)
            totals = []
            for idx, column in enumerate(columns):
                letter = xlsx_col(2 + idx)
                totals.append(
                    {
                        "formula": f"SUM({letter}{first_data}:{letter}{last_data})",
                        "value": sum(job[key][column] for job in jobs),
                    }
                )
            total_letter = xlsx_col(2 + len(columns))
            grand = {
                "formula": f"SUM({total_letter}{first_data}:{total_letter}{last_data})",
                "value": sum(job[key][column] for job in jobs for column in columns),
            }
        else:
            totals, grand = [0] * len(columns), 0
        rows.append({"values": ["Totales", *totals, grand], "styles": [2] + [4] * len(columns) + [3]})
        return rows

    by_month = matrix("Pagos por empresa por mes (Q)", short_months, "byMonth", state["months"])
    by_concept = matrix("Pagos por empresa por concepto (Q)", state["concepts"], "byConcept", state["concepts"])
    widths = {
        "Pagos recibidos": [12, 28, 16, 14, 10, 14, 16, 28, 24, 30],
        "Por mes": [28] + [12] * 12 + [16],
        "Por concepto": [28] + [16] * len(state["concepts"]) + [16],
    }
    return build_xlsx_workbook(
        {"Pagos recibidos": ledger, "Por mes": by_month, "Por concepto": by_concept}, widths
    )


def build_transactions_xlsx(dashboard: dict, month: str) -> bytes:
    rows = [
        {"values": ["Movimientos del mes", report_month_name(month)], "style": 1, "height": 24},
        {"values": []},
        {"values": ["Ingresos", "Gastos", "Ahorro", "Disponible"], "style": 2},
        {
            "values": [dashboard["income"], dashboard["expenses"], dashboard["savingsNet"],
                       "Sin definir" if dashboard["available"] is None else dashboard["available"]],
            "styles": [4, 5, 3, 3],
        },
        {"values": []},
        {"values": ["Fecha", "Tipo", "Categoría", "Cuenta", "Descripción", "Monto", "Origen"], "style": 2},
    ]
    for tx in dashboard["transactions"]:
        rows.append(
            {
                "values": [
                    tx["date"],
                    tx["type"],
                    tx["category"],
                    tx["account"],
                    tx["description"],
                    tx["amount"],
                    "Importado" if tx.get("source_import_id") else "Manual",
                ],
                "styles": [0, 0, 0, 0, 0, 3, 0],
            }
        )
    widths = {"Movimientos": [14, 14, 18, 26, 34, 14, 14]}
    return build_xlsx_workbook({"Movimientos": rows}, widths)




def build_sales_xlsx(dashboard: dict, month: str) -> bytes:
    # Una venta ligada a un ahorro viene en savingsTransactions: la pantalla suma las dos listas.
    sale_txs = sorted(
        (tx for tx in [*dashboard["transactions"], *dashboard["savingsTransactions"]] if tx["type"] == "Venta USD"),
        key=lambda tx: (tx["date"], tx["id"]),
    )
    gtq_total = sum(tx["amount"] for tx in sale_txs)
    usd_total = sum(tx.get("usd_amount") or 0 for tx in sale_txs)
    rows = [
        {"values": ["Ventas de dólares", report_month_name(month)], "style": 1, "height": 24},
        {"values": []},
        {"values": ["Ventas Quetzales", "Ventas USD", "Registros"], "style": 2},
        {"values": [gtq_total, usd_total, len(sale_txs)], "styles": [4, 7, 0]},
        {"values": []},
        {"values": ["Fecha", "Tipo", "Categoría", "Cuenta", "Descripción", "Monto Q", "Monto USD"], "style": 2},
    ]
    for tx in sale_txs:
        rows.append(
            {
                "values": [
                    tx["date"],
                    tx["type"],
                    tx["category"],
                    tx["account"],
                    tx["description"],
                    tx["amount"],
                    tx.get("usd_amount") or 0,
                ],
                "styles": [0, 0, 0, 0, 0, 3, 6],
            }
        )
    widths = {"Ventas USD": [14, 14, 16, 26, 34, 14, 14]}
    return build_xlsx_workbook({"Ventas USD": rows}, widths)


def build_house_xlsx(house: dict, month: str) -> bytes:
    rows = [
        {"values": ["Pagos de la casa", report_month_name(month)], "style": 1, "height": 24},
        {"values": []},
        {"values": ["Total pagado", "Cantidad de pagos"], "style": 2},
        {"values": [house["total"], house["count"]], "styles": [4, 0]},
        {"values": []},
        {"values": ["Fecha", "Concepto", "Monto", "Cuenta", "Documento"], "style": 2},
    ]
    for payment in house["payments"]:
        rows.append(
            {
                "values": [
                    payment["paymentDate"],
                    payment["description"],
                    payment["amount"],
                    payment.get("account") or "",
                    "Si" if payment["has_attachment"] else "No",
                ],
                "styles": [0, 0, 3, 0, 0],
            }
        )
    widths = {"Pagos casa": [14, 34, 14, 26, 14]}
    return build_xlsx_workbook({"Pagos casa": rows}, widths)


def build_debts_xlsx(debts_state: dict, month: str) -> bytes:
    debts = debts_state["debts"]
    rows = [
        {"values": ["Deudas y tarjetas", report_month_name(month)], "style": 1, "height": 24},
        {"values": []},
        {"values": ["Deuda total", "Crédito disponible", "Deuda en dólares", "Disponible en dólares"], "style": 2},
        {
            "values": [
                debts_state["totalDebt"],
                debts_state["totalAvailable"],
                sum(debt["balance_usd"] or 0 for debt in debts),
                sum(debt["available_usd"] or 0 for debt in debts),
            ],
            "styles": [5, 4, 8, 7],
        },
        {"values": []},
        {
            "values": [
                "Nombre", "Tipo", "Banco", "Saldo", "Límite/Original", "Saldo USD", "Límite USD",
                "Tasa %", "Cuota", "Día pago", "Fecha fin/limite",
            ],
            "style": 2,
        },
    ]
    for debt in debts:
        is_card = debt["type"] == "Tarjeta de credito"
        # Lo que no se anoto va con guion: un 0.00 pareceria un dato.
        rows.append(
            {
                "values": [
                    debt["name"],
                    debt["type"],
                    debt["bank"] or "-",
                    debt["current_balance"],
                    (debt["credit_limit"] if is_card else debt["original_amount"]) or "-",
                    debt["balance_usd"] if debt["balance_usd"] or debt["credit_limit_usd"] else "-",
                    debt["credit_limit_usd"] or "-",
                    debt["interest_rate"] or "-",
                    debt["monthly_payment"] or "-",
                    debt["due_day"] or "-",
                    debt["end_date"] or "-",
                ],
                "styles": [0, 0, 0, 5, 3, 8, 6, 0, 3, 0, 0],
            }
        )
    widths = {"Deudas": [24, 20, 18, 22, 16, 14, 14, 10, 14, 10, 16]}
    return build_xlsx_workbook({"Deudas": rows}, widths)


def build_ahorros_xlsx(ahorros_state: dict) -> bytes:
    today = datetime.now().strftime("%d/%m/%Y")
    rows = [
        {"values": ["Ahorros y fondos", today], "style": 1, "height": 24},
        {"values": []},
        {"values": ["Saldo total", "Cuentas registradas"], "style": 2},
        {"values": [ahorros_state["totalBalance"], ahorros_state["count"]], "styles": [5, 0]},
        {"values": []},
        {"values": ["Nombre", "Tipo", "Banco", "Cuenta", "Aporte mensual", "Saldo actual"], "style": 2},
    ]
    for ahorro in ahorros_state["ahorros"]:
        rows.append(
            {
                "values": [
                    ahorro["name"], ahorro["type"], ahorro["bank"], ahorro["account"],
                    ahorro["monthly_target"] if ahorro["type"] == "Fondo" else "-",
                    ahorro["current_balance"],
                ],
                "styles": [0, 0, 0, 0, 3, 5],
            }
        )
    widths = {"Ahorros": [24, 12, 16, 26, 16, 16]}
    return build_xlsx_workbook({"Ahorros": rows}, widths)


def ahorro_movement_delta(ahorro_type: str, tx_type: str, amount: float) -> float:
    # Mismo criterio que el SUM(CASE ...) de build_ahorros_state, para que el saldo
    # corrido del Excel termine exactamente en el saldo actual de la cuenta.
    if ahorro_type == "Fondo":
        return amount if tx_type == "Transferencia" else 0.0
    if tx_type in ("Ahorro", "Venta USD"):
        return amount
    if tx_type == "Gasto":
        return -amount
    return 0.0


def build_ahorro_movements_xlsx(ahorro: dict) -> bytes:
    today = datetime.now().strftime("%d/%m/%Y")
    initial = round(float(ahorro["initial_balance"]), 2)
    # Cronologico (el estado los trae del mas nuevo al mas viejo) para poder llevar saldo corrido.
    movements = sorted(ahorro["movements"], key=lambda tx: (tx["date"], tx["id"]))

    body = []
    balance = initial
    total_in = 0.0
    total_out = 0.0
    if initial:
        body.append(
            {
                "values": ["", "Saldo inicial", "", "Saldo inicial de la cuenta", "", "", balance],
                "styles": [0, 0, 0, 0, 4, 5, 3],
            }
        )
    for tx in movements:
        delta = ahorro_movement_delta(ahorro["type"], tx["type"], float(tx["amount"]))
        balance = round(balance + delta, 2)
        entry = delta if delta > 0 else ""
        exit_ = -delta if delta < 0 else ""
        total_in += delta if delta > 0 else 0.0
        total_out += -delta if delta < 0 else 0.0
        label = "Entrada" if delta > 0 else "Salida" if delta < 0 else "Sin efecto en saldo"
        body.append(
            {
                "values": [tx["date"], label, tx["category"], tx["description"], entry, exit_, balance],
                "styles": [0, 0, 0, 0, 4, 5, 3],
            }
        )

    header_rows = 6  # titulo, vacia, encabezado resumen, resumen, vacia, encabezado tabla
    first_row = header_rows + 1
    last_row = header_rows + len(body)
    if body:
        entries_total = {"formula": f"SUBTOTAL(109,E{first_row}:E{last_row})", "value": total_in}
        exits_total = {"formula": f"SUBTOTAL(109,F{first_row}:F{last_row})", "value": total_out}
    else:
        entries_total, exits_total = 0, 0

    rows = [
        {"values": [f'{ahorro["name"]} - movimientos', today], "style": 1, "height": 24},
        {"values": []},
        {"values": ["Cuenta", "Tipo", "Saldo inicial", "Entradas", "Salidas", "Saldo actual"], "style": 2},
        {
            "values": [
                ahorro["account"], ahorro["type"], initial, round(total_in, 2), round(total_out, 2), balance,
            ],
            "styles": [0, 0, 3, 4, 5, 3],
        },
        {"values": []},
        {"values": ["Fecha", "Movimiento", "Categoría", "Descripción", "Entrada", "Salida", "Saldo"], "style": 2},
        *body,
        {
            "values": ["Totales", "", "", "", entries_total, exits_total, balance],
            "styles": [2, 2, 2, 2, 4, 5, 3],
        },
    ]
    widths = {"Movimientos": [14, 20, 22, 44, 16, 16, 16]}
    return build_xlsx_workbook({"Movimientos": rows}, widths)


def pdf_escape_text(value) -> str:
    text = str(value).encode("latin-1", errors="replace").decode("latin-1")
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


REPORT_PDF_EXPENSES = 100


def build_report_pdf(report: dict) -> bytes:
    commands: list[str] = []
    pages: list[bytes] = []
    y = 720
    table_header: tuple | None = None

    def new_page() -> None:
        nonlocal commands, y
        if commands:
            pages.append("\n".join(commands).encode("latin-1", errors="replace"))
        commands = []
        y = 720  # debajo de la franja del encabezado
        commands.append("0.96 0.98 1 rg 0 0 612 792 re f")
        commands.append("0.09 0.22 0.36 rg 0 742 612 50 re f")
        add_text(42, 769, "Reporte financiero", 16, "white")
        add_text(42, 751, f"{report['periodText']} · {report_scope(report)}"[:110], 9, "white")

    def color_cmd(color: str) -> str:
        return {
            "navy": "0.09 0.22 0.36 rg",
            "muted": "0.35 0.42 0.52 rg",
            "green": "0.00 0.50 0.32 rg",
            "red": "0.78 0.10 0.10 rg",
            "amber": "0.70 0.42 0.02 rg",
            "white": "1 1 1 rg",
            "black": "0.07 0.09 0.14 rg",
        }.get(color, "0.07 0.09 0.14 rg")

    def add_text(x: int, yy: int, text: str, size: int = 10, color: str = "black") -> None:
        commands.append(f"{color_cmd(color)} BT /F1 {size} Tf {x} {yy} Td ({pdf_escape_text(text)}) Tj ET")

    def add_section(title: str) -> None:
        nonlocal y, table_header
        table_header = None
        if y < 150:
            new_page()
        y -= 24
        commands.append("0.88 0.92 0.97 rg 36 " + str(y - 8) + " 540 24 re f")
        add_text(44, y, title, 12, "navy")
        y -= 22

    def add_row(columns: list[str], widths: list[int], header: bool = False) -> None:
        nonlocal y, table_header
        if y < 70:
            new_page()
            if table_header and not header:
                add_row(*table_header, True)
        if header:
            table_header = (columns, widths)
        x = 42
        if header:
            commands.append("0.09 0.22 0.36 rg 36 " + str(y - 7) + " 540 22 re f")
        for idx, col in enumerate(columns):
            add_text(x, y, col[: int(widths[idx] / 4.7)], 8 if header else 9, "white" if header else "black")
            x += widths[idx]
        y -= 22

    new_page()
    summary, comparison = report["summary"], report["comparison"]
    for line in textwrap.wrap(report_sentence(report), 105):
        add_text(42, y, line, 10, "navy")
        y -= 15
    add_section("Resumen")
    add_row(["Concepto", "Actual", "Anterior", "Diferencia", "Cambio"], [120, 105, 105, 105, 105], True)
    for key in report["metrics"]:
        metric = comparison[key]
        add_row(
            [
                REPORT_METRICS[key],
                report_money(metric["current"]),
                report_money(metric["previous"]),
                report_money(metric["delta"]),
                report_percent(metric["percent"]),
            ],
            [120, 105, 105, 105, 105],
        )
    add_text(42, y, f"Anterior: {comparison['periodText']}", 8, "muted")
    y -= 10
    add_section("Gastos por categoría")
    add_row(["Categoría", "Monto", "Del total"], [300, 140, 100], True)
    for name, amount in report["byCategory"]:
        add_row([name, report_money(amount), report_percent(amount / summary["expenses"])], [300, 140, 100])
    if not report["account"]:
        add_section("Resumen por banco")
        add_row(["Banco", "Ingresos", "Gastos", "Neto", "Movs"], [170, 100, 100, 100, 70], True)
        for bank in report["byBank"]:
            add_row(
                [
                    bank["bank"],
                    report_money(bank["income"]),
                    report_money(bank["expenses"]),
                    report_money(bank["net"]),
                    str(bank["count"]),
                ],
                [170, 100, 100, 100, 70],
            )
        add_section("Flujo por cuenta")
        add_row(["Cuenta", "Neto"], [300, 240], True)
        for name, amount in report["byAccount"]:
            add_row([name, report_money(amount)], [300, 240])
    add_section(f"Tendencia de {len(report['trend'])} meses")
    add_row(["Mes", *REPORT_METRICS.values()], [140, 100, 100, 100, 100], True)
    for item in report["trend"]:
        add_row(
            [report_month_name(item["month"]), *(report_money(item[key]) for key in REPORT_METRICS)],
            [140, 100, 100, 100, 100],
        )
    for title, items in report_extras(report):
        add_section(title)
        add_row(["Concepto", "Monto"], [300, 240], True)
        for label, value, money in items:
            add_row([label, report_money(value) if money else value], [300, 240])
    add_section("Gastos, del mayor al menor")
    widths = [60, 175, 95, 135, 75]
    add_row(["Fecha", "Descripción", "Categoría", "Cuenta", "Monto"], widths, True)
    for expense in report["expenses"][:REPORT_PDF_EXPENSES]:
        add_row(
            [
                "/".join(reversed(expense["date"].split("-"))),
                expense["description"],
                expense["category"],
                expense["account"],
                report_money(expense["amount"]),
            ],
            widths,
        )
    if len(report["expenses"]) > REPORT_PDF_EXPENSES:
        add_text(42, y, f"Hay {len(report['expenses']) - REPORT_PDF_EXPENSES} gastos más: están todos en el Excel.", 9, "muted")
    pages.append("\n".join(commands).encode("latin-1", errors="replace"))

    objects: list[bytes] = []
    kids = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    for idx, content in enumerate(pages):
        content_id = 4 + idx * 2
        page_id = content_id + 1
        kids.append(f"{page_id} 0 R")
        objects.append(f"<< /Length {len(content)} >>\nstream\n".encode("latin-1") + content + b"\nendstream")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>".encode(
                "latin-1"
            )
        )
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode("latin-1")

    output = io.BytesIO()
    output.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj_id, obj in enumerate(objects, start=1):
        offsets.append(output.tell())
        output.write(f"{obj_id} 0 obj\n".encode("latin-1"))
        output.write(obj)
        output.write(b"\nendobj\n")
    xref = output.tell()
    output.write(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    output.write(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.write(f"{offset:010d} 00000 n \n".encode("latin-1"))
    output.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode(
            "latin-1"
        )
    )
    return output.getvalue()


class SingleInstanceHTTPServer(ThreadingHTTPServer):
    # En Windows, SO_REUSEADDR (que http.server activa por defecto) es mas permisivo
    # que en Linux y puede dejar que un segundo proceso se enlace al mismo puerto sin
    # error, aunque ya haya uno corriendo — asi terminamos con varios procesos zombie
    # sirviendo codigo viejo en silencio. SO_EXCLUSIVEADDRUSE es el equivalente correcto
    # en Windows para que un segundo intento de arranque falle de verdad y no se quede pegado.
    allow_reuse_address = False

    def server_bind(self) -> None:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


if __name__ == "__main__":
    init_db()
    init_all_accounts()
    server = SingleInstanceHTTPServer((APP_HOST, APP_PORT), App)
    display_host = "127.0.0.1" if APP_HOST in {"0.0.0.0", "::"} else APP_HOST
    print(f"Finanzas Local en http://{display_host}:{APP_PORT}")
    if AUTH_ENABLED and AUTH_PASSWORD == "cambiar-esta-clave" and not AUTH_PASSWORD_HASH:
        print("Aviso: cambia FINANZAS_PASSWORD o FINANZAS_PASSWORD_HASH antes de publicar el sistema.")
    if AUTH_ENABLED and not SESSION_SECRET_FROM_ENV:
        print("Aviso: define FINANZAS_SESSION_SECRET para que las sesiones sobrevivan a reinicios.")
    server.serve_forever()







