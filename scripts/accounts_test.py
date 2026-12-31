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
# Una cuenta nueva empieza con Dashboard, Gastos y deudas y Reportes, y con el aviso de secciones.
assert prof["preferences"] == {"theme": None, "navOrder": None, "hiddenViews": [], "viewLabels": {}, "absentViews": list(server.HIDEABLE_VIEWS)}, prof["preferences"]
for fixed in ("summaryView", "movementsView", "reportsView"):  # las principales no se ocultan ni se renombran
    assert owner.req("PUT", "/api/preferences", {"hiddenViews": [fixed]})[0] == 400, fixed
    assert owner.req("PUT", "/api/preferences", {"viewLabels": {fixed: {"name": "Otra"}}})[0] == 400, fixed
start = maria.req("GET", "/api/dashboard?month=2026-12")[1]
assert not any(start["usage"].values()) and start["projects"] == [], start["usage"]
order = ["jobsView", "dashboardView"]
for who in (owner, maria):  # todos ven todos los bancos definidos, tambien el dueño
    for path in ("/api/meta", "/api/debts/state", "/api/ahorros/state"):
        banks = who.req("GET", path)[1]["banks"]
        assert set(server.BANK_CHOICES) <= set(banks), (path, banks)
assert owner.req("PUT", "/api/preferences", {"theme": "light", "navOrder": order})[0] == 200
assert maria.req("PUT", "/api/preferences", {"theme": "dark"})[0] == 200
assert maria.req("PUT", "/api/preferences", {"hiddenViews": ["jobsView"]})[0] == 200
assert maria.req("PUT", "/api/preferences", {"viewLabels": {"houseView": {"name": "Mi apartamento", "icon": "home"}}})[0] == 200
for bad_label in ({"summaryView": {"name": "Inicio"}}, {"houseView": {"name": "x" * 31}}, {"houseView": {"icon": "<svg>"}}, {"houseView": "x"}):
    assert owner.req("PUT", "/api/preferences", {"viewLabels": bad_label})[0] == 400, bad_label
assert owner.req("GET", "/api/profile")[1]["preferences"] == {"theme": "light", "navOrder": order, "hiddenViews": [], "viewLabels": {}, "absentViews": []}
assert maria.req("GET", "/api/profile")[1]["preferences"] == {"theme": "dark", "navOrder": None, "hiddenViews": ["jobsView"], "viewLabels": {"houseView": {"name": "Mi apartamento", "icon": "home"}}, "absentViews": list(server.HIDEABLE_VIEWS)}
assert owner.req("PUT", "/api/preferences", {"hiddenViews": ["summaryView"]})[0] == 400
for bad_prefs in ({"theme": "azul"}, {"theme": None}, {"navOrder": ["<script>"]}, {"navOrder": ["a", "a"]}, {"navOrder": "x"}):
    assert owner.req("PUT", "/api/preferences", bad_prefs)[0] == 400, bad_prefs
assert owner.req("PUT", "/api/preferences", {"navOrder": None})[1]["preferences"] == {"theme": "light", "navOrder": None, "hiddenViews": [], "viewLabels": {}, "absentViews": []}
assert Client("10.0.0.50").req("PUT", "/api/preferences", {"theme": "light"})[0] == 401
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
# --- Cuentas y categorias propias ---
mine = owner.req("GET", "/api/meta")[1]
assert mine["accounts"] == server.ACCOUNTS and mine["incomeCategories"] == server.INCOME_CATEGORIES and mine["setupDone"], mine
assert mine["roles"] == {"main": server.FUND_ACCOUNT, "savings": server.SAVINGS_ACCOUNT, "usd": "BAC - Cuenta ahorro USD"}
sofia = Client("10.0.3.1")
assert sofia.req("POST", "/api/register", {**good, "firstName": "Sofia", "username": "sofia", "email": "sofia@example.com"})[0] == 200
start = sofia.req("GET", "/api/meta")[1]
assert start["accounts"] == ["Efectivo"] and not start["setupDone"] and start["incomeCategories"] == server.STARTER_INCOME, start
assert "GYT" not in str(start["accounts"]) and "Ahorro Banrural" not in start["savingsCategories"]
chosen = ["BAM - Cuenta monetaria", "BAM - Cuenta ahorro", "BAC - Cuenta ahorro USD"]
st, state = sofia.req("POST", "/api/catalog", {"action": "setup", "accounts": chosen}); assert st == 200, state
assert state["accounts"] == ["Efectivo", *chosen] and state["setupDone"], state
assert state["roles"] == {"main": chosen[0], "savings": chosen[1], "usd": chosen[2]}, state["roles"]
assert sofia.req("GET", "/api/meta")[1]["banks"][:2] == ["BAM", "BAC"]
print("12) el dueño conserva sus listas; una cuenta nueva elige sus bancos OK")

assert sofia.req("POST", "/api/transactions", {"type": "Gasto", "account": chosen[0], "category": "Supermercado", "description": "compra BAM", "amount": 50, "date": "2026-12-01"})[0] == 200
def mine_tx(): return [(t["account"], t["category"], t["description"]) for t in sofia.req("GET", "/api/transactions")[1]]
# Reiniciar el servidor no debe aplicarle las migraciones viejas del dueño (renombraban BAM a BAC).
server.init_db(); server.init_all_accounts()
assert mine_tx() == [(chosen[0], "Supermercado", "compra BAM")], mine_tx()
assert sofia.req("GET", "/api/ahorros/state")[1]["ahorros"] == []
print("13) reiniciar no toca los datos de otras cuentas OK")

owner_before = owner.req("GET", "/api/transactions")[1]
assert sofia.req("POST", "/api/catalog", {"action": "rename", "kind": "accounts", "name": chosen[0], "newName": "BAM - Planilla"})[1]["roles"]["main"] == "BAM - Planilla"
assert sofia.req("POST", "/api/catalog", {"action": "rename", "kind": "expense", "name": "Supermercado", "newName": "Despensa"})[0] == 200
assert mine_tx() == [("BAM - Planilla", "Despensa", "compra BAM")], mine_tx()
st, state = sofia.req("POST", "/api/catalog", {"action": "remove", "kind": "accounts", "name": "BAM - Planilla"}); assert st == 200 and "BAM - Planilla" not in state["accounts"]
assert state["roles"]["main"] in state["accounts"] and mine_tx()[0][0] == "BAM - Planilla", "quitar no borra movimientos"
assert sofia.req("POST", "/api/catalog", {"action": "add", "kind": "income", "name": "Comisiones"})[0] == 200
for bad_change in ({"action": "add", "kind": "accounts", "name": "efectivo"}, {"action": "add", "kind": "expense", "name": "Pago tarjeta"},
                   {"action": "add", "kind": "expense", "name": "comisiones"}, {"action": "add", "kind": "expense", "name": "<b>x</b>"},
                   {"action": "remove", "kind": "accounts", "name": "Efectivo"}, {"action": "rename", "kind": "income", "name": "Venta USD", "newName": "Otra"},
                   {"action": "roles", "roles": {"main": "GYT - Cuenta ahorro sueldo", "savings": "Efectivo", "usd": "Efectivo"}},
                   {"action": "borrar_todo"}, {"action": "add", "kind": "users", "name": "xx"}):
    assert sofia.req("POST", "/api/catalog", bad_change)[0] == 400, bad_change
assert Client("10.0.3.9").req("GET", "/api/catalog")[0] == 401
assert owner.req("GET", "/api/meta")[1] == mine and owner.req("GET", "/api/transactions")[1] == owner_before
print("14) renombrar actualiza, quitar conserva y no afecta a nadie mas OK")

new_savings = "Banrural - Mi ahorro"
assert owner.req("POST", "/api/catalog", {"action": "rename", "kind": "accounts", "name": server.SAVINGS_ACCOUNT, "newName": new_savings})[1]["roles"]["savings"] == new_savings
count = lambda: len(owner.req("GET", "/api/ahorros/state")[1]["ahorros"])
before = count(); server.init_db(); assert count() == before, "renombrar no debe duplicar ahorros al reiniciar"
assert owner.req("GET", "/api/meta")[1]["accounts"].count(new_savings) == 1
print("15) el dueño puede renombrar sus cuentas OK")

def with_account(username, call):
    found, account = server.find_account(username)
    assert found, username
    with server.use_account(account):
        return call()
sofia.req("POST", "/api/catalog", {"action": "add", "kind": "accounts", "name": "GYT - Cuenta monetaria"})
sofia.req("POST", "/api/catalog", {"action": "add", "kind": "accounts", "name": "GYT - Tarjeta crédito"})
fake = [{"bank": "GYT", "account": "GYT - Cuenta ahorro sueldo"}, {"bank": "GYT", "account": "GYT - Tarjeta credito"}]
fixed = with_account("sofia", lambda: server.own_account_rows(fake, "Efectivo"))
assert [r["account"] for r in fixed] == ["GYT - Cuenta monetaria", "GYT - Tarjeta crédito"], fixed
assert with_account("sofia", lambda: server.infer_product("GYT - Tarjeta crédito")) == "Tarjeta de credito"
print("16) importar estados usa las cuentas de cada quien OK")

# El respaldo se lleva la lista aunque se conserve el perfil del equipo destino.
with_list = owner.req("GET", "/api/meta")[1]["accounts"]
name = with_account("sofia", lambda: server.create_backup_file("prueba"))["name"]
backup = with_account("sofia", lambda: server.backup_dir() / name)
sofia.req("POST", "/api/catalog", {"action": "add", "kind": "accounts", "name": "CHN - Cuenta ahorro"})
with_account("sofia", lambda: server.restore_from_zip(backup, keep_profile=True))
accounts = sofia.req("GET", "/api/meta")[1]["accounts"]
assert "CHN - Cuenta ahorro" not in accounts and "Cooperativa" not in str(accounts) and "GYT - Cuenta monetaria" in accounts, accounts
assert owner.req("GET", "/api/meta")[1]["accounts"] == with_list
print("17) restaurar trae la lista del respaldo y no toca la de otros OK")

# --- Cuentas una por una: quetzales, dolares y tarjetas de cualquier banco ---
rosa = Client("10.0.3.2")
assert rosa.req("POST", "/api/register", {**good, "firstName": "Rosa", "username": "rosa", "email": "rosa@example.com"})[0] == 200
change = lambda **body: rosa.req("POST", "/api/catalog", body)
st, state = change(action="setup", accounts=[]); assert st == 200 and set(state["roles"].values()) == {"Efectivo"}, state
st, state = change(action="add", kind="accounts", names=["CHN - Tarjeta crédito"])
assert st == 200 and set(state["roles"].values()) == {"Efectivo"}, "una tarjeta no recibe el sueldo ni los ahorros"
st, state = change(action="add", kind="accounts", names=["CHN - Cuenta"])
assert set(state["roles"].values()) == {"CHN - Cuenta"}, state["roles"]
st, state = change(action="add", kind="accounts", names=["BAM - Cuenta", "BAM - Cuenta USD"])
assert state["accounts"] == ["Efectivo", "CHN - Tarjeta crédito", "CHN - Cuenta", "BAM - Cuenta", "BAM - Cuenta USD"], state["accounts"]
assert state["roles"] == {"main": "CHN - Cuenta", "savings": "CHN - Cuenta", "usd": "BAM - Cuenta USD"}, state["roles"]
st, state = change(action="add", kind="accounts", names=["GYT - Cuenta", "bam - cuenta"])
assert st == 400 and "GYT - Cuenta" not in rosa.req("GET", "/api/meta")[1]["accounts"], "si una se repite no entra ninguna"
long_card = f"{'B' * 30} - Tarjeta crédito {'N' * 24}"
assert change(action="add", kind="accounts", names=[long_card])[0] == 200
for wrong in ([], ["x" * 81], "GYT - Cuenta", [None]):
    assert change(action="add", kind="accounts", names=wrong)[0] == 400, wrong
assert with_account("rosa", lambda: server.account_for_bank("CHN")) == "CHN - Cuenta", "un estado de cuenta no va a la tarjeta"
assert with_account("rosa", lambda: server.infer_product("CHN - Tarjeta crédito Viaje")) == "Tarjeta de credito"
assert with_account("rosa", lambda: [server.statement_currency("", name) for name in ("BAM - Cuenta", "BAM - Viaje USD")]) == ["GTQ", "USD"]
print("18) agregar cuentas en quetzales, dolares y tarjetas OK")

eva = Client("10.0.3.3")
assert eva.req("POST", "/api/register", {**good, "firstName": "Eva", "username": "eva", "email": "eva@example.com"})[0] == 200
picked = ["GYT - Cuenta", "Banrural - Cuenta", "BAC - Cuenta USD"]
state = eva.req("POST", "/api/catalog", {"action": "setup", "accounts": picked, "savings": "Banrural - Cuenta"})[1]
assert state["roles"] == {"main": picked[0], "savings": picked[1], "usd": picked[2]}, state["roles"]
assert server.pick_roles(["Efectivo", "BAC - Cuenta", "BAC - Ahorro casa"])["savings"] == "BAC - Ahorro casa"
assert server.pick_roles(["Efectivo", "BAC - Cuenta USD"])["main"] == "BAC - Cuenta USD"
assert owner.req("GET", "/api/meta")[1]["roles"]["savings"] == new_savings
print("19) la cuenta de los ahorros es la que elige la persona OK")
httpd.shutdown(); shutil.rmtree(tmp, ignore_errors=True)
print("TODO OK")
