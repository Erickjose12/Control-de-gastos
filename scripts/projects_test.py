"""Pruebas de las secciones de proyecto: python scripts/projects_test.py"""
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
    if not payload.startswith((b"{", b"[")):
        return response.status, payload.decode("utf-8", "replace")  # pagina de error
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


def upload_to(path: str, fields: dict, files: dict):
    boundary = "----prueba"
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
             for key, value in fields.items()]
    for field, (name, data) in files.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n".encode() + data + b"\r\n"
        )
    raw = b"".join(parts) + f"--{boundary}--\r\n".encode()
    return request("POST", path, raw=raw, content_type=f"multipart/form-data; boundary={boundary}")


def movements() -> list:
    with server.db_connection() as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM transactions ORDER BY id")]


def expense(project_id: int) -> dict:
    return request("GET", f"/api/projects/{project_id}")[1]["expenses"][0]


ACCOUNT = "Efectivo"
request("POST", "/api/login", {"username": "erick", "password": "Duenio12345"})
section = {"name": "Viaje de prueba", "kind": "viaje", "icon": "plane", "budget": 5000}
status, created = request("POST", "/api/projects", section)
pid = created["id"]
check("Crear una seccion", (status, [p["name"] for p in created["projects"]]), (200, ["Viaje de prueba"]))
check(
    "Nombre repetido, tipo, icono o presupuesto invalidos",
    [request("POST", "/api/projects", {**section, **bad})[0]
     for bad in ({}, {"name": "x"}, {"name": "Otra", "kind": "a<b>"}, {"name": "Otra", "kind": "x" * 41}, {"name": "Otra", "icon": "<svg>"}, {"name": "Otra", "budget": -1},
                 {"name": "Otra", "budget": "nan"})],
    [400] * 7,
)
kinds = []
for number, typed in enumerate(("Mi negocio de repostería", "viaje o vacaciones", "")):
    made = request("POST", "/api/projects", {**section, "name": f"Tipo {number}", "kind": typed})[1]
    kinds.append(request("GET", f"/api/projects/{made['id']}")[1]["kind"])
    request("DELETE", f"/api/projects/{made['id']}")
check("El tipo se puede escribir; los sugeridos conservan sus categorias", kinds,
      ["Mi negocio de repostería", "viaje", "otro"])

status, state = upload_to(
    f"/api/projects/{pid}/expenses",
    {"description": "Boletos", "category": "Boletos", "amount": "1000", "initialPayment": "400",
     "paymentDate": "2026-12-01", "originAccount": ACCOUNT, "date": "2026-01-15", "vendor": "Aerolinea"},
    {"attachment": ("cotizacion.pdf", b"%PDF-1.4 a"), "initialPaymentAttachment": ("boleta.pdf", b"%PDF-1.4 b")},
)
item = state["expenses"][0]
eid = item["id"]
check(
    "Gasto con abono inicial y sus dos archivos",
    (status, item["paid_amount"], item["pending_amount"], item["status"], item["has_attachment"], item["payments"][0]["has_attachment"]),
    (201, 400.0, 600.0, "Abonado", True, True),
)
tx = movements()[0]
check(
    "El abono es un movimiento normal",
    (tx["type"], tx["category"], tx["amount"], tx["description"], tx["project_expense_id"]),
    ("Gasto", "Pago proyecto", 400.0, "Viaje de prueba: Boletos", eid),
)
due = [i for i in request("GET", "/api/dashboard/due-soon?days=30")[1]["items"] if i["source"] == "project"]
check("Aparece en proximos pagos", [(i["view"], i["amount"]) for i in due], [(f"project-{pid}", 600.0)])
check(
    "No se abona mas de lo pendiente ni desde una cuenta inventada",
    [request("POST", f"/api/projects/expenses/{eid}/payments", body)[0]
     for body in ({"amount": 601, "originAccount": ACCOUNT}, {"amount": 10, "originAccount": "Banco inventado"})],
    [400, 400],
)
board = request("GET", "/api/dashboard?month=2026-12")[1]
check("El Dashboard trae el avance de cada seccion",
      [(p["id"], p["paid"] > 0, p["pending"] > 0) for p in board["projects"]], [(pid, True, True)])
check("El Dashboard sabe que hay movimientos pero no ingresos",
      (board["usage"]["movements"], board["usage"]["income"]), (True, False))
check("El total no puede bajar de lo abonado", request("PUT", f"/api/projects/expenses/{eid}", {
    "description": "Boletos", "amount": 300})[0], 400)

request("POST", "/api/ahorros", {"type": "Ahorro", "name": "Prueba", "account": server.SAVINGS_ACCOUNT, "startDate": "2026-01-01"})
request("PUT", f"/api/transactions/{tx['id']}", {
    "date": "2026-12-02", "type": "Gasto", "account": server.SAVINGS_ACCOUNT, "amount": 450, "description": "Editado"})
tx = movements()[0]
check(
    "Editar el movimiento conserva categoria y liga, sigue a la cuenta y actualiza el proyecto",
    (tx["category"], tx["project_expense_id"], tx["ahorro_id"] is not None, expense(pid)["paid_amount"]),
    ("Pago proyecto", eid, True, 450.0),
)
status, result = request("DELETE", f"/api/transactions/{tx['id']}")
check("Borrar el abono en Movimientos devuelve lo pendiente", expense(pid)["pending_amount"], 1000.0)
request("POST", f"/api/papelera/transactions/{result['undo']['trashIds'][0]}/restore")
check("Restaurarlo desde la Papelera lo vuelve a ligar", expense(pid)["paid_amount"], 450.0)

with server.db_connection() as conn:
    stored = [row[0] for row in conn.execute("SELECT attachment_path FROM project_expenses")]
check("El documento queda en la carpeta de proyectos", stored[0].startswith("project_files/"), True)
check("Las carpetas de proyectos entran en el respaldo",
      server.user_path(server.PROJECT_FILES) in server.attachment_folders(), True)

check("El menu acepta ocultar y ordenar la seccion", request("PUT", "/api/preferences", {
    "hiddenViews": [f"project-{pid}"], "navOrder": ["summaryView", f"project-{pid}"]})[0], 200)

conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=30)
conn.request("GET", f"/api/projects/{pid}/export", headers={"Cookie": cookie})
export = conn.getresponse().read()
conn.close()
check("Excel de la seccion", zipfile.ZipFile(io.BytesIO(export)).testzip(), None)

owner_cookie = cookie
cookie = ""
status, _ = request("POST", "/api/register", {
    "firstName": "Maria", "lastName": "Lopez", "email": "maria@example.com", "username": "maria",
    "password": "Casa#Segura26", "confirm": "Casa#Segura26"})
check(
    "Otra persona no ve ni toca las secciones ajenas",
    (status, request("GET", "/api/projects")[1]["projects"], request("GET", f"/api/projects/{pid}")[0],
     request("POST", f"/api/projects/expenses/{eid}/payments", {"amount": 1, "originAccount": ACCOUNT})[0],
     request("DELETE", f"/api/projects/{pid}")[0]),
    (200, [], 404, 404, 404),
)
cookie = owner_cookie

request("DELETE", f"/api/projects/expenses/{eid}")
check("Eliminar el gasto manda sus abonos a la Papelera", movements(), [])
request("POST", f"/api/projects/{pid}/expenses", {"description": "Hotel", "amount": 200, "initialPayment": 50, "originAccount": ACCOUNT})
check("Un gasto nuevo no hereda abonos del eliminado", expense(pid)["paid_amount"], 50.0)
status, result = request("DELETE", f"/api/projects/{pid}")
check(
    "Eliminar la seccion deja los abonos en Movimientos",
    (status, result["projects"], [(t["amount"], t["project_expense_id"]) for t in movements()]),
    (200, [], [(50.0, None)]),
)

httpd.shutdown()
shutil.rmtree(tmp, ignore_errors=True)
print("TODO OK")
