# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

"Finanzas Local" — a personal finance tracker (income, expenses, savings, bank statement imports) for a single user, in Spanish (Quetzales/GTQ currency). It's a local-first web app: no build step, no frontend framework, no ORM. Runs from a single Python file plus static HTML/CSS/JS.

## Running

```bat
scripts\start_windows.bat
```

This creates `.venv`, installs `requirements.txt`, and starts the server at `http://127.0.0.1:8765`. On macOS/Linux use `scripts/start_unix.sh`.

Manual run (venv already set up):

```bash
.venv\Scripts\python.exe server.py      # Windows
./.venv/bin/python server.py            # macOS/Linux
```

Demo mode (isolated fake data, resets on every run) via `scripts\start_demo_windows.bat` — sets `FINANZAS_DEMO=1` and points `FINANZAS_DATA_DIR` at `data_demo/` instead of `data/`.

There is no lint/build/test-runner config (no pytest, no package.json). The one check available:

```bash
python scripts/smoke_test.py
```

It seeds example data into a temp dir and asserts `build_dashboard()` totals — the closest thing to a regression test. Run it after touching dashboard/report calculation logic.

## Architecture

**Backend (`server.py`, ~3300 lines, single file, stdlib only):**

- `App(BaseHTTPRequestHandler)` is the entire HTTP layer — no framework. Routing is a manual if/elif chain over `self.path` inside `do_GET`/`do_POST`/`do_PUT`/`do_DELETE`, dispatching to `handle_api_get` for `GET /api/*`. Follow this same pattern (add an `elif parsed.path == "..."` branch) when adding endpoints, rather than introducing a router/framework.
- `wsgi.py` wraps the same `App` class to run under a real WSGI server (used for PythonAnywhere deployment) by monkeypatching `send_response`/`send_header`/`end_headers` to buffer into a WSGI response instead of writing to a live socket. `server.py` and `wsgi.py` must stay in sync — changes to `App`'s response-writing behavior affect both entry points.
- Persistence is raw `sqlite3` (no ORM). `init_db()` creates all tables with `CREATE TABLE IF NOT EXISTS`, and schema changes to existing installs go through `ensure_column()` / small `migrate_*` functions called from `init_db()` — there are no numbered migration files. When changing the schema, add an `ensure_column` call or a `migrate_*` function rather than assuming a fresh DB.
- `db_connection()` is a context manager wrapping `sqlite3.connect`; use it for all queries so commits/rollbacks stay consistent.
- Config is entirely environment variables read at module load (`FINANZAS_DATA_DIR`, `FINANZAS_AUTH`, `FINANZAS_USER`, `FINANZAS_PASSWORD` / `FINANZAS_PASSWORD_HASH`, `FINANZAS_SESSION_SECRET`, `FINANZAS_HOST`, `PORT`/`FINANZAS_PORT`, `FINANZAS_DEMO`, `FINANZAS_SECURE_COOKIE`). See `README.md` "Login Y Seguridad" and "Subir A PythonAnywhere" for the full list and hosting setup.
- Auth is a from-scratch cookie session (`make_session_token`/`read_session_token`, HMAC-signed with `SESSION_SECRET`) gated by `AUTH_ENABLED` (read from `FINANZAS_AUTH`, on by default; `static/app.js` has its own `AUTH_DISABLED` flag for the client). The token carries `user|session_version|expiry|nonce`; `App.current_user()` also checks it against the `profile` row, so changing the password (which bumps `session_version`) or the username invalidates other sessions.
- **Perfil** (`profile` single-row table + `app_settings` key/value, `build_profile_state`, `/api/profile*`, `/api/brand*`, `profileView` in the SPA): name/phone (the `dpi` column is kept but no longer shown or written), photo, login email + username, password, and brand logo + accent color. Until the user saves a username/password in the profile, login falls back to `FINANZAS_USER`/`FINANZAS_PASSWORD(_HASH)`; once `profile.password_hash` (PBKDF2) is set it wins over the env var. Photo/logo files live in `data/profile_files` (magic-byte checked; backup includes them). The accent color is applied by `brand_css()`, which `serve_static` injects into `index.html` at `<!--BRAND_CSS-->` and which overrides the `--violet`/`--accent-*` CSS variables — new accent-colored UI should use those variables, not hard-coded hex. `/api/brand/logo` is public (login screen); the photo is not.
- **Respaldo y restauración** (`write_backup_zip`, `create_backup_file`, `maybe_auto_backup`, `restore_from_zip`, `/api/backup/*`, sección en `profileView`): un respaldo es un .zip con `finanzas.db` (copia consistente vía `sqlite3.backup`), las carpetas de adjuntos y `manifest.json` con el conteo de filas por tabla. `scripts/backup.py` usa el mismo código. Si agregas una carpeta de adjuntos nueva, inclúyela en `attachment_folders()`. La restauración valida el zip (rutas, tamaños, `integrity_check`), guarda antes un respaldo "antes-de-restaurar", cambia todo con renombrados y revierte si algo falla; `keepProfile` conserva `profile`/`app_settings`/`profile_files` del equipo destino. El POST de restaurar es el cuerpo crudo del zip (no multipart), exige la cabecera `X-Restore-Confirm: RESTAURAR` y su límite (`MAX_RESTORE_BYTES`) aplica también en `wsgi.py`. Hay un respaldo automático cada 24 h disparado por la primera petición GET a `/api/*` (apagable con `FINANZAS_AUTO_BACKUP=0`; nunca en modo demo).
- **Rutas de adjuntos**: en la base se guardan siempre con `/` (`stored_path(file_path)`) y se leen con `attachment_file(ruta)`, que también acepta las `\\` viejas; `migrate_attachment_paths` las normaliza en `init_db`. No armes `DATA / ruta` a mano.
- **Recuperación de contraseña por correo** (`password_resets`, `create_reset_token`/`find_reset_token`, `/api/password-reset/{status,check,request,confirm}`, paneles `resetRequestForm`/`resetConfirmForm` en la pantalla de acceso): el token es aleatorio, de un solo uso, vence a los 30 min y en la base solo se guarda su SHA-256; el enlace es `<FINANZAS_PUBLIC_URL>/#reset=TOKEN` (en el fragmento) y el correo va **siempre al email del perfil**. `request` responde lo mismo exista o no el usuario, envía en un hilo y tiene límites (5 por IP/10 min, 3 correos/hora); sin `FINANZAS_PUBLIC_URL` solo se acepta un Host local (nunca se confía en el Host para armar el enlace). SMTP se configura con `FINANZAS_SMTP_*`; sin él «¿Olvidaste…» se muestra pero avisa que falta configurarlo (`/api/password-reset/status`). Cambiar la clave sube `session_version`. Todos los `input[type=password]` reciben un ojito vía `addPasswordToggle`.
- **Cuentas de usuario** (bloque «Cuentas de usuario» en `server.py`, `/api/register*`, `/api/accounts*`, `registerForm` y Perfil > Usuarios): cada persona tiene su propia base y adjuntos. El dueño sigue en `DATA`; las demás en `DATA/users/<id>`. La cuenta de la petición sale de la cookie (`with_session_account` envuelve cada `do_*`). **Para leer o escribir datos usa `db_connection()`, `data_dir()`, `user_path(X_FILES)` y `backup_dir()`, nunca `DB`/`DATA`/`*_FILES`/`BACKUP_DIR` directamente**: eso mostraría datos de otro. Los hilos no heredan la cuenta (usa `contextvars.copy_context()`). Corre `python scripts/accounts_test.py` tras tocar sesiones, rutas de archivos, respaldos o restauración.
- **Ahorros por defecto**: `Ahorro Banrural` y `Fondo mensual` ya no se crean solos en instalaciones nuevas (solo en modo demo o si hay movimientos viejos de esas cuentas sin ahorro). El saldo/aporte inicial del fondo sale de `FINANZAS_FUND_INITIAL_BALANCE` / `FINANZAS_FUND_MONTHLY_AMOUNT` (por defecto 0). `seed_examples` crea su propio ahorro porque solo lo usan las pruebas.
- Bank statement import is format-specific parsing: separate `parse_<bank>_pdf()` functions (GYT, Banrural, BI, plus a generic fallback) and `parse_csv_upload()`, all funneling into `save_imports()` → the `imports` staging table. Rows sit in `imports` for manual review (`/api/imports`, action = Ingreso/Gasto/Ignorar/etc.) before `commit_imports()` promotes them into `transactions`. When adding support for a new bank's PDF format, follow the existing `parse_*_pdf` pattern and register it in `detect_pdf_bank`/`parse_pdf_upload`.
- Domain modules beyond core transactions live as parallel sets of tables + handlers in the same file: wedding budget (`wedding_*`), house payments (`house_*`), recurring monthly expenses (`recurring_*`), monthly savings "funds" (`monthly_budgets` / fund logic in `app.js`). Each has its own CRUD endpoints and its own attachment-file handling (`save_*_attachment`/`delete_*_attachment`), storing uploads under `data/wedding_files`, `data/house_files`, `data/transaction_files`.
- Report/export generation (`build_reports`, `build_report_xlsx`, `build_report_pdf`) writes XLSX and PDF byte streams by hand (manual OOXML zip / PDF object construction) — no `openpyxl`/`reportlab` dependency. Be careful with the manual `xlsx_cell`/`xlsx_sheet`/`pdf_escape_text` string building if you touch these; it's easy to produce a corrupt file.

**Frontend (`static/app.js`, ~1800 lines, vanilla JS, no build step, no framework):**

- Single global `state` object holds all client-side data (meta, imports, dashboard, wedding, house, recurring, reports, theme, etc.). Mutating `state` then calling the matching `render*()` function (e.g. `renderDashboard`, `renderWedding`, `renderReports`) is the update pattern — there's no reactive framework doing this automatically.
- `api(path, options)` wraps `fetch` against the `/api/*` endpoints defined in `server.py`; keep frontend request shapes in sync with the backend's manual routing/body parsing (no shared schema/types between them).
- `static/index.html` and `static/styles.css` are hand-written (no templating, no CSS framework/preprocessor). `index.html` is served directly by `App.serve_static`.
- Theme (dark/light) is persisted to `localStorage` and toggled via `document.documentElement.dataset.theme`.
- **Modo privacidad**: `fmtMoney`/`fmtUsd` are wrappers (not raw `Intl.NumberFormat`) that return `Q ••••` while `privacy.on` (toggle: eye button / Alt+P, persisted in `localStorage` `finanzas-privacy`; toggling calls `refreshAll()`). Always format money through them, never build "Q 1,234.00" strings by hand or on the server, or it will leak when privacy is on. Chart axis ticks also check `privacy.on`.
- **Tablas**: every paged table goes through `paginate(key, rows, anchor, rerender, sig)` (rows per page 10/25/50/100 in `localStorage` `finanzas-page-size`). Sortable headers are `<th data-sort="col" data-sort-key="key">` + `sortRows(key, rows, accessors)` before `paginate`; filters use `fillFilterSelect` and the totals line `renderTableSummary`. Pass every active filter to `pagerSignature(...)` so the page resets to 1.
- **Avisos (toast)**: `toast(msg, {type, actionLabel, onAction})` (container `#toastRegion`). Guardados confirman con `done(statusId, msg)` (limpia el mensaje en línea y avisa); los errores y "Guardando..." se quedan en línea en el formulario. Eliminaciones usan `toastDeleted(msg, result.undo)`: el servidor responde `undo: {kind, trashIds}` en `delete_transaction(s)`/`delete_ahorro` (`undo: None` si el movimiento está ligado a un pago de Trabajos, porque no se puede restaurar), y "Deshacer" llama a `/api/papelera/{kind}/{id}/restore`. Las deudas no tienen Deshacer (borrarlas también borra sus estados/importaciones): el aviso ofrece "Ver Papelera". No pongas montos en el texto de los avisos.
- **Estados vacíos**: no uses `<p class="empty">`; usa `emptyState({icon, title, text, actions})` (listas) o `emptyRow(colspan, {...})` (tablas), y `noResultsState(noun, clearIds)` cuando hay datos pero la búsqueda/filtros no dejan ninguno. Las acciones son `focus` (lleva a un campo, `formId:campo`), `view`, `click` o `clear` (ids de buscador/filtros a limpiar), manejadas por un único listener delegado.
- **Próximos pagos** (Dashboard): `build_due_soon_state(days)` / `GET /api/dashboard/due-soon?days=` merges cards, loans, house, recurring expenses and wedding into one list (overdue always, upcoming within `days`), skipping what is already paid for its month. A card is only "overdue" when that month has a saved statement balance (`debt_card_months`).

**Data directory (`data/`, gitignored except `.gitkeep`):** holds `finanzas.db` (SQLite) and per-domain attachment folders. Real financial data must never be committed — the `.gitignore` also blanket-excludes `*.pdf`/`*.csv`/`*.xlsx`/image files repo-wide for this reason. Demo mode uses a sibling `data_demo/` directory instead so real data is never touched.

## Notes

- Everything is in Spanish, including category names, account names, error messages sent to the client, and UI text — match that when adding strings.
- `ACCOUNTS`, `INCOME_CATEGORIES`, `EXPENSE_CATEGORIES`, `SAVINGS_CATEGORIES`, `TRANSFER_CATEGORIES`, `TRANSACTION_TYPES` near the top of `server.py` are the canonical domain vocabulary (also exposed via `GET /api/meta`) — the frontend and importers key off these exact strings, so treat renames as breaking changes across both files.
- The account model is one specific person's real bank setup (GYT, BAC, Banrural accounts) described in `README.md` under "Modelo De Uso" — read that section before changing account/category semantics, since the dashboard's Ingreso/Gasto/Ahorro/Venta USD/Transferencia split depends on it.
