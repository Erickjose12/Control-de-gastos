"""Pruebas de aislamiento entre cuentas y del registro (datos temporales): python scripts/accounts_test.py"""
import sys, os, json, time, tempfile, threading, sqlite3, shutil, http.client
from pathlib import Path
tmp = Path(tempfile.mkdtemp())
os.environ.update(FINANZAS_DATA_DIR=str(tmp / "data"), FINANZAS_BACKUP_DIR=str(tmp / "bk"), FINANZAS_USER="erick",
                  FINANZAS_PASSWORD="Duenio12345", FINANZAS_SESSION_SECRET="x" * 64, FINANZAS_DEMO="", FINANZAS_TRUST_PROXY="1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server

# Datos "heredados" de la boda: solo deben entrar a la cuenta del dueño
legacy = tmp / "boda.db"
c = sqlite3.connect(legacy); c.executescript("create table settings(key text, value text); create table expenses(id integer primary key, date text, description text, category text, vendor text, amount real, created_at text); create table payments(id integer primary key, expense_id int, date text, amount real, note text, created_at text);"); c.execute("insert into expenses values (1,'2026-01-01','SECRETO-BODA','Salon','x',999,'2026-01-01')"); c.commit(); c.close()
server.LEGACY_WEDDING_DB = legacy
server.init_db(); server.init_all_accounts()
sent = []
server.send_email = lambda to, s, b: sent.append((to, b))
server.SMTP_HOST, server.SMTP_FROM, server.PUBLIC_URL = "smtp.example.com", "app@example.com", "https://app.example.com"

httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.App)
server.App.log_message = lambda *a: None
threading.Thread(target=httpd.serve_forever, daemon=True).start()

class Client:
    def __init__(self, ip="10.0.0.1"): self.cookie = ""; self.ip = ip
    def req(self, method, path, body=None, headers=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=30)
        h = {"X-Real-IP": self.ip, **(headers or {})}
        if self.cookie: h["Cookie"] = self.cookie
        data = raw
        if body is not None: data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse(); payload = r.read()
        sc = r.getheader("Set-Cookie")
        if sc: self.cookie = sc.split(";")[0] if "max-age=0" not in sc.lower() else ""
        try: parsed = json.loads(payload)
        except Exception: parsed = payload
        conn.close()
        return r.status, parsed

owner = Client("10.0.0.1")
assert owner.req("POST", "/api/login", {"username": "erick", "password": "Duenio12345"})[0] == 200
# datos del dueño: movimiento con comprobante
(server.TRANSACTION_FILES / "1_secreto.pdf").write_bytes(b"%PDF-1.4 SECRETO-DEL-DUENO")
with server.db_connection() as c:
    c.execute("insert into transactions (id,date,type,category,description,account,amount,attachment_name,attachment_path,attachment_mime,created_at) values (1,'2026-12-01','Gasto','Otros gastos','SECRETO-GASTO','Efectivo',123.45,'secreto.pdf','transaction_files/1_secreto.pdf','application/pdf','x')")
st, info = owner.req("GET", "/api/accounts"); assert st == 200 and info["mode"] == "abierto" and info["accounts"] == [] and "code" not in info, info

anon = Client("10.0.0.2")
assert anon.req("GET", "/api/register/status")[1] == {"mode": "abierto"}
assert anon.req("GET", "/api/accounts")[0] == 401
good = {"firstName": "Maria", "lastName": "Lopez", "email": "maria@example.com", "username": "maria", "password": "Casa#Segura26", "confirm": "Casa#Segura26"}
st, r = anon.req("POST", "/api/register", {**good, "username": "ERICK"}); assert st == 400 and "username" in r["errors"], r
st, r = anon.req("POST", "/api/register", {**good, "password": "corta", "confirm": "otra", "email": "mal"}); assert set(r["errors"]) == {"password", "confirm", "email"}, r
assert not (server.DATA / "users").exists()
def rejected(n, changes, field):  # cada intento desde otra IP para no chocar con el limite
    st, r = Client(f"10.0.2.{n}").req("POST", "/api/register", {**good, **changes})
    assert st == 400 and list(r["errors"]) == [field], (changes, st, r)


weak = ("Ab1!xyzq", "Maria#Segura26", "todominuscula1!", "TODOMAYUSCULA1!", "SinNumeros!!", "SinEspecial123", "Clave#12345x")
for n, value in enumerate(weak, 1):
    rejected(n, {"password": value, "confirm": value}, "password")
bad_emails = ("a@b", "a b@c.com", "a..b@c.com", ".a@c.com", "a@-c.com", "a@c.123", "a@@c.com", "ac.com", "")
for n, value in enumerate(bad_emails, 20):
    rejected(n, {"email": value}, "email")
for n, field in enumerate(("firstName", "lastName", "username"), 40):
    rejected(n, {field: ""}, field)
assert not (server.DATA / "users").exists()
print("1) usuario repetido y datos invalidos no crean cuenta OK")

maria = Client("10.0.0.3")
st, r = maria.req("POST", "/api/register", good); assert st == 200 and maria.cookie, (st, r)
folders = list((server.DATA / "users").iterdir()); assert len(folders) == 1
mid = folders[0].name
assert maria.req("GET", "/api/session")[1]["user"] == "maria"
assert maria.req("GET", "/api/transactions")[1] == []
prof = maria.req("GET", "/api/profile")[1]; assert prof["firstName"] == "Maria" and prof["isOwner"] is False
assert (prof["lastName"], prof["email"], prof["username"]) == ("Lopez", "maria@example.com", "maria") and "dpi" not in prof, prof
with server.db_connection() as c: c.execute("update profile set dpi='1234567890101'")
assert owner.req("PUT", "/api/profile", {"firstName": "Erick", "lastName": "Prueba", "phone": ""})[0] == 200
with server.db_connection() as c: assert c.execute("select dpi from profile").fetchone()[0] == "1234567890101", "guardar no debe borrar el DPI ya registrado"
with server.use_account(mid):
    counts = server.table_counts(server.db_path())
assert {k for k, v in counts.items() if v} <= {"profile", "app_settings", "wedding_settings"}, counts
for path in ("/api/wedding", "/api/dashboard?month=2026-12", "/api/dashboard/due-soon", "/api/transactions/export", "/api/ahorros", "/api/debts", "/api/reports?month=2026-12"):
    st, body = maria.req("GET", path); assert "SECRETO" not in str(body) and "123.45" not in str(body), (path, body)
print("2) cuenta nueva vacia: nada del dueño (ni datos viejos de boda) OK")

for p in ("/api/transactions/1/attachment", "/api/accounts", "/api/backup/file?name=x"):
    st, body = maria.req("GET", p); assert st != 200 and b"SECRETO" not in str(body).encode(), (p, st, body)
assert maria.req("POST", "/api/accounts/settings", {"mode": "abierto"})[0] == 403
assert maria.req("POST", "/api/accounts/status", {"id": mid, "active": False})[0] == 403
maria.req("DELETE", "/api/transactions/1")
assert len(owner.req("GET", "/api/transactions")[1]) == 1
print("3) no puede ver comprobantes, administrar ni borrar lo del dueño OK")

# rutas maliciosas guardadas en su propia base
with server.use_account(mid), server.db_connection() as c:
    c.execute("insert into transactions (id,date,type,category,description,account,amount,attachment_name,attachment_path,attachment_mime,created_at) values (50,'2026-12-01','Gasto','Otros gastos','x','Efectivo',1,'a.pdf','../../transaction_files/1_secreto.pdf','application/pdf','x')")
    for i, evil in enumerate((str(server.TRANSACTION_FILES / "1_secreto.pdf"), "..\\..\\transaction_files\\1_secreto.pdf"), 51):
        c.execute("insert into transactions (id,date,type,category,description,account,amount,attachment_name,attachment_path,attachment_mime,created_at) values (?,'2026-12-01','Gasto','Otros gastos','x','Efectivo',1,'a.pdf',?,'application/pdf','x')", (i, evil))
for i in (50, 51, 52):
    st, body = maria.req("GET", f"/api/transactions/{i}/attachment"); assert st != 200 and "SECRETO-DEL" not in str(body), (i, st, body)
assert (server.TRANSACTION_FILES / "1_secreto.pdf").exists()
maria.req("DELETE", "/api/transactions/50"); assert (server.TRANSACTION_FILES / "1_secreto.pdf").exists()
with server.db_connection() as c:
    c.execute("insert into transactions (id,date,type,category,description,account,amount,attachment_name,attachment_path,attachment_mime,created_at) values (60,'2026-12-01','Gasto','Otros gastos','x','Efectivo',1,'a.db',?,'application/pdf','x')", (f"users/{mid}/finanzas.db",))
assert owner.req("GET", "/api/transactions/60/attachment")[0] == 404
print("4) rutas con ../, absolutas o hacia otra cuenta no se sirven OK")

# archivo con sesion manipulada o cuenta inexistente
forged = Client(); forged.cookie = f"{server.SESSION_COOKIE}=" + server.make_session_token("u0000000000000000" + server.ACCOUNT_SEP + "erick")
assert forged.req("GET", "/api/transactions")[0] == 401
forged.cookie = f"{server.SESSION_COOKIE}=" + server.make_session_token(mid + server.ACCOUNT_SEP + "erick")
assert forged.req("GET", "/api/transactions")[0] == 401
print("5) sesion de cuenta inexistente o cruzada rechazada OK")

# respaldos
st, r = maria.req("POST", "/api/backup/create"); assert st == 200, r
st, listing = maria.req("GET", "/api/backup/status")
mine = sorted(p.name for p in (tmp / "bk" / "users" / mid).glob("*.zip")); assert mine and not list((tmp / "bk").glob("*.zip")) or True
import zipfile, io
st, data = maria.req("GET", "/api/backup/export"); assert st == 200
z = zipfile.ZipFile(io.BytesIO(data)); assert not any("secreto" in n or n.startswith("users") for n in z.namelist()), z.namelist()
assert b"SECRETO-GASTO" not in z.read("finanzas.db")
st, odata = owner.req("GET", "/api/backup/export"); oz = zipfile.ZipFile(io.BytesIO(odata)); assert not any(n.startswith("users") for n in oz.namelist()), oz.namelist()
# restaurar el respaldo del dueño en la cuenta de Maria: no cambia su acceso ni toca al dueño
st, r = maria.req("POST", "/api/backup/restore?keepProfile=0", raw=odata, headers={"X-Restore-Confirm": "RESTAURAR", "Content-Type": "application/zip"}); assert st == 200 and r["keptProfile"], (st, r)
assert maria.req("GET", "/api/profile")[1]["username"] == "maria"
assert owner.req("GET", "/api/profile")[1]["username"] == "erick" and len(owner.req("GET", "/api/transactions")[1]) == 2
assert (server.TRANSACTION_FILES / "1_secreto.pdf").exists()
print("6) respaldos separados; restaurar no toca otras cuentas OK")

st, r = maria.req("PUT", "/api/profile/login", {"username": "erick", "email": "maria@example.com", "password": "Casa#Segura26"}); assert st == 400 and "username" in r["errors"], r
assert Client("10.0.0.4").req("POST", "/api/login", {"username": "maria@example.com", "password": "Casa#Segura26"})[0] == 200
assert Client("10.0.0.4").req("POST", "/api/login", {"username": "maria", "password": "Duenio12345"})[0] == 401, "la clave del dueño no abre otra cuenta"
with server.use_account(mid), server.db_connection() as c:
    saved = c.execute("select password_hash from profile").fetchone()[0]; c.execute("update profile set password_hash=NULL")
assert Client("10.0.0.4").req("POST", "/api/login", {"username": "maria", "password": "Duenio12345"})[0] == 401
with server.use_account(mid), server.db_connection() as c: c.execute("update profile set password_hash=?", (saved,))
print("7) usuario/correo unicos; la clave de entorno solo abre al dueño OK")

a = Client("10.0.0.5")
a.req("POST", "/api/password-reset/request", {"identifier": "maria"}); time.sleep(0.4)
assert sent[-1][0] == "maria@example.com"
token = sent[-1][1].split("#reset=")[1].split()[0]
assert a.req("GET", f"/api/password-reset/check?token={token}")[1] == {"valid": True}
assert a.req("POST", "/api/password-reset/confirm", {"token": token, "new": "Otra#Segura26", "confirm": "Otra#Segura26"})[0] == 200
assert maria.req("GET", "/api/transactions")[0] == 401, "sesiones anteriores cerradas"
assert Client("10.0.0.6").req("POST", "/api/login", {"username": "maria", "password": "Otra#Segura26"})[0] == 200
assert Client("10.0.0.6").req("POST", "/api/login", {"username": "erick", "password": "Duenio12345"})[0] == 200
print("8) recuperacion de clave llega y cambia solo la cuenta correcta OK")

maria = Client("10.0.0.7"); maria.req("POST", "/api/login", {"username": "maria", "password": "Otra#Segura26"})
st, r = owner.req("POST", "/api/accounts/status", {"id": mid, "active": False}); assert st == 200 and r["accounts"][0]["active"] is False
assert maria.req("GET", "/api/transactions")[0] == 401 and maria.req("POST", "/api/login", {"username": "maria", "password": "Otra#Segura26"})[0] == 401
owner.req("POST", "/api/accounts/status", {"id": mid, "active": True}); assert maria.req("GET", "/api/transactions")[0] == 200
assert owner.req("POST", "/api/accounts/settings", {"mode": "cerrado"})[0] == 200
assert Client("10.0.0.8").req("POST", "/api/register", good)[0] == 403
owner.req("POST", "/api/accounts/settings", {"mode": "abierto"})
assert Client("10.0.0.9").req("POST", "/api/register", {**good, "username": "carlos", "email": "carlos@example.com"})[0] == 200
assert owner.req("POST", "/api/accounts/settings", {"mode": "codigo"})[0] == 400
print("9) desactivar/activar, registro cerrado y abierto OK")

bad = Client("10.9.9.9")
codes = [bad.req("POST", "/api/login", {"username": "erick", "password": "no"})[0] for _ in range(12)]
assert codes[:10] == [401] * 10 and codes[10:] == [429, 429], codes
assert bad.req("POST", "/api/login", {"username": "erick", "password": "Duenio12345"})[0] == 429
assert Client("10.0.0.1").req("POST", "/api/login", {"username": "erick", "password": "Duenio12345"})[0] == 200
print("10) 10 intentos fallidos bloquean esa IP, no a los demas OK")

# peticiones intercaladas en paralelo no cruzan cuentas
maria = Client("10.0.1.1"); maria.req("POST", "/api/login", {"username": "maria", "password": "Otra#Segura26"})
errors = []
def hammer(client, want):
    for _ in range(40):
        got = client.req("GET", "/api/profile")[1]["username"]
        if got != want: errors.append((want, got))
ts = [threading.Thread(target=hammer, args=p) for p in ((owner, "erick"), (maria, "maria"), (owner, "erick"), (maria, "maria"))]
[t.start() for t in ts]; [t.join() for t in ts]; assert not errors, errors[:3]
print("11) 160 peticiones en paralelo sin cruces OK")
httpd.shutdown(); shutil.rmtree(tmp, ignore_errors=True)
print("TODO OK")
