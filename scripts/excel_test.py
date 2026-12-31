"""Cada Excel trae las mismas cifras que su pantalla. Uso: python scripts/excel_test.py"""
import http.client
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
tmp = tempfile.mkdtemp()
os.environ.update(FINANZAS_DATA_DIR=tmp, FINANZAS_BACKUP_DIR=tmp + "/respaldos", FINANZAS_AUTO_BACKUP="0",
                  FINANZAS_USER="prueba", FINANZAS_PASSWORD="Prueba#Local26", FINANZAS_DEMO="0")
import server  # noqa: E402

server.init_db()
httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.App)
server.App.log_message = lambda *a: None
threading.Thread(target=httpd.serve_forever, daemon=True).start()
cookie = ""
MONTH = "2026-12"
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def req(method, path, body=None):
    global cookie
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=30)
    conn.request(method, path, json.dumps(body) if body is not None else None,
                 {"Cookie": cookie, "Content-Type": "application/json"})
    res = conn.getresponse()
    data = res.read()
    cookie = (res.getheader("Set-Cookie") or cookie).split(";")[0]
    conn.close()
    assert res.status < 400, (method, path, res.status, data[:200])
    return data if data[:2] == b"PK" else json.loads(data)


def book(path):
    """Hojas del archivo: {nombre: filas de (valor, moneda)}. De paso recalcula cada formula."""
    package = zipfile.ZipFile(io.BytesIO(req("GET", path)))
    formats = [int(xf.get("numFmtId")) for xf in ET.fromstring(package.read("xl/styles.xml")).find(NS + "cellXfs")]
    names = [sheet.get("name") for sheet in ET.fromstring(package.read("xl/workbook.xml")).iter(NS + "sheet")]
    sheets = {}
    for index, name in enumerate(names, 1):
        cells, formulas, rows = {}, [], []
        for row in ET.fromstring(package.read(f"xl/worksheets/sheet{index}.xml")).iter(NS + "row"):
            values = []
            for cell in row.iter(NS + "c"):
                text = cell.find(f"{NS}is/{NS}t")
                value = (text.text or "") if text is not None else float(cell.find(NS + "v").text)
                cells[cell.get("r")] = value
                values.append((value, {164: "Q", 165: "$"}.get(formats[int(cell.get("s", 0))], "")))
                if (formula := cell.find(NS + "f")) is not None:
                    formulas.append((formula.text, value))
            rows.append(values)
        for formula, value in formulas:
            first, top, last, bottom = re.fullmatch(r"(?:SUM\(|SUBTOTAL\(109,)([A-Z]+)(\d+):([A-Z]+)(\d+)\)", formula).groups()
            inside = lambda ref: (lambda c, r: (len(first), first) <= (len(c), c) <= (len(last), last) and int(top) <= int(r) <= int(bottom))(
                *re.fullmatch(r"([A-Z]+)(\d+)", ref).groups())
            total = sum(v for ref, v in cells.items() if isinstance(v, float) and inside(ref))
            same(f"{path} {formula}", value, total)
        sheets[name] = rows
    return sheets


def same(label, got, expected):
    ok = abs(got - expected) < 0.005 if isinstance(got, float) and isinstance(expected, (int, float)) else got == expected
    assert ok, f"{label}: Excel {got!r}, pantalla {expected!r}"


def match(label, row, expected):
    """expected: valores, o (valor, moneda) cuando importa la moneda."""
    assert len(row) == len(expected), (label, row, expected)
    for (value, money), want in zip(row, expected):
        if isinstance(want, tuple):
            assert money == want[1], (label, value, money, want)
            want = want[0]
        same(label, value, want)


assert req("POST", "/api/login", {"username": "prueba", "password": "Prueba#Local26"})
main, saving_account, usd = (server.role_account(role) for role in ("main", "savings", "usd"))
add = lambda **data: req("POST", "/api/transactions", {"description": "x", **data})
q = lambda value: (value, "Q")
d = lambda value: (value, "$")

# 1) Ventas de dolares, con y sin ahorro ligado
sale = lambda date, amount, dollars: add(type="Venta USD", category="Venta USD", account=usd, date=date, amount=amount, usdAmount=dollars, exchangeRate=7.65)
sale("2026-12-20", 765, 100)
req("POST", "/api/ahorros", {"type": "Ahorro", "name": "Meta", "account": saving_account, "initialBalance": 1000})
sale("2026-12-10", 1530, 200), sale("2026-11-10", 382.5, 50)
rows = book(f"/api/sales/export?month={MONTH}")["Ventas USD"]
match("ventas", rows[3], [q(2295), d(300), 2])
assert [(row[0][0], row[5], row[6]) for row in rows[6:]] == [("2026-12-10", q(1530.0), d(200.0)), ("2026-12-20", q(765.0), d(100.0))]
same("ventas de otro mes", book("/api/sales/export?month=2026-11")["Ventas USD"][3][0][0], 382.5)
print("1) Ventas de dolares: todas, y en dolares OK")

# 2) Deudas: quetzales, dolares y lo que no se anoto
debt = lambda **data: req("POST", "/api/debts", {"month": MONTH, "bank": "BAC", **data})
debt(type="Tarjeta de credito", name="Visa", originalAmount=1500.5, originalAmountUsd=80, creditLimit=9000, creditLimitUsd=1000, dueDay=15)
debt(type="Tarjeta de credito", name="Sin limite", originalAmount=250)
debt(type="Prestamo", name="Carro", originalAmount=45000, monthlyPayment=1200.5, interestRate=12, dueDay=5)
state = req("GET", f"/api/debts/state?month={MONTH}")
visa = next(item["id"] for item in state["debts"] if item["name"] == "Visa")
req("POST", f"/api/debts/{visa}/payments", {"amount": 30, "currency": "USD", "date": "2026-12-11", "originAccount": main})
state = req("GET", f"/api/debts/state?month={MONTH}")
rows = book(f"/api/debts/export?month={MONTH}")["Deudas"]
assert rows[0][1][0] == "diciembre de 2026"
match("deudas", rows[3], [q(state["totalDebt"]), q(state["totalAvailable"]), d(50), d(950)])
lines = {row[0][0]: row[3:] for row in rows[6:]}
assert len(lines) == len(state["debts"])
match("Visa", lines["Visa"], [q(1500.5), q(9000), d(50), d(1000), "-", "-", 15, "-"])
match("Sin limite", lines["Sin limite"], [q(250), "-", "-", "-", "-", "-", "-", "-"])
match("Carro", lines["Carro"], [q(45000), q(45000), "-", "-", 12, q(1200.5), 5, "-"])
assert book("/api/debts/export?month=2026-11")["Deudas"][0][1][0] == "noviembre de 2026"
print("2) Deudas con dolares y mes OK")

# 3) Secciones con y sin presupuesto, y boda
req("PUT", "/api/wedding/budget", {"budget": 20000})
req("POST", "/api/wedding/expenses", {"description": "Salon", "amount": 9000.99, "date": "2026-12-20", "initialPayment": 500.5, "paymentDate": "2026-12-12", "originAccount": main})
paths = [("/api/wedding/state", "/api/wedding/export")]
for name, budget in (("Viaje", 5000), ("Libre", 0)):
    req("POST", "/api/projects", {"name": name, "kind": "otro", "icon": "plane", "budget": budget})
for project in req("GET", "/api/projects")["projects"]:
    path = f"/api/projects/{project['id']}"
    req("POST", path + "/expenses", {"description": "Vuelo", "amount": 1500.75, "date": "2026-12-22", "initialPayment": 400.25, "paymentDate": "2026-12-13", "originAccount": main})
    paths.append((path, path + "/export"))
for screen, export in paths:
    state = req("GET", screen)
    rows = next(iter(book(export).values()))
    budget = [q(state["budget"]), q(state["available"])] if state["budget"] else ["Sin definir", "-"]
    match(screen, rows[3], [budget[0], *(q(state[key]) for key in ("spent", "paid", "pending")), budget[1]])
    match(screen, rows[-1][4:7], [q(state[key]) for key in ("spent", "paid", "pending")])
    assert len(rows) == 7 + len(state["expenses"])
print("3) Secciones y boda OK")

# 4) Movimientos, casa, ahorros, trabajos y reporte
req("PUT", "/api/monthly-control", {"month": MONTH, "amount": 7000})
add(type="Ingreso", category="Otros ingresos", account="Efectivo", date="2026-12-01", amount=8000.1)
add(type="Ingreso", category="Otros ingresos", account="Efectivo", date="2026-11-01", amount=7000)
add(type="Gasto", category="Salud", account="Efectivo", date="2026-12-03", amount=100.1)
saving = req("GET", "/api/ahorros/state")["ahorros"][0]["id"]
for amount, direction in ((300.33, "Entrada"), (120.11, "Salida")):
    req("POST", f"/api/ahorros/{saving}/movements", {"amount": amount, "direction": direction, "date": "2026-12-04"})
req("POST", "/api/ahorros", {"type": "Fondo", "name": "Luz", "account": main, "initialBalance": 200, "monthlyTarget": 500})
req("POST", "/api/house/payments", {"amount": 2500.4, "paymentDate": "2026-12-05", "account": main})
req("POST", "/api/jobs", {"name": "Empresa", "currency": "USD"})
for amount, date in ((1000.55, "2026-12-28"), (900, "2025-12-28")):
    req("POST", "/api/jobs/1/payments", {"amount": amount, "date": date, "exchangeRate": 7.6543})

dash = req("GET", f"/api/dashboard?month={MONTH}")
rows = book(f"/api/transactions/export?month={MONTH}")["Movimientos"]
match("movimientos", rows[3], [q(dash[key]) for key in ("income", "expenses", "savingsNet", "available")])
for kind, key in (("Ingreso", "income"), ("Gasto", "expenses")):
    same(kind, sum(row[5][0] for row in rows[6:] if row[1][0] == kind), dash[key])

house = req("GET", f"/api/house/state?month={MONTH}")
match("casa", book(f"/api/house/export?month={MONTH}")["Pagos casa"][3], [q(house["total"]), house["count"]])

savings = req("GET", "/api/ahorros/state")
rows = book("/api/ahorros/export")["Ahorros"]
match("ahorros", rows[3], [q(savings["totalBalance"]), savings["count"]])
for item, row in zip(savings["ahorros"], rows[6:]):
    match(item["name"], [row[0], row[5]], [item["name"], q(item["current_balance"])])
    detail = book(f"/api/ahorros/{item['id']}/export")["Movimientos"]
    same(item["name"], detail[3][5][0], item["current_balance"])
    same(item["name"], detail[-1][6][0], item["current_balance"])

jobs = req("GET", f"/api/jobs/state?month={MONTH}")
sheets = book(f"/api/jobs/export?month={MONTH}")
match("trabajos por mes", sheets["Por mes"][-1], ["Totales", *(q(value) for value in jobs["monthTotals"]), q(jobs["yearCollected"])])
same("trabajos por concepto", sheets["Por concepto"][-1][-1][0], jobs["yearCollected"])
assert len(sheets["Pagos recibidos"]) == 4 + len(jobs["payments"]) and sheets["Pagos recibidos"][3][3] == d(1000.55)

report = req("GET", f"/api/reports?month={MONTH}")
sheets = book(f"/api/reports/export?month={MONTH}&format=xlsx")
KEYS = ("income", "expenses", "savings", "balance")
for row, key in zip(sheets["Resumen"][3:7], KEYS):
    same(key, row[1][0], report["summary"][key])
for row, key in zip(sheets["Resumen"][-4:], KEYS):
    match(key, row[1:4], [q(report["comparison"][key][name]) for name in ("current", "previous", "delta")])
for name, items, keys in (("Bancos", report["byBank"], ("income", "expenses", "savings", "transfers", "net")), ("Tendencia", report["trend"], KEYS)):
    assert len(sheets[name]) == 3 + len(items)
    for row, item in zip(sheets[name][3:], items):
        match(name, row[1:1 + len(keys)], [q(item[key]) for key in keys])
assert [(row[0][0], row[1][0]) for row in sheets["Categorías"][3:]] == [(name, round(total, 2)) for name, total in report["byCategory"]]
same("resumen y pantalla principal", report["summary"]["savings"], dash["savingsNet"])
print("4) Movimientos, casa, ahorros, trabajos y reporte OK")

httpd.shutdown()
shutil.rmtree(tmp, ignore_errors=True)
print("TODO OK")
