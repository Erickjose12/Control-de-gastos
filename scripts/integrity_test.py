"""Pruebas de que no se guardan datos equivocados (datos temporales): python scripts/integrity_test.py"""
import sys, os, json, io, tempfile, threading, http.client
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ.update(FINANZAS_DATA_DIR=str(tmp / "data"), FINANZAS_BACKUP_DIR=str(tmp / "bk"), FINANZAS_USER="prueba",
                  FINANZAS_PASSWORD="Prueba#Local26", FINANZAS_DEMO="", FINANZAS_AUTO_BACKUP="0")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server
from pypdf import PdfWriter

server.LEGACY_WEDDING_DB = tmp / "no-existe.db"
server.init_db()
server.fetch_usd_gtq_rate = lambda: {"ok": True, "rate": 7.7}
httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.App)
server.App.log_message = lambda *a: None
threading.Thread(target=httpd.serve_forever, daemon=True).start()
cookie = ""


def req(method, path, body=None, raw=None, headers=None):
    global cookie
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=30)
    headers = {"Cookie": cookie, **(headers or {})}
    if body is not None:
        raw, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    conn.request(method, path, body=raw, headers=headers)
    res = conn.getresponse()
    data = res.read()
    cookie = (res.getheader("Set-Cookie") or cookie).split(";")[0]
    conn.close()
    try:
        return res.status, json.loads(data)
    except ValueError:
        return res.status, data.decode("utf-8", "replace")


def form(path, fields, **files):
    mark, out = "----prueba", b""
    for key, value in fields.items():
        out += f'--{mark}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
    for key, (name, data) in files.items():
        out += f'--{mark}\r\nContent-Disposition: form-data; name="{key}"; filename="{name}"\r\n\r\n'.encode() + data + b"\r\n"
    return req("POST", path, raw=out + f"--{mark}--\r\n".encode(), headers={"Content-Type": f"multipart/form-data; boundary={mark}"})


def rows():
    with server.db_connection() as conn:
        tables = ("transactions", "debt_payments", "job_payments", "house_payments", "wedding_expenses", "wedding_payments",
                  "project_expenses", "ahorros", "debts", "monthly_budgets")
        return {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tables}


def rejected(result, text):
    status, body = result
    message = body["message"] if isinstance(body, dict) else body
    assert status in (400, 422) and text in message, result


assert req("POST", "/api/login", {"username": "prueba", "password": "Prueba#Local26"})[0] == 200
DAY = "2026-12-10"
add = lambda **data: req("POST", "/api/transactions", {"type": "Gasto", "account": "Efectivo", "date": DAY, **data})
views = lambda: (req("GET", "/api/dashboard?month=2026-12")[1], req("GET", "/api/monthly-control?month=2026-12")[1])

# 1) El disponible es el monto del mes menos los gastos reales, igual en las dos pantallas
dash, control = views()
assert dash["available"] is None and control["available"] is None
assert req("PUT", "/api/monthly-control", {"month": "2026-12", "amount": 7000})[0] == 200
add(type="Ingreso", amount=8000), add(type="Ingreso", amount=5000)
add(amount=100), add(amount=1000, account="GYT - Tarjeta credito")
add(type="Transferencia", category="Pago tarjeta", amount=1000)
dash, control = views()
assert dash["available"] == control["available"] == 5900, (dash["available"], control["available"])
assert dash["expenses"] == control["expenses"] == 1100 and dash["income"] == 13000
assert req("GET", "/api/transactions/export?month=2026-12")[0] == 200 and req("GET", "/api/transactions/export?month=2025-01")[0] == 200
print("1) Un solo disponible: monto del mes menos gastos reales OK")

# 2) Un comprobante rechazado no deja nada guardado, en ningun modulo
req("POST", "/api/debts", {"type": "Prestamo", "name": "Carro", "originalAmount": 1500})
req("POST", "/api/debts", {"type": "Tarjeta de credito", "name": "Visa", "originalAmount": 800, "originalAmountUsd": 50, "month": "2026-12"})
req("POST", "/api/debts", {"type": "Tarjeta de credito", "name": "Sin saldo", "month": "2026-12"})
debts = {d["name"]: d["id"] for d in req("GET", "/api/debts/state?month=2026-12")[1]["debts"]}
req("POST", "/api/ahorros", {"type": "Ahorro", "name": "Meta", "account": "Efectivo", "initialBalance": 100})
saving = req("GET", "/api/ahorros/state")[1]["ahorros"][0]["id"]
req("POST", "/api/jobs", {"name": "Empresa", "currency": "GTQ"})
req("POST", "/api/projects", {"name": "Viaje", "kind": "viaje", "icon": "plane", "budget": 5000})
before, bad = rows(), ("virus.exe", b"MZ")
data = {"amount": "50", "date": DAY, "paymentDate": DAY, "description": "x", "originAccount": "Efectivo", "type": "Gasto"}
for path in ("/api/transactions", f"/api/debts/{debts['Carro']}/payments", f"/api/ahorros/{saving}/movements", "/api/jobs/1/payments",
             "/api/house/payments", "/api/wedding/expenses", "/api/projects/1/expenses"):
    rejected(form(path, data, attachment=bad), "Solo se permiten")
rejected(form("/api/wedding/expenses", {**data, "initialPayment": "5"}, initialPaymentAttachment=bad), "Solo se permiten")
assert rows() == before, (before, rows())
assert form("/api/transactions", {**data, "amount": "1"}, attachment=("ok.pdf", b"%PDF-1.4"))[0] == 200
print("2) Un comprobante rechazado no guarda nada OK")

# 3) Montos y fechas no validos
before = rows()
for value, text in (("abc", "monto válido"), (-5, "negativos"), ("nan", "monto válido"), ("inf", "monto válido"), (0, "mayor a cero")):
    rejected(add(amount=value), text)
rejected(add(amount=5, date="2026-02-31"), "fecha no existe")
rejected(add(amount=5, date="0026-12-01"), "año")
rejected(add(amount=5, type="Inventado"), "tipo de movimiento")
rejected(req("POST", "/api/debts", {"type": "Prestamo", "name": "x", "originalAmount": -1}), "negativos")
rejected(req("PUT", "/api/wedding/budget", {"budget": -5}), "negativos")
rejected(form("/api/house/payments", {"amount": "abc"}), "monto válido")
rejected(req("POST", "/api/transactions", [1]), "no son válidos")
rejected(req("POST", "/api/transactions", raw=b"{mal", headers={"Content-Type": "application/json"}), "no son válidos")
assert rows() == before
assert add(amount=1, description=None)[0] == 200
print("3) Montos, fechas y datos no validos se rechazan OK")

# 4) No se abona mas de lo que se debe
pay = lambda name, amount, **more: form(f"/api/debts/{debts[name]}/payments", {"amount": amount, "date": DAY, "originAccount": "Efectivo", **more})
before = rows()
status, body = pay("Carro", "1500.01")
assert status == 400 and body["limit"] == 1500, body
assert pay("Visa", "801")[1]["limit"] == 800
status, body = pay("Visa", "51", currency="USD")
assert status == 400 and body["limit"] == 50 and body["currency"] == "USD", body
assert rows() == before
assert pay("Carro", "1000")[0] == 201 and pay("Carro", "501")[1]["limit"] == 500 and pay("Carro", "500")[0] == 201
rejected(pay("Carro", "1"), "ya está pagada")
assert pay("Visa", "800")[0] == 201 and pay("Visa", "50", currency="USD")[0] == 201
assert pay("Sin saldo", "300")[0] == 201  # sin saldo registrado no hay con que comparar
assert pay("Visa", "300", date="2027-01-05")[0] == 201  # otro mes, todavia sin saldo
print("4) No se abona de mas; sin saldo registrado se permite OK")

# 5) No se retira mas de lo ahorrado, ni al registrar ni al editar
move = lambda amount, direction: form(f"/api/ahorros/{saving}/movements", {"amount": amount, "direction": direction, "date": DAY})
assert move("50", "Entrada")[0] == 201
status, body = move("150.01", "Salida")
assert status == 400 and body["limit"] == 150, body
assert move("120", "Salida")[0] == 201
with server.db_connection() as conn:
    out = conn.execute("SELECT id FROM transactions WHERE category='Salida ahorro'").fetchone()["id"]
edit = lambda amount: req("PUT", f"/api/transactions/{out}", {"type": "Gasto", "account": "Efectivo", "date": DAY, "amount": amount, "description": "x"})
rejected(edit(151), "retiro es mayor")
assert req("GET", "/api/ahorros/state")[1]["ahorros"][0]["current_balance"] == 30
assert edit(150)[0] == 200 and req("GET", "/api/ahorros/state")[1]["ahorros"][0]["current_balance"] == 0
print("5) No se retira mas de lo ahorrado OK")

# 6) Un PDF que no se puede leer explica por que
writer, locked = PdfWriter(), io.BytesIO()
writer.add_blank_page(200, 200)
writer.encrypt("clave", algorithm="RC4-128")
writer.write(locked)
for content, text in ((b"no soy un pdf", "dañado"), (locked.getvalue(), "contraseña")):
    rejected(form("/api/import", {"bank": "GYT", "account": "Efectivo"}, file=("estado.pdf", content)), text)
print("6) PDF dañado o con contraseña: mensaje claro OK")

# 7) La categoria se puede corregir, salvo en movimientos que nacen en otra seccion
tx = add(amount=25, category="Transporte")[1]["id"]
change = lambda tx_id, **data: req("PUT", f"/api/transactions/{tx_id}", {"type": "Gasto", "account": "Efectivo", "date": DAY, "amount": 25, "description": "x", **data})
read = lambda tx_id: req("GET", f"/api/transactions/{tx_id}")[1]
assert change(tx, category="Salud")[0] == 200 and read(tx)["category"] == "Salud" and not read(tx)["category_locked"]
assert change(tx)[0] == 200 and read(tx)["category"] == "Salud"
move(25, "Entrada")
form("/api/house/payments", {"amount": "25", "paymentDate": DAY, "account": "Efectivo"})
with server.db_connection() as conn:
    house = conn.execute("SELECT id FROM transactions WHERE category='Pago casa'").fetchone()["id"]
for linked in (out, house):
    old = read(linked)
    assert old["category_locked"] and change(linked, category="Salud")[0] == 200 and read(linked)["category"] == old["category"]
print("7) Categoria editable, sin romper ahorros ni pagos de la casa OK")

# 8) Un mes sin monto sugiere el ultimo usado y no lo guarda solo
control = lambda month: req("GET", f"/api/monthly-control?month={month}")[1]
assert control("2027-02")["suggestedBudget"] == {"month": "2026-12", "amount": 7000} and control("2027-02")["budget"] == 0
assert control("2026-12")["suggestedBudget"] is None and control("2026-11")["suggestedBudget"] is None
print("8) Monto sugerido del mes anterior OK")

# 9) Un pago que se rechaza despues de guardar su comprobante no deja el archivo
stored = lambda: sorted(p.relative_to(server.DATA).as_posix() for p in server.DATA.rglob("*") if p.is_file() and p.parent != server.DATA)
other = next(name for name in server.ACCOUNTS if name != "Efectivo" and "Tarjeta" not in name)
assert req("POST", "/api/ahorros", {"type": "Ahorro", "name": "Otra meta", "account": other, "initialBalance": 100})[0] in (200, 201)
before, files = rows(), stored()
wedding = {"description": "Salon", "amount": "500", "date": DAY, "paymentDate": DAY, "originAccount": other}
status, body = form("/api/wedding/expenses", {**wedding, "initialPayment": "200"}, attachment=("salon.pdf", b"%PDF-1.4"))
assert status == 400, body
assert rows() == before and stored() == files, (set(stored()) - set(files))
assert form("/api/wedding/expenses", {**wedding, "initialPayment": "50"}, attachment=("salon.pdf", b"%PDF-1.4"))[0] == 201
assert rows() != before and len(stored()) == len(files) + 1
kept = server.DATA / next(name for name in stored() if name not in files)
try:
    with server.db_connection():
        server.save_attachment(kept.parent, "", {"filename": kept.name, "data": b"nuevo"})
        raise RuntimeError
except RuntimeError:
    pass
assert kept.read_bytes() == b"%PDF-1.4"  # al reemplazar, el anterior vuelve
print("9) Un pago rechazado no deja su comprobante sin uso OK")

# 10) Un dato con otra forma se explica; nunca termina en el error general
before = rows()
for path in ("/api/transactions", "/api/debts", "/api/ahorros", "/api/projects", "/api/projects/1/expenses", "/api/house/payments", "/api/wedding/expenses",
             "/api/recurring/expenses", "/api/jobs", f"/api/ahorros/{saving}/movements", f"/api/debts/{debts['Sin saldo']}/payments"):
    for key in ("category", "account", "originAccount", "bank", "type", "currency", "frequency", "direction"):
        for value in (["x"], {"a": 1}, "x" * 500):
            status, body = req("POST", path, {**data, "name": "x", "budget": 5, key: value})
            assert status == 400 and "Vuelve a elegir" in body["message"], (path, key, status, body)
    for key in ("description", "name", "note", "vendor"):
        rejected(req("POST", path, {**data, key: ["x"]}), "textos")
for ids in (None, 5, "12", {"a": 1}):
    rejected(req("POST", "/api/transactions/delete", {"ids": ids}), "Elige al menos un movimiento")
assert rows() == before
print("10) Datos con otra forma se explican OK")
print("TODO OK")
