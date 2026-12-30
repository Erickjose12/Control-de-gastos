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

httpd.shutdown()
shutil.rmtree(tmp, ignore_errors=True)
print("TODO OK")
