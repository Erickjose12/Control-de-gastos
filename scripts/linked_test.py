"""Pruebas de tarjetas, Papelera y movimientos de otras secciones (datos temporales): python scripts/linked_test.py"""
import sys, os, json, tempfile, threading, http.client
from datetime import datetime
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ.update(FINANZAS_DATA_DIR=str(tmp / "data"), FINANZAS_BACKUP_DIR=str(tmp / "bk"), FINANZAS_USER="prueba",
                  FINANZAS_PASSWORD="Prueba#Local26", FINANZAS_DEMO="", FINANZAS_AUTO_BACKUP="0")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server

server.LEGACY_WEDDING_DB = tmp / "no-existe.db"
server.init_db()
server.fetch_usd_gtq_rate = lambda: {"ok": True, "rate": 8.0}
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


def ok(result):
    assert result[0] in (200, 201), result
    return result[1]


def rejected(result, text):
    message = result[1]["message"] if isinstance(result[1], dict) else result[1]
    assert result[0] == 400 and text in message, result


def query(sql, *params):
    with server.db_connection() as conn:
        return [dict(row) for row in conn.execute(sql, params)]


def last_tx():
    return query("SELECT * FROM transactions ORDER BY id DESC LIMIT 1")[0]


def edit(tx, **changes):
    data = {key: tx[key] for key in ("date", "type", "account", "amount", "description")}
    return req("PUT", f"/api/transactions/{tx['id']}", {**data, **changes})


def debt(name, month="2026-12"):
    return next(d for d in ok(req("GET", f"/api/debts/state?month={month}"))["debts"] if d["name"] == name)


def undo(result):
    for trash_id in ok(result)["undo"]["trashIds"]:
        ok(req("POST", f"/api/papelera/transactions/{trash_id}/restore"))


def newest_trash():
    return query("SELECT * FROM transactions_trash ORDER BY trash_id DESC LIMIT 1")[0]


ok(req("POST", "/api/login", {"username": "prueba", "password": "Prueba#Local26"}))
CARD = {"type": "Tarjeta de credito", "name": "Visa", "bank": "BAC", "creditLimit": 10000, "dueDay": 15}
ok(req("POST", "/api/debts", {**CARD, "originalAmount": 4000, "originalAmountUsd": 100, "month": "2026-12"}))
visa = debt("Visa")["id"]
pay = lambda amount, date, **more: form(f"/api/debts/{visa}/payments", {"amount": amount, "date": date, "originAccount": "Efectivo", **more})

# 1) Eliminar y restaurar una tarjeta devuelve saldos, abonos y bandeja de importacion
ok(pay(1000, "2026-12-10"))
with server.db_connection() as conn:
    conn.execute(
        "INSERT INTO imports (source_name, bank, product, account, date, description, suggested_type, suggested_category, amount, created_at, debt_id)"
        " VALUES ('x','x','x','Efectivo','2026-12-01','Compra','Gasto','Otros gastos',5,'x',?)", (visa,))
before = debt("Visa")
assert (before["original_amount"], before["current_balance"], before["balance_usd"]) == (4000, 3000, 100)
ok(req("DELETE", f"/api/debts/{visa}"))
trash = ok(req("GET", "/api/papelera"))
assert not {"extras", "linked_payment"} & (set(trash["debts"][0]) | set(trash["transactions"][0]))
ok(req("POST", f"/api/papelera/debts/{trash['debts'][0]['trash_id']}/restore"))
assert debt("Visa") == before and len(query("SELECT 1 FROM imports WHERE debt_id=?", visa)) == 1
print("1) La Papelera devuelve la tarjeta con su saldo OK")

# 2) El saldo sin pagar pasa al mes siguiente, sin guardarse solo
january = debt("Visa", "2027-01")
assert (january["current_balance"], january["balance_usd"], january["carried_from"]) == (3000, 100, "2026-12")
assert january["available"] == 7000 and debt("Visa")["carried_from"] is None and debt("Visa", "2026-11")["current_balance"] == 0
assert ok(req("GET", "/api/debts/state?month=2027-03"))["totalDebt"] == 3000
same = {**CARD, "originalAmount": 3000, "originalAmountUsd": 100, "month": "2027-01"}
ok(req("PUT", f"/api/debts/{visa}", {**same, "dueDay": 16}))
assert debt("Visa", "2027-01")["carried_from"] == "2026-12" and debt("Visa")["due_day"] == 16
ok(req("PUT", f"/api/debts/{visa}", same))
ok(pay(1000, "2027-01-05"))
assert debt("Visa", "2027-01")["current_balance"] == 2000 and debt("Visa", "2027-02")["current_balance"] == 2000
assert debt("Visa")["current_balance"] == 3000  # diciembre no cambia
ok(req("PUT", f"/api/debts/{visa}", {**same, "originalAmount": 6000, "originalAmountUsd": ""}))  # estado nuevo de enero
january = debt("Visa", "2027-01")
assert (january["current_balance"], january["balance_usd"], january["carried_from"], january["month_paid"]) == (5000, 0, None, 1000)
ok(pay(5000, "2027-01-20"))
assert debt("Visa", "2027-02")["original_amount"] is None and debt("Visa", "2027-02")["carried_from"] is None
print("2) El saldo pendiente pasa al mes siguiente OK")

# 3) Proximos pagos no olvida lo vencido al cambiar de mes, ni lo repite
due = lambda y, m, d, source: [i for i in server.build_due_soon_state(15, datetime(y, m, d))["items"] if i["source"] == source]
ok(req("POST", "/api/debts", {**CARD, "name": "Oro", "originalAmount": 900, "month": "2026-11"}))
ok(req("POST", "/api/debts", {"type": "Prestamo", "name": "Carro", "bank": "BAC", "originalAmount": 5000, "monthlyPayment": 500, "dueDay": 5}))
oro = [i for i in due(2027, 1, 2, "debt") if i["title"] == "Oro"]
assert [(i["due_date"], i["amount"], i["overdue"]) for i in oro] == [("2026-11-15", 900, True)], oro
car = lambda: [i["due_date"] for i in due(2027, 1, 2, "debt") if i["title"] == "Carro"]
assert car() == ["2027-01-05"]  # sin abonos registrados no se supone un atraso
ok(form(f"/api/debts/{debt('Carro')['id']}/payments", {"amount": 500, "date": "2026-11-05"}))
assert car() == ["2026-12-05", "2027-01-05"]
with server.db_connection() as conn:
    conn.execute("INSERT OR REPLACE INTO house_settings (key, value) VALUES ('due_day', '10')")
assert [i["due_date"] for i in due(2027, 1, 2, "house")] == ["2027-01-10"]
ok(form("/api/house/payments", {"amount": 2000, "paymentDate": "2026-11-10", "account": "Efectivo"}))
assert [i["due_date"] for i in due(2027, 1, 2, "house")] == ["2026-12-10", "2027-01-10"]
print("3) Lo vencido sigue avisando en el mes nuevo OK")

# 4) Corregir un abono de deuda desde Movimientos cambia la deuda
ok(req("POST", "/api/debts", {**CARD, "name": "Azul", "originalAmount": 4000, "originalAmountUsd": 100, "month": "2026-12"}))
visa = debt("Azul")["id"]
ok(pay(1000, "2026-12-12"))
tx = last_tx()
info = ok(req("GET", f"/api/transactions/{tx['id']}"))
assert info["type_locked"] and info["category_locked"] and info["linked_section"] == "Tarjetas y préstamos"
ok(edit(tx, amount=3500))
assert debt("Azul")["current_balance"] == 500
result = edit(tx, amount=4001)
assert result[0] == 400 and result[1]["limit"] == 4000 and debt("Azul")["current_balance"] == 500
rejected(edit(tx, type="Gasto"), "no se puede cambiar su tipo")
ok(edit({**tx, "amount": 3500}, date="2027-01-03"))
assert debt("Azul")["current_balance"] == 4000 and debt("Azul", "2027-01")["current_balance"] == 500
undo(req("DELETE", f"/api/transactions/{tx['id']}"))
assert debt("Azul", "2027-01")["current_balance"] == 500
ok(pay(50, "2026-12-13", currency="USD"))
tx = last_tx()
ok(edit(tx, amount=390, usdAmount=50))
row = query("SELECT * FROM debt_payments WHERE transaction_id=?", tx["id"])[0]
assert (row["amount"], row["exchange_rate"]) == (50, 7.8) and debt("Azul")["balance_usd"] == 50
ok(edit({**tx, "amount": 390}, usdAmount=60))
assert debt("Azul")["balance_usd"] == 40
print("4) Corregir un abono cambia la deuda OK")

# 5) Casa y boda: corregir, eliminar y restaurar desde cualquiera de los dos lados
PDF = ("recibo.pdf", b"%PDF-1.4 prueba")
ok(req("POST", "/api/catalog", {"action": "add", "kind": "accounts", "name": "Ahorro prueba"}))
ok(req("POST", "/api/ahorros", {"type": "Ahorro", "name": "Meta", "account": "Ahorro prueba", "initialBalance": 9000}))
ok(form("/api/house/payments", {"amount": 700, "paymentDate": "2026-12-08", "account": "Efectivo", "description": "Cuota"}, attachment=PDF))
house = lambda: query("SELECT * FROM house_payments WHERE payment_date LIKE '2026-12%'")
tx, original = last_tx(), house()
ok(edit(tx, amount=800, account="Ahorro prueba", description="Cuota dic"))
assert [(h["amount"], h["account"], h["description"]) for h in house()] == [(800, "Ahorro prueba", "Cuota dic")]
assert last_tx()["ahorro_id"] and last_tx()["category"] == "Pago casa"
ok(edit(tx))
assert house() == original and last_tx()["ahorro_id"] is None
file = server.attachment_file(original[0]["attachment_path"])
for path in (f"/api/transactions/{tx['id']}", f"/api/house/payments/{original[0]['id']}"):
    ok(req("DELETE", path))
    assert not house() and file.exists()
    ok(req("POST", f"/api/papelera/transactions/{newest_trash()['trash_id']}/restore"))
    assert house() == original and last_tx()["id"] == tx["id"]
undo(req("POST", "/api/transactions/delete", {"ids": [tx["id"]]}))
assert house() == original
ok(req("DELETE", f"/api/transactions/{tx['id']}"))
ok(req("DELETE", f"/api/papelera/transactions/{newest_trash()['trash_id']}"))
assert not house() and not file.exists()

ok(form("/api/wedding/expenses", {"description": "Flores", "amount": 1000, "date": "2026-12-20", "category": "Otro"}))
flowers = query("SELECT id FROM wedding_expenses WHERE description='Flores'")[0]["id"]
abono = lambda amount: ok(form(f"/api/wedding/expenses/{flowers}/payments", {"amount": amount, "date": "2026-12-09", "originAccount": "Efectivo"}))
paid = lambda: query("SELECT COALESCE(SUM(amount),0) AS n FROM wedding_payments WHERE expense_id=?", flowers)[0]["n"]
abono(400)
tx = last_tx()
ok(edit(tx, amount=600))
assert paid() == 600 and edit(tx, amount=1001)[1]["limit"] == 1000 and paid() == 600
ok(req("DELETE", f"/api/wedding/payments/{query('SELECT id FROM wedding_payments WHERE expense_id=?', flowers)[0]['id']}"))
assert paid() == 0
trash_id = newest_trash()["trash_id"]
abono(500)
rejected(req("POST", f"/api/papelera/transactions/{trash_id}/restore"), "ya tiene otros abonos")
assert query("SELECT 1 FROM transactions_trash WHERE trash_id=?", trash_id) and paid() == 500
ok(req("DELETE", f"/api/transactions/{last_tx()['id']}"))
ok(req("POST", f"/api/papelera/transactions/{trash_id}/restore"))
assert paid() == 600
ok(req("DELETE", f"/api/wedding/expenses/{flowers}"))
ok(req("POST", f"/api/papelera/transactions/{newest_trash()['trash_id']}/restore"))  # sin su gasto, vuelve el movimiento
assert last_tx()["amount"] == 600 and paid() == 0
print("5) Casa y boda siguen a Movimientos y a la Papelera OK")

# 6) Proyectos y trabajos
project = ok(req("POST", "/api/projects", {"name": "Viaje", "kind": "viaje", "icon": "plane", "budget": 5000}))
ok(form("/api/projects/1/expenses", {"description": "Hotel", "amount": 1000, "category": "Hospedaje"}))
ok(form("/api/projects/expenses/1/payments", {"amount": 300, "date": "2026-12-09", "originAccount": "Efectivo"}))
tx = last_tx()
assert edit(tx, amount=5000)[1]["limit"] == 1000
rejected(edit(tx, type="Ingreso"), "no se puede cambiar su tipo")
ok(edit(tx, amount=1000))
saving = query("SELECT id FROM ahorros")[0]["id"]
ok(req("POST", "/api/jobs", {"name": "Empresa", "currency": "GTQ"}))
ok(form("/api/jobs/1/payments", {"amount": 900, "date": "2026-12-01", "account": "Efectivo", "ahorroId": saving}))
job = query("SELECT * FROM job_payments")
income = query("SELECT * FROM transactions WHERE id=?", job[0]["transaction_id"])[0]
rejected(edit(income, amount=5), "viene de Trabajos")
balance = lambda: server.build_ahorros_state()["ahorros"][0]["current_balance"]
total = balance()
undo(req("DELETE", f"/api/transactions/{income['id']}"))
assert query("SELECT * FROM job_payments") == job and balance() == total
undo(req("POST", "/api/transactions/delete", {"ids": [income["id"], job[0]["ahorro_transaction_id"]]}))
assert query("SELECT * FROM job_payments") == job and balance() == total
ok(req("DELETE", "/api/jobs/payments/1"))
assert not query("SELECT 1 FROM job_payments") and balance() == total - 900
trash_id = query("SELECT trash_id FROM transactions_trash WHERE original_id=?", income["id"])[0]["trash_id"]
ok(req("POST", f"/api/papelera/transactions/{trash_id}/restore"))
assert query("SELECT * FROM job_payments") == job and balance() == total
print("6) Proyectos y trabajos OK")

# 7) Importar: una compra es gasto; un pago de tarjeta o traslado propio, transferencia
BANK = "Cuenta monetaria"
for text in ("COMPRA VISA WALMART", "COMPRA MASTER CARD PAIZ", "VISA WALMART 1234", "AHORRO EN COMPRA FARMACIA", "FARMACIAS DEL AHORRO",
             "SUPERAHORRO ZONA 10", "PAGO TARJETA DE DEBITO WALMART", "PAGO CON TARJETA SHELL", "COMISION BANRURAL", "PAGO LUZ EEGSA"):
    assert server.suggest_type(text, -100, BANK) == "Gasto", text
    assert server.suggest_category(text, -100) != "Pago tarjeta", text
for text in ("PAGO TARJETA", "PAGO DE TARJETA DE CREDITO", "PAGO DE TARJETA DE CRÉDITO", "Pago TC BAC", "PAGO VISA 4555", "PAGO EN LINEA MASTERCARD",
             "ABONO A TARJETA", "MASTER CARD 5412XXXX1234", "VISA GYT", "PAGO G&T VISA"):
    assert server.suggest_type(text, -100, BANK) == "Transferencia", text
    assert server.suggested_category("Transferencia", text, -100) == "Pago tarjeta", text
for text in ("TRANSFERENCIA A BANRURAL", "TRASLADO AHORRO", "ACH BANRURAL 123"):
    assert server.suggest_type(text, -100, BANK) == "Transferencia", text
    assert server.suggested_category("Transferencia", text, -100) == "Transferencia entre cuentas", text
assert server.suggest_type("PAGO VISA NET", -100, "Tarjeta de credito") == "Gasto"
print("7) Compras y pagos de tarjeta bien clasificados OK")

# 8) Ahorros: nunca en negativo, venga de donde venga el cambio
ACCOUNT = "Banrural - Cuenta ahorro"
for item in ok(req("GET", "/api/ahorros/state"))["ahorros"]:
    ok(req("DELETE", f"/api/ahorros/{item['id']}"))
make = lambda name, kind="Ahorro", account=ACCOUNT, start=0: next(
    a["id"] for a in ok(req("POST", "/api/ahorros", {"type": kind, "name": name, "bank": "Banrural", "account": account, "initialBalance": start}))["ahorros"]
    if a["name"] == name)
saving = make("Meta QA")
of = lambda key: next(a["current_balance"] for a in ok(req("GET", "/api/ahorros/state"))["ahorros"] if a["id"] == key)
move = lambda key, amount, direction="Entrada", date="2026-11-10": ok(
    form(f"/api/ahorros/{key}/movements", {"amount": amount, "direction": direction, "date": date}))
move(saving, 500)
deposit = last_tx()
move(saving, 200, "Salida")
withdrawal = last_tx()
assert of(saving) == 300
bad = req("DELETE", f"/api/transactions/{deposit['id']}")
rejected(bad, "«Meta QA» quedaría en negativo")
assert bad[1]["limit"] == 300
rejected(req("POST", "/api/transactions/delete", {"ids": [deposit["id"]]}), "quedaría en negativo")
rejected(edit(deposit, amount=100), "quedaría en negativo")
rejected(edit(deposit, type="Gasto"), "no se puede cambiar su tipo")
house = {"paymentDate": "2026-11-12", "amount": 301, "account": ACCOUNT, "description": "Cuota"}
rejected(form("/api/house/payments", house), "quedaría en negativo")
assert not query("SELECT 1 FROM transactions WHERE ahorro_id=? AND amount=301", saving) and of(saving) == 300
ok(form("/api/house/payments", {**house, "amount": 300}))
assert of(saving) == 0
house_tx = last_tx()
gone = ok(req("DELETE", f"/api/transactions/{house_tx['id']}"))
ok(edit(withdrawal, amount=500))
rejected(req("POST", f"/api/papelera/transactions/{gone['undo']['trashIds'][0]}/restore"), "quedaría en negativo")
ok(edit(withdrawal, amount=200))
undo((200, gone))
assert of(saving) == 0
rejected(req("PUT", f"/api/ahorros/{saving}", {"type": "Ahorro", "name": "Meta QA", "bank": "Banrural", "account": ACCOUNT, "initialBalance": -5}), "")
with server.db_connection() as conn:  # un ahorro que ya venia en negativo se puede ir corrigiendo
    conn.execute("UPDATE transactions SET amount=900 WHERE id=?", (withdrawal["id"],))
assert of(saving) == -700
move(saving, 50)
assert of(saving) == -650
ok(edit(withdrawal, amount=200))
print("8) Ahorros sin saldo negativo OK")

# 9) Restaurar un movimiento cuyo ahorro ya no esta
other = make("Viaje QA")
move(other, 80)
trash = ok(req("DELETE", f"/api/transactions/{last_tx()['id']}"))["undo"]["trashIds"][0]
parent = ok(req("DELETE", f"/api/ahorros/{other}"))["undo"]["trashIds"][0]
rejected(req("POST", f"/api/papelera/transactions/{trash}/restore"), "Restaura primero el ahorro")
ok(req("POST", f"/api/papelera/ahorros/{parent}/restore"))
ok(req("POST", f"/api/papelera/transactions/{trash}/restore"))
assert of(other) == 80
trash = ok(req("DELETE", f"/api/transactions/{last_tx()['id']}"))["undo"]["trashIds"][0]
parent = ok(req("DELETE", f"/api/ahorros/{other}"))["undo"]["trashIds"][0]
ok(req("DELETE", f"/api/papelera/ahorros/{parent}"))
rejected(req("POST", f"/api/papelera/transactions/{trash}/restore"), "ya no existe")
print("9) Papelera de ahorros OK")

# 10) El ahorro del mes resta los retiros y es igual en Dashboard, Reportes y Excel
fund = make("Fondo QA", "Fondo", "Efectivo")
move(saving, 1000, date="2025-03-05")
move(saving, 300, "Salida", "2025-03-06")
move(fund, 150, date="2025-03-07")
with server.db_connection() as conn:  # un gasto en la cuenta de un fondo no cambia su saldo
    conn.execute("INSERT INTO transactions (date, type, category, description, account, amount, ahorro_id, created_at)"
                 " VALUES ('2025-03-08','Gasto','Otros gastos','x','Efectivo',40,?,'')", (fund,))
assert ok(req("GET", "/api/dashboard?month=2025-03"))["savingsNet"] == 850
report = ok(req("GET", "/api/reports?month=2025-03"))
assert report["summary"]["savings"] == report["comparison"]["savings"]["current"] == 850
for name, bank in {"BAM - Monetaria": "BAM", "Banco Promerica - Tarjeta crédito": "Banco Promerica", "Bantrab - Ahorro": "Bantrab",
                   "Ficohsa - Ahorro": "Ficohsa", "CHN - Ahorro": "CHN", "Banco Industrial - Monetaria": "Banco Industrial",
                   "G&T Continental": "GYT", "Ahorro BAC": "BAC", "Cooperativa Sol - Ahorro": "Cooperativa Sol", "Efectivo": "Efectivo",
                   "Tabaco": "Otro", "Bam-Bam": "BAM"}.items():
    assert server.bank_from_account(name) == bank, (name, server.bank_from_account(name))
assert set(server.BANK_CHOICES) <= set(server.BANK_PATTERNS)
print("10) Ahorro del mes y bancos en Reportes OK")

# 11) Recurrentes: nada antes de empezar; el anual pasa al año siguiente
recurring = lambda name, frequency, due: ok(req("POST", "/api/recurring/expenses", {
    "name": name, "amount": 100, "frequency": frequency, "nextDueDate": due, "category": "Servicios", "account": "TC"}))
def dues(name, year, month, day):
    items = server.build_due_soon_state(30, datetime(year, month, day))["items"]
    return [(i["due_date"], i["overdue"]) for i in items if i["title"] == name]
recurring("Gimnasio QA", "Mensual", "2027-03-15")
recurring("Seguro QA", "Anual", "2026-02-10")
assert dues("Gimnasio QA", 2026, 12, 20) == [] and dues("Gimnasio QA", 2027, 2, 20) == [("2027-03-15", False)]
assert dues("Gimnasio QA", 2027, 4, 20) == [("2027-04-15", True), ("2027-05-15", False)]
assert dues("Seguro QA", 2026, 1, 20) == [("2026-02-10", False)] and dues("Seguro QA", 2026, 3, 1) == [("2026-02-10", True)]
key = query("SELECT id FROM recurring_expenses WHERE name='Seguro QA'")[0]["id"]
with server.db_connection() as conn:
    conn.execute("INSERT INTO recurring_payments (recurring_expense_id, month) VALUES (?, '2026-02')", (key,))
assert dues("Seguro QA", 2026, 3, 1) == [] and dues("Seguro QA", 2027, 1, 20) == [("2027-02-10", False)]
assert dues("Seguro QA", 2028, 3, 1) == [("2028-02-10", True)]
due_in = lambda month: {i["name"]: i["is_due"] for i in server.build_recurring_state(month)["items"]}
assert due_in("2026-12") == {"Gimnasio QA": False, "Seguro QA": False}
assert due_in("2027-02") == {"Gimnasio QA": False, "Seguro QA": True} and due_in("2027-03")["Gimnasio QA"]
print("11) Gastos recurrentes OK")

# 12) La ruta de un abono no elimina la deuda que tenga el mismo numero
debts = len(query("SELECT id FROM debts"))
assert req("DELETE", f"/api/debts/payments/{query('SELECT id FROM debts')[0]['id']}")[0] == 400
assert len(query("SELECT id FROM debts")) == debts
print("12) Rutas de deudas OK")

# 13) Pagar casa, boda o proyecto desde la cuenta de un Fondo es un gasto del mes y no cambia el fondo
MAIN = server.FUND_ACCOUNT
fund = make("Fondo GYT", "Fondo", MAIN)
move(fund, 400, date="2025-04-01")
ok(form("/api/house/payments", {"paymentDate": "2025-04-02", "amount": 70, "account": MAIN, "description": "Cuota"}))
board = lambda month: ok(req("GET", f"/api/dashboard?month={month}"))
assert board("2025-04")["expenses"] == 70 and of(fund) == 400 and board("2025-04")["savingsNet"] == 400
with server.db_connection() as conn:  # asi quedaban los pagos anteriores
    conn.execute("UPDATE transactions SET ahorro_id=? WHERE id=?", (fund, last_tx()["id"]))
assert board("2025-04")["expenses"] == 0
old = ok(req("DELETE", f"/api/transactions/{last_tx()['id']}"))
undo((200, old))
assert board("2025-04")["expenses"] == 70  # la Papelera tambien lo devuelve bien
with server.db_connection() as conn:
    conn.execute("UPDATE transactions SET ahorro_id=? WHERE id=?", (fund, last_tx()["id"]))
server.init_db()
assert board("2025-04")["expenses"] == 70 and of(fund) == 400 and board("2025-04")["savingsNet"] == 400
make("Ahorro GYT", "Ahorro", MAIN, 100)  # con un ahorro en la misma cuenta, el pago si sale del ahorro
ok(form("/api/house/payments", {"paymentDate": "2025-04-03", "amount": 30, "account": MAIN, "description": "Cuota"}))
assert board("2025-04")["expenses"] == 70 and [a["current_balance"] for a in ok(req("GET", "/api/ahorros/state"))["ahorros"] if a["name"] == "Ahorro GYT"] == [70]
print("13) Pagos desde la cuenta de un Fondo OK")

# 14) Meses, cuentas y montos no validos
for month in ("2026-13", "abc", "2026-1", "0001-01", "9999-12", "2026-12%0d%0aX-Mala:%201"):
    for path in ("dashboard", "reports", "reports/export?format=csv&", "transactions/export", "house/export", "jobs/state"):
        url = f"/api/{path}{'' if '?' in path else '?'}month={month}"
        rejected(req("GET", url), "Ese mes no es válido")
base = {"date": "2026-12-01", "type": "Gasto", "amount": 5, "description": "x"}
rejected(req("POST", "/api/transactions", {**base, "account": "No existe"}), "Elige una de tus cuentas")
rejected(req("POST", "/api/transactions", {**base, "account": "Efectivo", "amount": 0.004}), "0.01")
rejected(req("POST", "/api/jobs", {"name": "x", "month": "2026-99"}), "Ese mes no es válido")
rejected(form("/api/house/payments", {"paymentDate": "2026-12-01", "amount": 1, "account": "No existe"}), "Elige una de tus cuentas")
rejected(req("POST", "/api/ahorros", {"type": "Ahorro", "name": "x", "account": "No existe"}), "Elige una de tus cuentas")
ok(req("POST", "/api/transactions", {key: base[key] for key in base}))
assert last_tx()["account"] in ok(req("GET", "/api/meta"))["accounts"]
with server.db_connection() as conn:  # una cuenta que se quito de la lista se conserva al corregir otra cosa
    conn.execute("UPDATE transactions SET account='Cuenta vieja' WHERE id=?", (last_tx()["id"],))
ok(edit(last_tx(), amount=6))
assert last_tx()["account"] == "Cuenta vieja" and last_tx()["amount"] == 6
rejected(edit(last_tx(), account="Otra vieja"), "Elige una de tus cuentas")
assert req("DELETE", "/api/debts/99999999999999999999999")[0] == 400
print("14) Meses, cuentas y montos no validos OK")

# 15) Un pago de tarjeta que ya esta en Movimientos no se suma dos veces
def bank_payment(date, amount, account="Efectivo"):
    with server.db_connection() as conn:
        return conn.execute(
            "INSERT INTO transactions (date, type, category, description, account, amount, created_at)"
            " VALUES (?, 'Transferencia', 'Pago tarjeta', 'PAGO TC BANCO', ?, ?, '')", (date, account, amount),
        ).lastrowid


ok(req("POST", "/api/debts", {"type": "Tarjeta de credito", "name": "Doble", "month": "2024-03", "originalAmount": 900,
                              "originalAmountUsd": 40, "creditLimit": 5000, "creditLimitUsd": 500, "dueDay": 31}))
card = debt("Doble", "2024-03")
assert card["balance_month"] == "2024-03" and debt("Doble", "2024-04")["balance_month"] == "2024-03"
assert debt("Doble", "2024-02")["balance_month"] is None
pay = lambda amount, date="2024-03-12", **more: req(
    "POST", f"/api/debts/{card['id']}/payments", {"amount": amount, "date": date, "originAccount": "Efectivo", **more})
total = lambda: ok(req("GET", "/api/dashboard?month=2024-03"))["transfers"]
imported = bank_payment("2024-03-10", 300)
status, answer = pay(300)
assert status == 409 and answer["match"]["id"] == imported and total() == 300 and debt("Doble", "2024-03")["current_balance"] == 900
ok(pay(300, linkTransaction=imported))
assert total() == 300 and debt("Doble", "2024-03")["current_balance"] == 600
payment = query("SELECT * FROM debt_payments ORDER BY id DESC LIMIT 1")[0]
assert payment["transaction_id"] == imported and payment["date"] == "2024-03-10"
ok(pay(300))  # ese movimiento ya tiene su abono: este es otro pago
assert total() == 600 and debt("Doble", "2024-03")["current_balance"] == 300
second = bank_payment("2024-03-14", 100)
ok(pay(100, linkTransaction="new"))
assert total() == 800 and debt("Doble", "2024-03")["current_balance"] == 200
assert pay(100, linkTransaction=999999)[0] == 409  # un movimiento que no corresponde vuelve a preguntar
bank_payment("2024-03-25", 50)
ok(pay(50))  # lejos de la fecha no pregunta
undo(req("DELETE", f"/api/transactions/{imported}"))
assert debt("Doble", "2024-03")["current_balance"] == 150
usd = bank_payment("2024-03-12", 320)
with server.db_connection() as conn:
    conn.execute("UPDATE transactions SET usd_amount=40 WHERE id=?", (usd,))
ok(pay(40, currency="USD", linkTransaction=usd))
paid = query("SELECT * FROM debt_payments ORDER BY id DESC LIMIT 1")[0]
assert paid["exchange_rate"] == 8 and debt("Doble", "2024-03")["balance_usd"] == 0
row = {"account": "Efectivo", "date": "2024-03-15", "amount": 40.0, "suggested_category": "Pago tarjeta"}
ok(pay(40, date="2024-03-13", linkTransaction="new"))
with server.db_connection() as conn:  # y al reves: el banco lo anota dias despues de «Pagar»
    assert server.mark_duplicates(conn, [dict(row)])[0].get("duplicate")
    assert not server.mark_duplicates(conn, [{**row, "date": "2024-03-28"}])[0].get("duplicate")
    assert not server.mark_duplicates(conn, [{**row, "suggested_category": "Otros gastos"}])[0].get("duplicate")
print("15) Pagos de tarjeta sin repetir OK")

# 16) Pagar desde una cuenta que tambien guarda un ahorro
accounts = ok(req("GET", "/api/meta"))["accounts"]
SHARED, ONLY = [name for name in accounts if not query("SELECT 1 FROM ahorros WHERE account=?", name)
                and not query("SELECT 1 FROM transactions WHERE account=?", name)][:2]
balance = lambda key: next(a for a in ok(req("GET", "/api/ahorros/state"))["ahorros"] if a["id"] == key)["current_balance"]
house = lambda amount, account: form("/api/house/payments", {"paymentDate": "2024-05-03", "amount": amount, "account": account})
empty, second = make("Vacio", "Ahorro", SHARED), make("Segundo", "Ahorro", SHARED, 900)
ok(house(500, SHARED))
assert balance(empty) == 0 and balance(second) == 400  # sale del que alcanza
rejected(house(500, SHARED), "quedaría en negativo")  # no se sabe de otro dinero en la cuenta
ok(req("POST", "/api/transactions", {"date": "2024-05-01", "type": "Ingreso", "amount": 8000, "account": SHARED, "description": "Sueldo"}))
ok(house(500, SHARED))
assert balance(second) == 400 and board("2024-05")["expenses"] == 500  # del sueldo: gasto del mes
spare = make("Sin fondos", "Ahorro", ONLY)
ok(house(60, ONLY))
assert balance(spare) == 0 and board("2024-05")["expenses"] == 560
ok(req("POST", "/api/wedding/expenses", {"description": "Salon", "amount": 900, "date": "2024-05-04", "initialPayment": 450, "originAccount": SHARED}))
assert last_tx()["ahorro_id"] is None and balance(second) == 400
wedding = query("SELECT * FROM wedding_payments ORDER BY id DESC LIMIT 1")[0]
ok(req("PUT", f"/api/wedding/payments/{wedding['id']}", {"amount": 300, "date": "2024-05-04", "originAccount": SHARED}))
assert last_tx()["ahorro_id"] is None and last_tx()["amount"] == 300 and balance(second) == 400  # corregirlo no lo pasa al ahorro
print("16) Pagos desde una cuenta con ahorros OK")
print("TODO OK")
