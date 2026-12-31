"""Pruebas de sesion, intentos y cabeceras (datos temporales): python scripts/security_test.py"""
import sys, os, json, io, tempfile, threading, http.client
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
CLAVE = "Prueba#Local26"
os.environ.update(FINANZAS_DATA_DIR=str(tmp / "data"), FINANZAS_BACKUP_DIR=str(tmp / "bk"), FINANZAS_USER="prueba",
                  FINANZAS_PASSWORD=CLAVE, FINANZAS_DEMO="", FINANZAS_AUTO_BACKUP="0", FINANZAS_TRUST_PROXY="1",
                  FINANZAS_SECURE_COOKIE="")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server
import wsgi

httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.App)
server.App.log_message = lambda *a: None
threading.Thread(target=httpd.serve_forever, daemon=True).start()


def req(method, path, body=None, cookie="", ip="10.0.0.1"):
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=30)
    conn.request(method, path, body=None if body is None else json.dumps(body),
                 headers={"Cookie": cookie, "X-Real-IP": ip, "Content-Type": "application/json"})
    res = conn.getresponse()
    data = res.read()
    conn.close()
    return res.status, data, res


def login(username="prueba", password=CLAVE):
    status, _, res = req("POST", "/api/login", {"username": username, "password": password})
    assert status == 200, status
    return res.getheader("Set-Cookie").split(";")[0]


alive = lambda cookie: req("GET", "/api/meta", cookie=cookie)[0] == 200

# 1) «Salir» cierra esa sesion en el servidor y no toca las demas
one, other = login(), login()
assert alive(one) and alive(other)
assert req("POST", "/api/logout", {}, one)[0] == 200
assert not alive(one) and alive(other)
name, _, token = one.partition("=")
assert not alive(f"{name}={token[:8]}!{token[8:]}")  # el mismo token escrito de otra forma
assert req("PUT", "/api/monthly-control", {"month": "2026-12", "amount": 5}, one)[0] == 401
assert req("POST", "/api/logout", {}, "")[0] == 200 and req("POST", "/api/logout", {}, one)[0] == 200
print("1) Salir anula la sesion aunque copien la cookie OK")

# 2) Restaurar un respaldo no revive una sesion cerrada
backup = server.create_backup_file("prueba")
closed = login()
req("POST", "/api/logout", {}, closed)
for keep in (True, False):
    server.restore_from_zip(next(server.backup_dir().rglob(backup["name"])), keep_profile=keep)
    assert not alive(closed) and not alive(one)
print("2) Restaurar no revive sesiones cerradas OK")

# 3) La cuenta de otra persona tambien
status, data, res = req("POST", "/api/register", {"username": "sofia", "email": "sofia@example.com", "password": "Otra#Clave26x", "confirm": "Otra#Clave26x", "firstName": "Sofia", "lastName": "Prueba"})
assert status in (200, 201), data
sofia = login("sofia", "Otra#Clave26x")
owner = login()
req("POST", "/api/logout", {}, sofia)
assert not alive(sofia) and alive(owner) and alive(login("sofia", "Otra#Clave26x"))
print("3) Cada cuenta cierra solo su sesion OK")

# 4) Limite al adivinar la contraseña actual, por cuenta y aunque cambie la conexion
change = lambda cookie, current, ip: req("PUT", "/api/profile/password", {"current": current, "new": "Nueva#Clave26", "confirm": "Nueva#Clave26"}, cookie, ip)
for n in range(9):
    assert change(owner, "mala", f"10.1.0.{n}")[0] == 400
assert req("PUT", "/api/profile/login", {"username": "prueba2", "email": "", "password": "mala"}, owner)[0] == 400
status, data, _ = change(owner, CLAVE, "10.1.0.99")
assert status == 429 and "Demasiados intentos" in json.loads(data)["message"]
assert req("PUT", "/api/profile/login", {"username": "prueba2", "email": "", "password": CLAVE}, owner)[0] == 429
assert alive(owner) and alive(login())
sofia = login("sofia", "Otra#Clave26x")
assert change(sofia, "Otra#Clave26x", "10.0.0.1")[0] == 200  # otra cuenta no queda bloqueada
server._reset_hits.clear()
assert change(owner, CLAVE, "10.0.0.1")[0] == 200 and not alive(owner)
print("4) Limite de intentos al cambiar contraseña o usuario OK")

# 5) Cabeceras en toda respuesta, tambien en errores y en el modo de PythonAnywhere
wanted = ("X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy", "Permissions-Policy")
for path in ("/", "/app.js", "/api/meta", "/api/session", "/no-existe"):
    res = req("GET", path)[2]
    assert all(len(res.headers.get_all(name) or []) == 1 for name in wanted), (path, res.headers.items())
    assert bool(res.getheader("Content-Security-Policy")) == (path == "/"), path
    assert "Python" not in (res.getheader("Server") or "") and not res.getheader("Strict-Transport-Security")
assert req("GET", "/api/session")[2].getheader("Cache-Control") == "no-store"


def call(method, path, length="0"):
    seen = {}
    b"".join(wsgi.application({"REQUEST_METHOD": method, "PATH_INFO": path, "CONTENT_LENGTH": length, "wsgi.input": io.BytesIO()},
                              lambda status, headers: seen.update(status=status, headers=headers)))
    return seen["status"], seen["headers"]


for method, path, length in (("GET", "/", "0"), ("GET", "/api/meta", "0"), ("GET", "/no-existe", "0"), ("PATCH", "/", "0"), ("POST", "/api/login", str(10**12))):
    status, headers = call(method, path, length)
    names = [name for name, _ in headers]
    assert all(names.count(name) == 1 for name in wanted), (status, path, names)
assert "Content-Security-Policy" in [name for name, _ in call("GET", "/")[1]]
page = req("GET", "/")[1].decode()
assert "onclick=" not in page and "<script>" not in page
print("5) Protecciones del navegador en toda respuesta OK")

# 6) Un fallo interno no corta la conexion ni muestra su detalle, tampoco en PythonAnywhere
me = login("prueba", "Nueva#Clave26")
real_dashboard, real_trace = server.build_dashboard, server.traceback.print_exc
logged = []


def broken(month):
    raise RuntimeError("ruta secreta C:/datos")


server.build_dashboard, server.traceback.print_exc = broken, lambda: logged.append(1)
status, data, _ = req("GET", "/api/dashboard", cookie=me)
assert status == 500 and json.loads(data)["message"] == server.INTERNAL_ERROR, data
seen = {}
body = b"".join(wsgi.application({"REQUEST_METHOD": "GET", "PATH_INFO": "/api/dashboard", "HTTP_COOKIE": me, "wsgi.input": io.BytesIO()},
                                 lambda status, headers: seen.update(status=status, headers=headers)))
assert seen["status"].startswith("500") and json.loads(body)["message"] == server.INTERNAL_ERROR and len(logged) == 2
server.build_dashboard, server.traceback.print_exc = real_dashboard, real_trace

# Nombres de archivo y textos raros no agregan cabeceras ni formulas
folder = server.data_dir() / "transaction_files"
(folder / "x.pdf").write_bytes(b"%PDF-1.4")
with server.db_connection() as conn:
    tx = conn.execute(
        "INSERT INTO transactions (date, type, category, description, account, amount, created_at, attachment_name, attachment_path, attachment_mime)"
        " VALUES ('2026-12-01','Gasto','Otros gastos',?,'Efectivo',10,'',?,'transaction_files/x.pdf','application/pdf')",
        ('=HYPERLINK("http://malo")' + chr(11), 'a"\r\nX-Mala: 1\r\n\r\n漢.pdf')).lastrowid
status, data, res = req("GET", f"/api/transactions/{tx}/attachment", cookie=me)
assert status == 200 and data == b"%PDF-1.4" and not res.getheader("X-Mala") and "inline" in res.getheader("Content-Disposition")
assert req("GET", "/api/transactions/99999/attachment", cookie=me)[0] == 404
status, data, _ = req("GET", "/api/reports/export?month=2026-12&format=csv", cookie=me)
assert status == 200 and "'=HYPERLINK" in data.decode("utf-8-sig") and "\n=HYPERLINK" not in data.decode("utf-8-sig") and ',10.0' in data.decode("utf-8-sig")
import zipfile
from xml.etree import ElementTree
for path in ("transactions/export?month=2026-12", "reports/export?month=2026-12&format=xlsx"):
    status, data, _ = req("GET", f"/api/{path}", cookie=me)
    assert status == 200, path
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        [ElementTree.fromstring(book.read(name)) for name in book.namelist() if name.endswith(".xml")]
print("6) Errores internos, adjuntos y exportaciones seguras OK")

# 7) Con https activado, la cookie es Secure y se pide https
server.SECURE_COOKIE = True
_, _, res = req("POST", "/api/login", {"username": "prueba", "password": "Nueva#Clave26"})
assert "Secure" in res.getheader("Set-Cookie") and res.getheader("Strict-Transport-Security")
print("7) Cookie segura con FINANZAS_SECURE_COOKIE OK")
print("TODO OK")
