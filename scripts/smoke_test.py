import json
import tempfile
from datetime import datetime
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp)
        # Redirigimos todas las rutas del modulo al temporal para que el test
        # sea hermetico y no cree carpetas dentro del repo.
        server.DATA = data
        server.DB = data / "finanzas.db"
        server.WEDDING_FILES = data / "wedding_files"
        server.HOUSE_FILES = data / "house_files"
        server.TRANSACTION_FILES = data / "transaction_files"
        server.DEBT_FILES = data / "debt_files"
        server.JOB_FILES = data / "job_files"
        server.PROFILE_FILES = data / "profile_files"
        server.PROJECT_FILES = data / "project_files"
        server.BACKUP_DIR = data / "respaldos"
        # Si falta una carpeta arriba, la prueba moveria archivos reales al restaurar.
        assert all(data in folder.parents for folder in server.attachment_folders()), "carpeta de adjuntos fuera de la prueba"
        server.init_db()
        with server.db_connection() as conn:
            server.seed_examples(conn)
        dashboard = server.build_dashboard("2026-06")

        # Totales operativos: el dashboard excluye la cuenta de ahorro (Banrural),
        # por eso el Ahorro y la Venta USD sembrados en esa cuenta no suman aqui.
        assert dashboard["income"] == 7000.0, dashboard["income"]
        assert dashboard["expenses"] == 2100.0, dashboard["expenses"]
        assert dashboard["savings"] == 0, dashboard["savings"]
        assert dashboard["balance"] == 4900.0, dashboard["balance"]

        # La separacion de la cuenta de ahorro es la logica que se debe blindar:
        # esos movimientos viven en savingsTransactions, no en los totales.
        savings_txs = dashboard["savingsTransactions"]
        assert len(savings_txs) == 2, len(savings_txs)
        assert sum(tx["amount"] for tx in savings_txs) == 2500.0

        # Trabajos: un pago recibido queda en el registro por empresa y suma como ingreso real.
        class Handler(server.App):
            def __init__(self):
                self.out = None

            def send_json(self, data, status=200):
                self.out = (status, data)

            def send_error(self, code, message=None, *args):
                self.out = (code, message)

        def call(method, *args):
            handler = Handler()
            method(handler, *args)
            return handler.out

        status, jobs_state = call(server.App.create_job, {"name": "Forza", "month": "2026-06"})
        assert status == 201, (status, jobs_state)
        job_id = jobs_state["jobs"][0]["id"]
        status, jobs_state = call(
            server.App.create_job_payment,
            job_id,
            {"amount": "400.50", "date": "2026-06-10", "concept": "Bono 14", "month": "2026-06"},
        )
        assert status == 201, (status, jobs_state)
        job = jobs_state["jobs"][0]
        assert (job["yearTotal"], job["byConcept"]["Bono 14"], job["paymentsCount"]) == (400.5, 400.5, 1), job
        assert jobs_state["bonusYear"] == 400.5
        job_dashboard = server.build_dashboard("2026-06")
        assert job_dashboard["income"] == 7400.5, "el pago debe sumar como ingreso"
        job_flags = [tx["from_job"] for tx in job_dashboard["transactions"] if tx["description"] == "Bono 14 Forza"]
        assert job_flags == [True], "el movimiento del pago debe marcarse como originado en Trabajos"
        assert not any(tx["from_job"] for tx in job_dashboard["transactions"] if tx["description"] != "Bono 14 Forza")
        assert len(server.build_jobs_xlsx(jobs_state)) > 0

        # Depositar un pago en un ahorro: el saldo sube y bajar el pago lo devuelve.
        def savings_balance(ahorro_id):
            return next(a for a in server.build_ahorros_state()["ahorros"] if a["id"] == ahorro_id)["current_balance"]

        ahorro_id = jobs_state["defaultAhorroId"]
        assert ahorro_id is not None, "debe ofrecerse el ahorro de Banrural"
        before = savings_balance(ahorro_id)
        status, jobs_state = call(
            server.App.create_job_payment,
            job_id,
            {"amount": "100", "date": "2026-06-11", "ahorroId": str(ahorro_id), "month": "2026-06"},
        )
        assert status == 201, (status, jobs_state)
        deposit = next(p for p in jobs_state["payments"] if p["date"] == "2026-06-11")
        assert deposit["ahorroId"] == ahorro_id and savings_balance(ahorro_id) == before + 100
        status, jobs_state = call(server.App.delete_job_payment, deposit["id"], "2026-06")
        assert status == 200 and savings_balance(ahorro_id) == before

        # Perfil: sin personalizar usa el usuario de la configuracion y los colores de siempre;
        # la contraseña que se cambia desde la app se guarda con hash y sal, nunca en claro.
        profile = server.build_profile_state()
        assert profile["username"] == server.AUTH_USER and profile["brand"]["css"] == "", profile
        stored = server.hash_password("Abc12345")
        assert stored != "Abc12345" and server.verify_password_hash("Abc12345", stored)
        assert not server.verify_password_hash("Abc12346", stored)

        # Proximos pagos: tarjeta saldada no aparece, tarjeta con saldo si (con monto), vencida es negativa,
        # la cuota de un prestamo ya abonada se omite y la ventana recorta lo lejano.
        today = datetime(2026, 12, 16)
        with server.db_connection() as conn:
            def add_debt(**fields):
                cols = ",".join(fields)
                marks = ",".join("?" * len(fields))
                return conn.execute(f"INSERT INTO debts ({cols}) VALUES ({marks})", tuple(fields.values())).lastrowid

            paid_card = add_debt(type="Tarjeta de credito", name="Saldada", bank="GYT", due_day=20)
            open_card = add_debt(type="Tarjeta de credito", name="Con saldo", bank="BAC", due_day=18)
            late_card = add_debt(type="Tarjeta de credito", name="Vencida", bank="BAC", due_day=10)
            paid_loan = add_debt(type="Prestamo", name="Cuota pagada", bank="GYT", due_day=22, monthly_payment=800, original_amount=9000)
            for debt_id, amount in ((paid_card, 1000), (open_card, 2500), (late_card, 900)):
                conn.execute("INSERT INTO debt_card_months (debt_id, month, original_amount) VALUES (?, '2026-12', ?)", (debt_id, amount))
            conn.execute("INSERT INTO debt_payments (debt_id, date, amount, currency) VALUES (?, '2026-12-05', 1000, 'GTQ')", (paid_card,))
            conn.execute("INSERT INTO debt_payments (debt_id, date, amount, currency) VALUES (?, '2026-12-06', 500, 'GTQ')", (open_card,))
            conn.execute("INSERT INTO debt_payments (debt_id, date, amount, currency) VALUES (?, '2026-12-03', 800, 'GTQ')", (paid_loan,))
        due = {item["title"]: item for item in server.build_due_soon_state(15, today)["items"]}
        assert "Saldada" not in due and "Cuota pagada" not in due, sorted(due)
        assert due["Con saldo"]["amount"] == 2000 and due["Con saldo"]["days"] == 2, due["Con saldo"]
        assert due["Vencida"]["overdue"] and due["Vencida"]["days"] == -6, due["Vencida"]
        assert all(item["days"] <= 7 for item in server.build_due_soon_state(7, today)["items"] if not item["overdue"])

        # Una instalacion nueva no inventa cuentas de ahorro ni saldos: eso solo existe en modo demo.
        with server.db_connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM ahorros WHERE type='Fondo'").fetchone()[0] == 0

        # Rutas de adjuntos portables: las guardadas con "\\" (Windows) se migran a "/" y resuelven en cualquier SO.
        server.TRANSACTION_FILES.mkdir(parents=True, exist_ok=True)
        (server.TRANSACTION_FILES / "recibo.txt").write_text("comprobante", encoding="utf-8")
        with server.db_connection() as conn:
            tx_id = conn.execute("SELECT id FROM transactions LIMIT 1").fetchone()["id"]
            conn.execute("UPDATE transactions SET attachment_path=? WHERE id=?", ("transaction_files\\recibo.txt", tx_id))
            server.migrate_attachment_paths(conn)
            stored = conn.execute("SELECT attachment_path FROM transactions WHERE id=?", (tx_id,)).fetchone()[0]
        assert stored == "transaction_files/recibo.txt", stored
        assert server.attachment_file(stored).read_text(encoding="utf-8") == "comprobante"

        # Respaldo y restauracion: borrar datos, restaurar el zip y comprobar que vuelven (adjuntos incluidos).
        counts_before = server.table_counts(server.DB)
        backup = server.create_backup_file()
        with server.db_connection() as conn:
            conn.execute("DELETE FROM transactions")
        (server.TRANSACTION_FILES / "recibo.txt").unlink()
        result = server.restore_from_zip(server.BACKUP_DIR / backup["name"])
        assert server.table_counts(server.DB) == counts_before, (server.table_counts(server.DB), counts_before)
        assert (server.TRANSACTION_FILES / "recibo.txt").read_text(encoding="utf-8") == "comprobante"
        assert result["safetyBackup"].endswith("antes-de-restaurar.zip"), result

        # Recuperacion de contrasena: token de un solo uso (solo se guarda su hash) y enlace solo a direcciones confiables.
        assert server.new_password_error("corta") and server.new_password_error("sololetras1".replace("1", "")) and server.new_password_error("Valida1234") and not server.new_password_error("Valida#2468")
        with server.db_connection() as conn:
            token = server.create_reset_token(conn)
            assert token and server.find_reset_token(conn, token) is not None
            assert token not in str(conn.execute("SELECT * FROM password_resets").fetchall())
            conn.execute("UPDATE password_resets SET used_at=1")
            assert server.find_reset_token(conn, token) is None
        assert server.reset_base_url("127.0.0.1:8765") == "http://127.0.0.1:8765"
        assert server.reset_base_url("sitio-ajeno.example") is None
        assert not server.smtp_configured()

        print(json.dumps({"ok": True, "dashboard": dashboard["month"]}))


if __name__ == "__main__":
    main()
