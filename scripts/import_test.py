"""Pruebas del importador de estados de cuenta, con datos inventados: python scripts/import_test.py

Los PDF, Excel y CSV se arman aqui mismo. No agregues estados reales al repositorio.
"""
import http.client
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ.update(
    FINANZAS_DATA_DIR=str(tmp / "data"), FINANZAS_BACKUP_DIR=str(tmp / "bk"), FINANZAS_USER="erick",
    FINANZAS_PASSWORD="Duenio12345", FINANZAS_SESSION_SECRET="x" * 64, FINANZAS_DEMO="", FINANZAS_AUTO_BACKUP="0",
)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402

BAC = "BAC - Cuenta ahorro USD"
server.init_db()
server.init_all_accounts()
httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.App)
server.App.log_message = lambda *a: None
threading.Thread(target=httpd.serve_forever, daemon=True).start()
cookie = ""
passed = 0


def check(name: str, got, expected) -> None:
    global passed
    assert got == expected, f"{name}\n  esperado: {expected}\n  obtenido: {got}"
    passed += 1
    print(f"{passed}) {name} OK")


def request(method: str, path: str, body=None, raw=None, content_type="application/json"):
    global cookie
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=30)
    headers = {"Cookie": cookie} if cookie else {}
    data = raw
    if body is not None:
        data = json.dumps(body).encode()
    if data is not None:
        headers["Content-Type"] = content_type
    conn.request(method, path, body=data, headers=headers)
    response = conn.getresponse()
    payload = response.read()
    if set_cookie := response.getheader("Set-Cookie"):
        cookie = set_cookie.split(";")[0]
    conn.close()
    return response.status, json.loads(payload)


def upload(name: str, data: bytes, **fields):
    boundary = "----prueba"
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
             for key, value in fields.items()]
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n".encode() + data + f"\r\n--{boundary}--\r\n".encode()
    )
    return request("POST", "/api/import", raw=b"".join(parts), content_type=f"multipart/form-data; boundary={boundary}")


def make_pdf(lines: list[str]) -> bytes:
    """PDF de una pagina con una linea de texto por renglon."""
    escaped = [line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for line in lines]
    body = "BT /F1 9 Tf 40 800 Td " + " ".join(f"({line}) Tj 0 -14 Td" for line in escaped) + " ET"
    stream = body.encode("cp1252")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % number + obj + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        out.write(b"%010d 00000 n \n" % offset)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objects) + 1, xref))
    return out.getvalue()


def read_pdf_text(text: str, account="Efectivo", product="Efectivo") -> list[tuple]:
    """El lector generico sobre un texto ya extraido."""
    original = server.extract_pdf_text
    server.extract_pdf_text = lambda path: text
    try:
        rows = server.parse_generic_pdf("x", "x.pdf", "Banco", product, account, 7.8)
    finally:
        server.extract_pdf_text = original
    return [(row["date"], row["suggested_type"], row["amount"]) for row in rows]


def pending() -> list[dict]:
    return request("GET", "/api/imports?debtId=none")[1]


def clear() -> None:
    request("DELETE", "/api/imports?debtId=none")


# --- Lectura de PDF ---
check(
    "PDF con debito, credito y saldo; el saldo inicial no es un movimiento",
    read_pdf_text(
        "Fecha Descripcion Debito Credito Saldo\n01/12/2026 SALDO INICIAL 1,000.00\n"
        "02/12/2026 RETIRO CAJERO 200.00 0.00 800.00\n03/12/2026 DEPOSITO EN VENTANILLA 0.00 500.00 1,300.00\n"
        "03/12/2026 SALDO AL CORTE 1,300.00"
    ),
    [("2026-12-02", "Gasto", 200.0), ("2026-12-03", "Ingreso", 500.0)],
)
check(
    "Tarjeta con dos fechas: compras son gasto y el pago es transferencia",
    read_pdf_text(
        "02/12/2026 04/12/2026 SUPER LA TORRE 350.00\n10/12/2026 10/12/2026 PAGO RECIBIDO GRACIAS 1,000.00",
        "BAC - Tarjeta credito", "Tarjeta de credito",
    ),
    [("2026-12-02", "Gasto", 350.0), ("2026-12-10", "Transferencia", 1000.0)],
)
check(
    "Fechas cortas y con el mes en letras",
    read_pdf_text("02/12/26 COMPRA FARMACIA 45.00 955.00\n15-DIC-2026 PLANILLA 3,000.00"),
    [("2026-12-02", "Gasto", 45.0), ("2026-12-15", "Ingreso", 3000.0)],
)
check(
    "Montos sin decimales con columnas de debito y credito",
    read_pdf_text("F. Movimiento Transaccion Debitos Creditos\n10/12/2026 DEBITO POR SERVICIO 728 0\n"
                  "11/12/2026 CREDITO DE NOMINA 0 5,000"),
    [("2026-12-10", "Gasto", 728.0), ("2026-12-11", "Ingreso", 5000.0)],
)

check(
    "Tarjeta con columnas en quetzales y en dolares: no se pierde lo cobrado en dolares",
    read_pdf_text(
        "Fecha Descripcion Quetzales Dolares\n02/12/2026 SUPER 350.00 0.00\n03/12/2026 SERVICIO EN LINEA 0.00 10.00\n"
        "10/12/2026 PAGO GRACIAS 500.00- 0.00",
        "BAC - Tarjeta credito", "Tarjeta de credito",
    ),
    [("2026-12-02", "Gasto", 350.0), ("2026-12-03", "Gasto", 78.0), ("2026-12-10", "Transferencia", 500.0)],
)
check(
    "Fechas con el anio primero",
    read_pdf_text("2026/12/02 COMPRA 75.00 925.00"),
    [("2026-12-02", "Gasto", 75.0)],
)

# --- Recorrido completo por la aplicacion ---
status, _ = request("POST", "/api/login", {"username": "erick", "password": "Duenio12345"})
check("Entrar", status, 200)

statement = make_pdf([
    "Cuenta: Moneda: Fecha de generacion:", "PERSONA DE PRUEBA", "000000000", "USD", "28/12/2026  17:27:13",
    "86.88 2.00 84.88", "Fecha Referencia Codigo Descripcion Debito Creditos Balance",
    "01/12/2026 100000001 TF TEF A : 111111111 1,100.00 0.00 59.71",
    "15/12/2026 2000002 PA PLANILLA DE PRUEBA 0.00 1,232.00 1,291.71",
    "16/12/2026 100000003 TF TEF A : 111111111 1,200.00 0.00 91.71",
    "21/12/2026 99999 TF ABC123 4.83 0.00 86.88",
])
status, result = upload("Transacciones del mes.PDF", statement, account=BAC, exchangeRate="7.66")
check("PDF en dolares: cuatro movimientos, sin filas del encabezado", result.get("count"), 4)
rows = pending()
check(
    "Debitos como gasto, planilla como sueldo y dolares convertidos",
    [(r["suggested_type"], r["suggested_category"], r["usd_amount"], r["amount"]) for r in rows[:2]],
    [("Gasto", "Otros gastos", 1100.0, 8426.0), ("Ingreso", "Sueldo BAC USD", 1232.0, 9437.12)],
)
check(
    "Referencia, codigo y saldo como vienen en el estado",
    (rows[0]["document"], rows[0]["code"], rows[0]["balance"], rows[-1]["balance"]),
    ("100000001", "TF", 59.71, 86.88),
)
check(
    "Subir otra vez con otro tipo de cambio no duplica",
    upload("Transacciones del mes.PDF", statement, account=BAC, exchangeRate="7.90")[1].get("count"), 0,
)

# Correcciones que se recuerdan
status, result = request("POST", "/api/imports/update", {
    "id": rows[0]["id"], "suggested_type": "Transferencia", "suggested_category": "Transferencia entre cuentas",
})
check("Una correccion se aplica a las filas iguales", (result["also"], pending()[2]["suggested_type"]), (1, "Transferencia"))
clear()
upload("Transacciones del mes.PDF", statement, account=BAC, exchangeRate="7.66")
check(
    "La correccion llega ya puesta en la siguiente carga",
    [(r["suggested_type"], r["remembered"]) for r in pending()][::2],
    [("Transferencia", True), ("Transferencia", True)],
)

# Duplicados de lo anotado a mano y venta de dolares
request("POST", "/api/transactions", {
    "date": "2026-12-15", "type": "Ingreso", "category": "Sueldo BAC USD", "account": BAC, "amount": 9486.4,
    "usdAmount": 1232, "description": "Sueldo anotado a mano",
})
check(
    "Marca como posible duplicado solo lo ya registrado",
    [bool(r.get("duplicate")) for r in pending()], [False, True, False, False],
)
request("POST", "/api/ahorros", {"type": "Ahorro", "name": "Prueba", "account": server.SAVINGS_ACCOUNT, "startDate": "2026-01-01"})
status, _ = request("POST", "/api/imports/update", {
    "id": pending()[0]["id"], "suggested_type": "Venta USD", "suggested_category": "Venta USD", "exchange_rate": 7.7,
})
for row in pending():
    if row.get("duplicate"):
        request("DELETE", f"/api/imports/{row['id']}")
request("POST", "/api/imports/commit", {"debtId": "none"})
with server.db_connection() as conn:
    sale = conn.execute("SELECT * FROM transactions WHERE type='Venta USD'").fetchone()
check(
    "La venta importada usa su tipo de cambio y queda ligada al ahorro",
    (status, sale["amount"], sale["usd_amount"], sale["ahorro_id"] is not None),
    (200, 8470.0, 1100.0, True),
)
request("PUT", f"/api/transactions/{sale['id']}", {
    "date": sale["date"], "type": "Gasto", "category": "Otros gastos", "account": BAC, "amount": 8470,
    "description": "Editado",
})
check("Editar no borra los dolares", request("GET", f"/api/transactions/{sale['id']}")[1]["usd_amount"], 1100.0)


# --- Excel y CSV ---
def make_xlsx(table: list[list]) -> bytes:
    cells = "".join(
        f'<row r="{n}">' + "".join(
            f'<c r="{chr(65 + i)}{n}"><v>{value}</v></c>' if isinstance(value, (int, float))
            else f'<c r="{chr(65 + i)}{n}" t="inlineStr"><is><t>{value}</t></is></c>'
            for i, value in enumerate(row) if value != ""
        ) + "</row>"
        for n, row in enumerate(table, 1)
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as book:
        book.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{cells}</sheetData></worksheet>',
        )
    return out.getvalue()


def read_table(data: bytes) -> list[tuple]:
    table = server.read_statement_table(data, "x")
    header = server.find_header_row(table)
    guess = server.guess_columns(table[header])
    mapping = server.clean_mapping(guess, len(table[header]))
    rows = server.table_rows(table, header, mapping, "x", "Banco", "Cuenta de ahorro", "Efectivo", 7.8)
    return [(row["date"], row["suggested_type"], row["amount"]) for row in rows]


check(
    "Excel .xlsx con fechas de Excel y titulos antes de la tabla",
    read_table(make_xlsx([["Estado de cuenta"], [], ["Fecha", "Descripción", "Débito", "Créditos", "Balance"],
                          [46357, "COMPRA", 10, 0, 90], [46371, "PLANILLA", 0, 100, 190]])),
    [("2026-12-01", "Gasto", 10.0), ("2026-12-15", "Ingreso", 100.0)],
)
check(
    "Excel en HTML (.xls) con un solo monto",
    read_table(b"<table><tr><td>Fecha</td><td>Concepto</td><td>Monto (Q)</td></tr>"
               b"<tr><td>02/12/2026</td><td>Compra</td><td>-45.00</td></tr></table>"),
    [("2026-12-02", "Gasto", 45.0)],
)
check(
    "CSV de Windows con punto y coma y coma decimal",
    read_table("F. Movimiento;Transacción;Débitos;Créditos\n10/12/2026;Débito por cargo;25,50;0\n".encode("cp1252")),
    [("2026-12-10", "Gasto", 25.5)],
)
check(
    "Encabezados 'Valor Debito' y 'Monto Credito' son columnas distintas",
    read_table("Fecha Operación,Descripción,Valor Débito,Monto Crédito,Saldo Contable\n"
               "10/12/2026,COMPRA,25.00,0,75.00\n11/12/2026,DEPOSITO,0,100.00,175.00\n".encode("utf-8")),
    [("2026-12-10", "Gasto", 25.0), ("2026-12-11", "Ingreso", 100.0)],
)
check(
    "Columna aparte de dolares en una tabla",
    read_table("Fecha,Concepto,Monto Quetzales,Monto Dólares\n10/12/2026,COMPRA,-50.00,0\n"
               "11/12/2026,SERVICIO,0,-10.00\n".encode("utf-8")),
    [("2026-12-10", "Gasto", 50.0), ("2026-12-11", "Gasto", 78.0)],
)
csv_file = b"Fecha,Comercio,Monto\n20/12/2026,TIENDA,-12.00\n"
first = upload("banco.csv", csv_file, account="Efectivo")[1]
check("Un CSV nuevo pide marcar las columnas", first.get("needsMapping"), True)
upload("banco.csv", csv_file, account="Efectivo", mapping=json.dumps(first["guess"]))
clear()
check("Las columnas marcadas se recuerdan", upload("banco.csv", csv_file, account="Efectivo")[1].get("count"), 1)

# --- Cuenta, fechas y pagos de tarjeta ---
def load(data, name="nuevo.csv", debt=None, **mapping):
    """Sube una tabla con las columnas que se detectan solas (o las indicadas) y devuelve (respuesta, filas)."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    table = server.read_statement_table(raw, name)
    chosen = {**server.guess_columns(table[server.find_header_row(table)]), **mapping}
    scope = {"debtId": debt} if debt else {}
    request("DELETE", f"/api/imports?debtId={debt or 'none'}")
    status, answer = upload(name, raw, account="Efectivo", mapping=json.dumps(chosen), **scope)
    assert status == 200, answer
    return answer, request("GET", f"/api/imports?debtId={debt or 'none'}")[1]


answer, found = load("Fecha,Cuenta,Banco,Descripcion,Monto,Categoria\n05/12/2026,0012345678,BANCO X,Compra,-10.00,Inventada\n"
                     f"06/12/2026,{BAC},BAC,Compra,-11.00,Salud\n")
check(
    "La cuenta elegida manda; la del archivo solo vale si es una de las tuyas",
    [(r["account"], r["bank"], r["suggested_category"]) for r in found],
    [("Efectivo", "Efectivo", "Otros gastos"), (BAC, "BAC", "Salud")],
)
check("Un archivo sin problemas no avisa nada", answer["notices"], [])
answer, found = load("Fecha,Concepto,Monto\n11/05/2026,A,-1.00\n11/25/2026,B,-2.00\n")
check("Fechas mes/dia de un archivo en ingles", [r["date"] for r in found], ["2026-11-05", "2026-11-25"])
check("Y se avisa como se leyeron", "mes/día/año" in answer["notices"][0], True)
answer, found = load("Fecha,Concepto,Monto\n05/11/2026,A,-1.00\n25/11/2026,B,-2.00\n")
check("Fechas dia/mes como siempre, sin aviso", ([r["date"] for r in found], answer["notices"]), (["2026-11-05", "2026-11-25"], []))
year = server.datetime.now().year
check("Si todas sirven de las dos formas, no se dejan en el futuro",
      (server.dates_month_first([f"01/12/{year + 1}"]), server.dates_month_first([f"01/12/{year - 1}"]),
       server.dates_month_first([f"12/01/{year - 1}"])), (False, False, False))
real_datetime = server.datetime


class FixedDate(real_datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 3, 10)


server.datetime = FixedDate
check("Ambiguas: 03/05 y 03/09 vistas en marzo son de marzo",
      (server.dates_month_first(["03/05/2026", "03/09/2026"]), server.dates_month_first(["05/03/2026", "09/03/2026"])), (True, False))
server.datetime = real_datetime
check("PDF con fechas mes/dia", read_pdf_text("11/05/2026 COMPRA 75.00 925.00\n11/25/2026 COMPRA 25.00 900.00"),
      [("2026-11-05", "Gasto", 75.0), ("2026-11-25", "Gasto", 25.0)])

request("POST", "/api/debts", {"type": "Tarjeta de credito", "name": "Prueba", "bank": "BAC", "month": "2026-12"})
with server.db_connection() as conn:
    card_id = conn.execute("SELECT id FROM debts").fetchone()["id"]
header = "Fecha,Cuenta,Comercio,Monto\n"
kinds = lambda found: [r["suggested_type"] for r in found]
_, found = load(header + "01/12/2026,45551234,SUPER,100.00\n02/12/2026,45551234,PAGO RECIBIDO,1000.00\n"
                "03/12/2026,45551234,PAGO LUZ EEGSA,50.00\n04/12/2026,45551234,SU PAGO GRACIAS,20.00\n", debt=card_id, positive="expense")
check("Tarjeta sin signos: el pago recibido no es un gasto", kinds(found), ["Gasto", "Transferencia", "Gasto", "Transferencia"])
check("En una tarjeta tampoco manda la columna Cuenta", {r["account"] for r in found}, {"Efectivo"})
_, found = load(header + "01/12/2026,1,SUPER,100.00\n02/12/2026,1,PAGO RECIBIDO,-1000.00\n", debt=card_id, positive="expense")
check("Tarjeta con signos: se respetan", kinds(found), ["Gasto", "Transferencia"])
_, found = load("Fecha,Concepto,Monto\n01/12/2026,COMPRA,500.00 DB\n02/12/2026,DEPOSITO,300.00 CR\n")
check("Montos marcados DB y CR", kinds(found), ["Gasto", "Ingreso"])

# --- Nada se omite sin avisar ---
answer, found = load("Fecha,Concepto,Monto\n05/12,A,-1.00\n31/02/2026,B,-2.00\n05/12/2026,,-3.00\n06/12/2026,C,-4.00\n,TOTALES,-10.00\nTotal,,-10.00\n")
check("Avisa las filas sin fecha legible y no pierde las que no traen descripcion",
      (answer["notices"], [r["description"] for r in found]),
      (["No se cargaron 2 filas porque no se pudo leer su fecha (por ejemplo «05/12»)."], ["Sin descripción", "C"]))
big = "Fecha,Concepto,Monto\n" + "05/12/2026,A,-1.00\n" * 5000


def refused(name, data) -> str:
    status, answer = upload(name, data, account="Efectivo")
    assert status == 422, (status, answer)
    return answer["message"]


check("Un archivo con demasiadas filas no se corta: se explica", "más de 5,000 filas" in refused("g.csv", big.encode()), True)
rows_xlsx = [["Fecha", "Concepto", "Monto"]] + [["05/12/2026", "A", -1]] * 5000
check("Tambien en Excel", "más de 5,000 filas" in refused("g.xlsx", make_xlsx(rows_xlsx)), True)
check("CSV de Mac antiguo", read_table(b"Fecha,Concepto,Monto\r05/12/2026,A,-1.00\r"), [("2026-12-05", "Gasto", 1.0)])
check("CSV en UTF-16", read_table("Fecha\tConcepto\tMonto\n05/12/2026\tCafé\t-1.00\n".encode("utf-16")), [("2026-12-05", "Gasto", 1.0)])
check("Un campo enorme se explica", "dañado" in refused("x.csv", b'Fecha,Concepto,Monto\n05/12/2026,"' + b"a" * 140000 + b'",1\n'), True)
check("Un programa no es un estado de cuenta", "no es un estado" in refused("x.exe", b"MZ\x00\x01\x00"), True)
check("Solo encabezados", refused("x.csv", b"Fecha,Concepto,Monto\n"), "El archivo no tiene movimientos. Revisa el período que elegiste al descargarlo.")
check("Excel roto", "dañado" in refused("x.xlsx", b"PK\x03\x04roto"), True)
check("Montos imposibles", [server.statement_amount(text) for text in ("nan", "inf", "1e999", "-5")], [None, None, None, -5.0])

# --- Conteo real y datos no validos ---
once = "Fecha,Concepto,Monto\n08/12/2026,CAFE,-15.00\n08/12/2026,CAFE,-15.00\n"
load(once, "a.csv")
commit = lambda: {k: v for k, v in request("POST", "/api/imports/commit", {"debtId": "none"})[1].items() if k in ("count", "repeated")}
check("Dos compras iguales del mismo estado cuentan las dos", commit(), {"count": 2, "repeated": 0})
load(once + "09/12/2026,PAN,-5.00\n", "b.csv")
check("Al registrar dice cuantos entraron y cuantos ya estaban", commit(), {"count": 1, "repeated": 2})
_, found = load("Fecha,Concepto,Monto\n10/12/2026,X,-1.00\n", "c.csv")
for body in ({}, {"id": "x"}, {"id": found[0]["id"], "suggested_type": "Loteria"}, {"id": found[0]["id"], "account": "No existe"}):
    assert request("POST", "/api/imports/update", body)[0] == 400, body
check("Datos no validos se rechazan sin cortar la conexion", request("GET", "/api/imports?debtId=abc")[0], 400)

# 49) Las columnas se recuerdan aparte para cada cuenta o tarjeta: el signo puede ser el contrario
def signed_file(name, body, **scope):
    clear()
    data = ("Fecha,Texto largo,Importe final\n" + body).encode()
    status, answer = upload(name, data, account="Efectivo", **scope)
    asked = bool(answer.get("needsMapping"))
    if asked:
        columns = {**answer["guess"], "date": 0, "description": 1, "amount": 2}
        status, answer = upload(name, data, account="Efectivo", mapping=json.dumps(columns), **scope)
    assert status == 200, answer
    table = request("GET", f"/api/imports?debtId={scope.get('debtId', 'none')}")[1]
    kinds = [row["suggested_type"] for row in table]
    request("DELETE", f"/api/imports?debtId={scope.get('debtId', 'none')}")
    return asked, kinds


request("POST", "/api/debts", {"type": "Tarjeta de credito", "name": "Signos", "month": "2026-12", "originalAmount": 100})
with server.db_connection() as conn:
    card_id = str(conn.execute("SELECT MAX(id) FROM debts").fetchone()[0])
BANK, CARD = "01/12/2026,LUZ,-5\n02/12/2026,SUELDO,8000\n", "10/12/2026,PAGO RECIBIDO,-1000\n11/12/2026,PAIZ,50\n"
check("cuenta primero", signed_file("b1.csv", BANK, debtId="none"), (True, ["Gasto", "Ingreso"]))
check("tarjeta despues", signed_file("t1.csv", CARD, debtId=card_id), (True, ["Transferencia", "Gasto"]))
check("cuenta otra vez", signed_file("b2.csv", BANK, debtId="none"), (False, ["Gasto", "Ingreso"]))
check("tarjeta otra vez", signed_file("t2.csv", CARD, debtId=card_id), (False, ["Transferencia", "Gasto"]))
split = {"date": 0, "description": 1, "debit": 2, "credit": 3, "positive": "income"}
check("sin signos sirve para otra cuenta", server.recall_mapping({"a|b": split}, "a|b", "a|b\nOtra", 4), (split, None))
check("tarjeta que no existe", upload("x.csv", b"Fecha,Concepto,Monto\n01/12/2026,A,-5\n", account="Efectivo", debtId="99999")[0], 400)
# --- Categorias, fechas y montos que se leian mal ---
suggested = lambda text: server.suggest_category(text, -10)
for category, texts in {
    "Otros gastos": ("SUPERINTENDENCIA SAT", "HOTEL MANAGUA", "HOTEL LA TORRE", "RETIRO ATM WALMART", "PELUQUERIA", "TORRE UNO", "CLAROSCURO", "SUPERVIVENCIA"),
    "Comida fuera": ("UBER EATS", "UBER *EATS 123", "Pizza Hut", "STARBUCKS CAFE", "CAFÉ BARISTA", "RESTAURANTE LA TORRE"),
    "Entretenimiento": ("NETFLIX.COM", "SPOTIFY AB", "UNIVERSAL STUDIOS", "CINE"),
    "Supermercado": ("PRICESMART", "LA TORRE Z10", "SUPER24", "SUPERMERCADO X", "COMPRA WALMART", "MAXI DESPENSA", "PAIZ"),
    "Transporte": ("UBER TRIP", "UBER", "UNO GAS", "COMPRA UNO ZONA 10", "GASOLINERA PUMA", "SHELL"),
    "Servicios": ("CLARO GT", "CLARO502", "TIGO", "AGUA PURA", "TROPIGAS"),
    "Salud": ("FARMACIA MEYKOS", "GASTOS MEDICOS"),
    "Educacion": ("UNIVERSIDAD X", "COLEGIO Y"),
}.items():
    check(category, {text: suggested(text) for text in texts}, {text: category for text in texts})

clear()
request("POST", "/api/catalog", {"action": "rename", "kind": "expense", "name": "Transporte", "newName": "Carro"})
request("POST", "/api/catalog", {"action": "rename", "kind": "expense", "name": "Carro", "newName": "Auto"})
_, found = load("Fecha,Concepto,Monto\n11/12/2026,UBER TRIP,-5\n11/12/2026,TIENDA RARA,-6\n", "r1.csv")
by_text = lambda rows: {row["description"]: row["suggested_category"] for row in rows}
check("Una categoria renombrada se sugiere con su nombre", by_text(found)["UBER TRIP"], "Auto")
rare = next(row for row in found if row["description"] == "TIENDA RARA")
request("POST", "/api/imports/update", {"id": rare["id"], "suggested_category": "Auto"})
request("POST", "/api/catalog", {"action": "rename", "kind": "expense", "name": "Auto", "newName": "Vehiculo"})
clear()
_, found = load("Fecha,Concepto,Monto\n12/12/2026,TIENDA RARA,-7\n", "r2.csv")
check("Y la correccion guardada tambien la sigue", by_text(found), {"TIENDA RARA": "Vehiculo"})
request("POST", "/api/catalog", {"action": "rename", "kind": "expense", "name": "Vehiculo", "newName": "Transporte"})
request("POST", "/api/catalog", {"action": "remove", "kind": "expense", "name": "Salud"})
clear()
_, found = load("Fecha,Concepto,Monto\n12/12/2026,FARMACIA,-7\n12/12/2026,SHELL,-8\n", "r3.csv")
check("Una quitada de la lista va a la general", by_text(found), {"FARMACIA": "Otros gastos", "SHELL": "Transporte"})
request("POST", "/api/catalog", {"action": "add", "kind": "expense", "name": "Salud"})

check("Fechas escritas de otras formas",
      [server.parse_statement_date(text) for text in ("05 de diciembre de 2026", "5 de dic. del 2026", "Dic 5, 2026", "05.12.2026", "20261205", "5-dic-26")],
      ["2026-12-05"] * 6)
check("Y lo que no es fecha", [server.parse_statement_date(text) for text in ("5 de nada de 2026", "20261305", "1.234.567", "05.12")], [""] * 4)


def table(body, header="Fecha,Concepto,Monto", name="x.csv", mapping=None):
    lines = [line.split(";") for line in [header.replace(",", ";"), *body]]
    report = {}
    rows = server.table_rows(lines, 0, mapping or {"date": 0, "description": 1, "amount": 2, "positive": "income"},
                             name, "Banco", "Cuenta de ahorro", "Efectivo", 7.8, report=report)
    return [-row["amount"] if row["suggested_type"] == "Gasto" else row["amount"] for row in rows], server.import_notices(report)


year = server.datetime.now().year
amounts, notices = table(["05/12/1926;A;-1", f"05/12/{year + 9};B;-2", f"31/12/{year + 1};C;-3", "05/11/2020;D;-4"])
check("Años imposibles no se cargan y una fecha futura se avisa", (amounts, len(notices), "05/12/1926" in notices[0], "futura" in notices[1]),
      ([-3.0, -4.0], 2, True, True))
check("Punto de miles", table(["05/11/2020;A;1.234", "05/11/2020;B;-500", "05/11/2020;C;-2.500"])[0], [1234.0, -500.0, -2500.0])
check("Punto de miles con coma decimal", table(["05/11/2020;A;1.234", "05/11/2020;B;-12,50"])[0], [1234.0, -12.5])
check("Punto decimal si otro monto lo muestra", table(["05/11/2020;A;1.234", "05/11/2020;B;-12.50"]), ([1.23, -12.5], []))
check("En un Excel el punto es decimal", table(["05/11/2020;A;1.234"], name="x.xlsx"), ([1.23], []))
check("Se avisa como se leyo el punto", len(table(["05/11/2020;A;1.234"])[1]), 1)
check("Millones con punto, apostrofos y signo menos largo", [server.statement_amount(text) for text in ("1.234.567", "1'234.50", "−30.00", "–5", "1.234,50")],
      [1234567.0, 1234.5, -30.0, -5.0, 1234.5])
amounts, notices = table(["05/11/2020;A;abc", "05/11/2020;B;0.00", "05/11/2020;C;-", "05/11/2020;D;-4"])
check("Un monto que no se entiende se avisa; vacio o cero no", (amounts, notices), ([-4.0], ["No se cargó 1 fila porque no se pudo leer su monto."]))
both = {"date": 0, "description": 1, "debit": 2, "credit": 3, "positive": "income"}
amounts, notices = table(["05/11/2020;C;10;30", "05/11/2020;D;0.00;5", "05/11/2020;E;7;"], "Fecha,Concepto,Debito,Credito", mapping=both)
check("Debito y credito en la misma fila son dos movimientos", (amounts, len(notices)), ([30.0, -10.0, 5.0, -7.0], 1))

# --- Estados completos: nada se pierde ni se lee como de otro banco ---
GYT_HEAD = ["Nombre cuenta: PERSONA DE PRUEBA", " 31-12-2026  |", " 03:34:07", "Cuenta: MONETARIO QTZ. 00-0000-0"]
GYT_BODY = [
    "Saldo inicial 1,000.00 Saldo final 1,234.00", "No. de créditos 2 No. de débitos 3",
    "Valor créditos 900.00 Valor débitos 666.00", "Fecha Doc Descripción Lugar Crédito/Débito Saldo",
    "01/12/2026 501 CREDITO ACH Compensacion Guate ACH Q500.00 Q1,500.00",
    "02/12/2026 502 TIENDA CON NOMBRE", "LARGO Departamento 5B -Q100.00 Q1,400.00",
    "03/12/2026 503 N.D. DEPTO. CARTERA Cartera zona 4 -Q300.00 Q1,100.00",
    "SUPERMERCADOS DE PRUEBA\\9 04/12/2026 504 Departamento 5B -Q266.00 Q834.00", "1 2",
    *GYT_HEAD, "Fecha Doc Descripción Lugar Crédito/Débito Saldo", "CALLE",
    "05/12/2026 505 PAGO PLANILLA Bca. Empresa Q400.00 Q1,234.00",
]
BANRURAL_LINES = [
    "Movimientos de la Cuenta", "Del 01/12/2026 al 31/12/2026", "CUENTA: XXXX0000-Ahorro-PERSONA DE PRUEBA-GTQ",
    "Fecha Oficina Descripción Referencia Secuencial Cheque Propio/", "Local/Efectivo Débito (-) Crédito (+) Saldo Contable Saldo Disponible",
    "01/12/2026 9755", "N.CREDITO S/L", "TRANSFERENCIA 11 12 EFECTIVO Q 0.00 Q 50.00 Q 5,050.00 Q 5,050.00",
    "03/12/2026 914 COMPRAS TIENDA 13 14 Q 20.00 Q 0.00 Q 5,030.00 Q 5,030.00",
    "04/12/2026 914 COMPRAS OTRA 15 16 Q 30.00 Q 0.00 Q 5,000.00 Q 5,000.00",
]
BI_LINES = [
    "Consulta personalizada - Estado de Cuenta", "BANCO INDUSTRIAL, S.A 7a. Avenida", "****SALDO ANTERIOR****", "0.00",
    "16/09/2026", "1001", "DEPOSITO", "100.00", "100.00", "17/09/2026", "1002", "COMPRA", "40.00", "60.00",
]
MONETARY, RURAL, BI_ACCOUNT = "GYT - Cuenta ahorro sueldo", "Banrural - Cuenta ahorro", "Banco Industrial - Cuenta ahorro"
signed = lambda: [-r["amount"] if r["suggested_type"] == "Gasto" else r["amount"] for r in pending()]


def statement_upload(name, data, account, **fields):
    clear()
    status, answer = upload(name, data, account=account, **fields)
    return answer, signed()


answer, amounts = statement_upload("g1.pdf", make_pdf(GYT_HEAD + GYT_BODY), MONETARY)
check("GYT: comercio partido entre dos paginas, sin perder movimientos", (amounts, answer["notices"]), ([500.0, -100.0, -300.0, -266.0, 400.0], []))
check("Y su nombre queda completo", pending()[3]["description"], "SUPERMERCADOS DE PRUEBA\\9 Departamento 5B CALLE")
answer, _ = statement_upload("g2.pdf", make_pdf(GYT_HEAD + [line for line in GYT_BODY if " 503 " not in line]), MONETARY)
check("GYT: se avisa si faltan movimientos segun el estado", ["5 movimientos y se leyeron 4" in text for text in answer["notices"]], [True])
answer, _ = statement_upload("g3.pdf", make_pdf(GYT_HEAD + [line.replace("Valor créditos 900.00", "Valor créditos 950.00") for line in GYT_BODY]), MONETARY)
check("GYT: o si no coinciden los totales", ["totales no coinciden" in text for text in answer["notices"]], [True])

answer, amounts = statement_upload("r1.pdf", make_pdf(BANRURAL_LINES), RURAL)
check("Banrural: saldos que cuadran no avisan", (amounts, answer["notices"]), ([50.0, -20.0, -30.0], []))
answer, _ = statement_upload("r2.pdf", make_pdf([line for line in BANRURAL_LINES if "TIENDA" not in line]), RURAL)
check("Banrural: un saldo que no cuadra avisa cerca de que fecha", ["04/12/2026" in text for text in answer["notices"]], [True])
answer, amounts = statement_upload("i1.pdf", make_pdf(BI_LINES), BI_ACCOUNT)
check("BI: igual", (amounts, answer["notices"]), ([100.0, -40.0], []))
answer, _ = statement_upload("i2.pdf", make_pdf([*BI_LINES[:-1], "10.00"]), BI_ACCOUNT)
check("BI: monto que no explica el saldo", ["17/09/2026" in text for text in answer["notices"]], [True])

for name, lines, own, wrong, expected in (
    ("w1.pdf", BANRURAL_LINES, RURAL, MONETARY, [50.0, -20.0, -30.0]),
    ("w2.pdf", GYT_HEAD + GYT_BODY, MONETARY, RURAL, [500.0, -100.0, -300.0, -266.0, 400.0]),
    ("w3.pdf", BI_LINES, BI_ACCOUNT, "Efectivo", [100.0, -40.0]),
):
    answer, amounts = statement_upload(name, make_pdf(lines), wrong)
    check("Estado de otro banco: pregunta y no carga nada", (answer["otherBank"]["options"][0], amounts), (own, []))
    answer, amounts = statement_upload(name, make_pdf(lines), wrong, anyBank="1")
    check("Y si la persona insiste, los montos son los del estado", (amounts, {r["account"] for r in pending()}), (expected, {wrong}))
check("Nombrar otro banco en un movimiento no es otro banco",
      server.statement_bank("Estado de cuenta\nBAC Credomatic\n01/12/2026 TRASLADO BANRURAL 5.00 10.00"), "BAC")
check("Sin encabezado claro no se pregunta", server.statement_bank("Fecha Monto\n01/12/2026 BANCO INDUSTRIAL 5.00 10.00"), "")

BI_CSV = ("Tipo de Transacciones,\r\n,DE = Depósito,,,CQ = Pago de Cheque,\r\n\r\nCuenta: 000 - PRUEBA\r\nSaldo inicial (Q.): 0.00\r\n\r\n"
          "Fecha,TT,Descripción,No. Doc,Debe (Q.),Haber (Q.),Saldo (Q.)\r\n")
FULL = BI_CSV + "16/09/2026,NC,Depósito,1,,100.00,100.00\r\n17/09/2026,ND,Café,2,40.00,,60.00\r\n"
for encoding in ("utf-16-be", "utf-16-le", "utf-16"):
    clear()
    columns = json.dumps(upload("bi.csv", FULL.encode(encoding), account=BI_ACCOUNT, remap="1")[1]["guess"])
    _, amounts = statement_upload(f"{encoding}.csv", FULL.encode(encoding), BI_ACCOUNT, mapping=columns)
    check(f"CSV de BI en {encoding}", (amounts, [r["description"] for r in pending()]), ([100.0, -40.0], ["Depósito", "Café"]))
check("CSV de BI sin movimientos: se dice que esta vacio",
      upload("v.csv", BI_CSV.encode("utf-16-be"), account=BI_ACCOUNT)[1]["message"].split(".")[0], "El archivo no tiene movimientos")
check("CSV de BI en la cuenta de otro banco", upload("o.csv", FULL.encode("utf-16-be"), account=RURAL)[1]["otherBank"]["options"], [BI_ACCOUNT])

clear()
_, found = load("Fecha,Concepto,Monto\n01/12/2026,DEBITO ACH,-5\n02/12/2026,DEBITO ACH,-6\n03/12/2026,DEBITO ACH A PEDRO,-7\n04/12/2026,DEBITO ACH A PEDRO,-8\n", "c1.csv")
change = {"suggested_type": "Transferencia", "suggested_category": "Transferencia entre cuentas"}
_, first = request("POST", "/api/imports/update", {"id": found[0]["id"], **change})
_, third = request("POST", "/api/imports/update", {"id": found[2]["id"], **change})
check("Un nombre generico del banco se corrige solo en esa fila; con nombre de persona, en las iguales",
      (first["also"], first["alone"], third["also"], [r["suggested_type"] for r in pending()]),
      (0, True, 1, ["Transferencia", "Gasto", "Transferencia", "Transferencia"]))
with server.db_connection() as conn:
    rules = server.saved_dict(conn, server.RULES_SETTING)
    server.set_setting(conn, server.RULES_SETTING, json.dumps({**rules, "out|debito ach": {"type": "Transferencia", "category": "Transferencia entre cuentas"}}))
clear()
_, found = load("Fecha,Concepto,Monto\n05/12/2026,DEBITO ACH,-9\n", "c2.csv")
check("Una regla generica guardada antes ya no se aplica", (found[0]["suggested_type"], found[0]["remembered"]), ("Gasto", False))
check("Que nombres son genericos", [server.generic_description(f"out|{text}") for text in (
    "debito ach compensacion guate ach", "n.debito s/l transferencia electronica tif", "tef a : 111111111", "pago planilla", "retiro cajero", "ach banrural")],
    [True, True, False, False, False, False])

# --- Traslados, repetidos entre archivos, descripciones y totales ---
read_banrural = lambda text: server.BANRURAL_ENTRY_RE.match(text).groups()
check("Banrural: solo queda la descripcion y la referencia", [read_banrural(text) for text in (
    "9755 N.CREDITO S/L TRANSFERENCIA ELECTRONICA TIF 1850000001 1850000001 EFECTIVO", "914 3490000 14054 497000001",
    "917 N.DEBITO S/L N.D. RECAUDO PRUEBA 483000001", "914 COMPRAS TIENDA *X 40293 0000004988 568000001")],
    [("N.CREDITO S/L TRANSFERENCIA ELECTRONICA TIF", "1850000001"), ("3490000", "14054"),
     ("N.DEBITO S/L N.D. RECAUDO PRUEBA", None), ("COMPRAS TIENDA *X 40293", "0000004988")])
FULL_RURAL = [line.replace(" 11 12 ", " 1100001 1200001 ").replace(" 13 14 ", " 1300001 1400001 ").replace(" 15 16 ", " 1500001 1600001 ") for line in BANRURAL_LINES]
RURAL_CSV = ("Fecha,Descripción,Referencia,Débito (-),Crédito (+),Saldo Contable\n01/12/2026,N.CREDITO S/L TRANSFERENCIA,1100001,0,50.00,5050.00\n"
             "03/12/2026,COMPRAS TIENDA,1300001,20.00,0,5030.00\n04/12/2026,COMPRAS OTRA,1500001,30.00,0,5000.00\n")


def add(name, data, account):
    """Sube un archivo sin vaciar la bandeja, aceptando las columnas sugeridas."""
    answer = upload(name, data, account=account)[1]
    if answer.get("needsMapping"):
        answer = upload(name, data, account=account, mapping=json.dumps(answer["guess"]))[1]
    return answer


commit = lambda: request("POST", "/api/imports/commit", {"debtId": "none"})[1]
skip = lambda: request("POST", "/api/imports/skip-duplicates", {"debtId": "none"})[1]["count"]
flags = lambda: [bool(row.get("duplicate")) for row in sorted(pending(), key=lambda row: row["id"])]
clear()
add("mes.pdf", make_pdf(FULL_RURAL), RURAL)
from_pdf = [(r["description"], r["document"]) for r in pending()]
clear()
add("mes.csv", RURAL_CSV.encode(), RURAL)
check("El PDF y el CSV de Banrural dan la misma descripcion", from_pdf, [(r["description"], r["document"]) for r in pending()])
add("mes.pdf", make_pdf(FULL_RURAL), RURAL)
check("PDF y CSV juntos: se marca solo el segundo archivo", flags(), [False] * 3 + [True] * 3)
check("Omitir repetidos deja uno de cada uno", (skip(), len(pending()), {r["source_name"] for r in pending()}), (3, 3, {"mes.csv"}))
check("Se registran", commit()["count"], 3)
add("mes2.pdf", make_pdf(FULL_RURAL), RURAL)
check("Y al volver a subirlos se omiten todos", (flags(), skip(), pending()), ([True] * 3, 3, []))

SAME = "Fecha,Concepto,Debito,Credito\n10/11/2026,CAFE,7.00,\n10/11/2026,CAFE,7.00,\n10/11/2026,DEVOLUCION,,7.00\n"
add("a.csv", SAME.encode(), RURAL)
check("Dos compras iguales en un archivo no son repetidas", flags(), [False] * 3)
add("b.csv", (SAME + "10/11/2026,CAFE,7.00,\n").encode(), RURAL)
check("En otro archivo se marcan tantas como ya habia, y no lo que va al reves", flags(), [False] * 3 + [True] * 3 + [False])
clear()
request("POST", "/api/transactions", {"type": "Gasto", "category": "Otros gastos", "account": RURAL, "date": "2026-10-10", "amount": "44", "description": "A mano"})
add("c.csv", b"Fecha,Concepto,Debito,Credito\n10/10/2026,ENTRA,,44.00\n10/10/2026,SALE,44.00,\n", RURAL)
check("Lo que entra no es duplicado de un gasto", {r["description"]: bool(r.get("duplicate")) for r in pending()}, {"ENTRA": False, "SALE": True})

# Traslados: la otra mitad ya registrada
clear()
month = lambda: {key: request("GET", "/api/dashboard?month=2026-08")[1][key] for key in ("income", "expenses")}
add("g.csv", b"Fecha,Concepto,Debito,Credito\n05/08/2026,DEBITO ACH,300.00,\n06/08/2026,DEBITO ACH,80.00,\n07/08/2026,PAGO PLANILLA,,500.00\n", MONETARY)
check("Sin la otra cuenta no hay sugerencia", [r.get("transfer") for r in pending()], [None] * 3)
commit()
RURAL_AUG = b"Fecha,Concepto,Debito,Credito\n06/08/2026,N.CREDITO TIF,,300.00\n06/08/2026,TIENDA,80.00,\n07/08/2026,N.DEBITO TIF,500.00,\n20/08/2026,N.CREDITO TIF,,80.00\n"
add("r.csv", RURAL_AUG, RURAL)
rows = pending()
check("Se sugiere el monto que sale de una y entra a otra, no el sueldo, lo del mismo lado ni lo de otra fecha",
      [(r["amount"], r["transfer"]["account"]) for r in rows if r.get("transfer")], [(300.0, MONETARY)])
before = month()
check("Confirmar marca la fila", request("POST", "/api/imports/transfers", {"ids": [r["id"] for r in rows]})[1]["count"], 1)
check("Y no toca lo registrado hasta importar", (month(), [r["suggested_category"] for r in pending() if r["transfer_match"]]), (before, ["Transferencia entre cuentas"]))
commit()
check("Al importar, las dos mitades dejan de contar", (before, month()), ({"income": 500.0, "expenses": 380.0}, {"income": 580.0, "expenses": 660.0}))
with server.db_connection() as conn:
    check("Las dos quedan como traslado", [tuple(r) for r in conn.execute(
        "SELECT account, type, category FROM transactions WHERE amount=300 AND date LIKE '2026-08%' ORDER BY date")],
        [(MONETARY, *server.OWN_TRANSFER), (RURAL, *server.OWN_TRANSFER)])

add("g3.csv", b"Fecha,Concepto,Debito,Credito\n05/08/2026,OTRO NOMBRE,,300.00\n05/08/2026,OTRO NOMBRE,300.00,\n", MONETARY)
check("Un traslado registrado recuerda si salia o entraba", [bool(r.get("duplicate")) for r in pending()], [False, True])
clear()

# Cambiar de opinion y movimientos de otras secciones
add("g2.csv", b"Fecha,Concepto,Debito,Credito\n05/07/2026,DEBITO ACH,310.00,\n05/07/2026,DEBITO ACH,320.00,\n", MONETARY)
commit()
with server.db_connection() as conn:
    conn.execute("UPDATE transactions SET debt_id=? WHERE amount=320", (card_id,))
add("r2.csv", b"Fecha,Concepto,Debito,Credito\n05/07/2026,N.CREDITO TIF,,310.00\n05/07/2026,N.CREDITO TIF,,320.00\n", RURAL)
rows = pending()
check("Lo ligado a una tarjeta no se sugiere", [r["amount"] for r in rows if r.get("transfer")], [310.0])
request("POST", "/api/imports/transfers", {"ids": [rows[0]["id"]]})
request("POST", "/api/imports/update", {"id": rows[0]["id"], "suggested_type": "Ingreso", "suggested_category": "Otros ingresos"})
check("Si la persona lo regresa a ingreso, se olvida", pending()[0]["transfer_match"], None)
commit()
with server.db_connection() as conn:
    check("Y el otro lado queda como gasto", conn.execute("SELECT type FROM transactions WHERE amount=310 AND account=?", (MONETARY,)).fetchone()[0], "Gasto")

GYT_TABLE = ("Fecha,Descripción,Débito,Crédito,Saldo\n02/06/2026,TIENDA,10,,95.5\n01/06/2026,ABONO,,100.5,105.5\n"
             "No. De créditos:,1,No. De débitos:,{count}\nValor de créditos:,100.5,Valor de débitos:,10\n")
clear()
check("Los totales al pie no son filas perdidas", add("t1.csv", GYT_TABLE.format(count=1).encode(), MONETARY)["notices"], [])
clear()
check("Y sirven para avisar si falta algo", ["3 movimientos y se leyeron 2" in text for text in add("t2.csv", GYT_TABLE.format(count=2).encode(), MONETARY)["notices"]], [True])

# --- Estado de tarjeta de GYT (inventado) ---
clear()
TCR = ["Nombre cuenta: PERSONA DE PRUEBA", "Cuenta: TCR 4000-****-****-0001 Dia de corte 03 | Dia de pago 28",
       "Saldo actual QTZ 0.00 Saldo actual DOL 0.00", "Valor créditos QTZ 1,500.00 Valor créditos DOL 20.00",
       "Valor débitos QTZ 210.50 Valor débitos DOL 10.00", "Fecha Referencia Descripción Crédito/Débito",
       "20/05/2026 T1000000000000000001 PAGO POR INTERNET QTZ 1,500.00",
       "20/05/2026 T1000000000000000002 PAGO INTERNET MON. CRUZADA DOL 20.00",
       "12/05/2026 M1000000000000000003 FERRETERIA PRUEBA\\9 CALLE HOTEL ZONA GTM -QTZ 100.00", "1 2",
       "Cuenta: TCR 4000-****-****-0002", "11/05/2026 M1000000000000000004 SERVICIO WEB\\1 STREET USA -DOL 10.00",
       "10/05/2026 00000000000000000005 CP001 004/006TIENDA PRUEBA\\AVENIDA -QTZ 60.50",
       "09/05/2026 M1000000000000000006 ABARROTERIA PRUEBA\\6AV GTM -QTZ 50.00"]
request("POST", "/api/debts", {"type": "Tarjeta de credito", "name": "TCR", "bank": "GYT", "month": "2026-05"})
with server.db_connection() as conn:
    tcr = conn.execute("SELECT MAX(id) FROM debts").fetchone()[0]
tray = lambda: request("GET", f"/api/imports?debtId={tcr}")[1]
card_up = lambda name, lines, **extra: upload(name, make_pdf(lines), account=MONETARY, **{"debtId": tcr, **extra})
answer = card_up("tc.pdf", TCR)[1]
check("Tarjeta GYT: comercio, tipo y dolares", [(r["description"], r["suggested_type"], r["usd_amount"] or r["amount"], bool(r["usd_amount"])) for r in tray()], [
    ("ABARROTERIA PRUEBA", "Gasto", 50.0, False), ("TIENDA PRUEBA (cuota 4 de 6)", "Gasto", 60.5, False),
    ("SERVICIO WEB", "Gasto", 10.0, True), ("FERRETERIA PRUEBA", "Gasto", 100.0, False),
    ("PAGO POR INTERNET", "Transferencia", 1500.0, False), ("PAGO INTERNET MON. CRUZADA", "Transferencia", 20.0, True)])
check("Los pagos son «Pago tarjeta» y la direccion no decide la categoria",
      {r["description"]: r["suggested_category"] for r in tray() if r["amount"] in (100.0, 1500.0, 50.0)},
      {"FERRETERIA PRUEBA": "Otros gastos", "PAGO POR INTERNET": "Pago tarjeta", "ABARROTERIA PRUEBA": "Supermercado"})
check("Los totales cuadran: sin aviso", answer["notices"], [])
request("DELETE", f"/api/imports?debtId={tcr}")
check("Si falta una compra, se avisa", len(card_up("tc2.pdf", TCR[:-1])[1]["notices"]), 1)
request("DELETE", f"/api/imports?debtId={tcr}")
status, answer = upload("tc.pdf", make_pdf(TCR), account=MONETARY)
check("El estado de tarjeta no entra a una cuenta", (status, "tarjeta de crédito" in answer["message"], pending()), (422, True, []))
status, answer = card_up("cuenta.pdf", FULL_RURAL)
check("Ni el de una cuenta a la tarjeta", (status, "es de una cuenta" in answer["message"], tray()), (422, True, []))

add("banco.csv", b"Fecha,Concepto,Debito,Credito\n12/05/2026,OTRA COSA,100.00,\n21/05/2026,PAGO TARJETA,1500.00,\n21/05/2026,PAGO TARJETA,157.00,\n", MONETARY)
commit()
card_up("tc3.pdf", TCR)
check("El pago ya registrado desde la cuenta se marca; la compra del mismo monto en la cuenta, no",
      {r["description"] for r in tray() if r.get("duplicate")}, {"PAGO POR INTERNET", "PAGO INTERNET MON. CRUZADA"})
request("POST", "/api/imports/skip-duplicates", {"debtId": tcr})
request("POST", "/api/imports/commit", {"debtId": tcr})
may = request("GET", "/api/dashboard?month=2026-05")[1]
check("Ningun pago de tarjeta cuenta como ingreso", (may["income"], may["expenses"]), (0, 388.5))
add("banco2.csv", b"Fecha,Concepto,Debito,Credito\n09/05/2026,RETIRO,50.00,\n", MONETARY)
check("Una compra con tarjeta no marca un gasto de la cuenta", flags(), [False])
clear()
key = lambda text: server.import_rule_key({"suggested_type": "Gasto", "description": text})
check("Una correccion vale para la siguiente cuota", key("TIENDA (cuota 4 de 6)"), key("TIENDA (cuota 5 de 6)"))
httpd.shutdown()
shutil.rmtree(tmp, ignore_errors=True)
print("TODO OK")
