"""Reportes por periodo, cuenta y categoría, y sus PDF y Excel. Uso: python scripts/reports_test.py"""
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
from urllib.parse import urlencode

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
    return res.status, data, res.getheader("Content-Disposition") or ""


def report(**query):
    if "start" in query:
        query["from"], query["to"] = query.pop("start"), query.pop("end")
    status, data, _ = req("GET", "/api/reports?" + urlencode(query))
    return json.loads(data) if status == 200 else (status, json.loads(data)["message"])


def export(kind, **query):
    query["from"], query["to"] = query.pop("start"), query.pop("end")
    status, data, name = req("GET", "/api/reports/export?" + urlencode({**query, "format": kind}))
    assert status == 200, data[:200]
    if kind != "xlsx":
        return data.decode("latin-1" if kind == "pdf" else "utf-8"), name
    package = zipfile.ZipFile(io.BytesIO(data))
    names = [sheet.get("name") for sheet in ET.fromstring(package.read("xl/workbook.xml")).iter(NS + "sheet")]
    book = {}
    for index, sheet in enumerate(names, 1):
        root = ET.fromstring(package.read(f"xl/worksheets/sheet{index}.xml"))
        book[sheet] = [
            [(cell.find(f"{NS}is/{NS}t").text or "") if cell.find(NS + "is") is not None else float(cell.find(NS + "v").text)
             for cell in row.iter(NS + "c")]
            for row in root.iter(NS + "row")
        ]
    return book, name


assert req("POST", "/api/login", {"username": "prueba", "password": "Prueba#Local26"})[0] == 200
accounts = json.loads(req("GET", "/api/meta")[1])["accounts"]
bank = next(name for name in accounts if name != "Efectivo" and "Tarjeta" not in name)
rows = [
    ("2026-10-31", "Gasto", "Salud", "Efectivo", 50),
    ("2026-11-10", "Ingreso", "Otros ingresos", bank, 4000),
    ("2026-11-15", "Gasto", "Supermercado", "Efectivo", 400),
    ("2026-12-01", "Ingreso", "Otros ingresos", bank, 5000),
    ("2026-12-05", "Gasto", "Supermercado", "Efectivo", 300),
    ("2026-12-20", "Gasto", "Supermercado", bank, 200.55),
    ("2026-12-31", "Gasto", "Salud", bank, 100),
    ("2027-01-01", "Gasto", "Salud", bank, 999),
]
for date, kind, category, account, amount in rows:
    body = {"date": date, "type": kind, "category": category, "account": account, "amount": amount, "description": f"{category} {date}"}
    status, data, _ = req("POST", "/api/transactions", body)
    assert status == 200, data
status, data, _ = req("POST", "/api/house/payments", {"amount": 700, "paymentDate": "2026-11-20", "account": bank})
assert status in (200, 201), data

december = {"start": "2026-12-01", "end": "2026-12-31"}
full = report(**december)
assert full["summary"]["income"] == 5000 and full["summary"]["expenses"] == 600.55 and full["summary"]["balance"] == 4399.45
assert full["comparison"]["expenses"]["previous"] == 1100, full["comparison"]  # 400 + el pago de la casa
month = report(month="2026-12")
assert {**month} == {**full}, "el mes del Dashboard y el periodo de Reportes dan lo mismo"
assert full["byCategory"] == [["Supermercado", 500.55], ["Salud", 100]]
assert [item["amount"] for item in full["expenses"]] == [300, 200.55, 100]
assert full["headline"][:5] == ["Recibiste ", 5000, " y gastaste ", 600.55, "."] and full["headline"][6] == 4399.45
print("1) un mes: cifras, categorías y frase OK")

part = report(start="2026-12-05", end="2026-12-20")
assert part["summary"]["expenses"] == 500.55 and part["summary"]["income"] == 0, "los dos días de los extremos cuentan"
assert (part["comparison"]["start"], part["comparison"]["end"]) == ("2026-11-19", "2026-12-04") and not part["singleMonth"]
three = report(start="2026-10-01", end="2026-12-31")
assert three["summary"]["expenses"] == 1750.55 and (three["comparison"]["start"], three["comparison"]["end"]) == ("2026-07-01", "2026-09-30")
assert not three["comparison"]["hasData"] and three["comparison"]["expenses"]["percent"] is None
assert three["house"] == {"hasData": True, "total": 700, "count": 1} and len(three["trend"]) == 6
assert len(report(start="2026-01-01", end="2026-12-31")["trend"]) == 12 and len(report(start="2020-01-01", end="2026-12-31")["trend"]) == 24
assert server.previous_period("2028-03-01", "2028-03-31") == ("2028-02-01", "2028-02-29")
assert server.previous_period("2026-12-15", "2026-12-15") == ("2026-12-14", "2026-12-14")
print("2) rangos y periodo anterior OK")

cash = report(**december, account="Efectivo")
assert cash["summary"]["expenses"] == 300 and cash["byBank"] == cash["byAccount"] == [] and not cash["house"]["hasData"]
food = report(**december, category="Supermercado")
assert food["metrics"] == ["expenses"] and food["summary"]["expenses"] == 500.55 and food["comparison"]["expenses"]["previous"] == 400
assert food["headline"] == ["Gastaste ", 500.55, " en Supermercado."]
both = report(**december, account=bank, category="Supermercado")
assert both["summary"]["expenses"] == 200.55 and [item["account"] for item in both["expenses"]] == [bank]
assert sorted(both["options"]["categories"]) == sorted(full["options"]["categories"]), "los filtros ofrecen siempre todo"
nothing = report(**december, category="No existe' OR 1=1 --")
assert nothing["summary"]["expenses"] == 0 and nothing["headline"] == ["No hay movimientos en este periodo con estos filtros."]
print("3) filtros por cuenta y categoría OK")

for query in ({"from": "2026-12-31", "to": "2026-12-01"}, {"from": "2026-02-30", "to": "2026-03-01"}, {"from": "2026-12-01"},
              {"to": "2026-12-01"}, {"from": "0001-01-01", "to": "2026-12-01"}, {"month": "2026-13"}):
    answer = report(**query)
    assert answer[0] == 400 and "fecha" in answer[1].lower() + "fecha" * ("month" in query), answer
print("4) fechas no válidas OK")

for query in (december, {"start": "2026-10-01", "end": "2026-12-31"}, {**december, "account": bank}, {**december, "category": "Supermercado"}):
    data = report(**query)
    book, name = export("xlsx", **query)
    pdf, _ = export("pdf", **query)
    csv, _ = export("csv", **query)
    labels = [server.REPORT_METRICS[key] for key in data["metrics"]]
    assert [row[:2] for row in book["Resumen"][3:3 + len(labels)]] == [[label, data["summary"][key]] for label, key in zip(labels, data["metrics"])]
    assert book["Resumen"][0][1] == data["periodText"] and [server.report_sentence(data)] in book["Resumen"]
    assert [row[:2] for row in book["Categorías"][3:]] == data["byCategory"]
    assert [row[4] for row in book["Gastos"][3:]] == [item["amount"] for item in data["expenses"]]
    assert ("Bancos" in book) == ("Cuentas" in book) == (not data["account"])
    assert ("Pago de la casa" in book) == (not data["filtered"])
    assert ("Compromisos fijos del mes" in book) == (data["singleMonth"] and not data["filtered"])
    assert data["periodText"] in pdf and server.report_money(data["summary"]["expenses"]) in pdf and data["periodText"] in csv
    for label in server.REPORT_METRICS.values():
        assert (f"({label}) Tj" in pdf), label
    for item in data["expenses"]:
        assert server.report_money(item["amount"]) in pdf
    period = "2026-12" if data["singleMonth"] else "2026-10-01_2026-12-31"
    assert f'reporte-financiero-{period}{"-filtrado" if data["filtered"] else ""}.xlsx' in name, name
print("5) PDF y Excel iguales a la pantalla OK")

empty = export("pdf", start="2001-01-01", end="2001-01-31")[0]
assert empty.startswith("%PDF") and "No hay movimientos en este periodo." in empty
export("xlsx", start="2001-01-01", end="2001-01-31")
real = [{**item, "description": "Compra (larga) " * 20} for item in full["expenses"]] * 60
large = server.build_report_pdf({**full, "expenses": real}).decode("latin-1")
assert "80 gastos m" in large and large.count("/Type /Page ") > 3
assert re.search(r"startxref\n(\d+)", large) and large[int(re.search(r"startxref\n(\d+)", large)[1]):].startswith("xref")
heights = [int(y) for y in re.findall(r"Tf \d+ (-?\d+) Td", large)]
assert not [y for y in heights if 722 < y < 751 or y < 30], "ninguna fila queda debajo del encabezado ni fuera de la hoja"
assert large.count("(Descripci\xf3n) Tj") >= 3, "los títulos de la tabla se repiten en cada página"
print("6) sin datos y con muchos gastos OK")

httpd.shutdown()
shutil.rmtree(tmp, ignore_errors=True)
print("TODO OK")
