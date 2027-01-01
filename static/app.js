const AUTH_DISABLED = false;

const state = {
  activeView: "summaryView",
  projects: [],
  projectKinds: [],
  project: null,
  projectId: null,
  meta: {
    accounts: [],
    incomeCategories: [],
    expenseCategories: [],
    savingsCategories: [],
    transferCategories: [],
    categories: [],
    transactionTypes: [],
  },
  imports: [],
  dashboard: null,
  monthlyControl: null,
  wedding: {
    budget: 0,
    expenses: [],
    categories: [],
  },
  house: {
    total: 0,
    count: 0,
    payments: [],
  },
  debts: {
    types: [],
    banks: [],
    accounts: [],
    debts: [],
    totalDebt: 0,
    totalAvailable: 0,
    minPaymentTotal: 0,
    count: 0,
  },
  ahorros: {
    banks: [],
    accounts: [],
    ahorros: [],
    totalBalance: 0,
    count: 0,
  },
  reports: {
    summary: {},
    trend: [],
    byCategory: [],
    byAccount: [],
    byPaymentMethod: [],
    topExpenses: [],
  },
  deleteTransactionId: null,
  deleteTransactionIds: [],
  papelera: { transactions: [], debts: [], ahorros: [], counts: {} },
  pendingDeleteEntity: null,
  weddingAttachmentExpenseId: null,
  weddingPaymentExpenseId: null,
  weddingAttachmentPaymentId: null,
  weddingDetailExpenseId: null,
  weddingAttachmentViewerExpenseId: null,
  houseAttachmentPaymentId: null,
  debtPaymentDebtId: null,
  debtAttachmentPaymentId: null,
  debtDetailDebtId: null,
  openDebtCards: new Set(),
  importDebtId: null,
  jobs: null,
  jobPaymentJobId: null,
  jobAttachmentPaymentId: null,
  jobDepositPaymentId: null,
  debtImportTransactions: [],
  ahorroDetailAhorroId: null,
  ahorroMovementAhorroId: null,
  theme: localStorage.getItem("finanzas-theme") || "dark",
  uiBound: false,
  charts: { category: null, trend: null, reportsTrend: null },
  activeReportTab: "summary",
};

// ---- Tablas: paginacion, filas por pagina, orden por columna, filtros y totales ----
const PAGE_SIZES = [10, 25, 50, 100];
let pageSize = PAGE_SIZES.includes(Number(localStorage.getItem("finanzas-page-size")))
  ? Number(localStorage.getItem("finanzas-page-size"))
  : PAGE_SIZES[0];
document.documentElement.dataset.pageSize = String(pageSize);
const pagerState = {}; // key -> { page, sig }
const pagerRerender = {}; // key -> funcion que vuelve a pintar esa lista
const sortState = {}; // key -> { col, dir } ; sin entrada = orden original

function pagerSignature(...parts) {
  // Cambiar de busqueda o de mes vuelve a la pagina 1.
  return [...parts, $("monthInput")?.value || ""].join("|");
}

function sortRows(key, rows, accessors) {
  const sort = sortState[key];
  const get = sort && accessors[sort.col];
  if (!get) return rows;
  const dir = sort.dir === "desc" ? -1 : 1;
  return [...rows].sort((a, b) => {
    const x = get(a);
    const y = get(b);
    if (typeof x === "number" && typeof y === "number") return (x - y) * dir;
    return String(x ?? "").localeCompare(String(y ?? ""), "es", { numeric: true, sensitivity: "base" }) * dir;
  });
}

function toggleSort(th) {
  const key = th.dataset.sortKey;
  const col = th.dataset.sort;
  const current = sortState[key];
  if (!current || current.col !== col) sortState[key] = { col, dir: "asc" };
  else if (current.dir === "asc") sortState[key] = { col, dir: "desc" };
  else delete sortState[key];
  const active = sortState[key];
  document.querySelectorAll(`th[data-sort-key="${key}"]`).forEach((header) => {
    const on = active && active.col === header.dataset.sort;
    header.setAttribute("aria-sort", on ? (active.dir === "asc" ? "ascending" : "descending") : "none");
  });
  pagerRerender[key]?.();
}

document.addEventListener("click", (event) => {
  const th = event.target.closest("th[data-sort]");
  if (th) toggleSort(th);
});

document.addEventListener("keydown", (event) => {
  if ((event.key === "Enter" || event.key === " ") && event.target.matches?.("th[data-sort]")) {
    event.preventDefault();
    toggleSort(event.target);
  }
});

function paginate(key, items, anchorEl, rerender, sig = pagerSignature()) {
  const fullSig = `${sig}|${pageSize}|${sortState[key] ? `${sortState[key].col}:${sortState[key].dir}` : ""}`;
  const entry = pagerState[key] || (pagerState[key] = { page: 1, sig: fullSig });
  if (entry.sig !== fullSig) {
    entry.sig = fullSig;
    entry.page = 1;
  }
  const total = items.length;
  const pages = Math.max(1, Math.ceil(total / pageSize));
  entry.page = Math.min(Math.max(entry.page, 1), pages);
  pagerRerender[key] = rerender;

  let host = document.getElementById(`pager-${key}`);
  if (!host && anchorEl) {
    host = document.createElement("div");
    host.id = `pager-${key}`;
    host.className = "pager";
    host.dataset.pagerKey = key;
    const after = anchorEl.closest(".table-wrap") || anchorEl;
    // Con 10 filas por pagina la tabla ya cabe completa; con mas filas se desplaza con el encabezado fijo.
    after.classList.add("paged");
    after.insertAdjacentElement("afterend", host);
  }
  if (host) {
    if (total <= PAGE_SIZES[0]) {
      host.hidden = true;
      host.innerHTML = "";
    } else {
      const from = (entry.page - 1) * pageSize + 1;
      const to = Math.min(entry.page * pageSize, total);
      host.hidden = false;
      host.innerHTML = `
        <label class="pager-size">Filas
          <select data-pager-size aria-label="Filas por página">
            ${PAGE_SIZES.map((size) => `<option value="${size}" ${size === pageSize ? "selected" : ""}>${size}</option>`).join("")}
          </select>
        </label>
        <span>${from}-${to} de ${total}</span>
        <button class="table-action" type="button" data-pager-dir="-1" ${entry.page <= 1 ? "disabled" : ""}>&lsaquo; Anterior</button>
        <span>Página ${entry.page} de ${pages}</span>
        <button class="table-action" type="button" data-pager-dir="1" ${entry.page >= pages ? "disabled" : ""}>Siguiente &rsaquo;</button>`;
    }
  }
  return items.slice((entry.page - 1) * pageSize, entry.page * pageSize);
}

document.addEventListener("click", (event) => {
  const button = event.target.closest(".pager button[data-pager-dir]");
  if (!button || button.disabled) return;
  const key = button.closest(".pager").dataset.pagerKey;
  const entry = pagerState[key];
  if (!entry) return;
  entry.page += Number(button.dataset.pagerDir);
  pagerRerender[key]?.();
});

document.addEventListener("change", (event) => {
  const select = event.target.closest?.("[data-pager-size]");
  if (!select) return;
  pageSize = Number(select.value);
  localStorage.setItem("finanzas-page-size", String(pageSize));
  document.documentElement.dataset.pageSize = String(pageSize);
  Object.values(pagerRerender).forEach((rerender) => {
    try {
      rerender();
    } catch {
      // una lista que ya no esta en pantalla no debe frenar a las demas
    }
  });
});

// Llena un <select> de filtro con los valores presentes en los datos y conserva la seleccion si sigue existiendo.
function fillFilterSelect(id, values, allLabel) {
  const select = $(id);
  const previous = select.value;
  const unique = [...new Set(values.filter(Boolean))].sort((a, b) => String(a).localeCompare(String(b), "es"));
  select.innerHTML = `<option value="">${allLabel}</option>` + unique.map((value) => `<option value="${escapeHtml(value)}">${escapeHtml(value)}</option>`).join("");
  select.value = unique.includes(previous) ? previous : "";
  return select.value;
}

// Linea de resumen bajo el buscador: "Mostrando X de Y · Total ..."; parts = [{ label, value, className }]
function renderTableSummary(id, shown, total, noun, parts = []) {
  const target = $(id);
  if (!target) return;
  if (total === 0) {
    target.innerHTML = "";
    return;
  }
  const count = shown === total ? `${total} ${noun}` : `Mostrando ${shown} de ${total} ${noun}`;
  target.innerHTML =
    `<span>${count}</span>` +
    parts.map((part) => `<span class="${part.className || ""}"><small>${part.label}</small> ${part.value}</span>`).join("");
}

function setClearFiltersButton(id, active) {
  const button = $(id);
  if (button) button.hidden = !active;
}

// Cuenta del sueldo, de ahorro y en dolares de este usuario (Perfil > Cuentas y categorias).
const roleAccount = (role) => state.meta?.roles?.[role] || "";
const AHORRO_TYPES = ["Ahorro", "Fondo"];

// Modo privacidad: con el ojo del encabezado activo, todo monto (tablas, tarjetas, graficos) se pinta
// como "Q ••••". Todos los montos pasan por fmtMoney / fmtUsd, asi que se enmascara en un solo punto.
const privacy = { on: localStorage.getItem("finanzas-privacy") === "1" };
document.documentElement.dataset.privacy = privacy.on ? "on" : "off";

const moneyFormat = new Intl.NumberFormat("es-GT", {
  style: "currency",
  currency: "GTQ",
  currencyDisplay: "narrowSymbol",
});

const usdFormat = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});

const fmtMoney = { format: (value) => (privacy.on ? "Q ••••" : moneyFormat.format(value)) };
const fmtUsd = { format: (value) => (privacy.on ? "US$ ••••" : usdFormat.format(value)) };

const $ = (id) => document.getElementById(id);

// ---- Avisos (toast) ----
// toast(mensaje, { type: "success" | "error" | "info", actionLabel, onAction, duration })
// Se apilan abajo a la derecha, se cierran solos (se pausan al pasar el mouse) y los lectores de pantalla los anuncian.
const TOAST_ICONS = {
  success: `<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>`,
  error: `<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16.5v.01"/></svg>`,
  info: `<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 7.5v.01"/></svg>`,
};
const TOAST_MAX = 4;

function toast(message, options = {}) {
  const region = document.getElementById("toastRegion");
  if (!region || !message) return null;
  const type = options.type || "success";
  // Un mismo aviso repetido no se apila: se reemplaza.
  region.querySelectorAll(".toast").forEach((node) => {
    if (node.dataset.message === message) node.remove();
  });
  while (region.children.length >= TOAST_MAX) region.firstElementChild.remove();

  const node = document.createElement("div");
  node.className = `toast ${type}`;
  node.dataset.message = message;
  node.setAttribute("role", type === "error" ? "alert" : "status");
  node.innerHTML = `
    <span class="toast-icon">${TOAST_ICONS[type] || TOAST_ICONS.info}</span>
    <span class="toast-text"></span>
    ${options.actionLabel ? `<button class="toast-action" type="button"></button>` : ""}
    <button class="toast-close" type="button" aria-label="Cerrar aviso">&times;</button>`;
  node.querySelector(".toast-text").textContent = message;

  const duration = options.duration ?? (options.actionLabel ? 8000 : type === "error" ? 7000 : 4000);
  let timer = null;
  const close = () => {
    clearTimeout(timer);
    node.classList.add("leaving");
    setTimeout(() => node.remove(), 180);
  };
  const arm = () => {
    clearTimeout(timer);
    if (duration > 0) timer = setTimeout(close, duration);
  };
  node.addEventListener("mouseenter", () => clearTimeout(timer));
  node.addEventListener("mouseleave", arm);
  node.querySelector(".toast-close").addEventListener("click", close);
  const action = node.querySelector(".toast-action");
  if (action) {
    action.textContent = options.actionLabel;
    action.addEventListener("click", async () => {
      action.disabled = true;
      close();
      try {
        await options.onAction?.();
      } catch (error) {
        toast(readableError(error) || "No se pudo completar la acción.", { type: "error" });
      }
    });
  }
  region.appendChild(node);
  arm();
  return node;
}

// Confirma un guardado: limpia el mensaje en linea del formulario y avisa con un toast.
function done(statusId, message) {
  const status = document.getElementById(statusId);
  if (status) status.textContent = "";
  toast(message, { type: "success" });
}

// Aviso de eliminacion con "Deshacer" cuando el servidor indica que la Papelera puede devolverlo todo.
function toastDeleted(message, undo) {
  if (!undo || !undo.trashIds?.length) {
    toast(message, { type: "info" });
    return;
  }
  toast(message, {
    type: "info",
    actionLabel: "Deshacer",
    onAction: async () => {
      for (const trashId of undo.trashIds) {
        await api(`/api/papelera/${undo.kind}/${trashId}/restore`, { method: "POST" });
      }
      await refreshAfterPapeleraAction();
      toast("Se restauró lo que eliminaste.", { type: "success" });
    },
  });
}

// ---- Estados vacios con guia ----
// emptyState({ icon, title, text, actions: [{ label, type, target, primary }] })
//   type: "focus" (lleva a un campo; "formId:campo" para campos por nombre), "view" (abre una pantalla),
//         "clear" (limpia buscador/filtros: lista de ids separados por coma) o "click" (pulsa un elemento).
const EMPTY_ICONS = {
  inbox: `<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.5 5.1 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.5-6.9A2 2 0 0 0 16.7 4H7.3a2 2 0 0 0-1.8 1.1z"/>`,
  card: `<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M2 10h20"/>`,
  savings: `<path d="M19 7a7 7 0 0 0-13 3H4a1 1 0 0 0-1 1v2a1 1 0 0 0 1 1h1.5a7 7 0 0 0 3.5 3.7V20h3v-1.5h3V20h3v-3.3a4 4 0 0 0 2-3.4V11a4 4 0 0 0-1-4z"/>`,
  money: `<circle cx="12" cy="12" r="9"/><path d="M14.5 9a2.5 2.5 0 0 0-2.5-1.5c-1.4 0-2.5.8-2.5 2s1 1.7 2.5 2 2.5.8 2.5 2-1.1 2-2.5 2A2.5 2.5 0 0 1 9.5 15M12 6v1.5M12 16.5V18"/>`,
  house: `<path d="m3 11 9-8 9 8"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/>`,
  briefcase: `<rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/>`,
  search: `<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>`,
  calendar: `<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>`,
  bank: `<path d="M3 10 12 4l9 6"/><path d="M5 10v8M9.5 10v8M14.5 10v8M19 10v8M3 21h18"/>`,
};

function emptyState({ icon = "inbox", title, text = "", actions = [] }) {
  const buttons = actions
    .map(
      (action) =>
        `<button type="button" class="${action.primary ? "primary" : "ghost"}" data-empty-action="${action.type}" data-empty-target="${escapeHtml(action.target)}">${action.label}</button>`,
    )
    .join("");
  return `
    <div class="empty-state">
      <span class="empty-icon"><svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${EMPTY_ICONS[icon] || EMPTY_ICONS.inbox}</svg></span>
      <strong>${title}</strong>
      ${text ? `<p>${text}</p>` : ""}
      ${buttons ? `<div class="empty-actions">${buttons}</div>` : ""}
    </div>`;
}

const emptyRow = (colspan, options) => `<tr><td class="empty-cell" colspan="${colspan}">${emptyState(options)}</td></tr>`;

// Cuando hay datos pero la busqueda o los filtros no dejan ninguno.
function noResultsState(noun, clearIds) {
  return emptyState({
    icon: "search",
    title: `No encontramos ${noun}`,
    text: "Prueba con otra palabra o quita los filtros.",
    actions: [{ label: "Limpiar búsqueda y filtros", type: "clear", target: clearIds }],
  });
}

document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-empty-action]");
  if (!button) return;
  const type = button.dataset.emptyAction;
  const target = button.dataset.emptyTarget;
  const openView = (viewId) => document.querySelector(`.nav-item[data-view="${viewId}"]`)?.click();
  if (type === "view") {
    openView(target);
  } else if (type === "click") {
    document.getElementById(target)?.click();
  } else if (type === "clear") {
    target.split(",").forEach((id) => {
      const field = document.getElementById(id);
      if (!field) return;
      field.value = "";
      field.dispatchEvent(new Event(field.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
    });
  } else if (type === "focus") {
    const [formId, fieldName] = target.split(":");
    const field = fieldName ? document.getElementById(formId)?.elements[fieldName] : document.getElementById(formId);
    if (!field) return;
    const view = field.closest(".view-section");
    if (view && !view.classList.contains("active")) openView(view.id);
    revealMovementsField(field);
    field.scrollIntoView({ behavior: "smooth", block: "center" });
    setTimeout(() => field.focus({ preventScroll: true }), 250);
  }
});

function currentUsdRate() {
  const value = Number($("importExchangeRate")?.value);
  return value > 0 ? value : 7.8;
}

function applyTheme(theme) {
  state.theme = theme === "light" ? "light" : "dark";
  document.documentElement.dataset.theme = state.theme;
  localStorage.setItem("finanzas-theme", state.theme);
  // La etiqueta dice a que modo se cambia; el sol o la luna resaltado muestra el modo actual.
  const toggle = $("themeToggle");
  $("themeToggleText").textContent = state.theme === "light" ? "Modo oscuro" : "Modo claro";
  toggle.setAttribute("aria-label", state.theme === "light" ? "Cambiar a modo oscuro" : "Cambiar a modo claro");
  toggle.setAttribute("aria-checked", String(state.theme === "dark"));
  toggle.dataset.mode = state.theme;
  // Botones de la pantalla de acceso y de la de bancos: dicen a que modo se cambia.
  document.querySelectorAll("[data-screen-theme]").forEach((button) => {
    button.textContent = state.theme === "light" ? "☾ Modo oscuro" : "☀ Modo claro";
  });
}

// Un formulario queda ocupado desde que manda sus datos hasta que llega la respuesta: un doble clic
// (o Enter dos veces) no guarda dos veces. Vale para todos los formularios sin que hagan nada.
let submittingForm = null;
document.addEventListener("submit", (event) => {
  if (event.target.getAttribute("aria-busy") === "true") {
    event.preventDefault();
    event.stopImmediatePropagation();
    return;
  }
  submittingForm = event.target;
  setTimeout(() => { submittingForm = null; }, 0);
}, true);

async function api(path, options = {}) {
  const form = (options.method || "GET") === "GET" ? null : submittingForm;
  if (!form) return sendRequest(path, options);
  form.setAttribute("aria-busy", "true");
  try {
    return await sendRequest(path, options);
  } finally {
    // Se libera despues de que el formulario se limpie o se cierre.
    setTimeout(() => form.removeAttribute("aria-busy"), 0);
  }
}

async function sendRequest(path, options) {
  const skipAuthRedirect = options.skipAuthRedirect;
  const requestOptions = { ...options };
  delete requestOptions.skipAuthRedirect;
  let res;
  try {
    res = await fetch(path, requestOptions);
  } catch (error) {
    console.error(error);
    throw new Error("No hubo respuesta del sistema. Revisa tu conexión y, antes de repetirlo, confirma si ya se guardó.");
  }
  if (res.status === 401 && !skipAuthRedirect && !AUTH_DISABLED) {
    showLogin();
  }
  if (!res.ok) throw Object.assign(new Error(await res.text()), { apiStatus: res.status });
  return res.json();
}

// Un rechazo del servidor que ninguna pantalla atendio (por ejemplo, al eliminar) siempre se explica.
window.addEventListener("unhandledrejection", (event) => {
  const status = event.reason?.apiStatus;
  if (status && status !== 401) toast(readableError(event.reason), { type: "error" });
});

// Enlace de recuperacion: llega como #reset=TOKEN (en el fragmento no viaja al servidor) y se quita de la barra.
let resetToken = null;
{
  const match = location.hash.match(/^#reset=([\w-]{20,200})$/);
  if (match) {
    resetToken = match[1];
    history.replaceState(null, "", location.pathname + location.search);
  }
}

// El enlace del correo pegado en esta misma pestaña solo cambia el «#»: hay que recargar para leerlo.
window.addEventListener("hashchange", () => {
  if (location.hash.startsWith("#reset=")) location.reload();
});

function showLoginPanel(name) {
  const forms = { login: "loginForm", request: "resetRequestForm", confirm: "resetConfirmForm", register: "registerForm" };
  Object.entries(forms).forEach(([key, id]) => {
    $(id).hidden = key !== name;
  });
  setTimeout(() => $(forms[name]).querySelector("input:not([type=hidden])")?.focus(), 50);
}

let resetMailEnabled = true;

async function loadResetAvailability() {
  try {
    resetMailEnabled = Boolean((await (await fetch("/api/password-reset/status")).json()).enabled);
  } catch (error) {
    resetMailEnabled = true; // sin conexion: el servidor responde al enviar
  }
}

async function validateResetToken() {
  try {
    const result = await (await fetch(`/api/password-reset/check?token=${encodeURIComponent(resetToken)}`)).json();
    if (result.valid) return;
  } catch (error) {
    // Sin conexion: se deja intentar y el servidor responde al guardar.
    return;
  }
  resetToken = null;
  showLoginPanel("request");
  $("resetRequestStatus").textContent = "Ese enlace ya no es válido o venció. Pide uno nuevo.";
  $("resetRequestStatus").className = "status error";
}

function showLogin() {
  if (AUTH_DISABLED) {
    hideLogin();
    return;
  }
  const wasHidden = $("loginScreen").hidden;
  $("loginScreen").hidden = false;
  $("loginForm").elements.password.value = "";
  resetPasswordToggles($("loginScreen"));
  if (!wasHidden) return; // varias peticiones pueden devolver 401 a la vez: no se reinicia el panel
  $("loginStatus").className = "status";
  $("loginStatus").textContent = "";
  showLoginPanel(resetToken ? "confirm" : "login");
  loadResetAvailability();
  if (resetToken) validateResetToken();
}

function hideLogin() {
  $("loginScreen").hidden = true;
}

async function boot() {
  applyTheme(state.theme);
  hideLogin();
  const logoutBtn = $("logoutBtn");
  if (logoutBtn) logoutBtn.hidden = AUTH_DISABLED;
  try {
    await load();
  } catch (error) {
    console.error(error);
  }
  if (resetToken) showLogin(); // abrio el enlace de recuperacion con una sesion ya iniciada
}

function readableError(error) {
  const text = String(error?.message || error || "Ocurrió un error");
  const match = text.match(/<p>Message:\s*([^<]+)<\/p>/i);
  if (match) return match[1].replaceAll("..", ".");
  // Las respuestas de error en JSON ({"ok": false, "message": "..."}) se muestran solo con el mensaje.
  try {
    const parsed = JSON.parse(text);
    if (parsed && typeof parsed.message === "string") {
      // El monto llega aparte para respetar el modo privacidad.
      if (typeof parsed.limit !== "number") return parsed.message;
      return `${parsed.message}: ${(parsed.currency === "USD" ? fmtUsd : fmtMoney).format(parsed.limit)}.`;
    }
  } catch (parseError) {
    // No era JSON: se muestra el texto tal cual.
  }
  return text.replace(/^[45]\d\d /, ""); // en el hosting (wsgi.py) el texto empieza con el codigo
}

function optionList(values, selected) {
  const all = selected && !values.includes(selected) ? [...values, selected] : values;
  return all
    .map((value) => `<option ${value === selected ? "selected" : ""}>${escapeHtml(value)}</option>`)
    .join("");
}

function setSelectValue(select, value) {
  const text = value ?? "";
  if (text && ![...select.options].some((option) => option.value === text)) select.add(new Option(text, text));
  select.value = text;
}

// "Hoy" segun la hora de esta computadora (no UTC): pasadas las 6 pm en Guatemala, toISOString()
// ya devuelve la fecha de manana.
function todayLocalIso(now = new Date()) {
  const pad = (value) => String(value).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

function defaultDateForSelectedMonth() {
  const selectedMonth = $("monthInput").value;
  const today = todayLocalIso();
  if (!selectedMonth) return today;
  return today.startsWith(selectedMonth) ? today : `${selectedMonth}-01`;
}

function setWeddingDefaultDates() {
  const today = todayLocalIso();
  $("weddingExpenseForm").elements.date.value = today;
  $("weddingExpenseForm").elements.paymentDate.value = today;
}

function setHouseDefaultDate() {
  $("housePaymentForm").elements.paymentDate.value = defaultDateForSelectedMonth();
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function normalizeSearch(value) {
  return String(value ?? "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .trim();
}

function matchesSearch(values, query) {
  if (!query) return true;
  return normalizeSearch(values.join(" ")).includes(query);
}

function amountClassForType(type) {
  return {
    Ingreso: "amount-income",
    Gasto: "amount-expense",
    Ahorro: "amount-saving",
    "Venta USD": "amount-income",
    Transferencia: "amount-transfer",
  }[type] || "";
}

function importMovementSide(row) {
  const type = row.suggested_type || "";
  if (["Ingreso", "Ahorro", "Venta USD"].includes(type)) return "credit";
  // Un pago abona a la tarjeta; en una cuenta, un traslado puede entrar o salir.
  if (type === "Transferencia" && (state.importDebtId || String(row.rule_key || "").startsWith("in|"))) return "credit";
  if (["Gasto", "Transferencia"].includes(type)) return "debit";
  return Number(row.amount || 0) < 0 ? "debit" : "credit";
}

function renderImportTotals() {
  const totals = state.imports.reduce(
    (summary, row) => {
      const amount = Math.abs(Number(row.amount || 0));
      if (importMovementSide(row) === "credit") {
        summary.credit += amount;
      } else {
        summary.debit += amount;
      }
      return summary;
    },
    { credit: 0, debit: 0 },
  );
  const net = totals.credit - totals.debit;
  $("importCreditTotal").textContent = fmtMoney.format(totals.credit);
  $("importDebitTotal").textContent = fmtMoney.format(totals.debit);
  $("importNetTotal").textContent = fmtMoney.format(net);
  $("importTotalCount").textContent = state.imports.length;
  $("importNetCard").classList.toggle("positive", net >= 0);
  $("importNetCard").classList.toggle("negative", net < 0);
}

function fillMetaSelects() {
  const { accounts, expenseCategories } = state.meta;
  $("accountSelect").innerHTML = optionList(accounts, roleAccount("main"));
  $("manualAccount").innerHTML = optionList(accounts, roleAccount("usd"));
  $("housePaymentAccount").innerHTML = optionList(accounts, roleAccount("savings"));
  $("weddingPaymentAccount").innerHTML = optionList(accounts, roleAccount("savings"));
  $("weddingInitialPaymentAccount").innerHTML = optionList(accounts, roleAccount("savings"));
  $("cashExpenseCategory").innerHTML = optionList(expenseCategories, "Otros gastos");
  // Importar: la misma lista de bancos que deudas y ahorros (los del usuario primero).
  const banks = state.meta.banks || [];
  $("bankSelect").innerHTML = optionList(banks, banks[0]);
}

async function load() {
  applyTheme(state.theme);
  state.meta = await api("/api/meta");
  loadProfile();
  if (state.meta.setupDone === false) openBankSetup();
  if (state.meta.roles) loadCatalog();
  if (state.meta.latestMonth) {
    $("monthInput").value = state.meta.latestMonth;
  }
  fillMetaSelects();
  $("manualForm").elements.date.value = defaultDateForSelectedMonth();
  $("cashExpenseDate").value = defaultDateForSelectedMonth();
  setWeddingDefaultDates();
  setHouseDefaultDate();
  updateManualDefaults();
  if (!state.uiBound) {
    bindNavigation();
    bindImportUploader();
    state.uiBound = true;
  }
  await refreshAll();
}

async function refreshAll() {
  await Promise.all([
    loadImports(),
    loadDashboard(),
    loadMonthlyControl(),
    loadWedding(),
    loadHouse(),
    loadDebts(),
    loadAhorros(),
    loadReports(),
    loadImportExchangeRate(),
    loadPapelera(),
    loadDueSoon(),
    loadJobs(),
    loadProject(),
  ]);
}

async function loadAhorros() {
  state.ahorros = await api("/api/ahorros/state");
  renderAhorros();
}

async function loadDebts() {
  const month = $("monthInput").value;
  const data = await api(`/api/debts/state?month=${encodeURIComponent(month)}`);
  if ($("monthInput").value !== month) return;
  state.debts = data;
  renderDebts();
}

async function loadPapelera() {
  state.papelera = await api("/api/papelera");
  renderPapelera();
}

function papeleraRowHtml(kind, item) {
  let badge = "Movimiento";
  let title = "";
  let subtitle = "";
  if (kind === "transaction") {
    title = `${fmtMoney.format(item.amount)} · ${escapeHtml(item.type)}`;
    subtitle = `${escapeHtml(formatDisplayDate(item.date))} · ${escapeHtml(item.description || "")}`;
    if (item.cascadeLabel) subtitle += ` · ${escapeHtml(item.cascadeLabel)}`;
  } else if (kind === "debt") {
    badge = "Deuda";
    // El saldo de una tarjeta va por mes y vuelve al restaurarla.
    const balance = item.type === "Tarjeta de credito" ? "" : ` · ${fmtMoney.format(item.current_balance)}`;
    title = `${escapeHtml(item.name)}${balance}`;
    subtitle = [item.type, item.bank].filter(Boolean).map(escapeHtml).join(" · ");
  } else {
    badge = "Ahorro";
    title = escapeHtml(item.name);
    subtitle = [item.type, item.bank].filter(Boolean).map(escapeHtml).join(" · ");
  }
  return `
    <div class="wedding-payment-row" data-papelera-kind="${kind}" data-trash-id="${item.trash_id}">
      <div class="wedding-payment-row-main">
        <strong>${title}</strong>
        <small>${subtitle}</small>
      </div>
      <div class="wedding-payment-row-actions">
        <span class="pill">${badge}</span>
        <button class="table-action success-text" type="button" data-papelera-action="restore">Restaurar</button>
        <button class="table-action danger-text" type="button" data-papelera-action="purge">Eliminar definitivamente</button>
      </div>
    </div>`;
}

function renderPapelera() {
  const data = state.papelera || {};
  const rows = [
    ...(data.transactions || []).map((item) => papeleraRowHtml("transaction", item)),
    ...(data.debts || []).map((item) => papeleraRowHtml("debt", item)),
    ...(data.ahorros || []).map((item) => papeleraRowHtml("ahorro", item)),
  ];
  const pagedRows = paginate("papelera", rows, $("papeleraList"), renderPapelera);
  $("papeleraList").innerHTML = rows.length
    ? pagedRows.join("")
    : `<p class="wedding-payment-history-empty">La papelera está vacía.</p>`;
  const total = data.counts?.total || 0;
  $("openPapeleraBtn").textContent = total > 0 ? `Papelera (${total})` : "Papelera";
  $("papeleraEmptyBtn").hidden = total === 0;
}

async function refreshAfterPapeleraAction() {
  await Promise.all([refreshMonthlyData(), refreshLinkedSections()]);
}

async function loadImportExchangeRate() {
  const note = $("importExchangeRateNote");
  const input = $("importExchangeRate");
  try {
    const data = await api("/api/exchange-rate");
    if (!data.ok || !data.rate) throw new Error(data.message || "Sin tasa");
    input.value = data.rate.toFixed(4);
    note.innerHTML = `<strong>Tipo de cambio USD-GTQ actualizado: ${data.rate.toFixed(4)}</strong>`;
  } catch (error) {
    note.innerHTML = `<strong>Tipo de cambio USD-GTQ: ${Number(input.value).toFixed(4)} (sin conexión, valor de referencia)</strong>`;
    console.error(error);
  }
  if (state.debts?.debts?.length) renderDebts();
}

// Sin tarjeta, la bandeja es la de las cuentas ("none"), para no mezclarla con la de las tarjetas.
function importQuery() {
  return `?debtId=${encodeURIComponent(state.importDebtId || "none")}`;
}

async function loadImports() {
  state.imports = await api(`/api/imports${importQuery()}`);
  renderImports();
}

async function loadDashboard() {
  const month = $("monthInput").value;
  const data = await api(`/api/dashboard?month=${encodeURIComponent(month)}`);
  // El usuario pudo cambiar el mes mientras esta peticion estaba en curso; si ya no
  // coincide, esta respuesta quedo vieja y aplicarla pisaria los datos del mes actual.
  if ($("monthInput").value !== month) return;
  state.dashboard = data;
  renderDashboard();
}

async function loadWedding() {
  state.wedding = await api("/api/wedding/state");
  renderWedding();
}

async function loadJobs() {
  const month = $("monthInput").value;
  const data = await api(`/api/jobs/state?month=${encodeURIComponent(month)}`);
  if ($("monthInput").value !== month) return;
  state.jobs = data;
  renderJobs();
}

async function loadDueSoon() {
  state.dueSoon = await api(`/api/dashboard/due-soon?days=${dueWindowDays()}`);
  renderDueSoon();
}

async function loadHouse() {
  const month = $("monthInput").value;
  const data = await api(`/api/house/state?month=${encodeURIComponent(month)}`);
  if ($("monthInput").value !== month) return;
  state.house = data;
  renderHouse();
}

async function loadReports() {
  const month = $("monthInput").value;
  const data = await api(`/api/reports?month=${encodeURIComponent(month)}`);
  if ($("monthInput").value !== month) return;
  state.reports = data;
  renderDashboardExtras();
  if (state.activeView === "reportsView") await loadReportView();
}

// Sin monto para el mes no hay disponible que calcular (month_available en server.py).
function availableText(available) {
  return available === null || available === undefined ? "Sin definir" : fmtMoney.format(available);
}

function renderMonthlyControl() {
  const data = state.monthlyControl || {};
  const budget = Number(data.budget || 0);
  $("monthlyBudgetKpi").textContent = availableText(data.available);
  $("monthlyDebitKpi").textContent = fmtMoney.format(Number(data.expenses || 0));
  $("monthlyBudgetAmount").value = budget > 0 ? budget.toFixed(2) : "";
  const suggestion = data.suggestedBudget;
  $("monthlyBudgetSuggestion").hidden = !suggestion;
  if (suggestion) {
    $("monthlyBudgetSuggestion").textContent = `Usar ${fmtMoney.format(suggestion.amount)}, como en ${longMonthLabel(suggestion.month)}`;
  }
  $("monthlyBudgetCard").classList.toggle("negative", Number(data.available || 0) < 0);
}

async function loadMonthlyControl() {
  const month = $("monthInput").value;
  const data = await api(`/api/monthly-control?month=${encodeURIComponent(month)}`);
  if ($("monthInput").value !== month) return;
  state.monthlyControl = data;
  renderMonthlyControl();
}

// Casa, Boda y Próximos pagos cambian cuando se corrige, elimina o restaura un movimiento suyo.
function refreshLinkedSections() {
  return Promise.all([loadHouse(), loadWedding(), loadDueSoon()]);
}

async function refreshMonthlyData() {
  await Promise.all([loadDashboard(), loadMonthlyControl(), loadDebts(), loadAhorros(), loadPapelera(), loadJobs(), loadProject()]);
}
function renderDashboard() {
  const data = state.dashboard;
  renderDashboardLayout();
  $("incomeKpi").textContent = fmtMoney.format(data.income);
  $("expenseKpi").textContent = fmtMoney.format(data.expenses);
  $("balanceKpi").textContent = availableText(data.available);
  $("initialBalanceKpi").textContent = fmtMoney.format(data.initialBalance || 0);
  const savingsNet = data.savingsNet; // aportes menos retiros, igual que en Reportes
  $("rateKpi").textContent = data.income
    ? `${fmtMoney.format(savingsNet)} / ${Math.round((savingsNet / data.income) * 100)}%`
    : fmtMoney.format(savingsNet);

  $("accountSummary").innerHTML =
    (data.byBank || []).length === 0
      ? emptyState({ icon: "bank", title: "Sin movimientos por banco", text: "Aparecerán cuando registres o importes movimientos de este mes." })
      : data.byBank
          .map((item) => {
            const tone = item.net >= 0 ? "positive" : "negative";
            return `
              <div class="bank-summary-row">
                <div class="bank-summary-head">
                  <strong>${escapeHtml(item.bank)}</strong>
                  <span class="${tone}">${fmtMoney.format(item.net)}</span>
                </div>
                <div class="bank-summary-grid">
                  <span class="income"><small>Ingresos</small>${fmtMoney.format(item.income || 0)}</span>
                  <span class="expense"><small>Gastos</small>${fmtMoney.format(item.expenses || 0)}</span>
                  ${item.transfers ? `<span class="expense"><small>Pagos de tarjeta/deuda</small>${fmtMoney.format(item.transfers)}</span>` : ""}
                </div>
              </div>`;
          })
          .join("");

  // "Venta USD" tiene su propia seccion dedicada (Venta dolares) y los pagos de empresas
  // viven en Trabajos; se excluyen aqui para no duplicar la misma fila en dos secciones,
  // igual que ya pasa con Ahorro/Fondo. Siguen contando en los totales del mes.
  const movementsThisSection = data.transactions.filter((tx) => tx.type !== "Venta USD" && !tx.from_job);
  const transactionQuery = normalizeSearch($("transactionsSearch").value);
  const typeFilter = fillFilterSelect("transactionsTypeFilter", movementsThisSection.map((tx) => tx.type), "Todos");
  const categoryFilter = fillFilterSelect("transactionsCategoryFilter", movementsThisSection.map((tx) => tx.category), "Todas");
  const accountFilter = fillFilterSelect("transactionsAccountFilter", movementsThisSection.map((tx) => tx.account), "Todas");
  const originFilter = $("transactionsOriginFilter").value;
  const originOf = (tx) => (tx.source_import_id ? "Importado" : "Manual");
  const matchedTransactions = movementsThisSection.filter(
    (tx) =>
      (!typeFilter || tx.type === typeFilter) &&
      (!categoryFilter || tx.category === categoryFilter) &&
      (!accountFilter || tx.account === accountFilter) &&
      (!originFilter || originOf(tx) === originFilter) &&
      matchesSearch(
        [tx.date, tx.type, tx.category, tx.account, tx.description, fmtMoney.format(tx.amount), originOf(tx)],
        transactionQuery,
      ),
  );
  const filteredTransactions = sortRows("transactions", matchedTransactions, {
    date: (tx) => tx.date,
    type: (tx) => tx.type,
    category: (tx) => tx.category,
    account: (tx) => tx.account,
    description: (tx) => tx.description,
    amount: (tx) => Number(tx.amount || 0),
    origin: originOf,
  });
  setClearFiltersButton("transactionsClearFilters", Boolean(typeFilter || categoryFilter || accountFilter || originFilter));
  const totalsByType = (type) => matchedTransactions.filter((tx) => tx.type === type).reduce((sum, tx) => sum + Number(tx.amount || 0), 0);
  renderTableSummary(
    "transactionsSummary",
    matchedTransactions.length,
    movementsThisSection.length,
    "movimientos",
    [["Ingreso", "Ingresos"], ["Gasto", "Gastos"], ["Ahorro", "Ahorro"], ["Transferencia", "Transferencias"]]
      .map(([type, label]) => ({ type, label, total: totalsByType(type) }))
      .filter((part) => part.total !== 0)
      .map((part) => ({ label: part.label, value: fmtMoney.format(part.total), className: amountClassForType(part.type) })),
  );

  const pagedTransactions = paginate(
    "transactions", filteredTransactions, $("transactionsBody"), renderDashboard,
    pagerSignature(transactionQuery, typeFilter, categoryFilter, accountFilter, originFilter),
  );
  $("transactionsBody").innerHTML =
    movementsThisSection.length === 0
      ? emptyRow(9, { icon: "inbox", title: "Aún no hay movimientos en este mes", text: "Registra un gasto o importa un estado de cuenta. Si esperabas ver datos, revisa el mes en el selector de arriba.", actions: [{ label: "Registrar", type: "click", target: "quickAddBtn", primary: true }] })
      : filteredTransactions.length === 0
        ? emptyRow(9, { icon: "search", title: "No encontramos movimientos", text: "Prueba con otra palabra o quita los filtros.", actions: [{ label: "Limpiar búsqueda y filtros", type: "clear", target: "transactionsSearch,transactionsTypeFilter,transactionsCategoryFilter,transactionsAccountFilter,transactionsOriginFilter" }] })
        : pagedTransactions
          .map(
            (tx) => `
            <tr data-transaction-id="${tx.id}">
              <td class="select-cell">
                <input class="transaction-check" type="checkbox" value="${tx.id}" aria-label="Seleccionar movimiento" />
              </td>
              <td>${escapeHtml(tx.date)}</td>
              <td>${escapeHtml(tx.type)}</td>
              <td>${escapeHtml(tx.category)}</td>
              <td>${escapeHtml(tx.account)}</td>
              <td class="description">${escapeHtml(tx.description)}</td>
              <td class="money ${amountClassForType(tx.type)}">${fmtMoney.format(tx.amount)}</td>
              <td>${tx.source_import_id ? "Importado" : "Manual"}</td>
              <td class="actions-cell">
                <button class="table-action success-text" type="button" data-action="view">Ver</button>
                <button class="table-action" type="button" data-action="edit">Editar</button>
                <button class="table-action danger-text" type="button" data-action="delete">Eliminar</button>
              </td>
            </tr>`,
          )
          .join("");
  updateBulkDeleteState();
  renderSavingSales();
  renderDashboardKpiExtras();
}

function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function chartPalette() {
  return ["--violet", "--blue", "--teal", "--green", "--amber", "--red"].map(cssVar).filter(Boolean);
}

function renderDashboardKpiExtras() {
  const dashboard = state.dashboard;
  if (!dashboard) return;
  const net = Number(dashboard.income || 0) - Number(dashboard.expenses || 0);
  $("dashboardNetKpi").textContent = fmtMoney.format(net);
  $("dashboardNetKpi").classList.toggle("negative-text", net < 0);
  $("dashboardSavingsTotalKpi").textContent = fmtMoney.format(state.ahorros?.totalBalance || 0);
}

function renderDashboardCategoryChart() {
  if (typeof Chart === "undefined") return;
  const canvas = $("dashboardCategoryChart");
  const byCategory = state.reports?.byCategory || [];
  const hasData = byCategory.length > 0;
  $("dashboardCategoryEmpty").hidden = hasData;
  canvas.hidden = !hasData;
  if (!hasData) {
    if (state.charts.category) {
      state.charts.category.destroy();
      state.charts.category = null;
    }
    return;
  }
  const labels = byCategory.map(([category]) => category);
  const values = byCategory.map(([, amount]) => Number(amount || 0));
  const palette = chartPalette();
  const colors = labels.map((_, index) => palette[index % palette.length] || "#8292b5");
  const textColor = cssVar("--ink");
  if (state.charts.category) {
    state.charts.category.destroy();
  }
  state.charts.category = new Chart(canvas, {
    type: "doughnut",
    data: { labels, datasets: [{ data: values, backgroundColor: colors, borderWidth: 0 }] },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { position: "bottom", labels: { color: textColor, boxWidth: 12, padding: 10, font: { size: 11 } } },
        tooltip: { callbacks: { label: (ctx) => `${ctx.label}: ${fmtMoney.format(ctx.parsed)}` } },
      },
    },
  });
}

function renderDashboardTrendChart() {
  if (typeof Chart === "undefined") return;
  const canvas = $("dashboardTrendChart");
  const trend = state.reports?.trend || [];
  const labels = trend.map((item) => reportMonthLabel(item.month));
  const textColor = cssVar("--ink");
  const gridColor = cssVar("--line");
  const data = {
    labels,
    datasets: [
      {
        hidden: state.dashboard?.usage?.income === false,
        label: "Ingresos",
        data: trend.map((item) => Number(item.income || 0)),
        borderColor: cssVar("--green"),
        backgroundColor: cssVar("--green"),
        tension: 0.3,
      },
      {
        label: "Gastos",
        data: trend.map((item) => Number(item.expenses || 0)),
        borderColor: cssVar("--red"),
        backgroundColor: cssVar("--red"),
        tension: 0.3,
      },
    ],
  };
  if (state.charts.trend) {
    state.charts.trend.destroy();
  }
  state.charts.trend = new Chart(canvas, {
    type: "line",
    data,
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        x: { ticks: { color: textColor }, grid: { color: gridColor } },
        y: { ticks: { color: textColor, callback: (value) => (privacy.on ? "" : fmtMoney.format(value)) }, grid: { color: gridColor } },
      },
      plugins: {
        legend: { display: state.dashboard?.usage?.income !== false, position: "bottom", labels: { color: textColor } },
        tooltip: { callbacks: { label: (ctx) => `${ctx.dataset.label}: ${fmtMoney.format(ctx.parsed.y)}` } },
      },
    },
  });
}

function renderDashboardRecurring() {
  const summary = state.reports?.recurringSummary || {};
  const due = Number(summary.dueThisMonth || 0);
  const paid = Number(summary.paidThisMonth || 0);
  const pending = Number(summary.pendingThisMonth || 0);
  const monthlyEquivalent = Number(summary.monthlyEquivalent || 0);
  // Sin recurrentes no hay panel: no existe una pantalla donde agregarlos.
  $("dashboardRecurringPanel").hidden = !monthlyEquivalent && !due;
  if ($("dashboardRecurringPanel").hidden) return;
  const progress = due > 0 ? Math.round((paid / due) * 100) : 100;
  $("dashboardRecurringSummary").innerHTML = `
    <article class="report-bank-card">
      <div class="report-bank-card-head">
        <div>
          <strong>Recurrentes del mes</strong>
          <small>${progress}% pagado</small>
        </div>
        <div>
          <small>Pendiente</small>
          <span class="${pending > 0 ? "negative" : "positive"}">${fmtMoney.format(pending)}</span>
        </div>
      </div>
      <div class="report-mini-track">
        <div class="report-mini-fill" style="width:${Math.min(100, Math.max(0, progress))}%"></div>
      </div>
      <div class="report-bank-metrics">
        <span class="income"><small>Pagado</small>${fmtMoney.format(paid)}</span>
        <span class="expense"><small>Debido este mes</small>${fmtMoney.format(due)}</span>
        <span><small>Equivalente mensual</small>${fmtMoney.format(monthlyEquivalent)}</span>
      </div>
    </article>`;
}

const DUE_WINDOWS = [7, 15, 30];
const DUE_GROUP_LIMIT = 6;

function dueWindowDays() {
  const saved = Number(localStorage.getItem("finanzas-due-days"));
  return DUE_WINDOWS.includes(saved) ? saved : 15;
}

function dueViewAvailable(view) {
  // Un modulo oculto del menu (p. ej. Gastos de boda) no se abre desde el Dashboard.
  if (!view) return false;
  const nav = document.querySelector(`.nav-item[data-view="${view}"]`);
  return Boolean(nav && !nav.hidden);
}

function dueBadge(item) {
  if (item.overdue) return { top: String(-item.days), bottom: item.days === -1 ? "día atraso" : "días atraso", tone: "overdue" };
  if (item.days === 0) return { top: "Hoy", bottom: "vence", tone: "today" };
  return { top: String(item.days), bottom: item.days === 1 ? "día" : "días", tone: item.days <= 3 ? "soon" : "ok" };
}

function dueRowHtml(item) {
  const badge = dueBadge(item);
  const clickable = dueViewAvailable(item.view);
  const tag = clickable ? "button" : "div";
  const attrs = clickable ? `type="button" data-due-view="${escapeHtml(item.view)}" title="Abrir ${escapeHtml(item.sourceLabel)}"` : "";
  const amount = item.amount === null || item.amount === undefined
    ? item.usdBalance
      ? `<strong>${escapeHtml(fmtUsd.format(item.usdBalance))}</strong>`
      : `<strong class="due-amount-unknown">Monto sin definir</strong>`
    : `<strong>${fmtMoney.format(item.amount)}</strong>`;
  const note = item.amountNote ? `${escapeHtml(item.amountNote)} · ` : "";
  return `
    <${tag} class="due-row ${badge.tone}" ${attrs}>
      <span class="due-badge"><b>${escapeHtml(badge.top)}</b><small>${escapeHtml(badge.bottom)}</small></span>
      <span class="due-main">
        <strong>${escapeHtml(item.title)} <span class="due-tag">${escapeHtml(item.sourceLabel)}</span></strong>
        <small>${escapeHtml(item.subtitle || "")}${item.usdBalance ? ` · saldo ${escapeHtml(fmtUsd.format(item.usdBalance))}` : ""}</small>
      </span>
      <span class="due-amount">${amount}<small>${note}${escapeHtml(item.label)}</small></span>
    </${tag}>`;
}

function renderDueSoon() {
  const target = $("dashboardDueSoon");
  if (!target) return;
  const days = state.dueSoon?.windowDays || dueWindowDays();
  document.querySelectorAll("[data-due-days]").forEach((button) => {
    const active = Number(button.dataset.dueDays) === days;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });

  const items = state.dueSoon?.items || [];
  const overdue = items.filter((item) => item.overdue);
  const upcoming = items.filter((item) => !item.overdue);
  const total = (list) => list.reduce((sum, item) => sum + Number(item.amount || 0), 0);
  const withoutAmount = items.filter((item) => item.amount === null || item.amount === undefined).length;

  if (items.length === 0) {
    $("dueSoonSummary").innerHTML = "";
    target.innerHTML = `
      ${emptyState({ icon: "calendar", title: `Nada vence en los próximos ${days} días`, text: `Para que aparezcan tus pagos, indica el día de pago en tus tarjetas y préstamos${dueViewAvailable("houseView") ? ", y el día de vencimiento de la casa" : ""}.`, actions: [{ label: "Tarjetas y préstamos", type: "focus", target: "debtNewBtn" }, ...(dueViewAvailable("houseView") ? [{ label: "Gastos de la casa", type: "view", target: "houseView" }] : [])] })}`;
    return;
  }

  const chip = (tone, label, value, detail) => `
    <div class="due-chip ${tone}"><span>${label}</span><strong>${value}</strong>${detail ? `<small>${detail}</small>` : ""}</div>`;
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
  $("dueSoonSummary").innerHTML = [
    overdue.length ? chip("overdue", "Vencidos", fmtMoney.format(total(overdue)), plural(overdue.length, "pago", "pagos")) : "",
    chip("ok", `Próximos ${days} días`, fmtMoney.format(total(upcoming)), plural(upcoming.length, "pago", "pagos")),
    withoutAmount ? chip("muted", "Sin monto definido", String(withoutAmount), "no suman al total") : "",
  ].join("");

  const groups = [
    ["Vencidos", overdue],
    ["Esta semana", upcoming.filter((item) => item.days <= 7)],
    ["Más adelante", upcoming.filter((item) => item.days > 7)],
  ];
  const expanded = state.dueExpanded || (state.dueExpanded = {});
  target.innerHTML = groups
    .filter(([, list]) => list.length)
    .map(([title, list]) => {
      const open = expanded[title];
      const shown = open ? list : list.slice(0, DUE_GROUP_LIMIT);
      const hidden = list.length - shown.length;
      const toggle = list.length > DUE_GROUP_LIMIT
        ? `<button class="due-more" type="button" data-due-more="${title}">${open ? "Mostrar menos" : `Mostrar ${hidden} más`}</button>`
        : "";
      return `
      <h3 class="due-group-title">${title} <span>${list.length}</span></h3>
      ${shown.map(dueRowHtml).join("")}${toggle}`;
    })
    .join("");
}

document.addEventListener("click", (event) => {
  const windowButton = event.target.closest("[data-due-days]");
  if (windowButton) {
    localStorage.setItem("finanzas-due-days", windowButton.dataset.dueDays);
    loadDueSoon();
    return;
  }
  const more = event.target.closest("[data-due-more]");
  if (more) {
    const key = more.dataset.dueMore;
    state.dueExpanded = { ...state.dueExpanded, [key]: !state.dueExpanded?.[key] };
    renderDueSoon();
    return;
  }
  const row = event.target.closest("[data-due-view]");
  if (!row) return;
  // Lo que vence en Gastos y deudas son tarjetas y prestamos.
  if (row.dataset.dueView === "movementsView") setMovementsTab("deudas");
  document.querySelector(`.nav-item[data-view="${row.dataset.dueView}"]`)?.click();
});

function renderDashboardExtras() {
  if (state.dueSoon && $("summaryView")) renderDueSoon();
  if (!state.reports || !$("summaryView")) return;
  renderDashboardKpiExtras();
  renderDashboardLayout();
  renderDashboardCategoryChart();
  renderDashboardTrendChart();
  renderDashboardRecurring();
}

// «noviembre de 2026», para textos corridos.
function longMonthLabel(month) {
  const [year, number] = month.split("-").map(Number);
  return new Intl.DateTimeFormat("es-GT", { month: "long", year: "numeric" }).format(new Date(year, number - 1, 1));
}

function reportMonthLabel(month) {
  if (!month) return "";
  const [year, monthNumber] = month.split("-").map(Number);
  return new Intl.DateTimeFormat("es-GT", { month: "short" })
    .format(new Date(year, monthNumber - 1, 1))
    .replace(".", "");
}

function renderReportBreakdown(targetId, rows, emptyText) {
  const total = rows.reduce((sum, [, amount]) => sum + Math.abs(Number(amount || 0)), 0);
  $(targetId).innerHTML =
    rows.length === 0
      ? `<p class="empty">${emptyText}</p>`
      : rows
          .map(([label, amount]) => {
            const numericAmount = Number(amount || 0);
            const width = total ? Math.max(4, (Math.abs(numericAmount) / total) * 100) : 0;
            const tone = numericAmount >= 0 ? "positive" : "negative";
            return `
              <div class="report-breakdown-row">
                <div class="report-breakdown-head">
                  <span>${escapeHtml(label)}</span>
                  <strong class="${tone}">${fmtMoney.format(numericAmount)}</strong>
                </div>
                <div class="report-mini-track">
                  <div class="report-mini-fill ${tone}" style="width:${width}%"></div>
                </div>
              </div>`;
          })
          .join("");
}

function goalsCardsHtml(wedding, house) {
  const cards = [];
  if (wedding.hasData) {
    const progress = Math.round(Number(wedding.progress || 0) * 100);
    const tone = Number(wedding.available || 0) >= 0 ? "positive" : "negative";
    cards.push(`
      <article class="report-bank-card">
        <div class="report-bank-card-head">
          <div>
            <strong>Boda</strong>
            <small>${progress}% ejecutado del presupuesto</small>
          </div>
          <div>
            <small>Presupuesto disponible</small>
            <span class="${tone}">${fmtMoney.format(wedding.available || 0)}</span>
          </div>
        </div>
        <div class="report-mini-track">
          <div class="report-mini-fill" style="width:${Math.min(100, Math.max(0, progress))}%"></div>
        </div>
        <div class="report-bank-metrics">
          <span class="expense"><small>Gastado</small>${fmtMoney.format(wedding.spent || 0)}</span>
          <span class="income"><small>Pagado</small>${fmtMoney.format(wedding.paid || 0)}</span>
          <span><small>Pendiente</small>${fmtMoney.format(wedding.pending || 0)}</span>
        </div>
      </article>`);
  }
  if (house.hasData) {
    const movementLabel = Number(house.count || 0) === 1 ? "pago" : "pagos";
    cards.push(`
      <article class="report-bank-card">
        <div class="report-bank-card-head">
          <div>
            <strong>Pago de la casa</strong>
            <small>${house.count || 0} ${movementLabel} este mes</small>
          </div>
          <span class="positive">${fmtMoney.format(house.total || 0)}</span>
        </div>
      </article>`);
  }
  return cards;
}

function renderReportGoals(wedding, house) {
  const cards = goalsCardsHtml(wedding, house);
  $("reportGoalsPanel").hidden = cards.length === 0;
  $("reportGoalsSummary").innerHTML = cards.join("");
}

// El Dashboard se arma con lo que cada quien usa: lo que no tiene datos no se muestra.
function renderDashboardLayout() {
  const data = state.dashboard;
  if (!data?.usage) return;
  const usage = data.usage;
  const projects = (data.projects || []).filter((project) => dueViewAvailable(`project-${project.id}`));
  const started = usage.movements || usage.debts || usage.budget || usage.savings;
  const savings = started && (usage.savings || dueViewAvailable("savingsAccountView"));
  $("startCard").hidden = usage.movements || usage.debts || usage.budget;

  const visible = {
    income: usage.income,
    expense: started,
    savingsMonth: savings,
    savingsTotal: savings,
    available: usage.budget,
    net: usage.income,
    debt: usage.debts,
  };
  document.querySelectorAll("#dashboardKpis [data-kpi]").forEach((card) => {
    card.hidden = !visible[card.dataset.kpi];
  });
  $("dashboardKpis").hidden = !Object.values(visible).some(Boolean);
  $("initialBalanceRow").hidden = !data.initialBalance;
  $("setBudgetBtn").hidden = Boolean(data.initialBalance);

  $("dashboardDuePanel").hidden = !started && !projects.length && !(state.dueSoon?.items || []).length;
  $("dashboardBankPanel").hidden = !(data.byBank || []).length;

  const hasCategories = Boolean(state.reports?.byCategory?.length);
  const hasTrend = Boolean(state.reports?.trend?.some((item) => Number(item.income) || Number(item.expenses)));
  $("dashboardCategoryPanel").hidden = !hasCategories;
  $("dashboardTrendPanel").hidden = !hasTrend;
  $("dashboardCharts").hidden = !hasCategories && !hasTrend;
  $("dashboardCharts").classList.toggle("solo", hasCategories !== hasTrend);
  $("dashboardTrendTitle").textContent = usage.income ? "Ingresos vs gastos" : "Gastos por mes";

  renderDashboardSections(projects);
}

function renderDashboardSections(projects) {
  const money = (value) => fmtMoney.format(value || 0);
  const cards = projects.map((project) => {
    const hasBudget = Number(project.budget) > 0;
    const percent = Math.round((project.progress || 0) * 100);
    return `
      <button type="button" class="section-card" data-section-view="project-${project.id}">
        <span class="section-card-head">${projectIcon(project.icon)}<strong>${escapeHtml(project.name)}</strong><small>${hasBudget ? `${percent}%` : "Sin presupuesto"}</small></span>
        <span class="report-mini-track"><span class="report-mini-fill" style="width:${hasBudget ? Math.min(100, percent) : 0}%"></span></span>
        <span class="section-card-metrics">
          <span><small>Presupuesto</small>${hasBudget ? money(project.budget) : "—"}</span>
          <span><small>Pagado</small>${money(project.paid)}</span>
          <span><small>Pendiente</small>${money(project.pending)}</span>
        </span>
      </button>`;
  });
  const house = dueViewAvailable("houseView") ? state.reports?.house || {} : {};
  const extra = goalsCardsHtml(state.reports?.wedding || {}, house);
  const add = `
      <button type="button" class="section-card section-card-new" data-section-new>
        <strong>+ Nueva sección</strong>
        <small>Un viaje, una remodelación o el servicio del carro, con su presupuesto.</small>
      </button>`;
  $("dashboardSectionCards").innerHTML = [...cards, ...extra, add].join("");
}

// ---- Reportes: periodo, cuenta y categoría. El Dashboard sigue con el mes del encabezado (state.reports);
// esta pantalla tiene su propio reporte (state.reportView), que es también el que se exporta.
const reportFilters = { period: "", base: "", month: "", from: "", to: "", account: "", category: "" };
let reportRequest = 0;

// Primer y último día de un mes, contando meses desde el actual (-1 = mes pasado).
function monthRange(offset, count = 1) {
  const now = new Date();
  const year = now.getFullYear();
  const month = now.getMonth() + offset;
  return [todayLocalIso(new Date(year, month, 1)), todayLocalIso(new Date(year, month + count, 0))];
}

function reportRange() {
  const { period, month, from, to } = reportFilters;
  if (period === "last") return monthRange(-1);
  if (period === "three") return monthRange(-2, 3);
  // El año llega hasta este mes: compararlo completo con el pasado haría ver bajas que no existen.
  if (period === "year") return monthRange(-new Date().getMonth(), new Date().getMonth() + 1);
  if (period === "custom") return [from, to];
  if (period === "month" && month) {
    const [year, number] = month.split("-").map(Number);
    return [`${month}-01`, todayLocalIso(new Date(year, number, 0))];
  }
  return monthRange(0);
}

function reportQuery() {
  const [from, to] = reportRange();
  const { account, category } = reportFilters;
  return new URLSearchParams({ from, to, account, category }).toString();
}

// Al entrar se muestra el mes elegido en el resto del sistema.
function openReports() {
  const base = $("monthInput").value;
  if (base !== reportFilters.base) {
    const current = todayLocalIso().slice(0, 7);
    Object.assign(reportFilters, { base, month: base, period: !base || base === current ? "this" : "month" });
  }
  return loadReportView();
}

async function loadReportView() {
  renderReportFilters();
  const [from, to] = reportRange();
  const status = $("reportStatus");
  const problem = !from || !to ? "Elige las dos fechas." : from > to ? "La fecha «Desde» no puede ser después de «Hasta»." : "";
  const request = ++reportRequest;
  status.textContent = problem;
  $("exportReportPdfBtn").disabled = $("exportReportExcelBtn").disabled = Boolean(problem);
  if (problem) return;
  const query = reportQuery();
  try {
    const data = await api(`/api/reports?${query}`);
    if (request !== reportRequest) return;
    state.reportView = { ...data, query };
    renderReports();
  } catch (error) {
    if (request === reportRequest) status.textContent = readableError(error);
  }
}

function setReportFilter(changes) {
  Object.assign(reportFilters, changes);
  loadReportView();
}

function renderReportFilters() {
  const { period, month, from, to, account, category } = reportFilters;
  document.querySelectorAll("[data-report-period]").forEach((button) => {
    const active = button.dataset.reportPeriod === period;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  $("reportMonthField").hidden = period !== "month";
  $("reportFromField").hidden = $("reportToField").hidden = period !== "custom";
  $("reportMonth").value = month;
  // Mientras se escribe una fecha no se toca su campo.
  if (document.activeElement !== $("reportFrom")) $("reportFrom").value = from;
  if (document.activeElement !== $("reportTo")) $("reportTo").value = to;
  $("reportClearBtn").hidden = period === "this" && !account && !category;
}

document.querySelectorAll("[data-report-period]").forEach((button) => {
  button.addEventListener("click", () => {
    const period = button.dataset.reportPeriod;
    // «Otro mes» y «Elegir fechas» parten de lo que ya se está viendo.
    const [from, to] = reportRange();
    const changes = { period };
    if (period === "custom" && reportFilters.period !== "custom") Object.assign(changes, { from, to });
    if (period === "month" && reportFilters.period !== "month") changes.month = (to || todayLocalIso()).slice(0, 7);
    setReportFilter(changes);
  });
});
$("reportMonth").addEventListener("change", (event) => event.target.value && setReportFilter({ month: event.target.value }));
$("reportFrom").addEventListener("change", (event) => setReportFilter({ from: event.target.value }));
$("reportTo").addEventListener("change", (event) => setReportFilter({ to: event.target.value }));
$("reportAccount").addEventListener("change", (event) => setReportFilter({ account: event.target.value }));
$("reportCategory").addEventListener("change", (event) => setReportFilter({ category: event.target.value }));
$("reportClearBtn").addEventListener("click", () => setReportFilter({ period: "this", account: "", category: "" }));

// «Q 200.00 menos que en noviembre (-15%)»
function reportChangeText(metric, comparison, singleMonth) {
  const before = singleMonth ? `en ${longMonthLabel(comparison.previousMonth).replace(/ de \d+$/, "")}` : "en el periodo anterior";
  if (!comparison.hasData) return `Sin movimientos ${before}`;
  const delta = Number(metric.delta || 0);
  if (!delta) return `Igual que ${before}`;
  const percent = metric.percent === null ? "" : ` (${delta > 0 ? "+" : ""}${Math.round(metric.percent * 100)}%)`;
  return `${fmtMoney.format(Math.abs(delta))} ${delta > 0 ? "más" : "menos"} que ${before}${percent}`;
}

const REPORT_CARDS = {
  income: ["Ingresos", "income", 1],
  expenses: ["Gastos", "expense", -1],
  savings: ["Ahorro", "rate", 1],
  balance: ["Ingresos menos gastos", "balance", 1],
};

function reportExpenseRows(rows) {
  return rows
    .map(
      (item) => `
        <li>
          <span><strong>${escapeHtml(item.description)}</strong><small>${formatDisplayDate(item.date)} · ${escapeHtml(item.account)}</small></span>
          <b>${fmtMoney.format(item.amount)}</b>
        </li>`,
    )
    .join("");
}

function renderReportCategories(data) {
  const target = $("reportCategories");
  const open = new Set([...target.querySelectorAll("details[open]")].map((item) => item.dataset.category));
  const total = Number(data.summary.expenses || 0);
  const byCategory = {};
  data.expenses.forEach((item) => (byCategory[item.category] ||= []).push(item));
  target.innerHTML = data.byCategory.length
    ? data.byCategory
        .map(([name, amount]) => {
          const percent = total ? (amount / total) * 100 : 0;
          const rows = byCategory[name] || [];
          return `
            <details class="report-category" data-category="${escapeHtml(name)}" ${open.has(name) || data.category ? "open" : ""}>
              <summary>
                <span class="report-category-head">
                  <span>${escapeHtml(name)} <small>${rows.length} ${rows.length === 1 ? "gasto" : "gastos"}</small></span>
                  <span><strong>${fmtMoney.format(amount)}</strong><small>${percent > 0 && percent < 1 ? "menos de 1" : Math.round(percent)}%</small></span>
                </span>
                <span class="report-mini-track"><span class="report-mini-fill" style="width:${Math.max(1, percent)}%"></span></span>
              </summary>
              <ul tabindex="0" aria-label="Gastos de ${escapeHtml(name)}">${reportExpenseRows(rows)}</ul>
            </details>`;
        })
        .join("")
    : emptyState({ icon: "inbox", title: "Sin gastos en este periodo", text: "Prueba con otras fechas o quita los filtros." });
}

function renderReports() {
  const data = state.reportView;
  if (!data) return;
  const summary = data.summary;
  const comparison = data.comparison;

  // Solo lo que tiene movimientos; lo elegido se conserva aunque ya no tenga.
  for (const [id, values, selected, label] of [
    ["reportAccount", data.options.accounts, reportFilters.account, "Todas las cuentas"],
    ["reportCategory", data.options.categories, reportFilters.category, "Todas las categorías"],
  ]) {
    fillFilterSelect(id, [...values, selected], label);
    $(id).value = selected;
  }

  $("reportScope").textContent =
    `Del ${formatDisplayDate(data.start)} al ${formatDisplayDate(data.end)} · ${data.account || "Todas las cuentas"} · ${data.category || "Todas las categorías"}`;
  $("reportHeadline").textContent = data.headline.map((part) => (typeof part === "number" ? fmtMoney.format(part) : part)).join("");
  $("reportKpis").innerHTML = data.metrics
    .map((key) => {
      const [label, tone, good] = REPORT_CARDS[key];
      const delta = comparison.hasData ? Number(comparison[key].delta || 0) * good : 0;
      const share =
        key === "savings" && !data.filtered && summary.income > 0 && summary.savings > 0
          ? `<small>${Math.round(summary.savingsRate * 100)}% de tus ingresos</small>`
          : "";
      return `
        <article class="kpi ${tone}">
          <span>${label}</span>
          <strong>${fmtMoney.format(summary[key])}</strong>
          ${share}
          <em class="${delta > 0 ? "positive" : delta < 0 ? "negative" : ""}">${reportChangeText(comparison[key], comparison, data.singleMonth)}</em>
        </article>`;
    })
    .join("");
  $("reportCompared").textContent =
    `Se compara con el periodo del ${formatDisplayDate(comparison.start)} al ${formatDisplayDate(comparison.end)}.`;
  renderReportCategories(data);

  $("reportTrendHint").textContent = `Meses completos, los últimos ${data.trend.length}.`;
  $("reportTrendRows").innerHTML = [...data.trend]
    .reverse()
    .map(
      (item) => `
        <tr>
          <td>${longMonthLabel(item.month)}</td>
          <td class="money">${fmtMoney.format(item.income)}</td>
          <td class="money">${fmtMoney.format(item.expenses)}</td>
          <td class="money">${fmtMoney.format(item.savings)}</td>
          <td class="money">${fmtMoney.format(item.balance)}</td>
        </tr>`,
    )
    .join("");
  renderReportsTrendChart();

  $("reportBankPanel").hidden = $("reportAccountPanel").hidden = Boolean(data.account);
  $("reportBankSummary").innerHTML =
    data.byBank.length === 0
      ? emptyState({ icon: "bank", title: "Sin movimientos por banco", text: "No hay movimientos en este periodo." })
      : data.byBank
          .map((bank) => {
            const tone = Number(bank.net || 0) >= 0 ? "positive" : "negative";
            const movementLabel = Number(bank.count || 0) === 1 ? "movimiento" : "movimientos";
            return `
              <article class="report-bank-card">
                <div class="report-bank-card-head">
                  <div>
                    <strong>${escapeHtml(bank.bank)}</strong>
                    <small>${bank.count || 0} ${movementLabel}</small>
                  </div>
                  <span class="${tone}">${fmtMoney.format(bank.net || 0)}</span>
                </div>
                <div class="report-bank-metrics">
                  <span class="income"><small>Ingresos</small>${fmtMoney.format(bank.income || 0)}</span>
                  <span class="expense"><small>Gastos</small>${fmtMoney.format(bank.expenses || 0)}</span>
                  <span><small>Ahorro</small>${fmtMoney.format(bank.savings || 0)}</span>
                  <span><small>Transferencias</small>${fmtMoney.format(bank.transfers || 0)}</span>
                </div>
              </article>`;
          })
          .join("");
  renderReportBreakdown("reportAccountFlow", data.byAccount, "Sin movimientos por cuenta.");
  renderReportGoals(data.wedding, data.house);
  renderReportExpenses();
}

function renderReportExpenses() {
  const data = state.reportView;
  const body = $("reportTopExpenses");
  const rows = sortRows("reportExpenses", data.expenses, {
    date: (item) => item.date,
    description: (item) => item.description,
    category: (item) => item.category,
    account: (item) => item.account,
    amount: (item) => Number(item.amount),
  });
  const shown = paginate("reportExpenses", rows, body, renderReportExpenses, pagerSignature(data.query));
  body.innerHTML = shown.length
    ? shown
        .map(
          (expense) => `
            <tr>
              <td>${formatDisplayDate(expense.date)}</td>
              <td class="description">${escapeHtml(expense.description)}</td>
              <td>${escapeHtml(expense.category)}</td>
              <td>${escapeHtml(expense.account)}</td>
              <td class="money amount-expense">${fmtMoney.format(expense.amount)}</td>
            </tr>`,
        )
        .join("")
    : emptyRow(5, { icon: "inbox", title: "Sin gastos en este periodo", text: "Prueba con otras fechas o quita los filtros." });
}

function renderReportsTrendChart() {
  if (typeof Chart === "undefined" || state.activeReportTab !== "trends") return;
  const canvas = $("reportTrendCanvas");
  const trend = state.reportView?.trend || [];
  const labels = trend.map((item) => `${reportMonthLabel(item.month)}${trend.length > 6 ? ` ${item.month.slice(2, 4)}` : ""}`);
  const textColor = cssVar("--ink");
  const gridColor = cssVar("--line");
  const data = {
    labels,
    datasets: [
      {
        label: "Ingresos",
        data: trend.map((item) => Number(item.income || 0)),
        borderColor: cssVar("--green"),
        backgroundColor: cssVar("--green"),
        tension: 0.3,
      },
      {
        label: "Gastos",
        data: trend.map((item) => Number(item.expenses || 0)),
        borderColor: cssVar("--red"),
        backgroundColor: cssVar("--red"),
        tension: 0.3,
      },
    ],
  };
  if (state.charts.reportsTrend) {
    state.charts.reportsTrend.destroy();
  }
  state.charts.reportsTrend = new Chart(canvas, {
    type: "line",
    data,
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        x: { ticks: { color: textColor }, grid: { color: gridColor } },
        y: { ticks: { color: textColor, callback: (value) => (privacy.on ? "" : fmtMoney.format(value)) }, grid: { color: gridColor } },
      },
      plugins: {
        legend: { position: "bottom", labels: { color: textColor } },
        tooltip: { callbacks: { label: (ctx) => `${ctx.dataset.label}: ${fmtMoney.format(ctx.parsed.y)}` } },
      },
    },
  });
}

function setReportTab(tab) {
  state.activeReportTab = tab;
  document.querySelectorAll(".report-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.reportTab === tab);
  });
  document.querySelectorAll(".report-tab-panel").forEach((panel) => {
    panel.hidden = panel.dataset.reportTabPanel !== tab;
  });
  if (tab === "trends") renderReportsTrendChart();
}

document.querySelectorAll(".report-tab[data-report-tab]").forEach((btn) => {
  btn.addEventListener("click", () => setReportTab(btn.dataset.reportTab));
});

// Pestañas del Perfil: Mis datos / Apariencia / Acceso y seguridad / Respaldo
function setProfileTab(tab, focus = false) {
  document.querySelectorAll("[data-profile-tab]").forEach((btn) => {
    const active = btn.dataset.profileTab === tab;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
    btn.tabIndex = active ? 0 : -1;
    if (active && focus) btn.focus();
  });
  document.querySelectorAll("[data-profile-tab-panel]").forEach((panel) => {
    panel.hidden = panel.dataset.profileTabPanel !== tab;
    if (!panel.hidden) panel.setAttribute("aria-labelledby", `profileTab-${tab}`);
  });
  sessionStorage.setItem("finanzas-profile-tab", tab);
  if (tab === "cuentas" && state.meta.roles) loadCatalog();
}

// --- Pestañas de Gastos y deudas ---
function setMovementsTab(tab, focus = false) {
  const buttons = [...document.querySelectorAll("[data-movements-tab]")];
  if (!buttons.some((btn) => btn.dataset.movementsTab === tab)) tab = "gastos";
  buttons.forEach((btn) => {
    const active = btn.dataset.movementsTab === tab;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
    btn.tabIndex = active ? 0 : -1;
    if (active && focus) btn.focus();
  });
  // El formulario de deudas solo se ve en su pestaña y cuando se pidio abrirlo.
  document.querySelectorAll("[data-movements-panel]").forEach((panel) => {
    const closed = panel.id === "debtFormPanel" && !panel.dataset.open;
    panel.hidden = panel.dataset.movementsPanel !== tab || closed;
    if (!panel.hidden) panel.setAttribute("aria-labelledby", `movementsTab-${tab}`);
  });
  sessionStorage.setItem("finanzas-movements-tab", tab);
}

function showDebtForm(open) {
  $("debtFormPanel").dataset.open = open ? "1" : "";
  if (open) setMovementsTab("deudas");
  else $("debtFormPanel").hidden = true;
}

// Muestra la pestaña (y el formulario) donde esta un campo antes de llevar a la persona hasta el.
function revealMovementsField(field) {
  const panel = field.closest("[data-movements-panel]");
  if (!panel) return;
  if (panel.id === "debtFormPanel") showDebtForm(true);
  else setMovementsTab(panel.dataset.movementsPanel);
}

document.querySelectorAll("[data-movements-tab]").forEach((btn) => {
  btn.addEventListener("click", () => setMovementsTab(btn.dataset.movementsTab));
  btn.addEventListener("keydown", (event) => {
    const tabs = [...document.querySelectorAll("[data-movements-tab]")];
    let next = tabs.indexOf(btn);
    if (event.key === "ArrowRight") next += 1;
    else if (event.key === "ArrowLeft") next -= 1;
    else return;
    event.preventDefault();
    setMovementsTab(tabs[(next + tabs.length) % tabs.length].dataset.movementsTab, true);
  });
});
setMovementsTab(sessionStorage.getItem("finanzas-movements-tab") || "gastos");

// --- Cuentas y categorías propias ---
const CATALOG_LISTS = { accounts: "catalogAccounts", income: "catalogIncome", expense: "catalogExpense" };
const ROLE_SELECTS = { main: "roleMain", savings: "roleSavings", usd: "roleUsd" };

function renderCatalog(data) {
  state.catalog = data;
  Object.entries(CATALOG_LISTS).forEach(([kind, id]) => {
    $(id).innerHTML = data[kind]
      .map((name) => {
        const fixed = data.fixed.includes(name);
        const actions = fixed
          ? "<small>Fija</small>"
          : `<button class="ghost" type="button" data-catalog="rename">Renombrar</button>
             <button class="ghost" type="button" data-catalog="remove">Quitar</button>`;
        return `<li data-kind="${kind}" data-name="${escapeHtml(name)}"><span>${escapeHtml(name)}</span><div>${actions}</div></li>`;
      })
      .join("");
  });
  Object.entries(ROLE_SELECTS).forEach(([role, id]) => {
    $(id).innerHTML = optionList(data.accounts, data.roles[role]);
  });
  if (!accountForms.profileAccountForm) {
    mountAccountForm("profileAccountForm", {
      banks: data.banks,
      taken: () => state.catalog.accounts,
      onAdd: (names) =>
        changeCatalog({ action: "add", kind: "accounts", names }, names.length === 1 ? "Agregada." : "Se agregaron las dos cuentas."),
    });
  }
}

async function loadCatalog() {
  try {
    renderCatalog(await api("/api/catalog"));
  } catch (error) {
    console.error(error);
  }
}

// Los formularios, tablas y reportes usan las listas: se refrescan despues de cada cambio.
async function refreshAfterCatalog() {
  state.meta = await api("/api/meta");
  fillMetaSelects();
  await refreshAll();
}

async function changeCatalog(body, message) {
  try {
    renderCatalog(await profileRequest("/api/catalog", jsonRequest("POST", body)));
    await refreshAfterCatalog();
    if (message) toast(message);
    return true;
  } catch (error) {
    toast(error.errors?.form || readableError(error), { type: "error" });
    loadCatalog();
    return false;
  }
}

$("catalogPanel").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-catalog]");
  if (!button) return;
  const { kind, name } = button.closest("li").dataset;
  const what = kind === "accounts" ? "cuenta" : "categoría";
  if (button.dataset.catalog === "rename") {
    const newName = await askDialog({
      title: `Renombrar ${what}`,
      message: `«${name}». Tus movimientos también se actualizan.`,
      confirmLabel: "Guardar",
      input: name,
    });
    if (newName && newName !== name) changeCatalog({ action: "rename", kind, name, newName }, "Nombre actualizado.");
    return;
  }
  const accepted = await askDialog({
    title: `Quitar ${what}`,
    message: `¿Quitar «${name}» de tu lista? Los movimientos ya registrados no se borran.`,
    confirmLabel: "Quitar",
    danger: true,
  });
  if (accepted) changeCatalog({ action: "remove", kind, name }, "Quitado de la lista.");
});

document.querySelectorAll("form[data-catalog-add]").forEach((form) => {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const kind = form.dataset.catalogAdd;
    const name = form.elements.name.value.trim();
    if (!name) {
      toast("Escribe un nombre.", { type: "error" });
      return;
    }
    if (await changeCatalog({ action: "add", kind, name }, "Agregado.")) form.reset();
  });
});

Object.values(ROLE_SELECTS).forEach((id) => {
  $(id).addEventListener("change", () => {
    const roles = Object.fromEntries(Object.entries(ROLE_SELECTS).map(([role, select]) => [role, $(select).value]));
    changeCatalog({ action: "roles", roles }, "Cuentas principales actualizadas.");
  });
});

const BANK_INITIALS = {
  "Banco Industrial": "BI",
  Banrural: "BR",
  GYT: "GYT",
  BAC: "BAC",
  BAM: "BAM",
  "Banco Promerica": "PR",
  Bantrab: "BT",
  Ficohsa: "FC",
  CHN: "CHN",
};
// Iconos en static/bancos. Si un archivo no esta, la tarjeta se queda con las iniciales.
const BANK_ICONS = {
  "Banco Industrial": "banco-industrial.png",
  Banrural: "banrural.ico",
  GYT: "gyt.png",
  BAC: "bac.png",
  BAM: "bam.png",
  "Banco Promerica": "promerica.ico",
  Bantrab: "bantrab.png",
  Ficohsa: "ficohsa.ico",
  CHN: "chn.png",
};

// Una cuenta o tarjeta a la vez: que es, de que banco y en que moneda. Lo usan la bienvenida y el Perfil.
// onAdd(names) guarda y responde si se agregaron; taken() da los nombres que ya existen.
const accountForms = {};

function mountAccountForm(id, { banks, taken, onAdd }) {
  const host = $(id);
  const tile = (bank) => `
    <button class="bank-tile" type="button" data-bank="${escapeHtml(bank)}" aria-pressed="false">
      <span aria-hidden="true">${BANK_INITIALS[bank] || "+"}${BANK_ICONS[bank] ? `<img src="/bancos/${BANK_ICONS[bank]}" alt="" />` : ""}</span>
      ${escapeHtml(bank || "Otro banco")}
    </button>`;
  const pill = (type, name, value, label, checked) =>
    `<label><input type="${type}" name="${id}-${name}" value="${value}"${checked ? " checked" : ""} /><span>${label}</span></label>`;
  host.innerHTML = `
    <fieldset class="bank-row">
      <legend>¿Qué quieres agregar?</legend>
      <div class="bank-kinds">${pill("radio", "type", "cuenta", "Cuenta bancaria", true)}${pill("radio", "type", "tarjeta", "Tarjeta de crédito")}</div>
    </fieldset>
    <fieldset class="bank-row">
      <legend>¿De qué banco?</legend>
      <div class="bank-grid">${[...banks, ""].map(tile).join("")}</div>
      <input type="text" data-field="bank" maxlength="30" placeholder="Nombre del banco" aria-label="Nombre del otro banco" hidden />
    </fieldset>
    <div class="account-form-end">
      <fieldset class="bank-row" data-field="currency">
        <legend>¿En qué moneda?</legend>
        <div class="bank-kinds">${pill("checkbox", "currency", "GTQ", "Quetzales", true)}${pill("checkbox", "currency", "USD", "Dólares")}</div>
      </fieldset>
      <label class="bank-row account-form-name"><span>Nombre <small>(opcional)</small></span>
        <input type="text" data-field="name" maxlength="24" placeholder="Ej. Viaje, Sueldo" autocomplete="off" /></label>
    </div>
    <div class="account-form-foot">
      <p class="status" role="status"></p>
      <button class="ghost" type="button" data-add>Agregar</button>
    </div>`;
  const field = (name) => host.querySelector(`[data-field="${name}"]`);
  const value = (name) => host.querySelector(`input[name="${id}-${name}"]:checked`)?.value;
  const status = host.querySelector(".status");
  let bank = null; // "" es «Otro banco»
  let touched = false; // hay algo elegido que todavia no se agrega

  const say = (text, error = false) => {
    status.textContent = text;
    status.classList.toggle("error", error);
  };

  // {names} listos para agregar, o {error} con lo que falta.
  function read() {
    const card = value("type") === "tarjeta";
    if (bank === null) return { error: "Elige el banco." };
    const bankName = (bank || field("bank").value).replace(/\s+/g, " ").trim();
    if (!bankName) return { error: "Escribe el nombre del otro banco." };
    if (bankName.includes(" - ")) return { error: "Escribe solo el nombre del banco, sin « - »." };
    const name = field("name").value.replace(/\s+/g, " ").trim();
    if (/\b(usd|tarjeta)\b/i.test(name)) return { error: "Escribe el nombre sin «USD» ni «tarjeta»: eso se elige arriba." };
    let names;
    if (card) names = [`${bankName} - Tarjeta crédito${name ? ` ${name}` : ""}`];
    else {
      const currencies = [...host.querySelectorAll(`input[name="${id}-currency"]:checked`)].map((box) => box.value);
      if (!currencies.length) return { error: "Elige al menos una moneda." };
      names = currencies.map((currency) => `${bankName} - ${name || "Cuenta"}${currency === "USD" ? " USD" : ""}`);
    }
    const used = taken().map((item) => item.toLowerCase());
    const repeated = names.find((item) => used.includes(item.toLowerCase()));
    if (repeated) return { error: `Ya tienes «${repeated}». Si es otra, escríbele un nombre para distinguirla.` };
    return { names };
  }

  function refresh() {
    host.querySelectorAll(".bank-tile").forEach((item) => item.setAttribute("aria-pressed", String(item.dataset.bank === bank)));
    field("bank").hidden = bank !== "";
    field("currency").hidden = value("type") === "tarjeta";
    const { names } = read();
    say(touched && names ? `Se agregará: ${names.join(" y ")}` : "");
  }

  async function add() {
    const { names, error } = read();
    if (error) {
      say(error, true);
      return false;
    }
    if (!(await onAdd(names))) return false;
    // El banco queda elegido: lo normal es agregar otra cuenta del mismo.
    field("name").value = "";
    touched = false;
    refresh();
    return true;
  }

  host.addEventListener("click", (event) => {
    const chosen = event.target.closest(".bank-tile");
    if (chosen) {
      bank = chosen.dataset.bank;
      touched = true;
      refresh();
      if (!bank) field("bank").focus();
    } else if (event.target.closest("[data-add]")) add();
  });
  host.addEventListener("input", () => {
    touched = bank !== null;
    refresh();
  });
  // Enter en un campo agrega la cuenta; no envia la pantalla completa.
  host.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || !event.target.matches("input")) return;
    event.preventDefault();
    add();
  });
  // load/error no burbujean: se escuchan en la fase de captura.
  host.addEventListener("load", (event) => event.target.parentElement.classList.add("has-icon"), true);
  host.addEventListener("error", (event) => event.target.remove(), true);
  accountForms[id] = { add, pending: () => (touched ? read().names || null : null), unfinished: () => touched };
  refresh();
}

// Primera entrada de una cuenta nueva. Nada se guarda hasta «Guardar y empezar».
let setupAccounts = []; // {name, fixed}: fixed = ya estaba en la cuenta

async function openBankSetup() {
  if (!$("bankSetup").hidden) return;
  const data = await api("/api/catalog");
  setupAccounts = data.accounts.map((name) => ({ name, fixed: true }));
  $("setupSavings").value = "";
  mountAccountForm("setupAccountForm", {
    banks: data.banks,
    taken: () => setupAccounts.map((item) => item.name),
    onAdd: (names) => {
      setupAccounts.push(...names.map((name) => ({ name, fixed: false })));
      renderBankSetup();
      return true;
    },
  });
  renderBankSetup();
  $("bankSetup").hidden = false;
}

function renderBankSetup() {
  $("setupAccountList").innerHTML = setupAccounts
    .map(
      ({ name, fixed }) => `
      <li><span>${escapeHtml(name)}</span>${
        fixed ? "" : `<button type="button" data-setup-remove="${escapeHtml(name)}" aria-label="Quitar ${escapeHtml(name)}" title="Quitar">×</button>`
      }</li>`,
    )
    .join("");
  // Con una sola cuenta no hay nada que preguntar.
  const own = setupAccounts.map((item) => item.name).filter((name) => name !== "Efectivo" && !name.includes("Tarjeta cr"));
  const select = $("setupSavings");
  const chosen = select.value;
  $("setupSavingsField").hidden = own.length < 2;
  select.innerHTML = `<option value="">En ninguna en especial</option>${optionList(own, own.includes(chosen) ? chosen : null)}`;
  $("bankSetupStatus").textContent = "";
}

$("setupAccountList").addEventListener("click", (event) => {
  const button = event.target.closest("[data-setup-remove]");
  if (!button) return;
  setupAccounts = setupAccounts.filter((item) => item.name !== button.dataset.setupRemove);
  renderBankSetup();
});

async function saveBankSetup(skip) {
  if (!skip) {
    const form = accountForms.setupAccountForm;
    const pending = form.pending();
    if (pending) {
      // Lo elegido y no agregado se perderia sin avisar.
      const answer = await askDialog({
        title: "Falta agregar una cuenta",
        message: `Elegiste ${pending.join(" y ")}, pero no pulsaste «Agregar».`,
        confirmLabel: "Agregar y empezar",
        altLabel: "Empezar sin eso",
      });
      if (!answer || (answer !== "alt" && !(await form.add()))) return;
    } else if (form.unfinished()) {
      await form.add(); // muestra que le falta
      return;
    }
    if (!setupAccounts.some((item) => item.name !== "Efectivo")) {
      $("bankSetupStatus").textContent = "Agrega al menos una cuenta o tarjeta, o usa «Lo hago después».";
      return;
    }
  }
  const accounts = skip ? [] : setupAccounts.filter((item) => !item.fixed).map((item) => item.name);
  const savings = skip || $("setupSavingsField").hidden ? "" : $("setupSavings").value;
  if (await changeCatalog({ action: "setup", accounts, savings }, skip ? "" : "Tus cuentas quedaron listas.")) $("bankSetup").hidden = true;
}

$("bankSetupForm").addEventListener("submit", (event) => {
  event.preventDefault();
  saveBankSetup(false);
});
$("bankSetupSkip").addEventListener("click", () => saveBankSetup(true));
// Salir sin elegir: cierra la sesion; la pantalla vuelve a salir la proxima vez que entre.
$("bankSetupBack").addEventListener("click", () => $("logoutBtn").click());

document.querySelectorAll("[data-profile-tab]").forEach((btn) => {
  btn.addEventListener("click", () => setProfileTab(btn.dataset.profileTab));
  btn.addEventListener("keydown", (event) => {
    const tabs = [...document.querySelectorAll("[data-profile-tab]:not([hidden])")];
    const index = tabs.indexOf(btn);
    const next = { ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: tabs.length - 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setProfileTab(tabs[(next + tabs.length) % tabs.length].dataset.profileTab, true);
  });
});
setProfileTab(sessionStorage.getItem("finanzas-profile-tab") || "datos");

function exportReport(format) {
  const link = document.createElement("a");
  const extension = format === "pdf" ? "pdf" : "xlsx";
  // El nombre del archivo lo pone el servidor segun el periodo.
  link.href = `/api/reports/export?${reportQuery()}&format=${format}`;
  link.download = `reporte-financiero.${extension}`;
  link.hidden = true;
  document.body.appendChild(link);
  link.click();
  link.remove();
}

function ahorroMovementLabel(type) {
  // "Gasto" es la unica salida real de un ahorro; todo lo demas que puede quedar
  // vinculado (Ahorro, Transferencia de un Fondo, Venta USD) es dinero que entra.
  return type === "Gasto" ? "Salida" : "Entrada";
}

function updateAhorroFormFields() {
  const isFondo = $("ahorroType").value === "Fondo";
  document.querySelectorAll("#ahorroForm .ahorro-fondo-only").forEach((el) => {
    el.hidden = !isFondo;
  });
}

// Aportado en cada uno de los últimos 12 meses; los retiros no cuentan como aporte.
function savingsMonths(ahorro) {
  const types = ahorro.type === "Fondo" ? ["Transferencia"] : ["Ahorro", "Venta USD"];
  const today = new Date();
  return Array.from({ length: 12 }, (_, index) => {
    const date = new Date(today.getFullYear(), today.getMonth() - 11 + index, 1);
    const key = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`;
    const total = ahorro.movements
      .filter((movement) => types.includes(movement.type) && movement.date.startsWith(key))
      .reduce((sum, movement) => sum + Number(movement.amount || 0), 0);
    const name = date.toLocaleDateString("es-GT", { month: "long", year: "numeric" });
    return { total, name, current: index === 11 };
  });
}

function renderSavingsCalendar(ahorro) {
  const target = ahorro.type === "Fondo" ? Number(ahorro.monthly_target || 0) : 0;
  const months = savingsMonths(ahorro);
  const cells = months
    .map(({ total, name, current }) => {
      let tone = "";
      let detail = "sin aporte";
      if (total > 0) {
        tone = total >= target ? "on" : "partial";
        detail = `aporte de ${fmtMoney.format(total)}`;
      } else if (current) {
        tone = "now";
        detail = "aporte pendiente";
      }
      return `<i class="${tone}" title="${escapeHtml(`${name}: ${detail}`)}"></i>`;
    })
    .join("");
  const done = months.filter((month) => month.total > 0).length;
  return `
      <div class="month-grid" role="img" aria-label="Meses con aporte en los últimos 12: ${done}">${cells}</div>
      <div class="month-grid month-names" aria-hidden="true">${months.map((month) => `<span>${month.name[0].toUpperCase()}</span>`).join("")}</div>`;
}

function renderAhorroCard(ahorro) {
  const isFondo = ahorro.type === "Fondo";
  const subtitle = [
    isFondo ? "Fondo" : "Ahorro",
    ahorro.account,
    isFondo && ahorro.monthly_target ? `${fmtMoney.format(ahorro.monthly_target)} al mes` : "",
  ].filter(Boolean).join(" · ");
  return `
    <div class="goal-card savings-card" data-ahorro-id="${ahorro.id}">
      <div class="goal-card-head">
        <div>
          <p class="goal-name">${escapeHtml(ahorro.name)}</p>
          <span class="goal-tag">${escapeHtml(subtitle)}</span>
        </div>
        <span title="${escapeHtml(ahorro.bank)}">${renderBankLogo(ahorro.bank, "Q")}</span>
      </div>
      <p class="savings-balance">${fmtMoney.format(ahorro.current_balance)}</p>
      ${renderSavingsCalendar(ahorro)}
      <div class="goal-actions">
        <button class="table-action" type="button" data-ahorro-action="detail">Ver información</button>
        <button class="table-action success-text" type="button" data-ahorro-action="movement">${isFondo ? "Registrar aporte" : "Registrar movimiento"}</button>
      </div>
    </div>`;
}

function renderAhorros() {
  const data = state.ahorros || { ahorros: [] };
  const ahorros = data.ahorros || [];
  $("ahorroTotalKpi").textContent = fmtMoney.format(data.totalBalance || 0);
  $("dashboardSavingsTotalKpi").textContent = fmtMoney.format(data.totalBalance || 0);
  $("ahorroCountKpi").textContent = data.count || 0;
  $("ahorroType").innerHTML = optionList(data.types || AHORRO_TYPES, (data.types || AHORRO_TYPES)[0]);
  $("ahorroBank").innerHTML = optionList(data.banks || [], (data.banks || [])[0]);
  $("ahorroAccount").innerHTML = optionList(data.accounts || [], roleAccount("savings"));
  updateAhorroFormFields();
  $("ahorroCount").textContent =
    ahorros.length === 0 ? "Sin ahorros registrados." : `${ahorros.length} registrado${ahorros.length === 1 ? "" : "s"}.`;

  const query = normalizeSearch($("ahorroSearch").value);
  const filtered = ahorros.filter((ahorro) =>
    matchesSearch([ahorro.name, ahorro.type, ahorro.bank, ahorro.account, fmtMoney.format(ahorro.current_balance)], query),
  );

  const pagedAhorros = paginate("ahorros", filtered, $("ahorroGrid"), renderAhorros, pagerSignature(query));
  $("ahorroGrid").innerHTML =
    ahorros.length === 0
      ? emptyState({ icon: "savings", title: "Aún no tienes ahorros ni fondos", text: "Crea tu primera cuenta de ahorro o fondo para seguir su saldo y sus aportes.", actions: [{ label: "Crear ahorro", type: "focus", target: "ahorroForm:name", primary: true }] })
      : filtered.length === 0
        ? noResultsState("ahorros", "ahorroSearch")
        : pagedAhorros.map((ahorro) => renderAhorroCard(ahorro)).join("");

  renderDashboardKpiExtras();
}

function savingSaleRows() {
  const transactions = [
    ...(state.dashboard?.transactions || []),
    ...(state.dashboard?.savingsTransactions || []),
  ];
  return transactions.filter((tx) => tx.type === "Venta USD");
}

function renderSavingSales() {
  const rows = savingSaleRows();
  const sales = rows.reduce((sum, tx) => sum + Number(tx.amount || 0), 0);
  const usdSales = rows.reduce((sum, tx) => sum + Number(tx.usd_amount || 0), 0);
  $("usdSaleKpi").textContent = fmtMoney.format(sales);
  $("usdSaleUsdKpi").textContent = fmtUsd.format(usdSales);
  $("savingSaleCountKpi").textContent = rows.length;

  const query = normalizeSearch($("savingSaleSearch").value);
  const matchedRows = rows.filter((tx) =>
    matchesSearch(
      [tx.date, tx.type, tx.category, tx.account, tx.description, fmtMoney.format(tx.amount)],
      query,
    ),
  );
  const filteredRows = sortRows("savingSales", matchedRows, {
    date: (tx) => tx.date,
    type: (tx) => tx.type,
    category: (tx) => tx.category,
    account: (tx) => tx.account,
    description: (tx) => tx.description,
    amount: (tx) => Number(tx.amount || 0),
  });
  renderTableSummary("savingSaleSummary", matchedRows.length, rows.length, "ventas", [
    { label: "Total", value: fmtMoney.format(matchedRows.reduce((sum, tx) => sum + Number(tx.amount || 0), 0)), className: "amount-income" },
    { label: "USD", value: fmtUsd.format(matchedRows.reduce((sum, tx) => sum + Number(tx.usd_amount || 0), 0)) },
  ]);

  const pagedRows = paginate("savingSales", filteredRows, $("savingSaleBody"), renderSavingSales, pagerSignature(query));
  $("savingSaleBody").innerHTML =
    rows.length === 0
      ? emptyRow(7, { icon: "money", title: "Sin ventas de dólares en este mes", text: "Registra una venta con el formulario de arriba para llevar su seguimiento.", actions: [{ label: "Registrar venta", type: "focus", target: "manualForm:amount", primary: true }] })
      : filteredRows.length === 0
        ? emptyRow(7, { icon: "search", title: "No encontramos ventas", text: "Prueba con otra palabra.", actions: [{ label: "Limpiar búsqueda", type: "clear", target: "savingSaleSearch" }] })
        : pagedRows
          .map(
            (tx) => `
            <tr data-id="${tx.id}">
              <td>${escapeHtml(tx.date)}</td>
              <td>${escapeHtml(tx.type)}</td>
              <td>${escapeHtml(tx.category)}</td>
              <td>${escapeHtml(tx.account)}</td>
              <td class="description">${escapeHtml(tx.description)}</td>
              <td class="money ${amountClassForType(tx.type)}">${fmtMoney.format(tx.amount)}</td>
              <td class="actions-cell">
                <button class="table-action success-text" type="button" data-saving-action="view">Ver</button>
                <button class="table-action" type="button" data-saving-action="edit">Editar</button>
                ${
                  tx.attachment_path
                    ? `<button class="table-action success-text" type="button" data-saving-action="view-attachment" data-attachment-name="${escapeHtml(tx.attachment_name || "Boleta")}" data-attachment-mime="${escapeHtml(tx.attachment_mime || "")}">Ver boleta</button>
                       <button class="table-action" type="button" data-saving-action="attach">Cambiar</button>`
                    : `<button class="table-action" type="button" data-saving-action="attach">Adjuntar</button>`
                }
                <button class="table-action danger-text" type="button" data-saving-action="delete">Eliminar</button>
              </td>
            </tr>`,
          )
          .join("");
}

const IMPORT_TYPES = ["Ingreso", "Gasto", "Transferencia"];

// Una venta de dolares solo tiene sentido en la cuenta, con un monto en dolares.
function importTypes(row) {
  return !state.importDebtId && row.usd_amount ? [...IMPORT_TYPES, "Venta USD"] : IMPORT_TYPES;
}

// Como viene en el estado: codigo, descripcion y referencia.
function importDescription(row) {
  const code = row.code && row.description.startsWith(`${row.code} `) ? row.code : "";
  const text = code ? row.description.slice(code.length + 1) : row.description;
  return `${code ? `<span class="import-code" title="Código del banco">${escapeHtml(code)}</span> ` : ""}${escapeHtml(text)}${
    row.document ? `<small class="import-ref">Ref. ${escapeHtml(row.document)}</small>` : ""
  }`;
}

// El monto en la moneda del estado manda; los quetzales y el saldo van debajo.
function importAmount(row) {
  const format = row.usd_amount ? fmtUsd : fmtMoney;
  const main = format.format(row.usd_amount || row.amount);
  const gtq = row.usd_amount ? `<small class="import-sub">${fmtMoney.format(row.amount)}</small>` : "";
  const hasBalance = row.balance !== null && row.balance !== undefined;
  const balance = hasBalance ? `<small class="import-sub">Saldo ${format.format(row.balance)}</small>` : "";
  return `${main}${gtq}${balance}`;
}

function duplicateNote(row) {
  if (!row.duplicate) return "";
  // La descripcion de lo ya registrado puede traer montos: no se muestra en modo privacidad.
  const name = privacy.on ? row.duplicate.category : row.duplicate.description;
  const where = row.duplicate.file ? "también viene en el otro archivo" : row.duplicate.type;
  return `<small class="import-duplicate">Posible duplicado de «${escapeHtml(name)}» (${escapeHtml(where)})</small>`;
}

// El mismo monto sale de una cuenta y entra a otra: se sugiere, y la persona decide.
function transferNote(row) {
  if (row.transfer_match) return '<small class="import-transfer">Traslado entre tus cuentas</small>';
  if (!row.transfer) return "";
  return `<small class="import-transfer">¿Traslado con ${escapeHtml(row.transfer.account)}? <button type="button" data-import-action="transfer">Sí, es traslado</button></small>`;
}

function importCategories(type) {
  const { incomeCategories, expenseCategories, transferCategories } = state.meta;
  if (type === "Venta USD") return ["Venta USD"];
  if (type === "Ingreso") return incomeCategories;
  if (type === "Transferencia") return transferCategories;
  return expenseCategories;
}

function renderImports() {
  const importQuery = normalizeSearch($("importsSearch").value);
  const filteredImports = sortRows(
    "imports",
    state.imports.filter((row) =>
      matchesSearch(
        [
          row.date,
          row.account,
          row.description,
          row.document,
          row.suggested_type,
          row.suggested_category,
          fmtMoney.format(row.amount),
        ],
        importQuery,
      ),
    ),
    {
      date: (row) => row.date,
      description: (row) => row.description,
      type: (row) => row.suggested_type,
      category: (row) => row.suggested_category,
      amount: (row) => Number(row.amount || 0),
    },
  );

  const pagedImports = paginate("imports", filteredImports, $("importsBody"), renderImports, pagerSignature(importQuery));
  $("importsBody").innerHTML =
    state.imports.length === 0
      ? emptyRow(6, { icon: "inbox", title: "No hay movimientos por revisar", text: "Sube el estado de cuenta (PDF, Excel o CSV) y sus movimientos aparecerán aquí para revisarlos antes de registrarlos.", actions: [{ label: "Elegir archivo", type: "click", target: "fileInput", primary: true }] })
      : filteredImports.length === 0
        ? emptyRow(6, { icon: "search", title: "No encontramos movimientos", text: "Prueba con otra palabra.", actions: [{ label: "Limpiar búsqueda", type: "clear", target: "importsSearch" }] })
        : pagedImports
          .map(
            (row) => `
            <tr data-id="${row.id}"${row.duplicate ? ' class="is-duplicate"' : ""}>
              <td>${escapeHtml(row.date)}</td>
              <td class="description"><div class="import-text">${importDescription(row)}${row.remembered ? '<small class="import-remembered">Como tu corrección anterior</small>' : ""}${duplicateNote(row)}${transferNote(row)}</div></td>
              <td><select class="import-edit" data-import-field="suggested_type" aria-label="Tipo">${optionList(importTypes(row), row.suggested_type)}</select></td>
              <td><select class="import-edit" data-import-field="suggested_category" aria-label="Categoría">${optionList(importCategories(row.suggested_type), row.suggested_category)}</select></td>
              <td class="money ${amountClassForType(row.suggested_type)}">${importAmount(row)}</td>
              <td class="actions-cell">
                <button class="table-action danger-text" type="button" data-import-action="delete">Eliminar</button>
              </td>
            </tr>`,
          )
          .join("");
  renderImportTotals();
  renderImportWorkflow(filteredImports.length);
}

function renderImportWorkflow(filteredCount = state.imports.length) {
  const hasFile = Boolean($("fileInput")?.files?.length);
  const hasImports = state.imports.length > 0;
  $("importStepUpload").classList.toggle("active", !hasImports);
  $("importStepUpload").classList.toggle("done", hasImports);
  $("importStepReview").classList.toggle("active", hasImports);
  $("importStepReview").classList.toggle("done", false);
  $("importStepDone").classList.toggle("active", false);
  $("commitBtn").disabled = !hasImports;
  $("commitBtn").textContent = hasImports ? `Importar ${state.imports.length} registros` : "Importar registros";
  const account = hasImports ? state.imports[0].account : "";
  const card = (state.debts?.debts || []).find((debt) => String(debt.id) === String(state.importDebtId));
  const wrongCurrency = !state.importDebtId && !account.includes("USD") && state.imports.some((row) => row.usd_amount);
  $("importReviewSummary").textContent = hasImports
    ? `${filteredCount} de ${state.imports.length} movimientos listos para guardar en ${card ? card.name : account}.`
    : "Selecciona el archivo para revisar los movimientos antes de guardarlos.";
  $("importCurrencyWarning").hidden = !wrongCurrency;
  const duplicates = state.imports.filter((row) => row.duplicate).length;
  $("importDuplicateWarning").hidden = !duplicates;
  $("importDuplicateText").textContent =
    duplicates === 1
      ? "1 movimiento parece repetido: ya está registrado o viene en otro archivo."
      : `${duplicates} movimientos parecen repetidos: ya están registrados o vienen en otro archivo.`;
  $("importSkipDuplicates").textContent = duplicates === 1 ? "Omitir el repetido" : `Omitir los ${duplicates} repetidos`;
  const transfers = state.imports.filter((row) => row.transfer).length;
  $("importTransferWarning").hidden = !transfers;
  $("importTransferText").textContent =
    transfers === 1
      ? "1 movimiento parece un traslado entre tus cuentas. Como traslado no cuenta como ingreso ni gasto."
      : `${transfers} movimientos parecen traslados entre tus cuentas. Como traslado no cuentan como ingreso ni gasto.`;
  $("importMarkTransfers").textContent = transfers === 1 ? "Marcarlo como traslado" : `Marcar los ${transfers} como traslado`;
  $("importSubmitBtn").textContent = hasFile ? "Revisar archivo" : "Selecciona un archivo";
  $("cancelImportBtn").hidden = !hasFile && !hasImports;
}

function renderWedding() {
  const data = state.wedding;
  const progress = Math.min(data.progress || 0, 1);
  const progressText = `${Math.round(progress * 100)}%`;
  const owed = Math.max(Number(data.pending ?? Number(data.spent || 0) - Number(data.paid || 0)), 0);
  $("weddingDashBudget").textContent = fmtMoney.format(data.budget || 0);
  $("weddingDashSpent").textContent = fmtMoney.format(owed);
  $("weddingDashPaid").textContent = fmtMoney.format(data.paid || 0);
  $("weddingDashAvailable").textContent = fmtMoney.format(data.available || 0);
  $("weddingDashProgress").textContent = progressText;
  $("weddingDashBar").style.width = `${progress * 100}%`;

  $("weddingBudgetInput").value = data.budget || 0;
  $("weddingCategory").innerHTML = optionList(data.categories || [], "Lugar");

  const query = normalizeSearch($("weddingSearch").value);
  const expenses = (data.expenses || []).filter((expense) =>
    matchesSearch(
      [
        expense.date,
        expense.description,
        expense.category,
        expense.vendor,
        expense.status,
        fmtMoney.format(expense.amount),
        fmtMoney.format(expense.paid_amount),
        fmtMoney.format(expense.pending_amount),
        expense.attachment_name || "",
        expense.attachment_mime || "",
        expense.has_attachment ? "con archivo documento evidencia" : "sin archivo",
      ],
      query,
    ),
  );

  const pagedExpenses = paginate("wedding", expenses, $("weddingExpensesBody"), renderWedding, pagerSignature(query));
  $("weddingExpensesBody").innerHTML =
    data.expenses.length === 0
      ? emptyRow(9, { icon: "inbox", title: "Aún no hay gastos de boda", text: "Registra el primer gasto para empezar a seguir el presupuesto.", actions: [{ label: "Registrar gasto", type: "focus", target: "weddingExpenseForm:description", primary: true }] })
      : expenses.length === 0
        ? emptyRow(9, { icon: "search", title: "No encontramos gastos", text: "Prueba con otra palabra.", actions: [{ label: "Limpiar búsqueda", type: "clear", target: "weddingSearch" }] })
        : pagedExpenses
          .map((expense) => {
            const needsPayment = Number(expense.pending_amount) > 0;
            const receiptsTone = needsPayment ? "success-text" : "warning-text";
            const documentTone = expense.has_attachment ? "info-text" : "success-text";
            return `
            <tr data-wedding-expense-id="${expense.id}">
              <td>${escapeHtml(formatDisplayDate(expense.date))}</td>
              <td>${escapeHtml(expense.description)}</td>
              <td>${escapeHtml(expense.category)}</td>
              <td>${escapeHtml(expense.vendor || "-")}</td>
              <td class="money">${fmtMoney.format(expense.amount)}</td>
              <td class="money">${fmtMoney.format(expense.paid_amount)}</td>
              <td class="money">${fmtMoney.format(expense.pending_amount)}</td>
              <td><span class="pill ${statusClass(expense.status)}">${escapeHtml(expense.status)}</span></td>
              <td class="actions-cell">
                <button class="table-action" type="button" data-wedding-action="detail">Ver información</button>
                <button class="table-action ${receiptsTone}" type="button" data-wedding-action="view-receipts">Ver boleta</button>
                <button class="table-action ${documentTone}" type="button" data-wedding-action="document">Ver documento</button>
              </td>
            </tr>`;
          })
          .join("");
}

function renderWeddingPaymentHistory(expenseId) {
  const expense = (state.wedding.expenses || []).find((entry) => String(entry.id) === String(expenseId));
  const payments = expense?.payments || [];
  $("weddingPaymentHistory").innerHTML =
    payments.length === 0
      ? `<p class="wedding-payment-history-empty">Aún no hay abonos registrados para este gasto.</p>`
      : payments
          .map(
            (payment) => `
              <div class="wedding-payment-row" data-wedding-payment-id="${payment.id}">
                <div class="wedding-payment-row-main">
                  <strong>${fmtMoney.format(payment.amount)}</strong>
                  <small>${escapeHtml(formatDisplayDate(payment.date))}${payment.originAccount ? ` · ${escapeHtml(payment.originAccount)}` : ""}${payment.note ? ` · ${escapeHtml(payment.note)}` : ""}</small>
                </div>
                <div class="wedding-payment-row-actions">
                  ${
                    payment.has_attachment
                      ? `<button class="table-action success-text" type="button" data-payment-action="view-attachment" data-attachment-name="${escapeHtml(payment.attachment_name || "Boleta")}" data-attachment-mime="${escapeHtml(payment.attachment_mime || "")}">Ver</button>
                         <button class="table-action" type="button" data-payment-action="attachment">Cambiar</button>`
                      : `<button class="table-action" type="button" data-payment-action="attachment">Adjuntar</button>`
                  }
                  <button class="table-action warning-text" type="button" data-payment-action="edit">Editar</button>
                  <button class="table-action danger-text" type="button" data-payment-action="delete">Eliminar</button>
                </div>
              </div>`,
          )
          .join("");
}

function renderHouse() {
  const data = state.house || { payments: [] };
  const payments = data.payments || [];
  $("houseTotalKpi").textContent = fmtMoney.format(data.total || 0);
  $("houseCountKpi").textContent = data.count || 0;
  $("houseDueDayInput").value = data.dueDay ?? "";

  const query = normalizeSearch($("houseSearch").value);
  const matchedPayments = payments.filter((payment) =>
    matchesSearch(
      [
        payment.paymentDate,
        payment.description,
        fmtMoney.format(payment.amount),
        payment.account || "",
        payment.attachment_name || "",
        payment.has_attachment ? "con archivo documento evidencia" : "sin archivo",
      ],
      query,
    ),
  );
  const filtered = sortRows("house", matchedPayments, {
    date: (payment) => payment.paymentDate,
    description: (payment) => payment.description,
    amount: (payment) => Number(payment.amount || 0),
    account: (payment) => payment.account || "",
  });
  renderTableSummary("houseSummary", matchedPayments.length, payments.length, "pagos", [
    { label: "Total", value: fmtMoney.format(matchedPayments.reduce((sum, payment) => sum + Number(payment.amount || 0), 0)), className: "amount-expense" },
  ]);

  const pagedPayments = paginate("house", filtered, $("housePaymentsBody"), renderHouse, pagerSignature(query));
  $("housePaymentsBody").innerHTML =
    payments.length === 0
      ? emptyRow(6, { icon: "house", title: "Aún no hay pagos de casa en este mes", text: "Registra un pago con su comprobante. Si indicas el día de vencimiento, te avisaremos en el Dashboard.", actions: [{ label: "Registrar pago", type: "focus", target: "housePaymentForm:description", primary: true }, { label: "Indicar día de vencimiento", type: "focus", target: "houseDueDayInput" }] })
      : filtered.length === 0
        ? emptyRow(6, { icon: "search", title: "No encontramos pagos", text: "Prueba con otra palabra.", actions: [{ label: "Limpiar búsqueda", type: "clear", target: "houseSearch" }] })
        : pagedPayments
          .map(
            (payment) => `
            <tr data-house-payment-id="${payment.id}">
              <td>${escapeHtml(formatDisplayDate(payment.paymentDate))}</td>
              <td>${escapeHtml(payment.description)}</td>
              <td class="money">${fmtMoney.format(payment.amount)}</td>
              <td>${escapeHtml(payment.account || "—")}</td>
              <td>
                ${
                  payment.has_attachment
                    ? `<button class="table-action success-text" type="button" data-house-action="view-attachment" data-attachment-name="${escapeHtml(payment.attachment_name || "Archivo")}" data-attachment-mime="${escapeHtml(payment.attachment_mime || "")}">Ver</button>`
                    : `<span class="muted-text">Sin archivo</span>`
                }
              </td>
              <td class="actions-cell">
                <button class="table-action" type="button" data-house-action="attachment">${payment.has_attachment ? "Cambiar" : "Adjuntar"}</button>
                <button class="table-action danger-text" type="button" data-house-action="delete">Eliminar</button>
              </td>
            </tr>`,
          )
          .join("");
}

function debtDueInfo(debt) {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  if (debt.due_day) {
    // El día 31 vence el último día en los meses más cortos.
    const dueIn = (year, month) => new Date(year, month, Math.min(debt.due_day, new Date(year, month + 1, 0).getDate()));
    let due = dueIn(today.getFullYear(), today.getMonth());
    if (debt.balance_month && (debt.current_balance || debt.balance_usd)) {
      // Lo que falta pagar vence en el mes de su estado de cuenta, igual que en Próximos pagos.
      const [year, month] = debt.balance_month.split("-").map(Number);
      due = dueIn(year, month - 1);
    } else if (due < today) {
      due = dueIn(today.getFullYear(), today.getMonth() + 1);
    }
    const days = Math.round((due - today) / (1000 * 60 * 60 * 24));
    const dueLabel = formatDisplayDate(todayLocalIso(due));
    if (days < 0) return { label: `Venció el ${dueLabel}`, tone: "soon", days };
    if (days === 0) return { label: "Vence hoy", tone: "soon", days };
    if (days <= 5) return { label: `Vence en ${days} día${days === 1 ? "" : "s"} · ${dueLabel}`, tone: "soon", days };
    return { label: `Vence el ${dueLabel}`, tone: "ok", days };
  }
  if (debt.end_date) {
    const due = new Date(`${debt.end_date}T00:00:00`);
    const days = Math.round((due - today) / (1000 * 60 * 60 * 24));
    const dueLabel = formatDisplayDate(debt.end_date);
    if (days < 0) return { label: `Venció el ${dueLabel}`, tone: "soon", days };
    if (days === 0) return { label: "Vence hoy", tone: "soon", days };
    if (days <= 5) return { label: `Vence en ${days} día${days === 1 ? "" : "s"} · ${dueLabel}`, tone: "soon", days };
    return { label: `Vence el ${dueLabel}`, tone: "ok", days };
  }
  return { label: "Sin fecha de pago", tone: "none", days: null };
}

// Color de cada banco para la tarjeta que se dibuja cuando no hay una imagen propia.
const BANK_CARD_COLORS = {
  "Banco Industrial": ["#0b3d91", "#061f4d"],
  Banrural: ["#007a3d", "#00411f"],
  GYT: ["#12479c", "#0a2352"],
  BAC: ["#c8102e", "#6e0718"],
  BAM: ["#c2410c", "#6b2106"],
  "Banco Promerica": ["#0f6b3a", "#06371d"],
  Bantrab: ["#0369a1", "#0b2f4a"],
  Ficohsa: ["#00708c", "#003644"],
  CHN: ["#1d4e89", "#102a4c"],
};

function renderBankLogo(bank, fallback) {
  const icon = BANK_ICONS[bank];
  return `<span class="card-logo">${escapeHtml(BANK_INITIALS[bank] || fallback)}${icon ? `<img src="/bancos/${icon}" alt="" />` : ""}</span>`;
}

function renderCardFront(debt, flipped) {
  const open = `type="button" data-debt-action="toggle" aria-label="${escapeHtml(`Ver saldos de ${debt.name}`)}"${flipped ? " inert" : ""}`;
  if (debt.type !== "Tarjeta de credito") return renderLoanFront(debt, open);
  return `<button class="card-side card-face" ${open}>
      <span class="card-bank">
        ${renderBankLogo(debt.bank, "TC")}
        ${escapeHtml(debt.bank || "Tarjeta de crédito")}
      </span>
      <span class="card-chip" aria-hidden="true"></span>
      <span class="card-title">${escapeHtml(debt.name)}</span>
    </button>`;
}

// Préstamos y otros pagos no se ven como tarjetas de banco: ficha clara con su línea de tiempo.
function renderLoanFront(debt, open) {
  const isLoan = debt.type === "Prestamo";
  const kind = isLoan ? "Préstamo" : "Otro pago";
  const due = debtDueInfo(debt);
  let progress;
  if (debt.start_date && debt.end_date && debt.end_date > debt.start_date) {
    // La línea es de tiempo: cuánto ha pasado entre el inicio y el final (lo pagado va al reverso).
    const start = new Date(`${debt.start_date}T00:00:00`);
    const end = new Date(`${debt.end_date}T00:00:00`);
    const pct = Math.round(Math.min(1, Math.max(0, (new Date() - start) / (end - start))) * 100);
    progress = `
        <span class="timeline" aria-hidden="true">
          <span class="timeline-fill" style="width:${pct}%"></span>
          <span class="timeline-end"></span>
          <span class="timeline-now" style="left:${pct}%"></span>
        </span>
        <span class="timeline-dates">
          <span>Inicio<strong>${escapeHtml(formatDisplayDate(debt.start_date))}</strong></span>
          <span>Finaliza<strong>${escapeHtml(formatDisplayDate(debt.end_date))}</strong></span>
        </span>`;
  } else {
    const paid = Math.round((debt.progress || 0) * 100);
    progress = `
        <span class="timeline" aria-hidden="true"><span class="timeline-fill" style="width:${paid}%"></span></span>
        <span class="timeline-dates">
          <span>Pagado<strong>${paid}%</strong></span>
          ${debt.end_date ? `<span>Finaliza<strong>${escapeHtml(formatDisplayDate(debt.end_date))}</strong></span>` : ""}
        </span>`;
  }
  // Si la cuota está por vencer se avisa aquí; si no, solo se recuerda el día.
  const foot = due.tone !== "soon" && debt.due_day ? `Cuota el día ${debt.due_day} de cada mes` : due.label;
  return `<button class="card-side card-face loan-face" ${open}>
      <span class="loan-head">
        <span>
          <span class="loan-name">${escapeHtml(debt.name)}</span>
          <span class="loan-kind">${escapeHtml([kind, debt.bank].filter(Boolean).join(" · "))}</span>
        </span>
        ${renderBankLogo(debt.bank, "Q")}
      </span>
      <span class="loan-progress">${progress}</span>
      <span class="loan-foot ${due.tone}">${escapeHtml(foot)}</span>
    </button>`;
}

// Reverso de la tarjeta: lo del día a día; el resto está en «Información».
function renderCardBack(debt, flipped) {
  const isCard = debt.type === "Tarjeta de credito";
  const due = debtDueInfo(debt);
  const pct = Math.round(((isCard ? debt.utilization : debt.progress) || 0) * 100);
  const barColor = !isCard ? "#4ade80" : pct >= 70 ? "#f87171" : pct >= 30 ? "#fbbf24" : "#4ade80";
  const row = (label, values) =>
    values.some(Boolean) ? `<div><span>${label}</span><strong>${escapeHtml(values.filter(Boolean).join(" · "))}</strong></div>` : "";
  const money = (value) => (value ? fmtMoney.format(value) : "");
  const rows = isCard
    ? [
        row(debt.carried_from ? `Por pagar (de ${reportMonthLabel(debt.carried_from)})` : "Por pagar", [fmtMoney.format(debt.current_balance), debt.balance_usd ? fmtUsd.format(debt.balance_usd) : ""]),
        row("Disponible", [
          debt.available !== null ? fmtMoney.format(debt.available) : "",
          debt.available_usd !== null ? fmtUsd.format(debt.available_usd) : "",
        ]),
        debt.utilization !== null ? row("Utilización", [`${pct}%`]) : "",
      ]
    : [
        row("Saldo", [fmtMoney.format(debt.current_balance)]),
        row("Cuota mensual", [debt.type === "Prestamo" ? money(debt.monthly_payment) : ""]),
        row("Próximo pago", [debt.type === "Prestamo" && debt.due_day ? due.label : ""]),
        row("Monto a pagar", [debt.type === "Prestamo" ? "" : money(debt.original_amount)]),
        row("Tasa anual", [debt.interest_rate ? `${debt.interest_rate}%` : ""]),
        row("Pagado", [`${pct}%`]),
      ];
  return `
    <div class="card-side card-back"${flipped ? "" : " inert"}>
      <div class="card-back-head">
        <strong>${escapeHtml(debt.name)}</strong>
        <button class="card-back-close" type="button" data-debt-action="toggle" aria-label="Voltear la tarjeta">&#8635;</button>
      </div>
      <div class="card-data">${rows.join("")}</div>
      <div class="card-usage"><div style="width:${Math.min(100, pct)}%;background:${barColor};"></div></div>
      ${isCard ? `<span class="card-due ${due.tone}">${escapeHtml(due.label)}</span>` : ""}
      <div class="card-actions">
        <button type="button" data-debt-action="detail">Información</button>
        <button type="button" data-debt-action="pay">Pagar</button>
        ${isCard ? `<button type="button" data-debt-action="import">Importar</button>` : ""}
      </div>
    </div>`;
}

// Cada deuda se ve como una tarjeta: al hacer clic gira y muestra sus saldos.
function renderDebtCard(debt) {
  const flipped = state.openDebtCards.has(String(debt.id));
  const [from, to] = BANK_CARD_COLORS[debt.bank] || ["#475569", "#1e293b"];
  return `
    <div class="wallet-card${flipped ? " flipped" : ""}" data-debt-id="${debt.id}" style="--card-a:${from};--card-b:${to};">
      <div class="card-flip">
        ${renderCardFront(debt, flipped)}
        ${renderCardBack(debt, flipped)}
      </div>
    </div>`;
}

function renderDebts() {
  const data = state.debts || { debts: [] };
  const debts = data.debts || [];
  $("debtTotalKpi").textContent = fmtMoney.format(data.totalDebt || 0);
  $("dashboardDebtKpi").textContent = fmtMoney.format(data.totalDebt || 0);
  $("debtBank").innerHTML = optionList(data.banks || [], (data.banks || [])[0]);
  $("debtPaymentAccount").innerHTML = optionList(data.accounts || [], (data.accounts || [])[0]);
  updateDebtFormFields();

  $("debtCount").textContent =
    debts.length === 0 ? "Sin deudas registradas." : `${debts.length} registrada${debts.length === 1 ? "" : "s"}.`;

  const query = normalizeSearch($("debtSearch").value);
  const filtered = debts.filter((debt) =>
    matchesSearch([debt.name, debt.type, debt.bank, fmtMoney.format(debt.current_balance)], query),
  );

  const pagedDebts = paginate("debts", filtered, $("debtGrid"), renderDebts, pagerSignature(query));
  $("debtGrid").innerHTML =
    debts.length === 0
      ? emptyState({ icon: "card", title: "Aún no tienes deudas ni tarjetas", text: "Agrega una tarjeta o un préstamo con su día de pago y te avisaremos de sus vencimientos en el Dashboard.", actions: [{ label: "Agregar tarjeta o préstamo", type: "focus", target: "debtForm:name", primary: true }] })
      : filtered.length === 0
        ? noResultsState("deudas", "debtSearch")
        : pagedDebts.map((debt) => renderDebtCard(debt)).join("");
}

function renderDebtPaymentHistory(debtId) {
  const debt = (state.debts.debts || []).find((entry) => String(entry.id) === String(debtId));
  const payments = debt?.payments || [];
  $("debtPaymentHistory").innerHTML =
    payments.length === 0
      ? `<p class="wedding-payment-history-empty">Aún no hay pagos registrados para esta deuda.</p>`
      : payments
          .map(
            (payment) => `
              <div class="wedding-payment-row" data-debt-payment-id="${payment.id}">
                <div class="wedding-payment-row-main">
                  <strong>${payment.currency === "USD" ? fmtUsd.format(payment.amount) : fmtMoney.format(payment.amount)}</strong>
                  <small>${escapeHtml(formatDisplayDate(payment.date))}${payment.currency === "USD" && payment.exchangeRate ? ` · TC ${payment.exchangeRate.toFixed(4)}` : ""}${payment.note ? ` · ${escapeHtml(payment.note)}` : ""}</small>
                </div>
                <div class="wedding-payment-row-actions">
                  ${
                    payment.has_attachment
                      ? `<button class="table-action success-text" type="button" data-debt-payment-action="view-attachment" data-attachment-name="${escapeHtml(payment.attachment_name || "Boleta")}" data-attachment-mime="${escapeHtml(payment.attachment_mime || "")}">Ver</button>
                         <button class="table-action" type="button" data-debt-payment-action="attachment">Cambiar</button>`
                      : `<button class="table-action" type="button" data-debt-payment-action="attachment">Adjuntar</button>`
                  }
                </div>
              </div>`,
          )
          .join("");
}

function updateDebtFormFields() {
  const type = $("debtType").value;
  const isCard = type === "Tarjeta de credito";
  const isLoan = type === "Prestamo";
  const isOther = type === "Otro pago";
  document.querySelectorAll("#debtForm .debt-card-only").forEach((el) => {
    el.hidden = !isCard;
  });
  document.querySelectorAll("#debtForm .debt-loan-only").forEach((el) => {
    el.hidden = !isLoan;
  });
  document.querySelectorAll("#debtForm .debt-card-loan-only").forEach((el) => {
    el.hidden = isOther;
  });
  document.querySelectorAll("#debtForm .debt-loan-other-only").forEach((el) => {
    el.hidden = isCard;
  });
  const form = $("debtForm");
  const hasLimit = (name) => Number(form.elements[name].value) > 0;
  $("debtAmountLabel").textContent = isCard
    ? (hasLimit("creditLimit") ? "Saldo disponible" : "Saldo actual")
    : isOther ? "Monto a pagar" : "Monto del préstamo";
  $("debtAmountUsdLabel").textContent = hasLimit("creditLimitUsd") ? "Saldo disponible $" : "Saldo actual $";
  $("debtEndDateLabel").textContent = isOther ? "Fecha límite de pago" : "Fecha fin del préstamo";
}

// El límite en dólares de una tarjeta se calcula siempre a este cambio.
const CARD_USD_RATE = 8;
const CARD_AMOUNT_FIELDS = [
  { limit: "creditLimit", field: "originalAmount", key: "original", paid: "paid" },
  { limit: "creditLimitUsd", field: "originalAmountUsd", key: "originalUsd", paid: "paidUsd" },
];
// Deuda del mes del registro abierto en el formulario (lo que se guarda) y lo ya abonado.
let cardDebt = { original: "", originalUsd: "", paid: 0, paidUsd: 0 };

// Con límite, el campo muestra lo disponible; sin límite, lo que se debe.
function syncCardAmounts() {
  const form = $("debtForm");
  if (form.elements.type.value === "Tarjeta de credito") {
    CARD_AMOUNT_FIELDS.forEach(({ limit, field, key, paid }) => {
      const max = Number(form.elements[limit].value);
      const owed = Math.max(Number(cardDebt[key]) - cardDebt[paid], 0);
      form.elements[field].value = max > 0 ? Math.max(max - owed, 0).toFixed(2) : cardDebt[key];
    });
  }
  updateDebtFormFields();
}

function readCardAmount({ limit, field, key, paid }) {
  const form = $("debtForm");
  if (form.elements.type.value !== "Tarjeta de credito") return;
  const max = Number(form.elements[limit].value);
  const typed = form.elements[field].value;
  if (max > 0) {
    const owed = typed === "" ? 0 : Math.max(max - Number(typed), 0);
    cardDebt[key] = Math.round((owed + cardDebt[paid]) * 100) / 100;
  } else {
    cardDebt[key] = typed;
  }
}

$("debtForm").elements.creditLimit.addEventListener("input", (event) => {
  const limit = Number(event.target.value);
  $("debtForm").elements.creditLimitUsd.value = limit > 0 ? (limit / CARD_USD_RATE).toFixed(2) : "";
  syncCardAmounts();
});
$("debtForm").elements.creditLimitUsd.addEventListener("input", syncCardAmounts);
CARD_AMOUNT_FIELDS.forEach((amount) => {
  $("debtForm").elements[amount.field].addEventListener("input", () => readCardAmount(amount));
});

function formatDisplayDate(value) {
  if (!value) return "-";
  const [year, month, day] = value.split("-");
  return `${day}/${month}/${year}`;
}

function statusClass(status) {
  return {
    Pagado: "paid",
    Recibido: "paid",
    Abonado: "partial",
    Pendiente: "pending",
  }[status] || "pending";
}

function updateManualDefaults() {
  $("manualAccount").innerHTML = optionList(state.meta.accounts, roleAccount("usd"));
  $("cashExpenseCategory").innerHTML = optionList(state.meta.expenseCategories, "Otros gastos");
}

function calculateGtqFromUsd() {
  const form = $("manualForm");
  const usd = Number(form.elements.usdAmount.value || 0);
  const rate = Number(form.elements.exchangeRate.value || 0);
  if (usd > 0 && rate > 0) {
    form.elements.amount.value = (usd * rate).toFixed(2);
  }
}

// Secciones del sistema a las que se les puede cambiar el nombre o quitar del menu.
const EDITABLE_VIEWS = ["savingsAccountView", "savingsView", "jobsView", "houseView"];
// Las principales siempre estan en el menu, con su nombre.
const FIXED_VIEWS = ["summaryView", "movementsView", "reportsView"];

function setActiveView(viewId) {
  state.activeView = viewId;
  $("viewActions").hidden = !EDITABLE_VIEWS.includes(viewId);
  const project = (state.projects || []).find((item) => `project-${item.id}` === viewId);
  const sectionId = project ? "projectView" : viewId;
  document.querySelectorAll(".view-section").forEach((section) => {
    section.classList.toggle("active", section.id === sectionId);
  });
  document.querySelectorAll(".nav-item").forEach((button) => {
    button.classList.toggle("active", button.dataset.view === viewId);
  });
  const titles = {
    summaryView: ["Dashboard", "Resumen de lo que llevas registrado."],
    movementsView: ["Gastos y deudas", "Gastos del mes, tarjetas, préstamos e importación de estados de cuenta."],
    savingsAccountView: ["Ahorros", "Tus cuentas de ahorro y fondos, y su saldo actual."],
    savingsView: ["Venta dólares", "Seguimiento de ventas USD registradas manualmente."],
    jobsView: ["Trabajos", "Lo que te paga cada empresa: sueldo mensual, aguinaldo, bono 14 y más."],
    weddingView: ["Gastos de boda", "Presupuesto, abonos y proveedores del evento."],
    houseView: ["Gastos de la casa", "Control de pagos, documentos y evidencias de la casa."],
    reportsView: ["Reportes", "Elige el periodo y mira en qué se fue tu dinero."],
    profileView: ["Mi perfil", "Tus datos, la apariencia del sistema, tu acceso y tus respaldos."],
  };
  if (viewId === "profileView") loadBackups();
  if (viewId === "reportsView") openReports();
  // Al volver al Dashboard se piden sus datos: pudo crearse una seccion o un primer registro.
  if (viewId === "summaryView" && state.dashboard) Promise.all([loadDashboard(), loadReports()]);
  state.projectId = project?.id ?? null;
  if (project) openProject();
  const [title, subtitle] = project
    ? [project.name, "Presupuesto, gastos y abonos de este proyecto."]
    : titles[viewId] || titles.summaryView;
  $("viewTitle").textContent = state.profile?.preferences?.viewLabels?.[viewId]?.name || title;
  $("viewSubtitle").textContent = subtitle;
  // El perfil no depende del mes y Reportes tiene su propio periodo: se oculta el selector.
  document.querySelector(".page-heading .month-picker").hidden = ["profileView", "reportsView"].includes(viewId) || Boolean(project);
  $("profileChip").classList.toggle("active", viewId === "profileView");
}

function bindNavigation() {
  document.querySelectorAll(".nav-item").forEach((button) => {
    button.addEventListener("click", () => setActiveView(button.dataset.view));
  });
  document.querySelectorAll("[data-view-shortcut]").forEach((button) => {
    button.addEventListener("click", () => setActiveView(button.dataset.viewShortcut));
  });
}

function syncSelectedFileName() {
  const input = $("fileInput");
  const file = input.files?.[0];
  $("selectedFileName").textContent = file ? file.name : "o haz clic para seleccionar el archivo PDF, Excel o CSV";
  $("dropzoneTitle").textContent = file ? "Archivo listo para revisar" : "Arrastra tu estado de cuenta aquí";
  renderImportWorkflow();
}

function guessBankFromFileName(fileName) {
  const name = normalizeSearch(fileName);
  if (name.includes("banrural")) return "Banrural";
  if (name.includes("bac")) return "BAC";
  if (name.includes("banco industrial") || /\bbi\b/.test(name)) return "Banco Industrial";
  if (name.includes("gyt") || name.includes("g&t") || name.includes("continental")) return "GYT";
  return "";
}

function updateImportAccountForBank() {
  const bank = $("bankSelect").value;
  // La primera cuenta del usuario en ese banco (prefiere la de ahorro).
  const own = state.meta.accounts.filter((account) => account.startsWith(`${bank} - `));
  const card = state.importDebtId ? own.find((account) => account.includes("Tarjeta cr")) : null;
  const preferred = card || own.find((account) => account.includes("Cuenta ahorro")) || own.find((account) => !account.includes("Tarjeta")) || own[0];
  if (preferred) {
    $("accountSelect").innerHTML = optionList(state.meta.accounts, preferred);
  }
}

function bindImportUploader() {
  const dropzone = $("importDropzone");
  const fileInput = $("fileInput");
  const bankSelect = $("bankSelect");

  fileInput.addEventListener("change", () => {
    const guessedBank = guessBankFromFileName(fileInput.files?.[0]?.name || "");
    // El nombre del archivo no cambia la cuenta que la persona ya eligió.
    if (guessedBank && (state.importDebtId || !$("accountSelect").value)) {
      bankSelect.value = guessedBank;
      updateImportAccountForBank();
      syncImportRate();
    }
    syncSelectedFileName();
  });

  bankSelect.addEventListener("change", updateImportAccountForBank);

  ["dragenter", "dragover"].forEach((eventName) => {
    dropzone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropzone.classList.add("drag-over");
    });
  });

  ["dragleave", "drop"].forEach((eventName) => {
    dropzone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropzone.classList.remove("drag-over");
    });
  });

  dropzone.addEventListener("drop", (event) => {
    const file = event.dataTransfer.files?.[0];
    if (!file) return;
    const transfer = new DataTransfer();
    transfer.items.add(file);
    fileInput.files = transfer.files;
    fileInput.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

// Reemplaza a confirm() y prompt() del navegador. Devuelve el texto escrito (o true) al aceptar y null al cancelar.
function askDialog({ title, message, confirmLabel = "Aceptar", danger = false, input = null, label = "Nuevo nombre", altLabel = "" }) {
  const dialog = $("askDialog");
  const asksText = input !== null;
  $("askTitle").textContent = title;
  $("askMessage").textContent = message;
  $("askOk").textContent = confirmLabel;
  $("askOk").className = danger ? "danger" : "primary";
  $("askAlt").textContent = altLabel; // segunda respuesta posible: devuelve "alt"
  $("askAlt").hidden = !altLabel;
  dialog.classList.toggle("is-danger", danger);
  $("askField").hidden = !asksText;
  $("askLabel").textContent = label;
  $("askInput").required = asksText;
  $("askInput").value = input ?? "";
  dialog.returnValue = ""; // Escape cierra sin valor: cuenta como cancelar
  dialog.showModal();
  if (asksText) $("askInput").select();
  else $("askCancel").focus();
  return new Promise((resolve) => {
    dialog.addEventListener(
      "close",
      () => resolve(dialog.returnValue === "alt" ? "alt" : dialog.returnValue !== "ok" ? null : asksText ? $("askInput").value.trim() : true),
      { once: true },
    );
  });
}
$("askForm").addEventListener("submit", (event) => {
  event.preventDefault();
  $("askDialog").close("ok");
});
$("askCancel").addEventListener("click", () => $("askDialog").close());
$("askAlt").addEventListener("click", () => $("askDialog").close("alt"));
// Un clic fuera de la ventana (sobre el fondo oscuro) tambien cancela.
$("askDialog").addEventListener("mousedown", (event) => {
  if (event.target === event.currentTarget) event.currentTarget.close();
});

function openModal(id) {
  $(id).hidden = false;
}

function closeModals() {
  document.querySelectorAll(".modal").forEach((modal) => {
    modal.hidden = true;
  });
  state.deleteTransactionId = null;
  state.deleteTransactionIds = [];
  state.weddingAttachmentExpenseId = null;
  state.weddingAttachmentPaymentId = null;
  state.weddingDetailExpenseId = null;
  state.weddingAttachmentViewerExpenseId = null;
  state.houseAttachmentPaymentId = null;
  state.debtPaymentDebtId = null;
  state.debtAttachmentPaymentId = null;
  state.debtDetailDebtId = null;
  state.importDebtId = null;
  state.ahorroDetailAhorroId = null;
  state.ahorroMovementAhorroId = null;
  state.jobPaymentJobId = null;
  state.jobAttachmentPaymentId = null;
  state.jobDepositPaymentId = null;
  if ($("weddingAttachmentViewer")) {
    $("weddingAttachmentViewer").innerHTML = "";
  }
  if ($("weddingAttachmentStatus")) {
    $("weddingAttachmentStatus").textContent = "";
  }
  if ($("debtAttachmentStatus")) {
    $("debtAttachmentStatus").textContent = "";
  }
}

const FLOW_IN_TYPES = new Set(["Ingreso", "Ahorro", "Venta USD"]);
const MONTHS_ES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

function formatDetailDate(value) {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(value ?? ""));
  if (!match) return escapeHtml(value ?? "—");
  const [, year, month, day] = match;
  return `${Number(day)} ${MONTHS_ES[Number(month) - 1] || month} ${year}`;
}

function formatDetailDateTime(value) {
  const match = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/.exec(String(value ?? ""));
  if (!match) return formatDetailDate(value);
  return `${formatDetailDate(match[1])} · ${match[2]}`;
}

function detailItem(label, valueHtml) {
  return `
    <div class="detail-item">
      <span class="detail-item-label">${escapeHtml(label)}</span>
      <span class="detail-item-value">${valueHtml}</span>
    </div>`;
}

function showWeddingAttachment(expenseId, name, mime) {
  const url = `/api/wedding/expenses/${expenseId}/attachment`;
  $("weddingAttachmentViewTitle").textContent = name || "Documento adjunto";
  $("weddingAttachmentOpenLink").href = url;
  $("weddingAttachmentViewer").innerHTML = mime.startsWith("image/")
    ? `<img src="${url}" alt="${escapeHtml(name || "Documento adjunto")}" />`
    : `<iframe src="${url}" title="${escapeHtml(name || "Documento adjunto")}"></iframe>`;
  state.weddingAttachmentViewerExpenseId = expenseId;
  $("weddingAttachmentViewChangeBtn").hidden = false;
  openModal("weddingAttachmentViewModal");
}

function showWeddingPaymentAttachment(paymentId, name, mime) {
  const url = `/api/wedding/payments/${paymentId}/attachment`;
  $("weddingAttachmentViewTitle").textContent = name || "Documento adjunto";
  $("weddingAttachmentOpenLink").href = url;
  $("weddingAttachmentViewer").innerHTML = mime.startsWith("image/")
    ? `<img src="${url}" alt="${escapeHtml(name || "Documento adjunto")}" />`
    : `<iframe src="${url}" title="${escapeHtml(name || "Documento adjunto")}"></iframe>`;
  state.weddingAttachmentViewerExpenseId = null;
  $("weddingAttachmentViewChangeBtn").hidden = true;
  openModal("weddingAttachmentViewModal");
}

function showHouseAttachment(paymentId, name, mime) {
  const url = `/api/house/payments/${paymentId}/attachment`;
  $("weddingAttachmentViewTitle").textContent = name || "Documento adjunto";
  $("weddingAttachmentOpenLink").href = url;
  $("weddingAttachmentViewer").innerHTML = mime.startsWith("image/")
    ? `<img src="${url}" alt="${escapeHtml(name || "Documento adjunto")}" />`
    : `<iframe src="${url}" title="${escapeHtml(name || "Documento adjunto")}"></iframe>`;
  state.weddingAttachmentViewerExpenseId = null;
  $("weddingAttachmentViewChangeBtn").hidden = true;
  openModal("weddingAttachmentViewModal");
}

function showTransactionAttachment(transactionId, name, mime) {
  const url = `/api/transactions/${transactionId}/attachment`;
  $("weddingAttachmentViewTitle").textContent = name || "Boleta adjunta";
  $("weddingAttachmentOpenLink").href = url;
  $("weddingAttachmentViewer").innerHTML = mime.startsWith("image/")
    ? `<img src="${url}" alt="${escapeHtml(name || "Boleta adjunta")}" />`
    : `<iframe src="${url}" title="${escapeHtml(name || "Boleta adjunta")}"></iframe>`;
  state.weddingAttachmentViewerExpenseId = null;
  $("weddingAttachmentViewChangeBtn").hidden = true;
  openModal("weddingAttachmentViewModal");
}

async function showTransactionDetail(transactionId) {
  const tx = await api(`/api/transactions/${transactionId}`);
  const isInflow = FLOW_IN_TYPES.has(tx.type);
  const flow = isInflow ? "is-in" : "is-out";
  const sign = isInflow ? "+" : "−";
  const origin = tx.source_import_id ? `Importación #${tx.source_import_id}` : "Registro manual";
  $("transactionDetail").innerHTML = `
    <div class="detail-hero">
      <span class="detail-type-chip ${flow}">${escapeHtml(tx.type)}</span>
      <div class="detail-hero-amount ${flow}">${sign} ${escapeHtml(fmtMoney.format(tx.amount))}</div>
      <p class="detail-hero-desc">${escapeHtml(tx.description || "Sin descripción")}</p>
    </div>
    <div class="detail-list">
      ${detailItem("Fecha", formatDetailDate(tx.date))}
      ${detailItem("Categoría", `<span class="detail-tag">${escapeHtml(tx.category)}</span>`)}
      ${detailItem("Cuenta", escapeHtml(tx.account))}
      ${tx.usd_amount ? detailItem("Monto en dólares", escapeHtml(fmtUsd.format(tx.usd_amount))) : ""}
      ${detailItem("Creado", formatDetailDateTime(tx.created_at))}
      ${detailItem("Origen", `<span class="detail-origin">${escapeHtml(origin)}</span>`)}
    </div>`;
  openModal("viewTransactionModal");
}

async function askDeleteTransaction(transactionId) {
  const tx = await api(`/api/transactions/${transactionId}`);
  state.deleteTransactionId = transactionId;
  state.deleteTransactionIds = [Number(transactionId)];
  $("deleteTransactionText").textContent = `Vas a eliminar "${tx.description}" por ${fmtMoney.format(tx.amount)}.${tx.linked_section ? ` También se quitará de ${tx.linked_section}.` : ""} Podrás restaurarlo después desde la Papelera.`;
  openModal("deleteTransactionModal");
}

function selectedTransactionIds() {
  return [...document.querySelectorAll(".transaction-check:checked")].map((input) => Number(input.value));
}

function updateBulkDeleteState() {
  const ids = selectedTransactionIds();
  const hasRows = document.querySelectorAll(".transaction-check").length > 0;
  const allSelected = hasRows && ids.length === document.querySelectorAll(".transaction-check").length;
  $("deleteSelectedBtn").disabled = ids.length === 0;
  $("selectAllTransactions").checked = allSelected;
  $("selectAllTransactions").indeterminate = ids.length > 0 && !allSelected;
}

function askDeleteSelectedTransactions() {
  const ids = selectedTransactionIds();
  if (ids.length === 0) return;
  state.deleteTransactionId = null;
  state.deleteTransactionIds = ids;
  $("deleteTransactionText").textContent = `Vas a eliminar ${ids.length} movimientos seleccionados. Podrás restaurarlos después desde la Papelera.`;
  openModal("deleteTransactionModal");
}

async function showEditTransaction(transactionId) {
  const tx = await api(`/api/transactions/${transactionId}`);
  const form = $("editTransactionForm");
  form.elements.id.value = tx.id;
  form.elements.date.value = tx.date;
  const editableTypes = tx.ahorro_id
    ? state.meta.transactionTypes
    : state.meta.transactionTypes.filter((type) => type !== "Ahorro");
  form.elements.type.innerHTML = optionList(editableTypes, tx.type);
  form.elements.account.innerHTML = optionList(state.meta.accounts, tx.account);
  form.elements.amount.value = tx.amount;
  form.elements.usdAmount.value = tx.usd_amount || "";
  form.elements.description.value = tx.description;
  form.dataset.categoryLocked = tx.category_locked ? "1" : "";
  form.elements.type.disabled = Boolean(tx.type_locked); // deshabilitado no se envia
  $("editLinkedNote").hidden = !tx.linked_section;
  $("editLinkedNote").textContent = tx.linked_section
    ? `Este movimiento viene de ${tx.linked_section}: lo que cambies aquí también cambia ahí.`
    : "";
  form.dataset.category = tx.category;
  form.dataset.type = tx.type;
  $("editTransactionStatus").textContent = "";
  syncEditCategory();
  syncEditUsdField();
  openModal("editTransactionModal");
}

// Los movimientos de otras secciones (ahorros, casa, boda, proyectos) conservan la categoria del sistema.
function syncEditCategory() {
  const form = $("editTransactionForm");
  const type = form.elements.type.value;
  const select = form.elements.category;
  const locked = Boolean(form.dataset.categoryLocked) || type === "Ahorro";
  $("editCategoryField").hidden = locked;
  select.disabled = locked; // deshabilitado no se envia
  const names = importCategories(type);
  const other = type === "Ingreso" ? "Otros ingresos" : type === "Gasto" ? "Otros gastos" : names[0];
  select.innerHTML = optionList(names, type === form.dataset.type ? form.dataset.category : other);
}
$("editTransactionForm").elements.type.addEventListener("change", syncEditCategory);

// Los dolares se muestran si el movimiento ya los tiene o si la cuenta es en dolares.
function syncEditUsdField() {
  const form = $("editTransactionForm");
  $("editUsdField").hidden = !form.elements.usdAmount.value && !form.elements.account.value.includes("USD");
}
$("editTransactionForm").elements.account.addEventListener("change", syncEditUsdField);

$("importSubmitBtn").addEventListener("click", (event) => {
  // Antes de elegir un archivo este boton dice "Selecciona un archivo" pero es el submit
  // del formulario; sin esto, un clic ahi mismo enviaba el formulario vacio y fallaba con
  // "Falta archivo" en vez de abrir el selector de archivos.
  if (!$("fileInput").files?.length) {
    event.preventDefault();
    $("fileInput").click();
  }
});

function setImportMapping(visible) {
  $("importMapping").hidden = !visible;
  $("importMapping").closest(".movements-import-layout").classList.toggle("is-mapping", visible);
}

function hideImportMapping() {
  setImportMapping(false);
  $("importSubmitBtn").hidden = false;
  $("importRemapBtn").hidden = true;
}

const IMPORT_COLUMNS = [
  ["date", "Fecha"],
  ["description", "Descripción"],
  ["debit", "Débito (sale)"],
  ["credit", "Crédito (entra)"],
  ["amount", "Monto en una sola columna"],
  ["usd", "Monto en dólares (columna aparte)"],
  ["balance", "Saldo"],
  ["document", "Documento o referencia"],
];

function showImportMapping(result) {
  const names = result.columns.map((name, index) => name || `Columna ${index + 1}`);
  $("importSample").innerHTML = `<thead><tr>${names.map((name) => `<th>${escapeHtml(name)}</th>`).join("")}</tr></thead>
    <tbody>${result.sample.map((row) => `<tr>${names.map((_, index) => `<td>${escapeHtml(row[index] || "")}</td>`).join("")}</tr>`).join("")}</tbody>`;
  const columns = (chosen) =>
    `<option value="">No hay</option>${names.map((name, index) => `<option value="${index}"${index === chosen ? " selected" : ""}>${escapeHtml(name)}</option>`).join("")}`;
  $("importMappingFields").innerHTML =
    IMPORT_COLUMNS.map(([field, label]) => `<label>${label}<select data-map="${field}">${columns(result.guess[field])}</select></label>`).join("") +
    `<label id="importPositiveField">En el monto, los positivos son
      <select data-map="positive">
        <option value="income"${result.guess.positive === "expense" ? "" : " selected"}>Ingresos</option>
        <option value="expense"${result.guess.positive === "expense" ? " selected" : ""}>Gastos</option>
      </select></label>`;
  setImportMapping(true);
  $("importSubmitBtn").hidden = true;
  syncImportPositive();
  $("importMapping").scrollIntoView({ block: "nearest" });
}

// La pregunta de los positivos solo aplica cuando hay una sola columna de monto.
function syncImportPositive() {
  const amount = $("importMappingFields").querySelector('[data-map="amount"]');
  $("importPositiveField").hidden = !amount || amount.value === "";
}

function chosenImportColumns() {
  const mapping = {};
  $("importMappingFields").querySelectorAll("[data-map]").forEach((select) => {
    if (select.value === "") return;
    mapping[select.dataset.map] = select.dataset.map === "positive" ? select.value : Number(select.value);
  });
  return mapping;
}

// Filas que no se pudieron leer o fechas en otro orden: queda a la vista mientras se revisa la bandeja.
function showImportNotices(notices = []) {
  $("importNotices").textContent = notices.join(" ");
  $("importNotices").hidden = !notices.length;
}

// El estado parece de un banco y la cuenta elegida es de otro. Devuelve true si hay que volver a enviarlo.
async function confirmStatementBank({ bank, account, options }) {
  $("importStatus").textContent = `Este archivo parece de ${bank}, no de ${account}.`;
  const only = options.length === 1 ? options[0] : "";
  if (only && state.imports.length) {
    // Cambiar la cuenta aquí movería también lo que ya está en la bandeja.
    $("importStatus").textContent = `Este archivo parece de ${bank}. Primero importa o limpia lo que está en la bandeja y luego elige ${only}.`;
    return false;
  }
  const answer = await askDialog({
    title: "¿Es la cuenta correcta?",
    message: only
      ? `Este archivo parece de ${bank}, pero elegiste «${account}». ¿Dónde lo cargo?`
      : `Este archivo parece de ${bank}, pero elegiste «${account}». ${options.length ? "Cancela para elegir una de tus cuentas de ese banco." : "Si te falta esa cuenta, agrégala en Perfil > Cuentas y categorías."}`,
    confirmLabel: only ? `En ${only}` : `Cargar en ${account}`,
    altLabel: only ? `En ${account}` : "",
  });
  if (!answer) return false;
  if (only && answer !== "alt") {
    $("accountSelect").value = only;
    syncImportRate();
  } else {
    state.importBankOk = importFileKey();
  }
  return true;
}

// La respuesta vale para este archivo en esta cuenta, también al marcar sus columnas.
const importFileKey = () => `${$("fileInput").files[0]?.name}|${$("accountSelect").value}`;

async function submitImport({ remap = false } = {}) {
  const form = $("importForm");
  const data = new FormData(form);
  if (state.importDebtId) data.append("debtId", state.importDebtId);
  if (!state.importDebtId && !$("accountSelect").value) {
    $("importStatus").textContent = "Primero elige la cuenta de este estado.";
    $("accountSelect").focus();
    return;
  }
  if (state.importBankOk === importFileKey()) data.append("anyBank", "1");
  if (remap) data.append("remap", "1");
  else if (!$("importMapping").hidden) data.append("mapping", JSON.stringify(chosenImportColumns()));
  $("importStatus").textContent = "Leyendo archivo...";
  showImportNotices();
  try {
    const result = await api("/api/import", { method: "POST", body: data });
    if (result.otherBank) {
      if (await confirmStatementBank(result.otherBank)) await submitImport({ remap });
      return;
    }
    if (result.needsMapping) {
      showImportMapping(result);
      $("importStatus").textContent = "Marca las columnas para leer este archivo.";
      return;
    }
    done("importStatus", result.count ? `${result.count} movimientos cargados a revisión.` : "No hay movimientos nuevos: ese archivo ya se había cargado.");
    showImportNotices(result.notices);
    hideImportMapping();
    // Con Excel o CSV se conserva el archivo, por si hay que corregir las columnas.
    if (result.table) {
      $("importRemapBtn").hidden = false;
    } else {
      $("fileInput").value = "";
    }
    syncSelectedFileName();
    await loadImports();
  } catch (error) {
    $("importStatus").textContent = readableError(error) || "No se pudo importar el archivo.";
    console.error(error);
  }
}

$("importForm").addEventListener("submit", (event) => {
  event.preventDefault();
  submitImport();
});
$("importRemapBtn").addEventListener("click", async () => {
  // Se quitan los movimientos cargados con las columnas anteriores antes de volver a leer.
  await api(`/api/imports${importQuery()}`, { method: "DELETE" });
  await loadImports();
  $("importRemapBtn").hidden = true;
  await submitImport({ remap: true });
});
$("importMappingFields").addEventListener("change", syncImportPositive);
$("accountSelect").addEventListener("change", async () => {
  syncImportRate();
  hideImportMapping();
  $("importStatus").textContent = "";
  const account = $("accountSelect").value;
  // Con movimientos ya cargados, cambiar la cuenta los pasa todos a la nueva.
  if (state.importDebtId || !account || !state.imports.length) return;
  try {
    await api("/api/imports/account", { method: "POST", body: JSON.stringify({ account }) });
    toast(`Movimientos pasados a ${account}.`);
  } catch (error) {
    toast(readableError(error), { type: "error" });
  }
  await loadImports();
  selectPendingAccount();
});
$("accountImportBtn").addEventListener("click", () => openStatementImport(null));

async function skipDuplicates() {
  const { count } = await api("/api/imports/skip-duplicates", {
    method: "POST",
    body: JSON.stringify({ debtId: state.importDebtId || "none" }),
  });
  await loadImports();
  toast(count === 1 ? "Se omitió 1 movimiento repetido." : `Se omitieron ${count} movimientos repetidos.`);
}

async function markTransfers(ids) {
  const { count } = await api("/api/imports/transfers", { method: "POST", body: JSON.stringify({ ids }) });
  await loadImports();
  if (count) toast(count === 1 ? "Marcado como traslado." : `${count} movimientos marcados como traslado.`);
}

$("importSkipDuplicates").addEventListener("click", skipDuplicates);
$("importMarkTransfers").addEventListener("click", () =>
  markTransfers(state.imports.filter((row) => row.transfer).map((row) => row.id)),
);

$("commitBtn").addEventListener("click", async () => {
  if (!state.imports.length) return;
  const duplicates = state.imports.filter((row) => row.duplicate).length;
  if (duplicates) {
    const answer = await askDialog({
      title: duplicates === 1 ? "Hay 1 posible repetido" : `Hay ${duplicates} posibles repetidos`,
      message: "Ya están registrados o vienen en otro archivo de la bandeja. Si los importas, pueden quedar dos veces.",
      confirmLabel: duplicates === state.imports.length ? "Omitirlos" : "Omitirlos e importar los demás",
      altLabel: "Importar todos",
    });
    if (!answer) return;
    if (answer !== "alt") {
      await skipDuplicates();
      if (!state.imports.length) return;
    }
  }
  const button = $("commitBtn");
  if (button.getAttribute("aria-busy") === "true") return;
  button.setAttribute("aria-busy", "true");
  let result;
  try {
    result = await api("/api/imports/commit", {
      method: "POST",
      body: JSON.stringify({ debtId: state.importDebtId || "none" }),
    });
  } catch (error) {
    $("importStatus").textContent = readableError(error);
    return;
  } finally {
    button.removeAttribute("aria-busy");
  }
  const saved = result.count === 1 ? "Se registró 1 movimiento." : `Se registraron ${result.count} movimientos.`;
  done("importStatus", result.count || !result.repeated ? saved : "No se registró nada nuevo.");
  showImportNotices(
    result.repeated
      ? [
          `${result.repeated === 1 ? "1 ya estaba registrado igual y no se repitió." : `${result.repeated} ya estaban registrados iguales y no se repitieron.`} Si alguno es otro movimiento, anótalo con «+ Registrar».`,
        ]
      : [],
  );
  $("importRemapBtn").hidden = true;
  await loadImports();
  if (state.importDebtId) {
    await loadDebtCardTransactions(state.importDebtId);
  }
  await Promise.all([loadDebts(), refreshMonthlyData()]);
  if (result.cardPayments && (state.debts.debts || []).some((debt) => debt.type === "Tarjeta de credito")) {
    toast("Importaste un pago de tarjeta. Para bajar el saldo, usa «Pagar» en esa tarjeta: no se sumará dos veces.", {
      type: "info",
      actionLabel: "Ver tarjetas",
      duration: 12000,
      onAction: () => {
        closeModals();
        setMovementsTab("deudas");
      },
    });
  }
});

// Al cerrar la ventana de importar, lo que falta registrar no se queda ahí sin que la persona lo decida.
async function closeStatementImport() {
  if ($("askDialog").open) return;
  const count = state.imports.length;
  if (count) {
    const answer = await askDialog({
      title: count === 1 ? "Tienes 1 movimiento sin importar" : `Tienes ${count} movimientos sin importar`,
      message: "Si los descartas, tendrás que subir el archivo otra vez. Lo que ya importaste no se borra.",
      confirmLabel: "Descartar y cerrar",
      altLabel: "Guardar para después",
      danger: true,
    });
    if (!answer) return;
    if (answer !== "alt") {
      try {
        await clearImportDraft(count === 1 ? "Se descartó 1 movimiento." : `Se descartaron ${count} movimientos.`);
      } catch (error) {
        $("importStatus").textContent = readableError(error);
        return;
      }
    }
  }
  closeModals();
}

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || event.repeat || $("debtImportModal").hidden || $("askDialog").open) return;
  // Con otra ventana encima, Esc es de esa ventana.
  if (document.querySelectorAll(".modal:not([hidden])").length !== 1) return;
  event.preventDefault(); // si no, el mismo Esc cierra la pregunta apenas se abre
  closeStatementImport();
});

async function clearImportDraft(message = "Carga cancelada.") {
  await api(`/api/imports${importQuery()}`, { method: "DELETE" });
  // Se vacia solo el archivo: la cuenta elegida se mantiene.
  $("fileInput").value = "";
  hideImportMapping();
  showImportNotices();
  syncSelectedFileName();
  done("importStatus", message);
  await loadImports();
}

function redrawCharts() {
  if (!state.reports) return;
  renderDashboardCategoryChart();
  renderDashboardTrendChart();
  renderReportsTrendChart();
}

$("themeToggle").addEventListener("click", () => {
  applyTheme(state.theme === "light" ? "dark" : "light");
  savePreferences({ theme: state.theme });
  redrawCharts();
});

// Tema elegido antes de entrar: se guarda en la cuenta con la que se inicie sesion.
const THEME_CHOICE_KEY = "finanzas-theme-chosen";

document.querySelectorAll("[data-screen-theme]").forEach((button) => {
  button.addEventListener("click", () => {
    applyTheme(state.theme === "light" ? "dark" : "light");
    if (button.closest("#bankSetup")) {
      savePreferences({ theme: state.theme });
      redrawCharts();
    } else {
      sessionStorage.setItem(THEME_CHOICE_KEY, state.theme);
    }
  });
});

$("loginForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const data = Object.fromEntries(new FormData(form).entries());
  $("loginStatus").className = "status";
  $("loginStatus").textContent = "Validando acceso...";
  try {
    const result = await api("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
      skipAuthRedirect: true,
    });
    if (!result.ok) throw new Error(result.message || "No se pudo iniciar sesión");
    // Se recarga para no arrastrar en pantalla datos, colores ni logo de otra cuenta.
    location.reload();
  } catch (error) {
    $("loginStatus").className = "status error";
    $("loginStatus").textContent = readableError(error);
  }
});

// --- Recuperar contraseña desde la pantalla de acceso ---
$("forgotPasswordLink").addEventListener("click", () => {
  $("resetRequestStatus").textContent = "";
  $("resetRequestStatus").className = "status";
  const typed = $("loginForm").elements.username.value.trim();
  if (typed) $("resetRequestForm").elements.identifier.value = typed;
  const submit = $("resetRequestForm").querySelector('button[type="submit"]');
  submit.disabled = !resetMailEnabled;
  if (!resetMailEnabled) {
    $("resetRequestStatus").className = "status error";
    $("resetRequestStatus").textContent =
      "El envío de correos todavía no está configurado en este servidor. Quien administre el sistema debe agregar las variables FINANZAS_SMTP_* (ver el README).";
  }
  showLoginPanel("request");
});

document.querySelectorAll("[data-login-panel]").forEach((button) => {
  button.addEventListener("click", () => {
    if (button.dataset.loginPanel === "login") resetToken = null;
    showLoginPanel(button.dataset.loginPanel);
  });
});

$("resetRequestForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const status = $("resetRequestStatus");
  const submit = form.querySelector('button[type="submit"]');
  submit.disabled = true;
  status.className = "status";
  status.textContent = "Enviando...";
  try {
    const identifier = form.elements.identifier.value;
    const result = await profileRequest("/api/password-reset/request", jsonRequest("POST", { identifier }));
    // Regresa solo al inicio de sesion, con el aviso y el usuario ya escrito.
    status.textContent = "";
    form.reset();
    showLoginPanel("login");
    $("loginForm").elements.username.value = identifier.trim();
    $("loginStatus").className = "status ok";
    $("loginStatus").textContent = `${result.message} Después de cambiarla, inicia sesión aquí.`;
  } catch (error) {
    status.className = "status error";
    status.textContent = readableError(error);
  } finally {
    submit.disabled = false;
  }
});

$("resetConfirmForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const status = $("resetConfirmStatus");
  const submit = form.querySelector('button[type="submit"]');
  submit.disabled = true;
  status.className = "status";
  status.textContent = "Guardando...";
  try {
    await profileRequest(
      "/api/password-reset/confirm",
      jsonRequest("POST", { token: resetToken, new: form.elements.new.value, confirm: form.elements.confirm.value }),
    );
    showFieldErrors(form);
    form.reset();
    status.textContent = "";
    resetToken = null;
    showLoginPanel("login");
    $("loginStatus").className = "status ok";
    $("loginStatus").textContent = "Contraseña actualizada. Ya puedes iniciar sesión.";
    toast("Contraseña actualizada. Ya puedes iniciar sesión.");
  } catch (error) {
    showFieldErrors(form, error.errors);
    status.className = "status error";
    status.textContent = Object.keys(error.errors || {}).length ? "" : readableError(error);
  } finally {
    submit.disabled = false;
  }
});

// --- Validación de correo y contraseña ---
// Deben coincidir con EMAIL_RE y new_password_error en server.py.
const EMAIL_PATTERN =
  /^(?=[^@]{1,64}@)[A-Za-z0-9_%+'-]+(?:\.[A-Za-z0-9_%+'-]+)*@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}$/;
const PASSWORD_RULES = [
  { text: "9 caracteres o más", test: (value) => value.length >= 9 && value.length <= 128 },
  { text: "Una letra mayúscula", test: (value) => /\p{Lu}/u.test(value) },
  { text: "Una letra minúscula", test: (value) => /\p{Ll}/u.test(value) },
  { text: "Un número", test: (value) => /\p{Nd}/u.test(value) },
  { text: "Un carácter especial (! @ # $ % …)", test: (value) => /[^\p{L}\p{N}\s]/u.test(value) },
  {
    text: "Sin tu usuario, tu correo ni secuencias como 12345",
    test: (value, personal) => {
      const lowered = value.toLowerCase();
      const own = personal.map((item) => (item || "").split("@")[0].toLowerCase()).filter((item) => item.length >= 3);
      return Boolean(value) && ![...own, "12345", "qwerty", "password", "contraseña"].some((word) => lowered.includes(word));
    },
  },
];

const meetsPasswordRules = (value, personal) => PASSWORD_RULES.every((rule) => rule.test(value, personal));

// Lista de requisitos debajo del campo, que se va marcando mientras se escribe.
function attachPasswordRules(input, getPersonal) {
  const label = input.closest("label");
  const list = document.createElement("ul");
  list.className = "password-rules";
  list.id = `${input.form.id}-${input.name}-reglas`;
  list.innerHTML = PASSWORD_RULES.map((rule) => `<li>${escapeHtml(rule.text)}</li>`).join("");
  input.setAttribute("aria-label", label.firstChild.textContent.trim());
  input.setAttribute("aria-describedby", list.id);
  label.appendChild(list);
  const update = () => {
    const personal = getPersonal();
    [...list.children].forEach((item, index) => item.classList.toggle("met", PASSWORD_RULES[index].test(input.value, personal)));
  };
  input.form.addEventListener("input", update);
  input.form.addEventListener("reset", () => setTimeout(update));
}

const registerPersonal = () => {
  const fields = $("registerForm").elements;
  return [fields.username.value.trim(), fields.email.value.trim()];
};
attachPasswordRules($("registerForm").elements.password, registerPersonal);
attachPasswordRules($("resetConfirmForm").elements.new, () => []);
attachPasswordRules($("profilePasswordForm").elements.new, () => [state.profile?.username, state.profile?.email]);

const REGISTER_CHECKS = {
  firstName: (value) => (value.trim().length < 2 ? "Escribe tu nombre" : ""),
  lastName: (value) => (value.trim().length < 2 ? "Escribe tu apellido" : ""),
  email: (value) => (EMAIL_PATTERN.test(value.trim()) ? "" : "Escribe un correo válido, por ejemplo nombre@dominio.com"),
  username: (value) =>
    /^[A-Za-z0-9._-]{3,40}$/.test(value.trim()) ? "" : "Entre 3 y 40 caracteres: letras, números, punto, guion o guion bajo",
  password: (value) => (meetsPasswordRules(value, registerPersonal()) ? "" : "La contraseña aún no cumple todos los requisitos"),
  confirm: (value) => (value && value === $("registerForm").elements.password.value ? "" : "Las contraseñas no coinciden"),
};

function registerErrors(form) {
  const errors = {};
  Object.entries(REGISTER_CHECKS).forEach(([name, check]) => {
    const message = check(form.elements[name].value);
    if (message) errors[name] = message;
  });
  return errors;
}

function setRegisterError(input, message) {
  const small = $("registerForm").querySelector(`[data-error-for="${input.name}"]`);
  small.textContent = message;
  input.setAttribute("aria-invalid", message ? "true" : "false");
}

// Cada campo se revisa al salir de él; al corregirlo desaparece el aviso.
$("registerForm").addEventListener("focusout", (event) => {
  const check = REGISTER_CHECKS[event.target.name];
  if (check && event.target.value) setRegisterError(event.target, check(event.target.value));
});
$("registerForm").addEventListener("input", (event) => {
  const check = REGISTER_CHECKS[event.target.name];
  if (check && event.target.getAttribute("aria-invalid") === "true" && !check(event.target.value)) setRegisterError(event.target, "");
});

// --- Crear cuenta desde la pantalla de acceso ---
$("registerLink").addEventListener("click", async () => {
  const status = $("registerStatus");
  const submit = $("registerForm").querySelector('button[type="submit"]');
  status.className = "status";
  status.textContent = "";
  showFieldErrors($("registerForm"));
  showLoginPanel("register");
  let mode = "abierto";
  try {
    mode = (await (await fetch("/api/register/status")).json()).mode || mode;
  } catch (error) {
    // Sin conexion: el servidor respondera al enviar.
  }
  submit.disabled = mode === "cerrado";
  if (mode === "cerrado") {
    status.className = "status error";
    status.textContent = "Por ahora no se pueden crear cuentas nuevas. Pide acceso al administrador.";
  }
});

$("registerForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const status = $("registerStatus");
  const submit = form.querySelector('button[type="submit"]');
  const errors = registerErrors(form);
  showFieldErrors(form, errors);
  if (Object.keys(errors).length) {
    status.className = "status error";
    status.textContent = "Revisa los datos marcados.";
    form.elements[Object.keys(errors)[0]].focus();
    return;
  }
  submit.disabled = true;
  status.className = "status";
  status.textContent = "Creando tu cuenta...";
  try {
    await profileRequest("/api/register", jsonRequest("POST", Object.fromEntries(new FormData(form))));
    location.reload();
  } catch (error) {
    showFieldErrors(form, error.errors);
    status.className = "status error";
    status.textContent = Object.keys(error.errors || {}).length ? "Revisa los datos marcados." : readableError(error);
    submit.disabled = false;
  }
});

// --- Usuarios (solo el administrador) ---
function renderAccounts(data) {
  $("signupMode").value = data.mode;
  $("accountList").innerHTML = data.accounts.length
    ? data.accounts
        .map(
          (account) => `
          <li>
            <div>
              <strong>${escapeHtml(account.name || account.username)}</strong>
              <small>${escapeHtml(account.username)} · ${escapeHtml(account.email)}${account.active ? "" : " · desactivada"}</small>
            </div>
            <button class="ghost" type="button" data-account="${escapeHtml(account.id)}" data-active="${account.active ? "0" : "1"}">${account.active ? "Desactivar" : "Activar"}</button>
          </li>`,
        )
        .join("")
    : '<li class="account-empty">Todavía no hay otras cuentas.</li>';
}

async function loadAccounts() {
  try {
    renderAccounts(await api("/api/accounts"));
  } catch (error) {
    // Sin permiso o sin sesion: la pestaña queda como esta.
  }
}

async function accountsAction(path, body, message) {
  try {
    renderAccounts(await profileRequest(path, jsonRequest("POST", body)));
    if (message) toast(message);
  } catch (error) {
    toast(readableError(error), { type: "error" });
    loadAccounts();
  }
}

$("signupMode").addEventListener("change", (event) =>
  accountsAction("/api/accounts/settings", { mode: event.target.value }, "Registro actualizado."),
);
$("accountList").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-account]");
  if (!button) return;
  const active = button.dataset.active === "1";
  if (
    !active &&
    !(await askDialog({
      title: "Desactivar cuenta",
      message: "¿Desactivar esta cuenta? No podrá entrar, pero sus datos se conservan.",
      confirmLabel: "Desactivar",
      danger: true,
    }))
  ) {
    return;
  }
  accountsAction("/api/accounts/status", { id: button.dataset.account, active }, active ? "Cuenta activada." : "Cuenta desactivada.");
});

// --- Ver / ocultar contraseña (ojito en todos los campos de contraseña) ---
const EYE_SHOW = `<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>`;
const EYE_HIDE = `<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3l18 18"/><path d="M10.6 5.1A10.7 10.7 0 0 1 12 5c6.4 0 10 7 10 7a17.6 17.6 0 0 1-3.2 4.2M6.6 6.6A17.4 17.4 0 0 0 2 12s3.6 7 10 7a10.4 10.4 0 0 0 4.4-1"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg>`;

function addPasswordToggle(input) {
  if (input.closest(".password-field")) return;
  const wrapper = document.createElement("span");
  wrapper.className = "password-field";
  input.parentNode.insertBefore(wrapper, input);
  wrapper.appendChild(input);
  const button = document.createElement("button");
  button.type = "button";
  button.className = "password-toggle";
  button.setAttribute("aria-label", "Mostrar contraseña");
  button.setAttribute("aria-pressed", "false");
  button.innerHTML = EYE_SHOW;
  button.addEventListener("click", () => {
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    button.setAttribute("aria-pressed", String(show));
    button.setAttribute("aria-label", show ? "Ocultar contraseña" : "Mostrar contraseña");
    button.innerHTML = show ? EYE_HIDE : EYE_SHOW;
  });
  wrapper.appendChild(button);
}

function resetPasswordToggles(scope) {
  scope.querySelectorAll(".password-field").forEach((wrapper) => {
    const input = wrapper.querySelector("input");
    const button = wrapper.querySelector(".password-toggle");
    input.type = "password";
    button.setAttribute("aria-pressed", "false");
    button.setAttribute("aria-label", "Mostrar contraseña");
    button.innerHTML = EYE_SHOW;
  });
}

document.querySelectorAll('input[type="password"]').forEach(addPasswordToggle);
// Al limpiar un formulario o volver a mostrar el acceso, la contraseña vuelve a quedar oculta.
document.addEventListener("reset", (event) => resetPasswordToggles(event.target));

// --- Correo de recuperación (Perfil) ---
function renderMailStatus() {
  const enabled = Boolean(state.profile?.mail?.enabled);
  $("mailStatusText").textContent = enabled
    ? "Activa: desde la pantalla de acceso, «¿Olvidaste tu contraseña?» envía un enlace al correo guardado arriba. Usa el botón para comprobar que el correo llega."
    : "No está configurada en este servidor (faltan las variables FINANZAS_SMTP_*, ver el README). Hasta entonces, «¿Olvidaste tu contraseña?» en el acceso avisará que falta configurarla.";
  $("mailTestBtn").disabled = !enabled;
}

$("mailTestBtn").addEventListener("click", async () => {
  const button = $("mailTestBtn");
  button.disabled = true;
  try {
    const result = await profileRequest("/api/profile/test-email", { method: "POST" });
    toast(result.message);
  } catch (error) {
    toast(readableError(error), { type: "error" });
  } finally {
    button.disabled = !state.profile?.mail?.enabled;
  }
});

function applyPrivacy() {
  document.documentElement.dataset.privacy = privacy.on ? "on" : "off";
  const button = $("privacyBtn");
  button.setAttribute("aria-pressed", String(privacy.on));
  const label = privacy.on ? "Mostrar montos" : "Ocultar montos";
  button.setAttribute("aria-label", label);
  button.title = `${label} (Alt+P)`;
  $("privacyIconOn").hidden = privacy.on;
  $("privacyIconOff").hidden = !privacy.on;
}

async function togglePrivacy() {
  privacy.on = !privacy.on;
  localStorage.setItem("finanzas-privacy", privacy.on ? "1" : "0");
  applyPrivacy();
  // Los montos se pintan al renderizar: se vuelve a dibujar todo con el nuevo formato.
  await refreshAll();
}

applyPrivacy();
$("privacyBtn").addEventListener("click", togglePrivacy);
document.addEventListener("keydown", (event) => {
  if (event.altKey && !event.ctrlKey && !event.metaKey && event.key.toLowerCase() === "p") {
    event.preventDefault();
    togglePrivacy();
  }
});

$("logoutBtn").addEventListener("click", async () => {
  await api("/api/logout", { method: "POST", skipAuthRedirect: true });
  location.reload();
});

$("manualType").addEventListener("change", updateManualDefaults);
$("manualForm").elements.usdAmount.addEventListener("input", () => {
  const form = $("manualForm");
  const usd = Number(form.elements.usdAmount.value || 0);
  if (usd > 0 && $("manualType").value !== "Venta USD") {
    $("manualType").value = "Venta USD";
    updateManualDefaults();
  }
  calculateGtqFromUsd();
});
$("exchangeRateInput").addEventListener("input", calculateGtqFromUsd);

$("monthlyBudgetForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  const body = {
    month: $("monthInput").value,
    amount: Number(formData.get("amount") || 0),
  };
  $("monthlyBudgetStatus").textContent = "Guardando...";
  try {
    state.monthlyControl = await api("/api/monthly-control", {
      method: "PUT",
      body: JSON.stringify(body),
      headers: { "Content-Type": "application/json" },
    });
    renderMonthlyControl();
    done("monthlyBudgetStatus", "Monto mensual guardado.");
    await loadDashboard();
  } catch (error) {
    $("monthlyBudgetStatus").textContent = readableError(error);
  }
});

$("monthlyBudgetSuggestion").addEventListener("click", () => {
  const suggestion = state.monthlyControl?.suggestedBudget;
  if (!suggestion) return;
  $("monthlyBudgetAmount").value = suggestion.amount;
  $("monthlyBudgetForm").requestSubmit();
});

// «+ Registrar»: gasto o ingreso de cualquier cuenta desde cualquier pantalla. Recuerda la ultima cuenta y
// categoria de cada tipo en este navegador, por usuario.
let quickType = "Gasto";
const quickKey = () => `finanzas-quick:${state.profile?.username || ""}`;

function quickMemory() {
  try {
    return JSON.parse(localStorage.getItem(quickKey())) || {};
  } catch (error) {
    return {};
  }
}

function quickSaving() {
  const [, id] = $("quickAddForm").elements.account.value.match(/^ahorro:(\d+)$/) || [];
  return id ? (state.ahorros?.ahorros || []).find((item) => String(item.id) === id) : null;
}

function setQuickType(type) {
  quickType = type;
  document.querySelectorAll("[data-quick-type]").forEach((button) => {
    const active = button.dataset.quickType === type;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  const form = $("quickAddForm");
  const memory = quickMemory()[type] || {};
  const savings = (state.ahorros?.ahorros || []).filter((item) => item.type === "Ahorro");
  // La cuenta de ahorro se elige como ahorro: anotada como cuenta comun, su saldo no cambiaria.
  const covered = savings.some((item) => item.account === roleAccount("savings")) ? roleAccount("savings") : "";
  const accounts = state.meta.accounts.filter((name) => name === "Efectivo" || name !== covered);
  const fallback = type === "Ingreso" && accounts.includes(roleAccount("main")) ? roleAccount("main") : "Efectivo";
  form.elements.account.innerHTML =
    optionList(accounts, accounts.includes(memory.account) ? memory.account : fallback) +
    (savings.length
      ? `<optgroup label="Tus ahorros">${savings.map((item) => `<option value="ahorro:${item.id}">${escapeHtml(item.name)}</option>`).join("")}</optgroup>`
      : "");
  // Las ventas de dolares piden tipo de cambio: van en su propia seccion.
  const categories = importCategories(type).filter((name) => name !== "Venta USD");
  const other = type === "Ingreso" ? "Otros ingresos" : "Otros gastos";
  form.elements.category.innerHTML = optionList(categories, categories.includes(memory.category) ? memory.category : other);
  $("quickAccountLabel").textContent = type === "Ingreso" ? "¿Dónde lo recibiste?" : "¿Con qué pagaste?";
  syncQuickAccount();
}

function syncQuickAccount() {
  const saving = quickSaving();
  $("quickCategoryField").hidden = Boolean(saving);
  let hint = "";
  if (saving && quickType === "Gasto") hint = "Se anota como retiro: baja el saldo de tu ahorro y no se resta de tu disponible del mes.";
  else if (saving) hint = "Se anota como aporte a tu ahorro, no como ingreso.";
  else if (quickType === "Ingreso" && state.jobs?.jobs?.length) hint = "Si es un pago que ya registraste en Trabajos, no lo repitas aquí.";
  $("quickAddHint").textContent = hint;
  $("quickAddHint").hidden = !hint;
}

$("quickAddBtn").addEventListener("click", () => {
  const form = $("quickAddForm");
  form.reset();
  form.elements.date.value = todayLocalIso();
  $("quickAddStatus").textContent = "";
  setQuickType("Gasto");
  openModal("quickAddModal");
  form.elements.amount.focus();
});
document.querySelectorAll("[data-quick-type]").forEach((button) => {
  button.addEventListener("click", () => setQuickType(button.dataset.quickType));
});
$("quickAddForm").elements.account.addEventListener("change", syncQuickAccount);
$("quickAddModal").addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeModals();
});

$("quickAddForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const more = event.submitter?.value === "more";
  const saving = quickSaving();
  const type = quickType;
  const data = new FormData(form);
  if (saving) {
    data.set("direction", type === "Ingreso" ? "Entrada" : "Salida");
    data.delete("category");
    data.delete("account");
  } else {
    data.set("type", type);
    if (!data.get("description").trim()) data.set("description", data.get("category"));
  }
  $("quickAddStatus").textContent = "Guardando...";
  try {
    await api(saving ? `/api/ahorros/${saving.id}/movements` : "/api/transactions", { method: "POST", body: data });
  } catch (error) {
    $("quickAddStatus").textContent = readableError(error);
    return;
  }
  if (!saving) {
    const memory = { ...quickMemory(), [type]: { account: data.get("account"), category: data.get("category") } };
    localStorage.setItem(quickKey(), JSON.stringify(memory));
  }
  const month = data.get("date").slice(0, 7);
  const label = saving ? (type === "Ingreso" ? "Aporte guardado" : "Retiro guardado") : `${type} guardado`;
  $("quickAddStatus").textContent = "";
  if (month === $("monthInput").value) toast(`${label}.`);
  else {
    // Si no, parece que no se guardo: la pantalla muestra otro mes.
    toast(`${label} en ${longMonthLabel(month)}.`, {
      actionLabel: "Ver ese mes",
      onAction: () => {
        $("monthInput").value = month;
        $("monthInput").dispatchEvent(new Event("change", { bubbles: true }));
      },
    });
  }
  if (more) {
    ["amount", "description", "attachment"].forEach((name) => { form.elements[name].value = ""; });
    form.elements.amount.focus();
  } else closeModals();
  await Promise.all([refreshMonthlyData(), loadReports()]);
});

$("cashExpenseForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  formData.set("type", "Gasto");
  formData.set("account", "Efectivo");
  if (!String(formData.get("description") || "").trim()) {
    formData.set("description", "Gasto en efectivo");
  }
  $("cashExpenseStatus").textContent = "Guardando...";
  try {
    const result = await api("/api/transactions", {
      method: "POST",
      body: formData,
    });
    if (result.month) $("monthInput").value = result.month;
    done("cashExpenseStatus", "Gasto en efectivo guardado.");
    event.target.reset();
    $("cashExpenseDate").value = defaultDateForSelectedMonth();
    $("cashExpenseCategory").innerHTML = optionList(state.meta.expenseCategories, "Otros gastos");
    await refreshMonthlyData();
  } catch (error) {
    $("cashExpenseStatus").textContent = readableError(error);
  }
});
$("manualForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const formData = new FormData(form);
  const data = Object.fromEntries(formData.entries());
  $("manualStatus").textContent = "Guardando movimiento...";
  try {
    await api("/api/transactions", {
      method: "POST",
      body: formData,
    });
    done("manualStatus", "Movimiento manual guardado.");
    if (data.date) {
      $("monthInput").value = data.date.slice(0, 7);
    }
    const currentType = $("manualType").value;
    form.reset();
    $("manualForm").elements.date.value = defaultDateForSelectedMonth();
    $("cashExpenseDate").value = defaultDateForSelectedMonth();
    $("manualType").value = currentType;
    updateManualDefaults();
    await refreshMonthlyData();
  } catch (error) {
    $("manualStatus").textContent = readableError(error);
  }
});

function openAhorroEditForm(ahorro) {
  const form = $("ahorroForm");
  form.elements.id.value = ahorro.id;
  form.elements.type.value = ahorro.type;
  form.elements.name.value = ahorro.name;
  setSelectValue(form.elements.bank, ahorro.bank);
  setSelectValue(form.elements.account, ahorro.account);
  form.elements.initialBalance.value = ahorro.initial_balance;
  form.elements.monthlyTarget.value = ahorro.monthly_target;
  form.elements.type.disabled = (ahorro.movements || []).length > 0;
  updateAhorroFormFields();
  $("ahorroFormTitle").textContent = "Editar ahorro";
  $("ahorroSaveBtn").textContent = "Guardar cambios";
  $("ahorroCancelBtn").hidden = false;
  $("ahorroStatus").textContent = "";
  form.scrollIntoView({ behavior: "smooth", block: "start" });
}

function resetAhorroForm() {
  const form = $("ahorroForm");
  form.reset();
  form.elements.id.value = "";
  form.elements.type.disabled = false;
  updateAhorroFormFields();
  $("ahorroFormTitle").textContent = "Nuevo ahorro";
  $("ahorroSaveBtn").textContent = "Guardar";
  $("ahorroCancelBtn").hidden = true;
}

$("ahorroForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const ahorroId = form.elements.id.value;
  const data = {
    type: form.elements.type.value,
    name: form.elements.name.value,
    bank: form.elements.bank.value,
    account: form.elements.account.value,
    initialBalance: form.elements.initialBalance.value,
    monthlyTarget: form.elements.monthlyTarget.value,
  };
  $("ahorroStatus").textContent = ahorroId ? "Actualizando..." : "Guardando...";
  try {
    if (ahorroId) {
      state.ahorros = await api(`/api/ahorros/${ahorroId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      });
      done("ahorroStatus", "Cambios del ahorro guardados.");
    } else {
      state.ahorros = await api("/api/ahorros", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      });
      done("ahorroStatus", "Ahorro creado.");
    }
    resetAhorroForm();
    renderAhorros();
  } catch (error) {
    $("ahorroStatus").textContent = readableError(error);
  }
});

$("ahorroCancelBtn").addEventListener("click", () => {
  resetAhorroForm();
  $("ahorroStatus").textContent = "";
});

$("ahorroGrid").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-ahorro-action]");
  if (!button) return;
  const card = button.closest("[data-ahorro-id]");
  if (!card) return;
  const ahorroId = card.dataset.ahorroId;
  if (button.dataset.ahorroAction === "detail") {
    showAhorroDetail(ahorroId);
  } else if (button.dataset.ahorroAction === "movement") {
    openAhorroMovementForm(ahorroId);
  }
});

function openAhorroMovementForm(ahorroId) {
  const ahorro = (state.ahorros.ahorros || []).find((entry) => String(entry.id) === String(ahorroId));
  const isFondo = ahorro?.type === "Fondo";
  const form = $("ahorroMovementForm");
  form.reset();
  form.elements.ahorroId.value = ahorroId;
  form.elements.date.value = todayLocalIso();
  form.elements.description.value = isFondo ? "Aporte mensual a fondo" : "";
  $("ahorroMovementDirectionField").hidden = isFondo;
  $("ahorroMovementTitle").textContent = isFondo ? "Registrar aporte" : "Registrar movimiento";
  $("ahorroMovementStatus").textContent = "";
  state.ahorroMovementAhorroId = ahorroId;
  openModal("ahorroMovementModal");
}

$("ahorroMovementForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const ahorroId = form.elements.ahorroId.value;
  $("ahorroMovementStatus").textContent = "Guardando...";
  try {
    state.ahorros = await api(`/api/ahorros/${ahorroId}/movements`, {
      method: "POST",
      body: new FormData(form),
    });
    closeModals();
    toast("Movimiento registrado.");
    renderAhorros();
    if (state.ahorroDetailAhorroId === ahorroId) {
      showAhorroDetail(ahorroId);
    }
  } catch (error) {
    $("ahorroMovementStatus").textContent = readableError(error);
  }
});

function showAhorroDetail(ahorroId) {
  const ahorro = (state.ahorros.ahorros || []).find((entry) => String(entry.id) === String(ahorroId));
  if (!ahorro) return;
  state.ahorroDetailAhorroId = ahorroId;
  const isFondo = ahorro.type === "Fondo";
  $("ahorroDetail").innerHTML = `
    <div class="detail-hero">
      <div class="detail-hero-amount">${escapeHtml(fmtMoney.format(ahorro.current_balance))}</div>
      <p class="detail-hero-desc">${escapeHtml(ahorro.name)}</p>
    </div>
    <div class="detail-list">
      ${detailItem("Tipo", `<span class="detail-tag">${escapeHtml(isFondo ? "Fondo" : "Ahorro")}</span>`)}
      ${detailItem("Banco", escapeHtml(ahorro.bank))}
      ${detailItem("Cuenta", escapeHtml(ahorro.account))}
      ${detailItem("Saldo inicial", escapeHtml(fmtMoney.format(ahorro.initial_balance)))}
      ${isFondo && ahorro.monthly_target ? detailItem("Aporte mensual esperado", escapeHtml(fmtMoney.format(ahorro.monthly_target))) : ""}
    </div>`;
  renderAhorroDetailMovements(ahorro);
  openModal("ahorroDetailModal");
}

function renderAhorroDetailMovements(ahorro) {
  const movements = ahorro.movements || [];
  $("ahorroDetailMovementsCount").textContent = movements.length
    ? `${movements.length} movimiento${movements.length === 1 ? "" : "s"} registrado${movements.length === 1 ? "" : "s"}.`
    : "Sin movimientos registrados.";
  const pagedMovements = paginate(
    "ahorroDetail",
    movements,
    $("ahorroDetailMovementsBody"),
    () => {
      const current = (state.ahorros?.ahorros || []).find(
        (entry) => String(entry.id) === String(state.ahorroDetailAhorroId),
      );
      if (current) renderAhorroDetailMovements(current);
    },
    pagerSignature(ahorro.id),
  );
  $("ahorroDetailMovementsBody").innerHTML = movements.length
    ? pagedMovements
        .map((tx) => {
          const label = ahorroMovementLabel(tx.type);
          const sign = label === "Salida" ? "-" : "+";
          return `
          <div class="wedding-payment-row" data-id="${tx.id}">
            <div class="wedding-payment-row-main">
              <strong class="money ${amountClassForType(tx.type)}">${sign}${fmtMoney.format(tx.amount)}</strong>
              <small>${escapeHtml(formatDisplayDate(tx.date))} · ${escapeHtml(label)} · ${escapeHtml(tx.description)}</small>
            </div>
            <div class="wedding-payment-row-actions">
              <button class="table-action success-text" type="button" data-savings-action="view">Ver</button>
              ${
                tx.attachment_path
                  ? `<button class="table-action success-text" type="button" data-savings-action="view-attachment" data-attachment-name="${escapeHtml(tx.attachment_name || "Boleta")}" data-attachment-mime="${escapeHtml(tx.attachment_mime || "")}">Boleta</button>`
                  : ""
              }
              <button class="table-action danger-text" type="button" data-savings-action="delete">Eliminar</button>
            </div>
          </div>`;
        })
        .join("")
    : `<p class="wedding-payment-history-empty">Aún no hay movimientos registrados.</p>`;
}

$("ahorroDetailMovementsBody").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-savings-action]");
  if (!button) return;
  const transactionId = button.closest("[data-id]").dataset.id;
  if (button.dataset.savingsAction === "view") {
    await showTransactionDetail(transactionId);
  } else if (button.dataset.savingsAction === "view-attachment") {
    showTransactionAttachment(
      transactionId,
      button.dataset.attachmentName || "Boleta adjunta",
      button.dataset.attachmentMime || "",
    );
  } else if (button.dataset.savingsAction === "delete") {
    await askDeleteTransaction(transactionId);
  }
});

$("ahorroDetailExportBtn").addEventListener("click", () => {
  const ahorroId = state.ahorroDetailAhorroId;
  if (!ahorroId) return;
  const ahorro = (state.ahorros?.ahorros || []).find((entry) => String(entry.id) === String(ahorroId));
  const link = document.createElement("a");
  link.href = `/api/ahorros/${encodeURIComponent(ahorroId)}/export`;
  link.download = `movimientos-${(ahorro?.name || "ahorro").replace(/[^\w-]+/g, "-")}-${todayLocalIso()}.xlsx`;
  link.hidden = true;
  document.body.appendChild(link);
  link.click();
  link.remove();
});

$("ahorroDetailMovementBtn").addEventListener("click", () => {
  const ahorroId = state.ahorroDetailAhorroId;
  if (!ahorroId) return;
  closeModals();
  openAhorroMovementForm(ahorroId);
});

$("ahorroDetailEditBtn").addEventListener("click", () => {
  const ahorroId = state.ahorroDetailAhorroId;
  const ahorro = (state.ahorros.ahorros || []).find((entry) => String(entry.id) === String(ahorroId));
  if (!ahorro) return;
  closeModals();
  openAhorroEditForm(ahorro);
});

$("ahorroDetailDeleteBtn").addEventListener("click", () => {
  const ahorroId = state.ahorroDetailAhorroId;
  const ahorro = (state.ahorros.ahorros || []).find((entry) => String(entry.id) === String(ahorroId));
  if (!ahorroId || !ahorro) return;
  state.pendingDeleteEntity = { kind: "ahorro", id: ahorroId };
  $("deleteEntityText").textContent =
    `Vas a eliminar "${ahorro.name}" y todos sus movimientos. Podrás restaurarlo después desde la Papelera.`;
  closeModals();
  openModal("deleteEntityModal");
});

$("clearImportsBtn").addEventListener("click", async () => {
  await clearImportDraft("Bandeja limpia.");
});

$("cancelImportBtn").addEventListener("click", async () => {
  await clearImportDraft();
});

$("transactionsBody").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  const row = button.closest("tr[data-transaction-id]");
  if (!row) return;
  const transactionId = row.dataset.transactionId;
  if (button.dataset.action === "view") {
    await showTransactionDetail(transactionId);
  } else if (button.dataset.action === "edit") {
    await showEditTransaction(transactionId);
  } else if (button.dataset.action === "delete") {
    await askDeleteTransaction(transactionId);
  }
});

$("transactionsBody").addEventListener("change", (event) => {
  if (!event.target.closest(".transaction-check")) return;
  updateBulkDeleteState();
});

$("selectAllTransactions").addEventListener("change", (event) => {
  document.querySelectorAll(".transaction-check").forEach((input) => {
    input.checked = event.currentTarget.checked;
  });
  updateBulkDeleteState();
});

$("deleteSelectedBtn").addEventListener("click", askDeleteSelectedTransactions);

$("importsSearch").addEventListener("input", renderImports);

$("importsBody").addEventListener("change", async (event) => {
  const select = event.target.closest("select[data-import-field]");
  if (!select) return;
  const row = state.imports.find((item) => String(item.id) === select.closest("tr[data-id]").dataset.id);
  if (!row) return;
  const changes = { [select.dataset.importField]: select.value };
  if (select.dataset.importField === "suggested_type") {
    const categories = importCategories(select.value);
    changes.suggested_category = categories.find((name) => /^Otros|entre cuentas/.test(name)) || categories[0];
    if (row.usd_amount) {
      // Los demas tipos usan el tipo de cambio de referencia; una venta, el que se cobro.
      let rate = $("importExchangeRate").value;
      if (select.value === "Venta USD") {
        rate = await askDialog({
          title: "Venta de dólares",
          message: "¿A qué tipo de cambio los vendiste? Con eso se calculan los quetzales que recibiste.",
          label: "Tipo de cambio (Q por US$)",
          input: rate,
        });
        rate = rate === null ? null : rate.replace(",", ".");
        if (rate === null || !(Number(rate) > 0)) {
          if (rate !== null) toast("Escribe un tipo de cambio válido.", { type: "error" });
          renderImports();
          return;
        }
      }
      changes.exchange_rate = Number(rate);
    }
  }
  try {
    const result = await api("/api/imports/update", { method: "POST", body: JSON.stringify({ id: row.id, ...changes }) });
    if (result.alone) {
      toast("Solo cambié este: el banco usa el mismo nombre para movimientos distintos.", { type: "info" });
    }
    if (result.remembered) {
      toast(
        result.also
          ? `Lo recordaré. También lo apliqué a ${result.also === 1 ? "otro movimiento igual" : `otros ${result.also} movimientos iguales`}.`
          : "Lo recordaré para los próximos estados.",
      );
    }
  } catch (error) {
    toast(readableError(error), { type: "error" });
  }
  await loadImports();
});

$("importsBody").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-import-action]");
  if (!button) return;
  const row = button.closest("tr[data-id]");
  if (!row) return;
  const importId = row.dataset.id;
  if (button.dataset.importAction === "transfer") {
    await markTransfers([importId]);
    return;
  }
  await api(`/api/imports/${importId}`, { method: "DELETE" });
  await loadImports();
});
$("transactionsSearch").addEventListener("input", renderDashboard);
["transactionsTypeFilter", "transactionsCategoryFilter", "transactionsAccountFilter", "transactionsOriginFilter"].forEach((id) =>
  $(id).addEventListener("change", renderDashboard),
);
$("transactionsClearFilters").addEventListener("click", () => {
  ["transactionsTypeFilter", "transactionsCategoryFilter", "transactionsAccountFilter", "transactionsOriginFilter"].forEach((id) => {
    $(id).value = "";
  });
  renderDashboard();
});
$("ahorroSearch").addEventListener("input", renderAhorros);
$("savingSaleSearch").addEventListener("input", renderSavingSales);
$("weddingSearch").addEventListener("input", renderWedding);
$("houseSearch").addEventListener("input", renderHouse);
$("exportReportExcelBtn").addEventListener("click", () => exportReport("xlsx"));
$("exportReportPdfBtn").addEventListener("click", () => exportReport("pdf"));
$("exportWeddingCsvBtn").addEventListener("click", () => {
  const link = document.createElement("a");
  link.href = "/api/wedding/export";
  link.download = `gastos-boda-${todayLocalIso()}.xlsx`;
  link.hidden = true;
  document.body.appendChild(link);
  link.click();
  link.remove();
});

function downloadExport(path, filenamePrefix) {
  const month = $("monthInput").value || new Date().toISOString().slice(0, 7);
  const link = document.createElement("a");
  link.href = `${path}?month=${encodeURIComponent(month)}`;
  link.download = `${filenamePrefix}-${month}.xlsx`;
  link.hidden = true;
  document.body.appendChild(link);
  link.click();
  link.remove();
}

$("exportTransactionsBtn").addEventListener("click", () => downloadExport("/api/transactions/export", "movimientos"));
$("exportSavingsBtn").addEventListener("click", () => downloadExport("/api/ahorros/export", "ahorros"));
$("exportSalesBtn").addEventListener("click", () => downloadExport("/api/sales/export", "ventas-usd"));
$("exportHouseBtn").addEventListener("click", () => downloadExport("/api/house/export", "pago-casa"));

$("savingSaleBody").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-saving-action]");
  if (!button) return;
  const transactionId = button.closest("tr").dataset.id;
  if (button.dataset.savingAction === "view") {
    await showTransactionDetail(transactionId);
  } else if (button.dataset.savingAction === "edit") {
    await showEditTransaction(transactionId);
  } else if (button.dataset.savingAction === "view-attachment") {
    showTransactionAttachment(
      transactionId,
      button.dataset.attachmentName || "Boleta adjunta",
      button.dataset.attachmentMime || "",
    );
  } else if (button.dataset.savingAction === "attach") {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = ".pdf,.png,.jpg,.jpeg,.jfif,.webp,.gif,.bmp,.tif,.tiff,.heic,.heif,application/pdf,image/*";
    input.addEventListener("change", async () => {
      const file = input.files?.[0];
      if (!file) return;
      const payload = new FormData();
      payload.append("attachment", file);
      await api(`/api/transactions/${transactionId}/attachment`, {
        method: "POST",
        body: payload,
      });
      await refreshMonthlyData();
    });
    input.click();
  } else if (button.dataset.savingAction === "delete") {
    await askDeleteTransaction(transactionId);
  }
});

$("weddingBudgetForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const budget = Number($("weddingBudgetInput").value || 0);
  $("weddingBudgetStatus").textContent = "Actualizando...";
  try {
    state.wedding = await api("/api/wedding/budget", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ budget }),
    });
    done("weddingBudgetStatus", "Presupuesto actualizado.");
    renderWedding();
    await loadReports();
  } catch (error) {
    $("weddingBudgetStatus").textContent = readableError(error);
  }
});

function resetWeddingExpenseForm() {
  const form = $("weddingExpenseForm");
  form.reset();
  form.elements.id.value = "";
  setWeddingDefaultDates();
  $("weddingFormTitle").textContent = "Registrar gasto de boda";
  $("weddingSaveBtn").textContent = "Guardar gasto";
  $("weddingCancelBtn").hidden = true;
  $("weddingInitialPaymentField").hidden = false;
  $("weddingPaymentDateField").hidden = false;
  $("weddingInitialPaymentAccountField").hidden = false;
  $("weddingInitialPaymentAttachmentField").hidden = false;
}

$("weddingExpenseForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const expenseId = form.elements.id.value;
  $("weddingStatus").textContent = expenseId ? "Actualizando gasto..." : "Guardando gasto...";
  try {
    if (expenseId) {
      const data = {
        description: form.elements.description.value,
        category: form.elements.category.value,
        date: form.elements.date.value,
        amount: form.elements.amount.value,
        vendor: form.elements.vendor.value,
      };
      state.wedding = await api(`/api/wedding/expenses/${expenseId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      });
      done("weddingStatus", "Cambios del gasto guardados.");
    } else {
      state.wedding = await api("/api/wedding/expenses", {
        method: "POST",
        body: new FormData(form),
      });
      done("weddingStatus", "Gasto de boda guardado.");
    }
    resetWeddingExpenseForm();
    renderWedding();
    await loadReports();
    await refreshMonthlyData();
    await loadDueSoon();
  } catch (error) {
    $("weddingStatus").textContent = readableError(error);
  }
});

$("weddingCancelBtn").addEventListener("click", () => {
  resetWeddingExpenseForm();
  $("weddingStatus").textContent = "";
});

$("housePaymentForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  $("houseStatus").textContent = "Guardando pago...";
  try {
    state.house = await api("/api/house/payments", {
      method: "POST",
      body: new FormData(form),
    });
    $("monthInput").value = form.elements.paymentDate.value.slice(0, 7);
    form.reset();
    setHouseDefaultDate();
    done("houseStatus", "Pago de la casa guardado.");
    renderHouse();
    await loadReports();
    await refreshMonthlyData();
    await loadDueSoon();
  } catch (error) {
    $("houseStatus").textContent = readableError(error);
  }
});

$("houseSettingsForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const dueDay = $("houseDueDayInput").value;
  $("houseSettingsStatus").textContent = "Guardando...";
  try {
    state.house = await api("/api/house/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ dueDay, month: $("monthInput").value }),
    });
    done("houseSettingsStatus", "Día de vencimiento de la casa guardado.");
    renderHouse();
    await loadDueSoon();
  } catch (error) {
    $("houseSettingsStatus").textContent = readableError(error);
  }
});

$("weddingExpensesBody").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-wedding-action]");
  if (!button) return;
  const row = button.closest("tr[data-wedding-expense-id]");
  if (!row) return;
  const expenseId = row.dataset.weddingExpenseId;
  if (button.dataset.weddingAction === "view-receipts") {
    openWeddingReceipts(expenseId);
  } else if (button.dataset.weddingAction === "document") {
    const expense = (state.wedding.expenses || []).find((entry) => String(entry.id) === String(expenseId));
    if (!expense) return;
    if (expense.has_attachment) {
      showWeddingAttachment(expenseId, expense.attachment_name || "Documento adjunto", expense.attachment_mime || "");
    } else {
      openWeddingAttachmentForm(expenseId);
    }
  } else if (button.dataset.weddingAction === "detail") {
    showWeddingExpenseDetail(expenseId);
  }
});

function openWeddingReceipts(expenseId) {
  const expense = (state.wedding.expenses || []).find((entry) => String(entry.id) === String(expenseId));
  state.weddingPaymentExpenseId = expenseId;
  renderWeddingPaymentHistory(expenseId);
  $("weddingReceiptsAddBtn").hidden = !(expense && Number(expense.pending_amount) > 0);
  openModal("weddingReceiptsModal");
}

// Sin "payment" abre el formulario para registrar un abono nuevo; con "payment" lo edita.
function openWeddingPaymentForm(expenseId, payment = null) {
  const editing = Boolean(payment);
  const form = $("weddingPaymentForm");
  form.reset();
  form.elements.expenseId.value = expenseId;
  form.elements.paymentId.value = editing ? payment.id : "";
  form.elements.date.value = editing ? payment.date : todayLocalIso();
  if (editing) {
    form.elements.amount.value = payment.amount;
    form.elements.note.value = payment.note || "";
    if (payment.originAccount) setSelectValue(form.elements.originAccount, payment.originAccount);
  }
  $("weddingPaymentTitle").textContent = editing ? "Editar abono" : "Registrar abono";
  $("weddingPaymentSaveBtn").textContent = editing ? "Guardar cambios" : "Guardar abono";
  // La boleta de un abono ya guardado se cambia con el boton Cambiar del historial.
  $("weddingPaymentFileField").hidden = editing;
  $("weddingPaymentStatus").textContent = "";
  state.weddingPaymentExpenseId = expenseId;
  openModal("weddingPaymentModal");
}

function openWeddingAttachmentForm(expenseId) {
  const form = $("weddingAttachmentForm");
  form.reset();
  $("weddingAttachmentStatus").textContent = "";
  state.weddingAttachmentExpenseId = expenseId;
  state.weddingAttachmentPaymentId = null;
  form.elements.expenseId.value = expenseId;
  openModal("weddingAttachmentModal");
}

function openWeddingEditForm(expense) {
  const form = $("weddingExpenseForm");
  form.elements.id.value = expense.id;
  form.elements.description.value = expense.description;
  form.elements.category.value = expense.category;
  form.elements.date.value = expense.date;
  form.elements.amount.value = expense.amount;
  form.elements.vendor.value = expense.vendor || "";
  $("weddingInitialPaymentField").hidden = true;
  $("weddingPaymentDateField").hidden = true;
  $("weddingInitialPaymentAccountField").hidden = true;
  $("weddingInitialPaymentAttachmentField").hidden = true;
  $("weddingFormTitle").textContent = "Editar gasto de boda";
  $("weddingSaveBtn").textContent = "Guardar cambios";
  $("weddingCancelBtn").hidden = false;
  $("weddingStatus").textContent = "";
  form.scrollIntoView({ behavior: "smooth", block: "start" });
}

async function deleteWeddingExpense(expenseId) {
  await api(`/api/wedding/expenses/${expenseId}`, { method: "DELETE" });
  toast("Gasto de boda eliminado.", { type: "info" });
  await loadWedding();
  await loadReports();
  await refreshMonthlyData();
}

function showWeddingExpenseDetail(expenseId) {
  const expense = (state.wedding.expenses || []).find((entry) => String(entry.id) === String(expenseId));
  if (!expense) return;
  state.weddingDetailExpenseId = expenseId;
  $("weddingExpenseDetail").innerHTML = `
    <div class="detail-hero">
      <span class="pill ${statusClass(expense.status)}">${escapeHtml(expense.status)}</span>
      <div class="detail-hero-amount">${escapeHtml(fmtMoney.format(expense.amount))}</div>
      <p class="detail-hero-desc">${escapeHtml(expense.description)}</p>
    </div>
    <div class="detail-list">
      ${detailItem("Vencimiento", escapeHtml(formatDisplayDate(expense.date)))}
      ${detailItem("Categoría", `<span class="detail-tag">${escapeHtml(expense.category)}</span>`)}
      ${detailItem("Proveedor", escapeHtml(expense.vendor || "-"))}
      ${detailItem("Total", escapeHtml(fmtMoney.format(expense.amount)))}
      ${detailItem("Abonado", escapeHtml(fmtMoney.format(expense.paid_amount)))}
      ${detailItem("Pendiente", escapeHtml(fmtMoney.format(expense.pending_amount)))}
    </div>`;
  openModal("weddingExpenseDetailModal");
}

$("weddingReceiptsAddBtn").addEventListener("click", () => {
  const expenseId = state.weddingPaymentExpenseId;
  if (!expenseId) return;
  closeModals();
  openWeddingPaymentForm(expenseId);
});

$("weddingDetailEditBtn").addEventListener("click", () => {
  const expenseId = state.weddingDetailExpenseId;
  const expense = (state.wedding.expenses || []).find((entry) => String(entry.id) === String(expenseId));
  if (!expense) return;
  closeModals();
  openWeddingEditForm(expense);
});

$("weddingDetailDeleteBtn").addEventListener("click", async () => {
  const expenseId = state.weddingDetailExpenseId;
  if (!expenseId) return;
  closeModals();
  await deleteWeddingExpense(expenseId);
});

$("debtType").addEventListener("change", syncCardAmounts);
$("debtPaymentCurrency").addEventListener("change", updateDebtPaymentAmountLabel);
$("ahorroType").addEventListener("change", updateAhorroFormFields);

// Gira la tarjeta sin volver a dibujar la lista, para que se vea la animación.
function flipDebtCard(card) {
  const debtId = card.dataset.debtId;
  const flipped = !state.openDebtCards.has(debtId);
  if (flipped) state.openDebtCards.add(debtId);
  else state.openDebtCards.delete(debtId);
  card.classList.toggle("flipped", flipped);
  card.querySelector(".card-face").inert = flipped;
  card.querySelector(".card-back").inert = !flipped;
  card.querySelector(flipped ? ".card-back-close" : ".card-face").focus({ preventScroll: true });
}

$("debtGrid").addEventListener("click", (event) => {
  const card = event.target.closest("[data-debt-id]");
  if (!card) return;
  const button = event.target.closest("button[data-debt-action]");
  if (!button) {
    if (event.target.closest(".card-back")) flipDebtCard(card);
    return;
  }
  const debtId = card.dataset.debtId;
  if (button.dataset.debtAction === "toggle") {
    flipDebtCard(card);
  } else if (button.dataset.debtAction === "detail") {
    showDebtDetail(debtId);
  } else if (button.dataset.debtAction === "pay") {
    openDebtPaymentForm(debtId);
  } else if (button.dataset.debtAction === "import") {
    openStatementImport(debtId);
  }
});

// En dolares se muestra el tipo de cambio para poder ajustarlo antes de leer el archivo.
function syncImportRate() {
  // Una tarjeta puede traer consumos en dolares aunque su cuenta no lo diga.
  const card = Boolean(state.importDebtId);
  const usd = card || $("accountSelect").value.includes("USD");
  $("importRateField").hidden = !usd;
  $("importAccountCard").hidden = false;
  $("accountSelect").parentElement.hidden = card;
  $("importExchangeRateNote").hidden = !usd;
}

// La cuenta que se muestra es la de los movimientos que estan en la bandeja.
function selectPendingAccount() {
  if (state.importDebtId || !state.imports.length) return;
  $("accountSelect").value = state.imports[0].account;
  syncImportRate();
}

// debtId: la tarjeta desde la que se importa; null = estado de una cuenta.
function openStatementImport(debtId) {
  const debt = debtId ? (state.debts.debts || []).find((item) => String(item.id) === String(debtId)) : null;
  state.importDebtId = debtId;
  $("debtImportTitle").textContent = debt ? `Importar estado de cuenta · ${debt.name}` : "Importar estado de cuenta";
  $("importIntro").textContent = debtId
    ? "Sube el estado de cuenta de esta tarjeta (PDF, Excel o CSV)."
    : "Elige la cuenta y sube su estado (PDF, Excel o CSV).";
  $("debtCardMovements").hidden = !debtId;
  $("fileInput").value = "";
  // Sin cuenta preseleccionada: elegir la equivocada manda todo el estado a otro banco.
  $("accountSelect").innerHTML = debtId
    ? optionList(state.meta.accounts, roleAccount("main"))
    : `<option value="">Elige la cuenta</option>${optionList(state.meta.accounts, "")}`;
  $("importStatus").textContent = "";
  showImportNotices();
  hideImportMapping();
  syncSelectedFileName();
  // Pre-selecciona el banco de la tarjeta si coincide con las opciones del importador.
  if (debt && $("bankSelect")) {
    const options = [...$("bankSelect").options].map((opt) => opt.value);
    if (options.includes(debt.bank)) {
      $("bankSelect").value = debt.bank;
      updateImportAccountForBank();
    }
  }
  syncImportRate();
  state.imports = [];
  loadImports().then(selectPendingAccount);
  if (debtId) loadDebtCardTransactions(debtId);
  openModal("debtImportModal");
}

async function loadDebtCardTransactions(debtId) {
  try {
    const rows = await api(`/api/debts/${debtId}/transactions`);
    state.debtImportTransactions = rows;
    renderDebtCardTransactions();
  } catch (error) {
    console.error(error);
    state.debtImportTransactions = [];
    renderDebtCardTransactions();
  }
}

function renderDebtCardTransactions() {
  const rows = state.debtImportTransactions || [];
  const count = $("debtImportTxCount");
  if (count) {
    count.textContent = rows.length
      ? `${rows.length} movimiento${rows.length === 1 ? "" : "s"} registrado${rows.length === 1 ? "" : "s"} en esta tarjeta.`
      : "Sin movimientos registrados en esta tarjeta.";
  }
  const body = $("debtImportTxBody");
  if (!body) return;
  const pagedRows = paginate(
    "debtImportTx", rows, body, renderDebtCardTransactions, pagerSignature(state.importDebtId || ""),
  );
  body.innerHTML = rows.length
    ? pagedRows
        .map(
          (row) => `
          <tr data-transaction-id="${row.id}">
            <td>${escapeHtml(row.date)}</td>
            <td class="description">${escapeHtml(row.description)}</td>
            <td>${escapeHtml(row.category)}</td>
            <td class="money ${amountClassForType(row.type)}">${fmtMoney.format(row.amount)}</td>
            <td class="actions-cell">
              <button class="table-action danger-text" type="button" data-action="delete-debt-tx">Eliminar registro</button>
            </td>
          </tr>`,
        )
        .join("")
    : emptyRow(5, { icon: "card", title: "Aún no hay gastos en esta tarjeta", text: "Importa su estado de cuenta para cargar los movimientos." });
}

$("debtImportTxBody").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-action='delete-debt-tx']");
  if (!button) return;
  const transactionId = button.closest("tr").dataset.transactionId;
  await askDeleteTransaction(transactionId);
});

function openDebtPaymentForm(debtId) {
  const form = $("debtPaymentForm");
  form.reset();
  form.elements.debtId.value = debtId;
  form.elements.month.value = $("monthInput").value;
  form.elements.date.value = todayLocalIso();
  $("debtPaymentAccount").innerHTML = optionList(state.debts.accounts || [], (state.debts.accounts || [])[0]);
  const debt = (state.debts.debts || []).find((entry) => String(entry.id) === String(debtId));
  $("debtPaymentCurrencyField").hidden = debt?.type !== "Tarjeta de credito";
  form.elements.currency.value = "GTQ";
  updateDebtPaymentAmountLabel();
  $("debtPaymentStatus").textContent = "";
  state.debtPaymentDebtId = debtId;
  openModal("debtPaymentModal");
}

function updateDebtPaymentAmountLabel() {
  const currency = $("debtPaymentForm").elements.currency?.value || "GTQ";
  $("debtPaymentAmountLabel").textContent = currency === "USD" ? "Monto ($)" : "Monto (Q)";
}

function openDebtReceipts(debtId) {
  state.debtPaymentDebtId = debtId;
  renderDebtPaymentHistory(debtId);
  openModal("debtReceiptsModal");
}

function openDebtAttachmentForm(paymentId) {
  const form = $("debtAttachmentForm");
  form.reset();
  form.elements.month.value = $("monthInput").value;
  $("debtAttachmentStatus").textContent = "";
  state.debtAttachmentPaymentId = paymentId;
  openModal("debtAttachmentModal");
}

function openDebtEditForm(debt) {
  const form = $("debtForm");
  form.elements.id.value = debt.id;
  form.elements.type.value = debt.type;
  form.elements.name.value = debt.name;
  setSelectValue(form.elements.bank, debt.bank);
  form.elements.creditLimit.value = debt.credit_limit ?? "";
  form.elements.creditLimitUsd.value = debt.credit_limit_usd ?? "";
  form.elements.originalAmount.value = debt.original_amount ?? "";
  form.elements.originalAmountUsd.value = debt.original_amount_usd ?? "";
  form.elements.interestRate.value = debt.interest_rate ?? "";
  form.elements.statementDay.value = debt.statement_day ?? "";
  form.elements.dueDay.value = debt.due_day ?? "";
  form.elements.monthlyPayment.value = debt.monthly_payment ?? "";
  form.elements.startDate.value = debt.start_date ?? "";
  form.elements.endDate.value = debt.end_date ?? "";
  cardDebt = {
    original: debt.original_amount ?? "",
    originalUsd: debt.original_amount_usd ?? "",
    paid: debt.month_paid || 0,
    paidUsd: debt.month_paid_usd || 0,
  };
  syncCardAmounts();
  $("debtFormTitle").textContent = "Editar registro";
  $("debtSaveBtn").textContent = "Guardar cambios";
  $("debtCancelBtn").textContent = "Cancelar edición";
  $("debtStatus").textContent = "";
  showDebtForm(true);
  form.scrollIntoView({ behavior: "smooth", block: "start" });
}

function resetDebtForm() {
  const form = $("debtForm");
  form.reset();
  form.elements.id.value = "";
  cardDebt = { original: "", originalUsd: "", paid: 0, paidUsd: 0 };
  updateDebtFormFields();
  $("debtFormTitle").textContent = "Nuevo registro";
  $("debtSaveBtn").textContent = "Guardar";
  $("debtCancelBtn").textContent = "Cancelar";
}

async function deleteDebt(debtId) {
  await api(`/api/debts/${debtId}`, { method: "DELETE" });
  await loadDebts();
  await loadDueSoon();
}

function showDebtDetail(debtId) {
  const debt = (state.debts.debts || []).find((entry) => String(entry.id) === String(debtId));
  if (!debt) return;
  state.debtDetailDebtId = debtId;
  const isCard = debt.type === "Tarjeta de credito";
  const isLoan = debt.type === "Prestamo";
  const typeLabel = isCard ? "Tarjeta de crédito" : isLoan ? "Préstamo" : "Otro pago";
  const amountLabel = debt.is_other ? "Monto a pagar" : "Monto original";
  const due = debtDueInfo(debt);
  const rows = [detailItem("Tipo", `<span class="detail-tag">${escapeHtml(typeLabel)}</span>`)];
  if (debt.bank) rows.push(detailItem("Banco", escapeHtml(debt.bank)));
  rows.push(detailItem(isCard ? "Por pagar" : "Saldo actual", escapeHtml(fmtMoney.format(debt.current_balance))));
  if (isCard) {
    if (debt.carried_from) {
      rows.push(detailItem("Saldo pendiente de", `${escapeHtml(longMonthLabel(debt.carried_from))} <span class="muted-inline">(sigue aquí hasta que lo pagues o anotes el nuevo)</span>`));
    }
    if (debt.balance_usd) {
      rows.push(
        detailItem(
          "Por pagar en USD",
          `${escapeHtml(fmtUsd.format(debt.balance_usd))} <span class="muted-inline">(&asymp; ${escapeHtml(fmtMoney.format(debt.balance_usd * currentUsdRate()))})</span>`,
        ),
      );
    }
    if (debt.credit_limit) rows.push(detailItem("Límite de crédito", escapeHtml(fmtMoney.format(debt.credit_limit))));
    if (debt.credit_limit_usd) rows.push(detailItem("Límite de crédito $", escapeHtml(fmtUsd.format(debt.credit_limit_usd))));
    if (debt.available !== null) rows.push(detailItem("Disponible", escapeHtml(fmtMoney.format(debt.available))));
    if (debt.available_usd !== null) rows.push(detailItem("Disponible USD", escapeHtml(fmtUsd.format(debt.available_usd))));
    if (debt.statement_day) rows.push(detailItem("Día de corte", String(debt.statement_day)));
  } else {
    if (debt.original_amount) rows.push(detailItem(amountLabel, escapeHtml(fmtMoney.format(debt.original_amount))));
    if (isLoan && debt.monthly_payment) rows.push(detailItem("Cuota mensual", escapeHtml(fmtMoney.format(debt.monthly_payment))));
    if (isLoan && debt.start_date) rows.push(detailItem("Fecha inicio", escapeHtml(formatDisplayDate(debt.start_date))));
    if (isLoan && debt.end_date) rows.push(detailItem("Fecha fin", escapeHtml(formatDisplayDate(debt.end_date))));
  }
  if (debt.interest_rate) rows.push(detailItem("Tasa anual", `${debt.interest_rate}%`));
  rows.push(detailItem("Próximo pago", escapeHtml(due.label)));
  $("debtDetail").innerHTML = `
    <div class="detail-hero">
      <span class="pill ${isCard ? "partial" : "pending"}">${escapeHtml(typeLabel)}</span>
      <div class="detail-hero-amount">${escapeHtml(fmtMoney.format(debt.current_balance))}</div>
      <p class="detail-hero-desc">${escapeHtml(debt.name)}</p>
    </div>
    <div class="detail-list">${rows.join("")}</div>`;
  openModal("debtDetailModal");
}

$("debtPaymentHistory").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-debt-payment-action]");
  if (!button) return;
  const row = button.closest("div[data-debt-payment-id]");
  if (!row) return;
  const paymentId = row.dataset.debtPaymentId;
  if (button.dataset.debtPaymentAction === "view-attachment") {
    showDebtPaymentAttachment(
      paymentId,
      button.dataset.attachmentName || "Boleta",
      button.dataset.attachmentMime || "",
    );
  } else if (button.dataset.debtPaymentAction === "attachment") {
    openDebtAttachmentForm(paymentId);
  }
});

function showDebtPaymentAttachment(paymentId, name, mime) {
  const url = `/api/debts/payments/${paymentId}/attachment`;
  $("weddingAttachmentViewTitle").textContent = name || "Documento adjunto";
  $("weddingAttachmentOpenLink").href = url;
  $("weddingAttachmentViewer").innerHTML = mime.startsWith("image/")
    ? `<img src="${url}" alt="${escapeHtml(name || "Documento adjunto")}" />`
    : `<iframe src="${url}" title="${escapeHtml(name || "Documento adjunto")}"></iframe>`;
  state.weddingAttachmentViewerExpenseId = null;
  $("weddingAttachmentViewChangeBtn").hidden = true;
  openModal("weddingAttachmentViewModal");
}

$("debtReceiptsAddBtn").addEventListener("click", () => {
  const debtId = state.debtPaymentDebtId;
  if (!debtId) return;
  closeModals();
  openDebtPaymentForm(debtId);
});

$("debtDetailReceiptsBtn").addEventListener("click", () => {
  const debtId = state.debtDetailDebtId;
  if (!debtId) return;
  closeModals();
  openDebtReceipts(debtId);
});

$("debtDetailEditBtn").addEventListener("click", () => {
  const debtId = state.debtDetailDebtId;
  const debt = (state.debts.debts || []).find((entry) => String(entry.id) === String(debtId));
  if (!debt) return;
  closeModals();
  openDebtEditForm(debt);
});

$("debtDetailDeleteBtn").addEventListener("click", () => {
  const debtId = state.debtDetailDebtId;
  const debt = (state.debts.debts || []).find((entry) => String(entry.id) === String(debtId));
  if (!debtId || !debt) return;
  state.pendingDeleteEntity = { kind: "debt", id: debtId };
  $("deleteEntityText").textContent =
    `Vas a eliminar "${debt.name}" y todos sus movimientos y pagos. Podrás restaurarlo después desde la Papelera.`;
  closeModals();
  openModal("deleteEntityModal");
});

$("confirmDeleteEntityBtn").addEventListener("click", async () => {
  const pending = state.pendingDeleteEntity;
  if (!pending) return;
  closeModals();
  if (pending.kind === "debt") {
    await deleteDebt(pending.id);
    toast("Deuda eliminada.", {
      type: "info",
      actionLabel: "Ver Papelera",
      onAction: async () => {
        await loadPapelera();
        openModal("papeleraModal");
      },
    });
  } else if (pending.kind === "ahorro") {
    const removed = await api(`/api/ahorros/${pending.id}`, { method: "DELETE" });
    toastDeleted("Ahorro eliminado.", removed?.undo);
    await loadAhorros();
  } else if (pending.kind === "job") {
    state.jobs = await api(`/api/jobs/${pending.id}?month=${encodeURIComponent($("monthInput").value)}`, { method: "DELETE" });
    toast("Empresa eliminada.", { type: "info" });
    await refreshAfterJobChange();
  } else if (pending.kind === "wedding-payment") {
    state.wedding = await api(`/api/wedding/payments/${pending.id}`, { method: "DELETE" });
    toast("Abono eliminado.", { type: "info" });
    renderWedding();
    await loadReports();
    await refreshMonthlyData();
    await loadDueSoon();
    openWeddingReceipts(pending.expenseId);
  } else if (pending.kind === "job-payment") {
    state.jobs = await api(`/api/jobs/payments/${pending.id}?month=${encodeURIComponent($("monthInput").value)}`, { method: "DELETE" });
    toast("Pago eliminado.", { type: "info" });
    await refreshAfterJobChange();
  } else if (pending.kind === "empty-papelera") {
    await api("/api/papelera", { method: "DELETE" });
    toast("Papelera vaciada.", { type: "info" });
  }
  state.pendingDeleteEntity = null;
  await loadPapelera();
  if (pending.kind === "empty-papelera") {
    openModal("papeleraModal");
  }
});

$("openPapeleraBtn").addEventListener("click", async () => {
  $("papeleraStatus").textContent = "";
  await loadPapelera();
  openModal("papeleraModal");
});

$("papeleraList").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-papelera-action]");
  if (!button) return;
  const row = button.closest("[data-trash-id]");
  const kind = row.dataset.papeleraKind;
  const trashId = row.dataset.trashId;
  const action = button.dataset.papeleraAction;
  const basePath =
    kind === "transaction" ? "transactions" : kind === "debt" ? "debts" : "ahorros";
  $("papeleraStatus").textContent = "";
  try {
    if (action === "restore") {
      await api(`/api/papelera/${basePath}/${trashId}/restore`, { method: "POST" });
    } else {
      await api(`/api/papelera/${basePath}/${trashId}`, { method: "DELETE" });
    }
  } catch (error) {
    $("papeleraStatus").textContent = readableError(error);
    return;
  }
  toast(action === "restore" ? "Elemento restaurado." : "Eliminado definitivamente.", { type: action === "restore" ? "success" : "info" });
  await refreshAfterPapeleraAction();
});

$("papeleraEmptyBtn").addEventListener("click", () => {
  state.pendingDeleteEntity = { kind: "empty-papelera" };
  $("deleteEntityText").textContent =
    "Vas a eliminar definitivamente todo lo que está en la papelera. Esta acción no se puede deshacer.";
  closeModals();
  openModal("deleteEntityModal");
});

$("debtForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const debtId = form.elements.id.value;
  const data = {
    type: form.elements.type.value,
    name: form.elements.name.value,
    bank: form.elements.bank.value,
    creditLimit: form.elements.creditLimit.value,
    creditLimitUsd: form.elements.creditLimitUsd.value,
    originalAmount: form.elements.type.value === "Tarjeta de credito" ? String(cardDebt.original) : form.elements.originalAmount.value,
    originalAmountUsd: form.elements.type.value === "Tarjeta de credito" ? String(cardDebt.originalUsd) : form.elements.originalAmountUsd.value,
    interestRate: form.elements.interestRate.value,
    statementDay: form.elements.statementDay.value,
    dueDay: form.elements.dueDay.value,
    monthlyPayment: form.elements.monthlyPayment.value,
    startDate: form.elements.startDate.value,
    endDate: form.elements.endDate.value,
    month: $("monthInput").value,
  };
  $("debtStatus").textContent = debtId ? "Actualizando..." : "Guardando...";
  try {
    if (debtId) {
      state.debts = await api(`/api/debts/${debtId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      });
      done("debtStatus", "Cambios de la deuda guardados.");
    } else {
      state.debts = await api("/api/debts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      });
      done("debtStatus", "Deuda guardada.");
    }
    resetDebtForm();
    showDebtForm(false);
    renderDebts();
    await loadDueSoon();
  } catch (error) {
    $("debtStatus").textContent = readableError(error);
  }
});

$("debtCancelBtn").addEventListener("click", () => {
  resetDebtForm();
  showDebtForm(false);
  $("debtStatus").textContent = "";
});

$("debtNewBtn").addEventListener("click", () => {
  resetDebtForm();
  $("debtStatus").textContent = "";
  showDebtForm(true);
  $("debtForm").elements.name.focus();
});

$("debtPaymentForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const debtId = form.elements.debtId.value;
  $("debtPaymentStatus").textContent = "Guardando...";
  try {
    const body = new FormData(form);
    const send = () => api(`/api/debts/${debtId}/payments`, { method: "POST", body });
    try {
      state.debts = await send();
    } catch (error) {
      if (error.apiStatus !== 409) throw error;
      const { match } = JSON.parse(error.message);
      const answer = await askDialog({
        title: "Ese pago ya está en Movimientos",
        message: `Hay un pago de tarjeta por el mismo monto el ${formatDisplayDate(match.date)}: «${match.description}». Si es el mismo, se usa ese y no se suma dos veces.`,
        confirmLabel: "Es el mismo pago",
        altLabel: "Es otro pago",
      });
      if (!answer) {
        $("debtPaymentStatus").textContent = "";
        return;
      }
      body.set("linkTransaction", answer === "alt" ? "new" : match.id);
      state.debts = await send();
    }
    closeModals();
    toast("Pago registrado.");
    renderDebts();
    await refreshMonthlyData();
  } catch (error) {
    $("debtPaymentStatus").textContent = readableError(error);
  }
});

$("debtAttachmentForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const paymentId = state.debtAttachmentPaymentId;
  const file = form.elements.attachment.files[0];
  if (!file) return;
  $("debtAttachmentStatus").textContent = "Guardando archivo...";
  try {
    state.debts = await api(`/api/debts/payments/${paymentId}/attachment`, {
      method: "POST",
      body: new FormData(form),
    });
    done("debtAttachmentStatus", "Comprobante adjuntado.");
    closeModals();
    renderDebts();
  } catch (error) {
    $("debtAttachmentStatus").textContent = readableError(error);
  }
});

$("debtSearch").addEventListener("input", renderDebts);

$("exportDebtsBtn").addEventListener("click", () => {
  const link = document.createElement("a");
  link.href = `/api/debts/export?month=${encodeURIComponent($("monthInput").value)}`;
  link.download = `deudas-${$("monthInput").value}.xlsx`;
  link.hidden = true;
  document.body.appendChild(link);
  link.click();
  link.remove();
});

$("weddingAttachmentForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const file = form.elements.attachment.files[0];
  if (!file) return;
  $("weddingAttachmentStatus").textContent = "Guardando archivo...";
  try {
    if (state.weddingAttachmentPaymentId) {
      const paymentId = state.weddingAttachmentPaymentId;
      state.wedding = await api(`/api/wedding/payments/${paymentId}/attachment`, {
        method: "POST",
        body: new FormData(form),
      });
      done("weddingAttachmentStatus", "Comprobante adjuntado.");
      $("weddingAttachmentModal").hidden = true;
      state.weddingAttachmentPaymentId = null;
      renderWeddingPaymentHistory(state.weddingPaymentExpenseId);
      renderWedding();
    } else {
      const expenseId = form.elements.expenseId.value || state.weddingAttachmentExpenseId;
      state.wedding = await api(`/api/wedding/expenses/${expenseId}/attachment`, {
        method: "POST",
        body: new FormData(form),
      });
      done("weddingAttachmentStatus", "Documento adjuntado.");
      closeModals();
      renderWedding();
    }
  } catch (error) {
    $("weddingAttachmentStatus").textContent = readableError(error);
  }
});

$("weddingPaymentHistory").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-payment-action]");
  if (!button) return;
  const row = button.closest("div[data-wedding-payment-id]");
  if (!row) return;
  const paymentId = row.dataset.weddingPaymentId;
  if (button.dataset.paymentAction === "edit") {
    const expenseId = state.weddingPaymentExpenseId;
    const expense = (state.wedding.expenses || []).find((entry) => String(entry.id) === String(expenseId));
    const payment = (expense?.payments || []).find((entry) => String(entry.id) === String(paymentId));
    if (!payment) return;
    closeModals();
    openWeddingPaymentForm(expenseId, payment);
  } else if (button.dataset.paymentAction === "delete") {
    const expenseId = state.weddingPaymentExpenseId;
    const expense = (state.wedding.expenses || []).find((entry) => String(entry.id) === String(expenseId));
    const payment = (expense?.payments || []).find((entry) => String(entry.id) === String(paymentId));
    if (!payment) return;
    state.pendingDeleteEntity = { kind: "wedding-payment", id: paymentId, expenseId };
    $("deleteEntityText").textContent =
      `Vas a eliminar el abono de ${fmtMoney.format(payment.amount)} del ${formatDisplayDate(payment.date)}. El gasto que generó en Movimientos se va a la Papelera y el saldo de la cuenta de origen se recupera.`;
    closeModals();
    openModal("deleteEntityModal");
  } else if (button.dataset.paymentAction === "view-attachment") {
    showWeddingPaymentAttachment(
      paymentId,
      button.dataset.attachmentName || "Boleta",
      button.dataset.attachmentMime || "",
    );
  } else if (button.dataset.paymentAction === "attachment") {
    const form = $("weddingAttachmentForm");
    form.reset();
    $("weddingAttachmentStatus").textContent = "";
    state.weddingAttachmentExpenseId = null;
    state.weddingAttachmentPaymentId = paymentId;
    openModal("weddingAttachmentModal");
  }
});

$("housePaymentsBody").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-house-action]");
  if (!button) return;
  const row = button.closest("tr[data-house-payment-id]");
  if (!row) return;
  const paymentId = row.dataset.housePaymentId;
  if (button.dataset.houseAction === "view-attachment") {
    showHouseAttachment(
      paymentId,
      button.dataset.attachmentName || "Documento adjunto",
      button.dataset.attachmentMime || "",
    );
  } else if (button.dataset.houseAction === "attachment") {
    const form = $("houseAttachmentForm");
    form.reset();
    $("houseAttachmentStatus").textContent = "";
    state.houseAttachmentPaymentId = paymentId;
    form.elements.paymentId.value = paymentId;
    openModal("houseAttachmentModal");
  } else if (button.dataset.houseAction === "delete") {
    await api(`/api/house/payments/${paymentId}`, { method: "DELETE" });
    toast("Pago de la casa eliminado.", { type: "info" });
    await loadHouse();
    await loadReports();
    await refreshMonthlyData();
  }
});

$("houseAttachmentForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const paymentId = form.elements.paymentId.value || state.houseAttachmentPaymentId;
  const file = form.elements.attachment.files[0];
  if (!file) return;
  $("houseAttachmentStatus").textContent = "Guardando archivo...";
  try {
    state.house = await api(`/api/house/payments/${paymentId}/attachment`, {
      method: "POST",
      body: new FormData(form),
    });
    done("houseAttachmentStatus", "Documento adjuntado.");
    closeModals();
    renderHouse();
  } catch (error) {
    $("houseAttachmentStatus").textContent = readableError(error);
  }
});

$("weddingPaymentForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const expenseId = form.elements.expenseId.value;
  const paymentId = form.elements.paymentId.value;
  $("weddingPaymentStatus").textContent = "Guardando...";
  try {
    if (paymentId) {
      state.wedding = await api(`/api/wedding/payments/${paymentId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          date: form.elements.date.value,
          amount: form.elements.amount.value,
          originAccount: form.elements.originAccount.value,
          note: form.elements.note.value,
        }),
      });
    } else {
      state.wedding = await api(`/api/wedding/expenses/${expenseId}/payments`, {
        method: "POST",
        body: new FormData(form),
      });
    }
  } catch (error) {
    $("weddingPaymentStatus").textContent = readableError(error);
    return;
  }
  closeModals();
  toast(paymentId ? "Abono actualizado." : "Abono registrado.");
  renderWedding();
  await loadReports();
  await refreshMonthlyData();
  await loadDueSoon();
  // Al editar, se vuelve al historial para seguir revisando los demas abonos.
  if (paymentId) openWeddingReceipts(expenseId);
});

$("editTransactionForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const data = Object.fromEntries(new FormData(form).entries());
  const transactionId = data.id;
  delete data.id;
  $("editTransactionStatus").textContent = "Guardando...";
  try {
    await api(`/api/transactions/${transactionId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
  } catch (error) {
    $("editTransactionStatus").textContent = readableError(error);
    return;
  }
  closeModals();
  toast("Movimiento actualizado.");
  await Promise.all([refreshMonthlyData(), loadReports(), refreshLinkedSections()]);
});

$("confirmDeleteBtn").addEventListener("click", async () => {
  const debtImportId = state.importDebtId;
  const ahorroDetailId = state.ahorroDetailAhorroId;
  let deleted;
  let deletedCount = 1;
  if (state.deleteTransactionIds.length > 1) {
    deletedCount = state.deleteTransactionIds.length;
    deleted = await api("/api/transactions/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids: state.deleteTransactionIds }),
    });
  } else if (state.deleteTransactionIds.length === 1) {
    deleted = await api(`/api/transactions/${state.deleteTransactionIds[0]}`, { method: "DELETE" });
  } else if (state.deleteTransactionId) {
    deleted = await api(`/api/transactions/${state.deleteTransactionId}`, { method: "DELETE" });
  } else {
    return;
  }
  toastDeleted(deletedCount > 1 ? `${deletedCount} movimientos eliminados.` : "Movimiento eliminado.", deleted?.undo);
  if (debtImportId) {
    // Borrar un gasto desde "Importar estado de cuenta" no debe cerrar ese modal.
    $("deleteTransactionModal").hidden = true;
    state.deleteTransactionId = null;
    state.deleteTransactionIds = [];
    await loadDebtCardTransactions(debtImportId);
    await loadDebts();
    await loadPapelera();
  } else if (ahorroDetailId) {
    // Borrar un movimiento desde el detalle de un Ahorro/Fondo no debe cerrar ese modal.
    $("deleteTransactionModal").hidden = true;
    state.deleteTransactionId = null;
    state.deleteTransactionIds = [];
    await refreshMonthlyData();
    showAhorroDetail(ahorroDetailId);
  } else {
    closeModals();
    await Promise.all([refreshMonthlyData(), refreshLinkedSections()]);
  }
});

function closeAttachmentViewer() {
  $("weddingAttachmentViewModal").hidden = true;
  $("weddingAttachmentViewer").innerHTML = "";
}

$("weddingAttachmentViewChangeBtn").addEventListener("click", () => {
  const expenseId = state.weddingAttachmentViewerExpenseId;
  if (!expenseId) return;
  closeAttachmentViewer();
  openWeddingAttachmentForm(expenseId);
});

document.querySelectorAll("[data-close-modal]").forEach((element) => {
  if (element.closest("#weddingAttachmentViewModal")) {
    element.addEventListener("click", closeAttachmentViewer);
  } else if (element.closest("#debtImportModal")) {
    element.addEventListener("click", closeStatementImport);
  } else if (element.closest("#deleteTransactionModal")) {
    element.addEventListener("click", () => {
      if (state.importDebtId) {
        // Cancelar el borrado desde "Importar estado de cuenta" no debe cerrar ese modal.
        $("deleteTransactionModal").hidden = true;
        state.deleteTransactionId = null;
        state.deleteTransactionIds = [];
      } else {
        closeModals();
      }
    });
  } else {
    element.addEventListener("click", closeModals);
  }
});

$("monthInput").addEventListener("change", () => {
  $("manualForm").elements.date.value = defaultDateForSelectedMonth();
  $("cashExpenseDate").value = defaultDateForSelectedMonth();
  setHouseDefaultDate();
  refreshMonthlyData();
  loadHouse();
  loadReports();
});

// ---- Trabajos: pagos recibidos por empresa ----
function fmtJobMoney(amount, currency) {
  return (currency === "USD" ? fmtUsd : fmtMoney).format(amount || 0);
}

function findJob(jobId) {
  return (state.jobs?.jobs || []).find((entry) => String(entry.id) === String(jobId));
}

function jobMatrixHtml(jobs, keys, labels, mapKey) {
  const head = `<tr><th>Empresa</th>${labels.map((label) => `<th class="money">${escapeHtml(label)}</th>`).join("")}<th class="money">Total</th></tr>`;
  if (jobs.length === 0) {
    return { head, body: emptyRow(keys.length + 2, { icon: "briefcase", title: "Aún no hay empresas", text: "Cuando agregues una empresa verás aquí lo que te paga cada mes." }) };
  }
  const cell = (amount) => `<td class="money">${amount ? fmtMoney.format(amount) : "-"}</td>`;
  const totals = keys.map(() => 0);
  const rows = jobs.map((job) => {
    const values = keys.map((key) => job[mapKey]?.[key] || 0);
    values.forEach((value, idx) => {
      totals[idx] += value;
    });
    const total = values.reduce((sum, value) => sum + value, 0);
    return `<tr><td>${escapeHtml(job.name)}</td>${values.map(cell).join("")}<td class="money"><strong>${fmtMoney.format(total)}</strong></td></tr>`;
  });
  const grand = totals.reduce((sum, value) => sum + value, 0);
  rows.push(
    `<tr><td><strong>Totales</strong></td>${totals.map((value) => `<td class="money"><strong>${fmtMoney.format(value)}</strong></td>`).join("")}<td class="money"><strong>${fmtMoney.format(grand)}</strong></td></tr>`,
  );
  return { head, body: rows.join("") };
}

function renderJobs() {
  const data = state.jobs;
  if (!data) return;
  const jobs = data.jobs || [];
  const payments = data.payments || [];
  $("jobsMonthKpi").textContent = fmtMoney.format(data.monthCollected || 0);
  $("jobsYearKpi").textContent = fmtMoney.format(data.yearCollected || 0);
  $("jobsBonusKpi").textContent = fmtMoney.format(data.bonusYear || 0);
  $("jobsYearLabel").textContent = `Recibido en ${data.year}`;
  $("jobsBonusLabel").textContent = `Aguinaldo + Bono 14 de ${data.year}`;
  $("jobsYearColumn").textContent = `Total de ${data.year} (Q)`;
  $("jobsMonthlyTitle").textContent = `Pagos por empresa por mes - ${data.year}`;
  $("jobsConceptTitle").textContent = `Pagos por empresa por concepto - ${data.year}`;
  $("jobsCount").textContent =
    jobs.length === 0 ? "Sin empresas registradas." : `${jobs.length} empresa${jobs.length === 1 ? "" : "s"} registrada${jobs.length === 1 ? "" : "s"}.`;

  $("jobsBody").innerHTML =
    jobs.length === 0
      ? emptyRow(6, { icon: "briefcase", title: "Agrega tu primera empresa o trabajo", text: "Después podrás registrar cada pago recibido: sueldo, aguinaldo, bono 14 y más.", actions: [{ label: "Agregar empresa", type: "focus", target: "jobForm:name", primary: true }] })
      : jobs
          .map((job) => {
            const last = job.lastPayment;
            return `
            <tr data-job-id="${job.id}">
              <td>${escapeHtml(job.name)}${job.note ? `<br><small class="muted-text">${escapeHtml(job.note)}</small>` : ""}</td>
              <td>${escapeHtml(job.currency)}</td>
              <td>${
                job.receivedThisMonth
                  ? `<span class="pill paid">Recibido</span><br><small class="muted-text">${fmtJobMoney(job.monthAmount, job.currency)}</small>`
                  : `<span class="pill pending">Sin pago</span>`
              }</td>
              <td>${
                last
                  ? `${fmtJobMoney(last.amount, job.currency)} · ${escapeHtml(last.concept)}<br><small class="muted-text">${escapeHtml(formatDisplayDate(last.date))}</small>`
                  : "-"
              }</td>
              <td class="money">${fmtMoney.format(job.yearTotal)}</td>
              <td class="actions-cell">
                <button class="table-action success-text" type="button" data-job-action="pay">Registrar pago</button>
                <button class="table-action" type="button" data-job-action="edit">Editar</button>
                <button class="table-action danger-text" type="button" data-job-action="delete">Eliminar</button>
              </td>
            </tr>`;
          })
          .join("");

  const query = normalizeSearch($("jobSearch").value);
  const jobFilter = fillFilterSelect("jobPaymentsJobFilter", payments.map((payment) => payment.jobName), "Todas");
  const matchedPayments = payments.filter(
    (payment) =>
      (!jobFilter || payment.jobName === jobFilter) &&
      matchesSearch(
        [
          payment.date,
          payment.jobName,
          payment.concept,
          payment.account || "",
          payment.ahorroName || "",
          payment.note || "",
          fmtJobMoney(payment.amount, payment.currency),
          payment.has_attachment ? "con comprobante" : "sin comprobante",
        ],
        query,
      ),
  );
  const paymentInGtq = (payment) => (payment.currency === "USD" ? Number(payment.gtqAmount || 0) : Number(payment.amount || 0));
  const filtered = sortRows("jobPayments", matchedPayments, {
    date: (payment) => payment.date,
    job: (payment) => payment.jobName,
    concept: (payment) => payment.concept,
    amount: paymentInGtq,
    account: (payment) => payment.account || "",
  });
  setClearFiltersButton("jobPaymentsClearFilters", Boolean(jobFilter));
  renderTableSummary("jobPaymentsSummary", matchedPayments.length, payments.length, "pagos", [
    { label: "Total", value: fmtMoney.format(matchedPayments.reduce((sum, payment) => sum + paymentInGtq(payment), 0)), className: "amount-income" },
  ]);
  $("jobPaymentsCount").textContent =
    payments.length === 0 ? "Sin pagos registrados." : `${payments.length} pago${payments.length === 1 ? "" : "s"} registrado${payments.length === 1 ? "" : "s"}.`;
  const paged = paginate("jobPayments", filtered, $("jobPaymentsBody"), renderJobs, pagerSignature(query, jobFilter));
  $("jobPaymentsBody").innerHTML =
    payments.length === 0
      ? emptyRow(7, { icon: "money", title: "Aún no hay pagos registrados", text: "Usa «Registrar pago» en una empresa de la tabla de arriba para anotar lo que recibiste.", actions: [{ label: "Ir a Empresas", type: "focus", target: "jobForm:name" }] })
      : filtered.length === 0
        ? emptyRow(7, { icon: "search", title: "No encontramos pagos", text: "Prueba con otra palabra o quita el filtro de empresa.", actions: [{ label: "Limpiar búsqueda y filtros", type: "clear", target: "jobSearch,jobPaymentsJobFilter" }] })
        : paged
            .map((payment) => {
              const usd = payment.currency === "USD";
              return `
              <tr data-job-payment-id="${payment.id}">
                <td>${escapeHtml(formatDisplayDate(payment.date))}</td>
                <td>${escapeHtml(payment.jobName)}</td>
                <td>${escapeHtml(payment.concept)}</td>
                <td class="money">${fmtJobMoney(payment.amount, payment.currency)}${
                  usd && payment.exchangeRate
                    ? `<br><small class="muted-text">${fmtMoney.format(payment.gtqAmount)} (TC ${payment.exchangeRate.toFixed(4)})</small>`
                    : ""
                }</td>
                <td>${escapeHtml(payment.account || "-")}${
                  payment.ahorroName
                    ? `<br><small class="muted-text">Depositado en ${escapeHtml(payment.ahorroName)}</small>`
                    : ""
                }</td>
                <td>${
                  payment.has_attachment
                    ? `<button class="table-action success-text" type="button" data-job-payment-action="view-attachment" data-attachment-name="${escapeHtml(payment.attachment_name || "Comprobante")}" data-attachment-mime="${escapeHtml(payment.attachment_mime || "")}">Abrir</button>
                       <button class="table-action" type="button" data-job-payment-action="attachment">Cambiar</button>`
                    : `<button class="table-action" type="button" data-job-payment-action="attachment">Adjuntar</button>`
                }</td>
                <td class="actions-cell">
                  <button class="table-action info-text" type="button" data-job-payment-action="view">Ver</button>
                  ${
                    payment.ahorroId || !jobAhorroOptions().length
                      ? ""
                      : `<button class="table-action success-text" type="button" data-job-payment-action="deposit">Depositar</button>`
                  }
                  <button class="table-action" type="button" data-job-payment-action="edit">Editar</button>
                  <button class="table-action danger-text" type="button" data-job-payment-action="delete">Eliminar</button>
                </td>
              </tr>`;
            })
            .join("");

  const byMonth = jobMatrixHtml(jobs, data.months || [], (data.months || []).map((value) => MONTHS_ES[Number(value.slice(5)) - 1]), "byMonth");
  $("jobsMonthlyHead").innerHTML = byMonth.head;
  $("jobsMonthlyBody").innerHTML = byMonth.body;
  const byConcept = jobMatrixHtml(jobs, data.concepts || [], data.concepts || [], "byConcept");
  $("jobsConceptHead").innerHTML = byConcept.head;
  $("jobsConceptBody").innerHTML = byConcept.body;
}

function resetJobForm() {
  const form = $("jobForm");
  form.reset();
  form.elements.id.value = "";
  form.elements.currency.disabled = false;
  $("jobFormTitle").textContent = "Agregar empresa o trabajo";
  $("jobSaveBtn").textContent = "Guardar empresa";
  $("jobCancelBtn").hidden = true;
}

function openJobEditForm(job) {
  const form = $("jobForm");
  form.elements.id.value = job.id;
  form.elements.name.value = job.name;
  form.elements.currency.value = job.currency;
  // La moneda no se puede cambiar cuando ya hay pagos: sus montos estan en esa moneda.
  form.elements.currency.disabled = job.paymentsCount > 0;
  form.elements.note.value = job.note || "";
  $("jobFormTitle").textContent = "Editar empresa o trabajo";
  $("jobSaveBtn").textContent = "Guardar cambios";
  $("jobCancelBtn").hidden = false;
  $("jobStatus").textContent = "";
  form.scrollIntoView({ behavior: "smooth", block: "start" });
}

// Cuentas de ahorro a las que se puede depositar un pago (los fondos no cuentan).
function jobAhorroOptions() {
  return (state.ahorros?.ahorros || state.jobs?.ahorros || []).filter(
    (ahorro) => (ahorro.type || "Ahorro") === "Ahorro",
  );
}

function findJobPayment(paymentId) {
  return (state.jobs?.payments || []).find((entry) => String(entry.id) === String(paymentId));
}

// Sin "payment" abre el formulario para registrar un pago nuevo; con "payment" lo edita.
function openJobPaymentForm(jobId, payment = null) {
  const job = findJob(jobId);
  if (!job) return;
  const usd = job.currency === "USD";
  const editing = Boolean(payment);
  const form = $("jobPaymentForm");
  form.reset();
  form.elements.jobId.value = jobId;
  form.elements.paymentId.value = editing ? payment.id : "";
  form.elements.month.value = $("monthInput").value;
  form.elements.date.value = editing ? payment.date : todayLocalIso();
  $("jobPaymentTitle").textContent = editing ? `Editar pago de ${job.name}` : `Registrar pago de ${job.name}`;
  $("jobPaymentSaveBtn").textContent = editing ? "Guardar cambios" : "Guardar pago";
  $("jobPaymentConcept").innerHTML = optionList(
    state.jobs.concepts || [],
    editing ? payment.concept : "Sueldo mensual",
  );
  // El sueldo suele repetirse: se precarga el ultimo monto de sueldo registrado.
  form.elements.amount.value = editing ? payment.amount : job.lastSalary || "";
  $("jobPaymentAmountLabel").textContent = usd ? "Monto ($)" : "Monto (Q)";
  $("jobPaymentRateField").hidden = !usd;
  if (usd && editing && payment.exchangeRate) form.elements.exchangeRate.value = payment.exchangeRate;
  $("jobPaymentAccount").innerHTML = optionList(
    state.jobs.accounts || [],
    editing && payment.account ? payment.account : usd ? roleAccount("usd") : roleAccount("main"),
  );
  form.elements.note.value = editing ? payment.note || "" : "";
  // "Depositar en un ahorro": suma el pago al saldo del ahorro elegido (ademas del ingreso).
  // Al registrar uno nuevo se ofrece el ahorro de Banrural; al editar, el que ya tenia.
  // La lista sale del modulo de Ahorros (siempre al dia), solo cuentas de ahorro, no fondos.
  const ahorroOptions = jobAhorroOptions();
  const defaultAhorro = ahorroOptions.find((ahorro) => ahorro.account === roleAccount("savings"));
  const ahorroChoice = editing ? payment.ahorroId : defaultAhorro?.id;
  $("jobPaymentAhorro").innerHTML =
    `<option value="">No depositar en ahorro</option>` +
    ahorroOptions.map((ahorro) => `<option value="${ahorro.id}">${escapeHtml(ahorro.name)}</option>`).join("");
  $("jobPaymentAhorro").value = ahorroChoice ? String(ahorroChoice) : "";
  // El comprobante de un pago ya guardado se cambia desde la columna Comprobante.
  $("jobPaymentFileField").hidden = editing;
  $("jobPaymentStatus").textContent = "";
  state.jobPaymentJobId = jobId;
  openModal("jobPaymentModal");
}

function openJobDepositForm(paymentId) {
  const payment = findJobPayment(paymentId);
  if (!payment) return;
  const options = jobAhorroOptions();
  const preferred = options.find((ahorro) => ahorro.account === roleAccount("savings")) || options[0];
  $("jobDepositInfo").textContent =
    `${payment.concept} de ${payment.jobName} por ${fmtJobMoney(payment.amount, payment.currency)}` +
    (payment.currency === "USD" ? ` (se deposita el equivalente: ${fmtMoney.format(payment.gtqAmount)})` : "") +
    `. El depósito quedará con la fecha de hoy (${formatDisplayDate(todayLocalIso())}).`;
  $("jobDepositAhorro").innerHTML = options
    .map((ahorro) => `<option value="${ahorro.id}">${escapeHtml(ahorro.name)}</option>`)
    .join("");
  if (preferred) $("jobDepositAhorro").value = String(preferred.id);
  $("jobDepositStatus").textContent = "";
  state.jobDepositPaymentId = paymentId;
  openModal("jobDepositModal");
}

function openJobPaymentDetail(paymentId) {
  const payment = findJobPayment(paymentId);
  if (!payment) return;
  const usd = payment.currency === "USD";
  const rows = [
    detailItem("Empresa", escapeHtml(payment.jobName)),
    detailItem("Concepto", escapeHtml(payment.concept)),
    detailItem("Fecha de pago", escapeHtml(formatDisplayDate(payment.date))),
    detailItem("Cuenta", escapeHtml(payment.account || "-")),
    detailItem("Depositado en ahorro", payment.ahorroName ? escapeHtml(payment.ahorroName) : "No"),
  ];
  if (usd) {
    rows.push(detailItem("Tipo de cambio", payment.exchangeRate ? payment.exchangeRate.toFixed(4) : "-"));
    rows.push(detailItem("Equivalente en quetzales", escapeHtml(fmtMoney.format(payment.gtqAmount))));
  }
  if (payment.note) rows.push(detailItem("Nota", escapeHtml(payment.note)));
  rows.push(detailItem("Comprobante", payment.has_attachment ? escapeHtml(payment.attachment_name || "Adjunto") : "Sin comprobante"));
  $("jobPaymentDetail").innerHTML = `
    <div class="detail-hero">
      <span class="pill paid">${escapeHtml(payment.concept)}</span>
      <div class="detail-hero-amount">${escapeHtml(fmtJobMoney(payment.amount, payment.currency))}</div>
      <p class="detail-hero-desc">${escapeHtml(payment.jobName)}</p>
    </div>
    <div class="detail-list">${rows.join("")}</div>`;
  $("jobPaymentViewAttachmentBtn").hidden = !payment.has_attachment;
  state.jobPaymentViewId = payment.id;
  openModal("jobPaymentViewModal");
}

function showJobPaymentAttachment(paymentId, name, mime) {
  const url = `/api/jobs/payments/${paymentId}/attachment`;
  $("weddingAttachmentViewTitle").textContent = name || "Comprobante";
  $("weddingAttachmentOpenLink").href = url;
  $("weddingAttachmentViewer").innerHTML = mime.startsWith("image/")
    ? `<img src="${url}" alt="${escapeHtml(name || "Comprobante")}" />`
    : `<iframe src="${url}" title="${escapeHtml(name || "Comprobante")}"></iframe>`;
  state.weddingAttachmentViewerExpenseId = null;
  $("weddingAttachmentViewChangeBtn").hidden = true;
  openModal("weddingAttachmentViewModal");
}

async function refreshAfterJobChange() {
  renderJobs();
  await loadAhorros();
  await loadReports();
  await refreshMonthlyData();
  await loadDueSoon();
}

$("jobCancelBtn").addEventListener("click", () => {
  resetJobForm();
  $("jobStatus").textContent = "";
});
$("jobSearch").addEventListener("input", renderJobs);
$("jobPaymentsJobFilter").addEventListener("change", renderJobs);
$("jobPaymentsClearFilters").addEventListener("click", () => {
  $("jobPaymentsJobFilter").value = "";
  renderJobs();
});
$("exportJobsBtn").addEventListener("click", () => downloadExport("/api/jobs/export", "trabajos"));

$("jobForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const jobId = form.elements.id.value;
  const data = {
    name: form.elements.name.value,
    currency: form.elements.currency.value,
    note: form.elements.note.value,
    month: $("monthInput").value,
  };
  $("jobStatus").textContent = jobId ? "Actualizando..." : "Guardando...";
  try {
    state.jobs = await api(jobId ? `/api/jobs/${jobId}` : "/api/jobs", {
      method: jobId ? "PUT" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    resetJobForm();
    done("jobStatus", jobId ? "Cambios de la empresa guardados." : "Empresa guardada.");
    renderJobs();
  } catch (error) {
    $("jobStatus").textContent = readableError(error);
  }
});

$("jobsBody").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-job-action]");
  if (!button) return;
  const row = button.closest("tr[data-job-id]");
  const job = row && findJob(row.dataset.jobId);
  if (!job) return;
  const action = button.dataset.jobAction;
  if (action === "pay") {
    openJobPaymentForm(job.id);
  } else if (action === "edit") {
    openJobEditForm(job);
  } else if (action === "delete") {
    state.pendingDeleteEntity = { kind: "job", id: job.id };
    $("deleteEntityText").textContent =
      `Vas a eliminar "${job.name}" y todos sus pagos. Los ingresos que generaron se van a la Papelera y podrás restaurarlos desde ahí.`;
    openModal("deleteEntityModal");
  }
});

$("jobPaymentForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  $("jobPaymentStatus").textContent = "Guardando...";
  const paymentId = form.elements.paymentId.value;
  try {
    if (paymentId) {
      state.jobs = await api(`/api/jobs/payments/${paymentId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          concept: form.elements.concept.value,
          date: form.elements.date.value,
          amount: form.elements.amount.value,
          exchangeRate: form.elements.exchangeRate.value,
          account: form.elements.account.value,
          ahorroId: form.elements.ahorroId.value,
          note: form.elements.note.value,
          month: form.elements.month.value,
        }),
      });
    } else {
      state.jobs = await api(`/api/jobs/${form.elements.jobId.value}/payments`, {
        method: "POST",
        body: new FormData(form),
      });
    }
    closeModals();
    toast(paymentId ? "Pago actualizado." : "Pago registrado.");
    await refreshAfterJobChange();
  } catch (error) {
    $("jobPaymentStatus").textContent = readableError(error);
  }
});

$("jobPaymentsBody").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-job-payment-action]");
  if (!button) return;
  const row = button.closest("tr[data-job-payment-id]");
  if (!row) return;
  const paymentId = row.dataset.jobPaymentId;
  const action = button.dataset.jobPaymentAction;
  if (action === "view") {
    openJobPaymentDetail(paymentId);
  } else if (action === "deposit") {
    openJobDepositForm(paymentId);
  } else if (action === "edit") {
    const payment = findJobPayment(paymentId);
    if (payment) openJobPaymentForm(payment.jobId, payment);
  } else if (action === "view-attachment") {
    showJobPaymentAttachment(paymentId, button.dataset.attachmentName || "Comprobante", button.dataset.attachmentMime || "");
  } else if (action === "attachment") {
    const form = $("jobAttachmentForm");
    form.reset();
    form.elements.month.value = $("monthInput").value;
    $("jobAttachmentStatus").textContent = "";
    state.jobAttachmentPaymentId = paymentId;
    openModal("jobAttachmentModal");
  } else if (action === "delete") {
    state.pendingDeleteEntity = { kind: "job-payment", id: paymentId };
    const deleted = findJobPayment(paymentId);
    $("deleteEntityText").textContent = deleted?.ahorroName
      ? `Vas a eliminar este pago. El ingreso y el depósito en ${deleted.ahorroName} se van a la Papelera, y el saldo de ese ahorro baja de nuevo.`
      : "Vas a eliminar este pago. El ingreso que generó se va a la Papelera y podrás restaurarlo desde ahí.";
    openModal("deleteEntityModal");
  }
});

$("jobDepositForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const paymentId = state.jobDepositPaymentId;
  if (!paymentId) return;
  $("jobDepositStatus").textContent = "Depositando...";
  try {
    state.jobs = await api(`/api/jobs/payments/${paymentId}/deposit`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ahorroId: $("jobDepositAhorro").value, month: $("monthInput").value }),
    });
  } catch (error) {
    $("jobDepositStatus").textContent = readableError(error);
    return;
  }
  closeModals();
  toast("Pago depositado en el ahorro.");
  await refreshAfterJobChange();
});

$("jobPaymentViewEditBtn").addEventListener("click", () => {
  const payment = findJobPayment(state.jobPaymentViewId);
  if (!payment) return;
  closeModals();
  openJobPaymentForm(payment.jobId, payment);
});

$("jobPaymentViewAttachmentBtn").addEventListener("click", () => {
  const payment = findJobPayment(state.jobPaymentViewId);
  if (!payment) return;
  closeModals();
  showJobPaymentAttachment(payment.id, payment.attachment_name || "Comprobante", payment.attachment_mime || "");
});

$("jobAttachmentForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const paymentId = state.jobAttachmentPaymentId;
  if (!paymentId || !form.elements.attachment.files[0]) return;
  $("jobAttachmentStatus").textContent = "Guardando archivo...";
  try {
    state.jobs = await api(`/api/jobs/payments/${paymentId}/attachment`, {
      method: "POST",
      body: new FormData(form),
    });
    closeModals();
    toast("Comprobante adjuntado.");
    renderJobs();
  } catch (error) {
    $("jobAttachmentStatus").textContent = readableError(error);
  }
});

// ---------------------------------------------------------------------------
// Perfil del usuario: foto, datos personales, logo y color, acceso y contraseña
// ---------------------------------------------------------------------------
state.profile = null;
const profileDraft = { photoFile: null, photoUrl: null, logoFile: null, logoUrl: null, color: null };

// Las acciones del perfil devuelven los errores por campo en JSON; api() no los conserva.
async function profileRequest(path, options = {}) {
  const res = await fetch(path, options);
  if (res.status === 401 && !AUTH_DISABLED) {
    showLogin();
    throw new Error("La sesión venció. Inicia sesión de nuevo.");
  }
  let data = {};
  try {
    data = await res.json();
  } catch (error) {
    // Respuesta sin cuerpo JSON.
  }
  if (!res.ok) {
    const failure = new Error(data.message || "No se pudo completar la acción");
    failure.errors = data.errors || {};
    throw failure;
  }
  return data;
}

const jsonRequest = (method, body) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

function renderAvatar(element, profile, previewUrl = null) {
  const url = previewUrl || (profile.hasPhoto ? `/api/profile/photo?v=${encodeURIComponent(profile.photoVersion)}` : "");
  element.textContent = "";
  if (url) {
    const image = document.createElement("img");
    image.src = url;
    image.alt = "";
    element.append(image);
  } else {
    element.textContent = profile.initials || "?";
  }
}

function applyBrand(brand) {
  let style = $("brandStyle");
  if (!style) {
    style = document.createElement("style");
    style.id = "brandStyle";
    document.head.append(style);
  }
  style.textContent = brand.css || "";
}

// Texto que se lee mejor encima de un color (misma regla que usa el servidor).
function textOnColor(hex) {
  const channel = (offset) => {
    const value = parseInt(hex.slice(offset, offset + 2), 16) / 255;
    return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  const luminance = 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
  const contrastWhite = 1.05 / (luminance + 0.05);
  const contrastDark = (luminance + 0.05) / (0.0066 + 0.05);
  return contrastWhite >= contrastDark ? "#ffffff" : "#111318";
}

function setProfileStatus(element, text, kind = "") {
  element.textContent = text || "";
  element.classList.toggle("ok", kind === "ok");
  element.classList.toggle("error", kind === "error");
}

function showFieldErrors(form, errors = {}) {
  form.querySelectorAll("[data-error-for]").forEach((small) => {
    const message = errors[small.dataset.errorFor] || "";
    small.textContent = message;
    const input = form.elements[small.dataset.errorFor];
    if (input) input.setAttribute("aria-invalid", message ? "true" : "false");
  });
}

function fillProfileForms() {
  const profile = state.profile;
  if (!profile) return;
  const data = $("profileDataForm").elements;
  data.firstName.value = profile.firstName;
  data.lastName.value = profile.lastName;
  data.phone.value = profile.phone;
  $("profileInfoEmail").value = profile.email;
  $("profileInfoUsername").value = profile.username;
  const login = $("profileLoginForm").elements;
  login.email.value = profile.email;
  login.username.value = profile.username;
  login.password.value = "";
}

function renderBrandSection() {
  const brand = state.profile.brand;
  const chosen = profileDraft.color || brand.color;
  const text = textOnColor(chosen);
  const changed = chosen !== brand.color || profileDraft.logoFile !== null;

  const logoBox = $("brandLogoPreview");
  const logoUrl = profileDraft.logoUrl || (brand.hasLogo ? `/api/brand/logo?v=${encodeURIComponent(brand.logoVersion)}` : "");
  logoBox.textContent = "";
  logoBox.style.background = "";
  if (logoUrl) {
    const image = document.createElement("img");
    image.src = logoUrl;
    image.alt = "Logo";
    logoBox.append(image);
  } else {
    logoBox.textContent = "F";
    logoBox.style.background = chosen;
    logoBox.style.color = text;
  }
  $("brandLogoPickText").textContent = brand.hasLogo || profileDraft.logoFile ? "Cambiar logo" : "Subir logo";
  $("brandLogoRemove").hidden = !brand.hasLogo || profileDraft.logoFile !== null;

  $("brandSwatches")
    .querySelectorAll(".swatch")
    .forEach((swatch) => swatch.setAttribute("aria-pressed", String(swatch.dataset.color === chosen)));
  $("brandCustomDot").style.background = chosen;
  $("brandCustomColor").value = chosen;

  for (const id of ["brandPreviewButton", "brandPreviewTab"]) {
    $(id).style.background = chosen;
    $(id).style.color = text;
  }
  $("brandPreviewPill").style.background = `${chosen}1f`;
  $("brandPreviewPill").style.color = chosen;

  $("brandSave").disabled = !changed;
  $("brandUndo").hidden = !changed;
  $("brandReset").hidden = changed || brand.color === brand.defaultColor;
}

function buildBrandSwatches() {
  const holder = $("brandSwatches");
  holder.textContent = "";
  for (const option of state.profile.brand.colors) {
    const swatch = document.createElement("button");
    swatch.type = "button";
    swatch.className = "swatch";
    swatch.dataset.color = option.hex;
    swatch.title = option.name;
    swatch.setAttribute("aria-label", option.name);
    swatch.style.background = option.hex;
    holder.append(swatch);
  }
}

function renderProfile() {
  const profile = state.profile;
  if (!profile) return;
  renderAvatar($("profileAvatar"), profile);
  $("profileChipName").textContent = profile.displayName;
  $("profileChipEmail").textContent = profile.email;
  renderAvatar($("profilePhotoPreview"), profile, profileDraft.photoUrl);
  $("profilePhotoSave").hidden = profileDraft.photoFile === null;
  $("profilePhotoRemove").hidden = !profile.hasPhoto || profileDraft.photoFile !== null;
  renderBrandSection();
  renderMailStatus();
  renderOwnerOptions(Boolean(profile.isOwner));
}

function renderOwnerOptions(isOwner) {
  $("profileTab-usuarios").hidden = !isOwner;
  // Solo el administrador puede traer el acceso de otro equipo al restaurar.
  $("backupKeepProfile").closest("label").hidden = !isOwner;
  if (isOwner) loadAccounts();
  else if (sessionStorage.getItem("finanzas-profile-tab") === "usuarios") setProfileTab("datos");
}

async function loadProfile() {
  try {
    const [profile, projects] = await Promise.all([
      profileRequest("/api/profile"),
      // Un servidor sin reiniciar aun no conoce las secciones: el perfil debe cargar igual.
      api("/api/projects").catch(() => ({ projects: [], kinds: [] })),
    ]);
    state.profile = profile;
    state.projects = projects.projects;
    state.projectKinds = projects.kinds;
    syncProjectNav();
    applyBrand(state.profile.brand);
    applyPreferences(state.profile);
    if (!$("brandSwatches").children.length) buildBrandSwatches();
    fillProfileForms();
    renderProfile();
  } catch (error) {
    console.error(error);
  }
}

// Revisa el archivo al elegirlo para no mostrar una vista previa rota; el servidor vuelve a validarlo.
function imageProblem(file, maxMegabytes, label) {
  if (!/\.(jpe?g|png|webp)$/i.test(file.name)) return `${label} debe ser JPG, PNG o WebP`;
  if (file.size > maxMegabytes * 1024 * 1024) return `${label} pesa más de ${maxMegabytes} MB`;
  return "";
}

function clearPhotoDraft() {
  if (profileDraft.photoUrl) URL.revokeObjectURL(profileDraft.photoUrl);
  profileDraft.photoFile = null;
  profileDraft.photoUrl = null;
  $("profilePhotoInput").value = "";
}

function clearLogoDraft() {
  if (profileDraft.logoUrl) URL.revokeObjectURL(profileDraft.logoUrl);
  profileDraft.logoFile = null;
  profileDraft.logoUrl = null;
  profileDraft.color = null;
  $("brandLogoInput").value = "";
}

// --- Foto ---
$("profilePhotoInput").addEventListener("change", (event) => {
  const file = event.target.files?.[0];
  const problem = file ? imageProblem(file, 3, "La foto") : "";
  if (problem) {
    clearPhotoDraft();
    setProfileStatus($("profilePhotoStatus"), problem, "error");
    renderProfile();
    return;
  }
  if (profileDraft.photoUrl) URL.revokeObjectURL(profileDraft.photoUrl);
  profileDraft.photoFile = file || null;
  profileDraft.photoUrl = file ? URL.createObjectURL(file) : null;
  setProfileStatus($("profilePhotoStatus"), "");
  renderProfile();
});

$("profilePhotoSave").addEventListener("click", async () => {
  const status = $("profilePhotoStatus");
  const form = new FormData();
  form.append("photo", profileDraft.photoFile);
  setProfileStatus(status, "Subiendo...");
  try {
    const result = await profileRequest("/api/profile/photo", { method: "POST", body: form });
    state.profile = result.profile;
    clearPhotoDraft();
    renderProfile();
    setProfileStatus(status, result.message, "ok");
  } catch (error) {
    setProfileStatus(status, readableError(error), "error");
  }
});

$("profilePhotoRemove").addEventListener("click", async () => {
  const accepted = await askDialog({ title: "Quitar foto", message: "¿Quitar tu foto de perfil? Se mostrarán tus iniciales.", confirmLabel: "Quitar", danger: true });
  if (!accepted) return;
  const status = $("profilePhotoStatus");
  try {
    const result = await profileRequest("/api/profile/photo", { method: "DELETE" });
    state.profile = result.profile;
    renderProfile();
    setProfileStatus(status, result.message, "ok");
  } catch (error) {
    setProfileStatus(status, readableError(error), "error");
  }
});

// --- Datos personales ---
$("profileGoAccess").addEventListener("click", () => setProfileTab("acceso"));

$("profileDataForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const status = form.querySelector("[data-status]");
  const values = Object.fromEntries(new FormData(form).entries());
  setProfileStatus(status, "Guardando...");
  try {
    const result = await profileRequest("/api/profile", jsonRequest("PUT", values));
    state.profile = result.profile;
    showFieldErrors(form);
    fillProfileForms();
    renderProfile();
    setProfileStatus(status, result.message, "ok");
  } catch (error) {
    showFieldErrors(form, error.errors);
    setProfileStatus(status, Object.keys(error.errors || {}).length ? "" : readableError(error), "error");
  }
});

// --- Logo y color ---
$("brandSwatches").addEventListener("click", (event) => {
  const swatch = event.target.closest(".swatch");
  if (!swatch) return;
  profileDraft.color = swatch.dataset.color;
  setProfileStatus($("brandStatus"), "");
  renderBrandSection();
});

$("brandCustomColor").addEventListener("input", (event) => {
  profileDraft.color = event.target.value.toLowerCase();
  setProfileStatus($("brandStatus"), "");
  renderBrandSection();
});

$("brandLogoInput").addEventListener("change", (event) => {
  const file = event.target.files?.[0];
  const problem = file ? imageProblem(file, 2, "El logo") : "";
  if (problem) {
    event.target.value = "";
    setProfileStatus($("brandStatus"), problem, "error");
    return;
  }
  if (profileDraft.logoUrl) URL.revokeObjectURL(profileDraft.logoUrl);
  profileDraft.logoFile = file || null;
  profileDraft.logoUrl = file ? URL.createObjectURL(file) : null;
  setProfileStatus($("brandStatus"), "");
  renderBrandSection();
});

$("brandUndo").addEventListener("click", () => {
  clearLogoDraft();
  setProfileStatus($("brandStatus"), "");
  renderBrandSection();
});

async function saveBrand(color) {
  const status = $("brandStatus");
  setProfileStatus(status, "Guardando...");
  try {
    let brand = state.profile.brand;
    if (profileDraft.logoFile) {
      const form = new FormData();
      form.append("logo", profileDraft.logoFile);
      brand = (await profileRequest("/api/brand/logo", { method: "POST", body: form })).brand;
    }
    if (color && color !== brand.color) {
      brand = (await profileRequest("/api/brand", jsonRequest("PUT", { color }))).brand;
    }
    state.profile.brand = brand;
    clearLogoDraft();
    applyBrand(brand);
    renderProfile();
    setProfileStatus(status, "Guardado. Ya se ve en todo el sistema.", "ok");
  } catch (error) {
    setProfileStatus(status, readableError(error), "error");
  }
}

$("brandSave").addEventListener("click", () => saveBrand(profileDraft.color));
$("brandReset").addEventListener("click", () => saveBrand(state.profile.brand.defaultColor));

$("brandLogoRemove").addEventListener("click", async () => {
  const accepted = await askDialog({ title: "Quitar logo", message: "¿Quitar el logo? Volverá a mostrarse la letra F.", confirmLabel: "Quitar", danger: true });
  if (!accepted) return;
  try {
    const result = await profileRequest("/api/brand/logo", { method: "DELETE" });
    state.profile.brand = result.brand;
    applyBrand(result.brand);
    renderProfile();
    setProfileStatus($("brandStatus"), result.message, "ok");
  } catch (error) {
    setProfileStatus($("brandStatus"), readableError(error), "error");
  }
});

// --- Correo y usuario de acceso ---
$("profileLoginForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const status = form.querySelector("[data-status]");
  const values = Object.fromEntries(new FormData(form).entries());
  setProfileStatus(status, "Guardando...");
  try {
    const result = await profileRequest("/api/profile/login", jsonRequest("PUT", values));
    showFieldErrors(form);
    await loadProfile();
    setProfileStatus(status, result.message, "ok");
  } catch (error) {
    showFieldErrors(form, error.errors);
    const message = error.errors?.form || (Object.keys(error.errors || {}).length ? "" : readableError(error));
    setProfileStatus(status, message, "error");
    form.elements.password.value = "";
  }
});

// --- Contraseña ---
$("profilePasswordForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const status = form.querySelector("[data-status]");
  const values = Object.fromEntries(new FormData(form).entries());
  setProfileStatus(status, "Guardando...");
  try {
    const result = await profileRequest("/api/profile/password", jsonRequest("PUT", values));
    showFieldErrors(form);
    form.reset();
    setProfileStatus(status, result.message, "ok");
  } catch (error) {
    showFieldErrors(form, error.errors);
    setProfileStatus(status, Object.keys(error.errors || {}).length ? "" : readableError(error), "error");
  }
});

// --- Respaldo y restauración ---
const formatBytes = (bytes) => (bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`);
const formatBackupDate = (iso) =>
  new Intl.DateTimeFormat("es-GT", { dateStyle: "medium", timeStyle: "short" }).format(new Date(iso));

async function loadBackups() {
  try {
    state.backups = await api("/api/backup/status");
    renderBackups();
  } catch (error) {
    // Si falla (por ejemplo sin sesion) la seccion queda como esta.
  }
}

function renderBackups() {
  const data = state.backups;
  if (!data) return;
  $("backupSummary").textContent =
    (data.auto ? `Se crea una copia automática cada ${data.autoEveryHours} horas. ` : "") +
    `Se conservan las últimas ${data.keep}.`;
  $("backupList").innerHTML = data.backups.length
    ? data.backups
        .map(
          (backup) => `
        <div class="backup-row">
          <div class="backup-row-info">
            <strong>${escapeHtml(formatBackupDate(backup.createdAt))}</strong>
            <small>${formatBytes(backup.size)}${backup.kind === "antes-de-restaurar" ? " · antes de restaurar" : ""}</small>
          </div>
          <div class="backup-row-actions">
            <a class="ghost button-link" href="/api/backup/file?name=${encodeURIComponent(backup.name)}" download>Descargar</a>
            <button class="ghost danger-soft" type="button" data-backup-delete="${escapeHtml(backup.name)}">Eliminar</button>
          </div>
        </div>`,
        )
        .join("")
    : `<p class="backup-hint">Todavía no hay copias guardadas en el servidor.</p>`;
}

$("backupExportBtn").addEventListener("click", () => {
  window.location.href = "/api/backup/export";
  toast("Descargando el respaldo completo…", { type: "info" });
});

$("backupCreateBtn").addEventListener("click", async () => {
  const button = $("backupCreateBtn");
  const status = $("backupStatus");
  button.disabled = true;
  setProfileStatus(status, "Guardando copia...");
  try {
    state.backups = await api("/api/backup/create", { method: "POST" });
    renderBackups();
    setProfileStatus(status, "");
    toast("Copia guardada en el servidor.");
  } catch (error) {
    setProfileStatus(status, readableError(error), "error");
  } finally {
    button.disabled = false;
  }
});

$("backupList").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-backup-delete]");
  if (!button) return;
  const accepted = await askDialog({ title: "Eliminar copia", message: "¿Eliminar esta copia guardada en el servidor? No se puede deshacer.", confirmLabel: "Eliminar", danger: true });
  if (!accepted) return;
  try {
    state.backups = await api(`/api/backup/file?name=${encodeURIComponent(button.dataset.backupDelete)}`, { method: "DELETE" });
    renderBackups();
    toast("Copia eliminada.", { type: "info" });
  } catch (error) {
    toast(readableError(error), { type: "error" });
  }
});

function syncRestoreButton() {
  $("backupRestoreBtn").disabled = !($("backupRestoreFile").files?.length && $("backupRestoreConfirm").checked);
}
$("backupRestoreFile").addEventListener("change", syncRestoreButton);
$("backupRestoreConfirm").addEventListener("change", syncRestoreButton);

$("backupRestoreForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = $("backupRestoreFile").files?.[0];
  const status = $("backupRestoreStatus");
  if (!file || !$("backupRestoreConfirm").checked) return;
  const maxMb = state.backups?.maxRestoreMb || 100;
  if (file.size > maxMb * 1048576) {
    setProfileStatus(status, `El archivo pesa más de ${maxMb} MB, que es el máximo permitido.`, "error");
    return;
  }
  const keepProfile = $("backupKeepProfile").checked;
  $("backupRestoreBtn").disabled = true;
  setProfileStatus(status, "Restaurando... no cierres esta página.");
  try {
    const result = await profileRequest(`/api/backup/restore?keepProfile=${keepProfile ? 1 : 0}`, {
      method: "POST",
      headers: { "Content-Type": "application/zip", "X-Restore-Confirm": "RESTAURAR" },
      body: file,
    });
    $("backupRestoreForm").reset();
    syncRestoreButton();
    setProfileStatus(status, "");
    const movimientos = result.tables?.transactions ?? 0;
    toast(`Respaldo restaurado: ${movimientos} movimientos y ${result.attachments} archivos adjuntos.`);
    await Promise.all([refreshAll(), loadBackups(), loadProfile()]);
  } catch (error) {
    setProfileStatus(status, readableError(error), "error");
    syncRestoreButton();
  }
});

$("profileChip").addEventListener("click", () => setActiveView("profileView"));

// Orden del menu lateral: el usuario arrastra las opciones (o usa Alt + flechas) y se recuerda en su cuenta.
const NAV_ORDER_KEY = "finanzas-nav-order";
const navMenuEl = document.querySelector(".nav-menu");
const navButtons = () => [...navMenuEl.querySelectorAll(".nav-item")];
const DEFAULT_NAV_ORDER = navButtons().map((button) => button.dataset.view);
let draggedNavItem = null;
// Lo que ya viene oculto de fabrica (Gastos de boda) no es una eleccion de la persona.
const BUILTIN_HIDDEN_VIEWS = navButtons().filter((button) => button.hidden).map((button) => button.dataset.view);
// Las secciones de proyecto van al final (junto al boton para crear otra) mientras no se reordene el menu.
function defaultNavOrder() {
  return [...DEFAULT_NAV_ORDER, ...(state.projects || []).map((project) => `project-${project.id}`)];
}
// Las que esta cuenta no tiene (cuentas nuevas): ni en el menu ni en Perfil > Apariencia.
const absentViews = () => state.profile?.preferences?.absentViews || [];
const hideableViews = () =>
  defaultNavOrder().filter((view) => !FIXED_VIEWS.includes(view) && !BUILTIN_HIDDEN_VIEWS.includes(view) && !absentViews().includes(view));

function applyHiddenViews(hidden) {
  navButtons().forEach((button) => {
    const view = button.dataset.view;
    button.hidden = BUILTIN_HIDDEN_VIEWS.includes(view) || absentViews().includes(view) || hidden.includes(view);
  });
  // Los accesos de «Proximos pagos» dependen de que secciones hay; pueden haberse pintado antes.
  if (state.dueSoon) renderDueSoon();
  renderDashboardLayout();
  // En el orden normal de la lista, aunque el menu este reordenado.
  const listed = hideableViews();
  $("menuSections").hidden = !listed.length;
  $("menuSectionsHint").textContent = listed.length
    ? "Desmarca las que no uses. No se borra nada: puedes volver a mostrarlas cuando quieras. Dashboard, Gastos y deudas y Reportes siempre se muestran."
    : "Aquí aparecerán las secciones que crees. Dashboard, Gastos y deudas y Reportes siempre se muestran.";
  $("menuSections").innerHTML = listed
    .map((view) => {
      const label = navMenuEl.querySelector(`[data-view="${view}"] .nav-label`).textContent;
      return `<label><input type="checkbox" value="${view}"${hidden.includes(view) ? "" : " checked"} /> ${escapeHtml(label)}</label>`;
    })
    .join("");
}

$("menuSections").addEventListener("change", () => {
  const hidden = [...$("menuSections").querySelectorAll("input:not(:checked)")].map((input) => input.value);
  applyHiddenViews(hidden);
  if (state.profile?.preferences) state.profile.preferences.hiddenViews = hidden;
  savePreferences({ hiddenViews: hidden });
});

function currentNavOrder() {
  return navButtons().map((button) => button.dataset.view);
}

function applyNavOrder(order) {
  const byView = new Map(navButtons().map((button) => [button.dataset.view, button]));
  // Lo que no este en el orden guardado (por ejemplo una opcion nueva) queda al final en su orden normal.
  const finalOrder = [
    ...order.filter((view) => byView.has(view)),
    ...defaultNavOrder().filter((view) => !order.includes(view)),
  ];
  finalOrder.forEach((view) => navMenuEl.appendChild(byView.get(view)));
}

function syncNavOrderReset() {
  $("navOrderReset").hidden = currentNavOrder().join() === defaultNavOrder().join();
}

function saveNavOrder() {
  syncNavOrderReset();
  const isDefault = currentNavOrder().join() === defaultNavOrder().join();
  if (state.profile?.preferences) state.profile.preferences.navOrder = isDefault ? null : currentNavOrder();
  savePreferences({ navOrder: isDefault ? null : currentNavOrder() });
}

async function savePreferences(changes) {
  try {
    const result = await profileRequest("/api/preferences", jsonRequest("PUT", changes));
    if (state.profile) state.profile.preferences = result.preferences;
    return true;
  } catch (error) {
    toast("No se pudo guardar tu preferencia. " + readableError(error), { type: "error" });
    return false;
  }
}

// Orden que quedo guardado en el navegador antes de que las preferencias fueran por cuenta.
function legacyNavOrder() {
  try {
    const saved = JSON.parse(localStorage.getItem(NAV_ORDER_KEY) || "null");
    return Array.isArray(saved) ? saved : null;
  } catch (error) {
    return null;
  }
}

// Cada cuenta ve su tema y su menu. Lo que habia en el navegador pasa a la cuenta del dueño una sola vez.
function applyPreferences(profile) {
  if (!profile.preferences) return;
  const { theme, navOrder, hiddenViews, viewLabels } = profile.preferences;
  applyViewLabels(viewLabels || {});
  applyHiddenViews(hiddenViews || []);
  const legacyOrder = profile.isOwner && !navOrder ? legacyNavOrder() : null;
  applyNavOrder(navOrder || legacyOrder || defaultNavOrder());
  syncNavOrderReset();
  const previousTheme = state.theme;
  const chosen = sessionStorage.getItem(THEME_CHOICE_KEY);
  sessionStorage.removeItem(THEME_CHOICE_KEY);
  // Las cuentas nuevas empiezan en claro; el dueño sin tema guardado conserva el del navegador.
  applyTheme(chosen || theme || (profile.isOwner ? state.theme : "light"));
  if (state.theme !== previousTheme) redrawCharts();
  const changes = {};
  if (legacyOrder) changes.navOrder = currentNavOrder();
  if (chosen ? chosen !== theme : !theme && profile.isOwner) changes.theme = state.theme;
  if (Object.keys(changes).length) savePreferences(changes);
  localStorage.removeItem(NAV_ORDER_KEY);
}

function visibleNavButtons() {
  return navButtons().filter((button) => !button.hidden);
}

function moveNavItem(button, direction) {
  const visible = visibleNavButtons();
  const target = visible[visible.indexOf(button) + direction];
  if (!target) return;
  if (direction < 0) navMenuEl.insertBefore(button, target);
  else navMenuEl.insertBefore(button, target.nextElementSibling);
  button.focus();
  saveNavOrder();
}

function bindNavDrag(button) {
  button.draggable = true;
  button.addEventListener("dragstart", (event) => {
    draggedNavItem = button;
    button.classList.add("dragging");
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", button.dataset.view);
  });
  button.addEventListener("dragend", () => {
    button.classList.remove("dragging");
    draggedNavItem = null;
    saveNavOrder();
  });
  button.addEventListener("keydown", (event) => {
    if (!event.altKey || (event.key !== "ArrowUp" && event.key !== "ArrowDown")) return;
    event.preventDefault();
    moveNavItem(button, event.key === "ArrowUp" ? -1 : 1);
  });
}
navButtons().forEach(bindNavDrag);

navMenuEl.addEventListener("dragover", (event) => {
  if (!draggedNavItem) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = "move";
  const target = event.target.closest(".nav-item");
  if (!target || target === draggedNavItem || target.hidden) return;
  const box = target.getBoundingClientRect();
  const after = event.clientY > box.top + box.height / 2;
  const reference = after ? target.nextElementSibling : target;
  if (reference !== draggedNavItem) navMenuEl.insertBefore(draggedNavItem, reference);
});

navMenuEl.addEventListener("drop", (event) => {
  if (draggedNavItem) event.preventDefault();
});

$("navOrderReset").addEventListener("click", () => {
  applyNavOrder(defaultNavOrder());
  saveNavOrder();
});

syncNavOrderReset();

// Boton de hamburguesa: oculta o muestra el menu lateral y recuerda la eleccion.
const SIDEBAR_COLLAPSED_KEY = "finanzas-sidebar-collapsed";

function setSidebarCollapsed(collapsed) {
  document.body.classList.toggle("sidebar-collapsed", collapsed);
  $("menuToggle").setAttribute("aria-expanded", String(!collapsed));
  try {
    localStorage.setItem(SIDEBAR_COLLAPSED_KEY, collapsed ? "1" : "0");
  } catch (error) {
    // Sin almacenamiento local simplemente no se recuerda la eleccion.
  }
}

// En pantallas chicas el menu es un panel que se abre encima y se cierra al elegir; no se recuerda.
const smallScreen = window.matchMedia("(max-width: 980px)");

function setMenuOpen(open) {
  document.body.classList.toggle("menu-open", open);
  $("menuToggle").setAttribute("aria-expanded", String(open));
}

function syncMenuMode() {
  document.body.classList.remove("menu-open");
  if (smallScreen.matches) {
    document.body.classList.remove("sidebar-collapsed");
    setMenuOpen(false);
  } else {
    setSidebarCollapsed(localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "1");
  }
}

$("menuToggle").addEventListener("click", () => {
  if (smallScreen.matches) setMenuOpen(!document.body.classList.contains("menu-open"));
  else setSidebarCollapsed(!document.body.classList.contains("sidebar-collapsed"));
});
$("menuBackdrop").addEventListener("click", () => setMenuOpen(false));
$("mainMenu").addEventListener("click", (event) => {
  if (smallScreen.matches && event.target.closest(".nav-item, .nav-add")) setMenuOpen(false);
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || !document.body.classList.contains("menu-open")) return;
  setMenuOpen(false);
  $("menuToggle").focus();
});
smallScreen.addEventListener("change", syncMenuMode);
syncMenuMode();

// En celular las tablas .stack-table se ven como lista: cada celda toma el titulo de su columna.
document.querySelectorAll("table.stack-table").forEach((table) => {
  const label = () => {
    const heads = [...table.tHead.rows[0].cells].map((th) => th.textContent.trim());
    for (const row of table.tBodies[0].rows) {
      if (row.cells.length === heads.length) [...row.cells].forEach((cell, index) => { cell.dataset.label = heads[index]; });
    }
  };
  new MutationObserver(label).observe(table.tBodies[0], { childList: true });
  label();
});

boot().catch((error) => {
  console.error(error);
  $("importStatus").textContent = "No se pudo cargar la app local.";
});





// ---------------------------------------------------------------------------
// Secciones de proyecto con presupuesto que crea cada persona (Perfil > Apariencia).
const PROJECT_ICONS = {
  folder: ["Carpeta", '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>'],
  plane: ["Viaje", '<path d="M17.8 19.2 16 11l3.5-3.5C21 6 21.5 4 21 3c-1-.5-3 0-4.5 1.5L13 8 4.8 6.2c-.5-.1-.9.1-1.1.5l-.3.5c-.2.5-.1 1 .3 1.3L9 12l-2 3H4l-1 1 3 2 2 3 1-1v-3l3-2 3.5 5.3c.3.4.8.5 1.3.3l.5-.2c.4-.3.6-.7.5-1.2z"/>'],
  hammer: ["Obra", '<path d="m15 12-8.5 8.5a2.12 2.12 0 0 1-3-3L12 9"/><path d="m18 15 4-4"/><path d="m21.5 11.5-1.9-1.9A2 2 0 0 1 19 8.2V7l-3.6-3.6A5 5 0 0 0 11.9 2H9l1.8 1.6A6 6 0 0 1 13 8.2V9l2 2h1.2a2 2 0 0 1 1.4.6l1.9 1.9"/>'],
  book: ["Estudios", '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/>'],
  gift: ["Celebración", '<rect x="3" y="8" width="18" height="4" rx="1"/><path d="M12 8v13M19 12v7a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-7M7.5 8a2.5 2.5 0 0 1 0-5C11 3 12 8 12 8s1-5 4.5-5a2.5 2.5 0 0 1 0 5"/>'],
  car: ["Vehículo", '<path d="M19 17h2v-4l-2-5H5l-2 5v4h2"/><circle cx="7" cy="17" r="2"/><circle cx="17" cy="17" r="2"/><path d="M9 17h6M3 13h18"/>'],
  heart: ["Corazón", '<path d="M19 14c1.5-1.5 3-3.2 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.8 0-3 .5-4.5 2-1.5-1.5-2.7-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4 3 5.5l7 7Z"/>'],
  home: ["Casa", '<path d="M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8"/><path d="M3 10a2 2 0 0 1 .7-1.5l7-6a2 2 0 0 1 2.6 0l7 6A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'],
  paw: ["Mascota", '<circle cx="11" cy="4" r="2"/><circle cx="18" cy="8" r="2"/><circle cx="20" cy="16" r="2"/><path d="M9 10a5 5 0 0 1 5 5v3.5a3.5 3.5 0 0 1-6.84 1.05q-.64-2.43-3.34-3.6a3.5 3.5 0 0 1 .53-6.53A5 5 0 0 1 9 10Z"/>'],
  phone: ["Tecnología", '<rect x="5" y="2" width="14" height="20" rx="2"/><path d="M12 18h.01"/>'],
};
const KIND_ICONS = { viaje: "plane", obra: "hammer", estudios: "book", evento: "gift", vehiculo: "car", otro: "folder" };

function projectIcon(key) {
  const [, paths] = PROJECT_ICONS[key] || PROJECT_ICONS.folder;
  return `<svg class="nav-icon" viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${paths}</svg>`;
}

// Una opcion del menu por cada seccion de la cuenta.
function syncProjectNav() {
  navButtons()
    .filter((button) => button.dataset.view.startsWith("project-"))
    .forEach((button) => button.remove());
  (state.projects || []).forEach((project) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "nav-item";
    button.dataset.view = `project-${project.id}`;
    button.title = project.name;
    button.innerHTML = `${projectIcon(project.icon)}<span class="nav-label">${escapeHtml(project.name)}</span>`;
    button.addEventListener("click", () => setActiveView(button.dataset.view));
    bindNavDrag(button);
    navMenuEl.appendChild(button);
  });
}

function refreshProjectNav(projects) {
  state.projects = projects;
  syncProjectNav();
  const preferences = state.profile?.preferences || {};
  applyNavOrder(preferences.navOrder || defaultNavOrder());
  applyHiddenViews(preferences.hiddenViews || []);
  syncNavOrderReset();
}

function openProject() {
  if (state.project?.id !== state.projectId) {
    state.project = null;
    resetProjectExpenseForm();
    $("projectSearch").value = "";
    $("projectExpensesBody").innerHTML = "";
  }
  loadProject();
}

async function loadProject() {
  const id = state.projectId;
  if (!id) return;
  const project = await api(`/api/projects/${id}`);
  if (state.projectId !== id) return;
  state.project = project;
  renderProject();
}

function showProject(project) {
  state.project = project;
  renderProject();
  loadDueSoon();
}

function resetProjectExpenseForm() {
  const form = $("projectExpenseForm");
  form.reset();
  form.elements.id.value = "";
  form.querySelectorAll("[data-new-only]").forEach((field) => (field.hidden = false));
  form.elements.originAccount.innerHTML = optionList(state.meta.accounts || [], roleAccount("main"));
  form.elements.paymentDate.value = todayLocalIso();
  $("projectFormTitle").textContent = "Agregar gasto";
  $("projectSaveBtn").textContent = "Guardar gasto";
  $("projectCancelBtn").hidden = true;
  $("projectStatus").textContent = "";
}

function renderProject() {
  const data = state.project;
  if (!data) return;
  const progress = Math.min(data.progress || 0, 1);
  const hasBudget = Number(data.budget) > 0;
  $("projectKindText").textContent = projectKindLabel(data.kind);
  $("projectBudgetKpi").textContent = hasBudget ? fmtMoney.format(data.budget) : "Sin definir";
  $("projectPendingKpi").textContent = fmtMoney.format(data.pending);
  $("projectPaidKpi").textContent = fmtMoney.format(data.paid);
  $("projectAvailableKpi").textContent = hasBudget ? fmtMoney.format(data.available) : "—";
  $("projectProgressText").textContent = hasBudget ? `${Math.round((data.progress || 0) * 100)}%` : "Sin presupuesto";
  $("projectProgressBar").style.width = `${hasBudget ? progress * 100 : 0}%`;

  const query = normalizeSearch($("projectSearch").value);
  const expenses = data.expenses.filter((expense) =>
    matchesSearch(
      [expense.date, expense.description, expense.category, expense.vendor, expense.status, fmtMoney.format(expense.amount)],
      query,
    ),
  );
  const paged = paginate("project", expenses, $("projectExpensesBody"), renderProject, pagerSignature(data.id, query));
  $("projectExpensesBody").innerHTML =
    data.expenses.length === 0
      ? emptyRow(9, { icon: "inbox", title: "Aún no hay gastos en este proyecto", text: "Anota lo que vas a pagar y luego registra tus abonos.", actions: [{ label: "Agregar gasto", type: "focus", target: "projectExpenseForm:description", primary: true }] })
      : expenses.length === 0
        ? emptyRow(9, { icon: "search", title: "No encontramos gastos", text: "Prueba con otra palabra.", actions: [{ label: "Limpiar búsqueda", type: "clear", target: "projectSearch" }] })
        : paged
            .map(
              (expense) => `
            <tr data-project-expense="${expense.id}">
              <td>${escapeHtml(expense.date ? formatDisplayDate(expense.date) : "Sin fecha")}</td>
              <td>${escapeHtml(expense.description)}</td>
              <td>${escapeHtml(expense.category)}</td>
              <td>${escapeHtml(expense.vendor || "-")}</td>
              <td class="money">${fmtMoney.format(expense.amount)}</td>
              <td class="money">${fmtMoney.format(expense.paid_amount)}</td>
              <td class="money">${fmtMoney.format(expense.pending_amount)}</td>
              <td><span class="pill ${statusClass(expense.status)}">${escapeHtml(expense.status)}</span></td>
              <td class="actions-cell">
                <button class="table-action success-text" type="button" data-project-action="payments">Abonos</button>
                ${
                  expense.has_attachment
                    ? '<button class="table-action info-text" type="button" data-project-action="view">Ver documento</button>'
                    : ""
                }
                <button class="table-action" type="button" data-project-action="attach">${expense.has_attachment ? "Cambiar documento" : "Adjuntar"}</button>
                <button class="table-action warning-text" type="button" data-project-action="edit">Editar</button>
                <button class="table-action danger-text" type="button" data-project-action="delete">Eliminar</button>
              </td>
            </tr>`,
            )
            .join("");
  if (!$("projectPaymentsModal").hidden) renderProjectPayments();
}

function projectExpense(expenseId) {
  return state.project?.expenses.find((expense) => String(expense.id) === String(expenseId));
}

function renderProjectPayments() {
  const expense = projectExpense($("projectPaymentsModal").dataset.expense);
  if (!expense) {
    $("projectPaymentsModal").hidden = true;
    return;
  }
  $("projectPaymentsTitle").textContent = `Abonos: ${expense.description}`;
  $("projectPaymentList").innerHTML = expense.payments.length
    ? expense.payments
        .map(
          (payment) => `
            <div class="wedding-payment-row" data-project-payment="${payment.id}">
              <div class="wedding-payment-row-main">
                <strong>${fmtMoney.format(payment.amount)}</strong>
                <small>${escapeHtml(formatDisplayDate(payment.date))} · ${escapeHtml(payment.account)}</small>
              </div>
              <div class="wedding-payment-row-actions">
                ${payment.has_attachment ? '<button class="table-action success-text" type="button" data-payment-do="view">Ver boleta</button>' : ""}
                <button class="table-action" type="button" data-payment-do="attach">${payment.has_attachment ? "Cambiar" : "Adjuntar boleta"}</button>
                <button class="table-action warning-text" type="button" data-payment-do="edit">Editar</button>
                <button class="table-action danger-text" type="button" data-payment-do="delete">Eliminar</button>
              </div>
            </div>`,
        )
        .join("")
    : '<p class="wedding-payment-history-empty">Aún no hay abonos para este gasto.</p>';
  const form = $("projectPaymentForm");
  form.hidden = Number(expense.pending_amount) <= 0;
  form.elements.amount.max = expense.pending_amount;
}

function openProjectPayments(expense) {
  const form = $("projectPaymentForm");
  form.reset();
  form.elements.date.value = todayLocalIso();
  form.elements.amount.value = expense.pending_amount || "";
  form.elements.originAccount.innerHTML = optionList(state.meta.accounts, roleAccount("main"));
  $("projectPaymentStatus").textContent = "";
  $("projectPaymentsModal").dataset.expense = expense.id;
  openModal("projectPaymentsModal");
  renderProjectPayments();
}

// Un solo selector de archivo para adjuntar el documento de un gasto o la boleta de un abono.
function pickProjectFile(upload) {
  const input = $("projectFileInput");
  input.value = "";
  input.onchange = async () => {
    const file = input.files[0];
    if (!file) return;
    const body = new FormData();
    body.append("attachment", file);
    try {
      await upload(body);
      toast("Archivo guardado.", { type: "success" });
      await loadProject();
    } catch (error) {
      toast(readableError(error), { type: "error" });
    }
  };
  input.click();
}

function showProjectDocument(expense) {
  const url = `/api/projects/expenses/${expense.id}/attachment`;
  const name = expense.attachment_name || "Documento";
  $("weddingAttachmentViewTitle").textContent = name;
  $("weddingAttachmentOpenLink").href = url;
  $("weddingAttachmentViewer").innerHTML = (expense.attachment_mime || "").startsWith("image/")
    ? `<img src="${url}" alt="${escapeHtml(name)}" />`
    : `<iframe src="${url}" title="${escapeHtml(name)}"></iframe>`;
  state.weddingAttachmentViewerExpenseId = null;
  $("weddingAttachmentViewChangeBtn").hidden = true;
  openModal("weddingAttachmentViewModal");
}

$("projectExpensesBody").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-project-action]");
  if (!button) return;
  const expense = projectExpense(button.closest("[data-project-expense]").dataset.projectExpense);
  const action = button.dataset.projectAction;
  if (action === "payments") {
    openProjectPayments(expense);
  } else if (action === "view") {
    showProjectDocument(expense);
  } else if (action === "attach") {
    pickProjectFile((body) => api(`/api/projects/expenses/${expense.id}/attachment`, { method: "POST", body }));
  } else if (action === "edit") {
    resetProjectExpenseForm();
    const form = $("projectExpenseForm");
    ["id", "description", "category", "date", "amount", "vendor"].forEach((name) => (form.elements[name].value = expense[name] ?? ""));
    form.querySelectorAll("[data-new-only]").forEach((field) => (field.hidden = true));
    $("projectFormTitle").textContent = "Editar gasto";
    $("projectSaveBtn").textContent = "Guardar cambios";
    $("projectCancelBtn").hidden = false;
    form.scrollIntoView({ behavior: "smooth", block: "center" });
    form.elements.description.focus();
  } else if (action === "delete") {
    const ok = await askDialog({
      title: "Eliminar gasto",
      message: `Se eliminará «${expense.description}» con su documento. Sus abonos pasan a la Papelera.`,
      confirmLabel: "Eliminar",
      danger: true,
    });
    if (!ok) return;
    try {
      showProject(await api(`/api/projects/expenses/${expense.id}`, { method: "DELETE" }));
      toast("Gasto eliminado.");
      await refreshMonthlyData();
    } catch (error) {
      toast(readableError(error), { type: "error" });
    }
  }
});

$("projectPaymentList").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-payment-do]");
  if (!button) return;
  const expense = projectExpense($("projectPaymentsModal").dataset.expense);
  const id = button.closest("[data-project-payment]").dataset.projectPayment;
  const payment = expense.payments.find((item) => String(item.id) === id);
  const action = button.dataset.paymentDo;
  if (action === "attach") {
    pickProjectFile((body) => api(`/api/transactions/${id}/attachment`, { method: "POST", body }));
    return;
  }
  if (action === "delete") {
    const ok = await askDialog({ title: "Eliminar abono", message: "El movimiento pasa a la Papelera.", confirmLabel: "Eliminar", danger: true });
    if (!ok) return;
    try {
      const result = await api(`/api/transactions/${id}`, { method: "DELETE" });
      toastDeleted("Abono eliminado.", result.undo);
      await Promise.all([refreshMonthlyData(), loadDueSoon()]);
    } catch (error) {
      toast(readableError(error), { type: "error" });
    }
    return;
  }
  // Ver y editar usan las ventanas de Movimientos.
  closeModals();
  if (action === "view") showTransactionAttachment(id, payment.attachment_name, payment.attachment_mime || "");
  else await showEditTransaction(id);
});

$("projectExpenseForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const id = form.elements.id.value;
  $("projectStatus").textContent = "Guardando...";
  try {
    const project = id
      ? await api(`/api/projects/expenses/${id}`, jsonRequest("PUT", Object.fromEntries(["description", "category", "date", "amount", "vendor"].map((name) => [name, form.elements[name].value]))))
      : await api(`/api/projects/${state.projectId}/expenses`, { method: "POST", body: new FormData(form) });
    resetProjectExpenseForm();
    showProject(project);
    done("projectStatus", id ? "Gasto actualizado." : "Gasto guardado.");
    await refreshMonthlyData();
  } catch (error) {
    $("projectStatus").textContent = readableError(error);
  }
});

$("projectPaymentForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const expenseId = $("projectPaymentsModal").dataset.expense;
  $("projectPaymentStatus").textContent = "Guardando...";
  try {
    const project = await api(`/api/projects/expenses/${expenseId}/payments`, { method: "POST", body: new FormData(form) });
    form.elements.note.value = "";
    form.elements.attachment.value = "";
    showProject(project);
    form.elements.amount.value = projectExpense(expenseId)?.pending_amount || "";
    done("projectPaymentStatus", "Abono guardado.");
    await refreshMonthlyData();
  } catch (error) {
    $("projectPaymentStatus").textContent = readableError(error);
  }
});

$("projectCancelBtn").addEventListener("click", resetProjectExpenseForm);
$("projectSearch").addEventListener("input", renderProject);
$("projectExportBtn").addEventListener("click", () => {
  window.location.href = `/api/projects/${state.projectId}/export`;
});

function selectProjectIcon(key) {
  const input = $("projectIconOptions").querySelector(`input[value="${key}"]`);
  if (input) input.checked = true;
}

// Campo para escribir con sugerencias. La lista es propia porque la de <datalist> la pinta el navegador
// con sus colores. Al hacer clic salen todas; al escribir se filtran.
function bindCombo(input, list, options) {
  let active = -1;
  const items = () => [...list.children];
  const close = () => {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
  };
  const open = (filter = "") => {
    const query = normalizeSearch(filter);
    const matches = options().filter((option) => normalizeSearch(option).includes(query));
    active = -1;
    list.innerHTML = matches
      .map((option) => `<button type="button" role="option" tabindex="-1">${escapeHtml(option)}</button>`)
      .join("");
    list.hidden = !matches.length;
    input.setAttribute("aria-expanded", String(!list.hidden));
  };
  const choose = (value) => {
    input.value = value;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    close();
  };
  input.addEventListener("click", () => open());
  input.addEventListener("input", () => open(input.value));
  input.addEventListener("blur", close);
  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (list.hidden) open();
      const step = event.key === "ArrowDown" ? 1 : -1;
      active = (active + step + items().length) % items().length;
      items().forEach((item, index) => item.setAttribute("aria-selected", String(index === active)));
      items()[active]?.scrollIntoView({ block: "nearest" });
    } else if (event.key === "Enter" && !list.hidden && active >= 0) {
      event.preventDefault();
      choose(items()[active].textContent);
    } else if (event.key === "Escape" && !list.hidden) {
      event.preventDefault();
      event.stopPropagation();
      close();
    }
  });
  // Sin esto el clic en la lista le quita el foco al campo y se cierra antes de elegir.
  list.addEventListener("mousedown", (event) => event.preventDefault());
  list.addEventListener("click", (event) => {
    event.preventDefault();
    const option = event.target.closest("[role=option]");
    if (option) choose(option.textContent);
  });
}

bindCombo($("projectForm").elements.kind, $("projectKindList"), () => (state.projectKinds || []).map((kind) => kind.label));
bindCombo($("projectExpenseForm").elements.category, $("projectCategoryList"), () => state.project?.categories || []);

// Los tipos sugeridos se guardan con clave; los que escribe la persona, con su nombre.
function projectKindLabel(kind) {
  return (state.projectKinds || []).find((item) => item.key === kind)?.label || kind;
}

function openProjectForm(project = null) {
  const form = $("projectForm");
  form.reset();
  form.dataset.id = project?.id || "";
  $("projectIconOptions").innerHTML = Object.entries(PROJECT_ICONS)
    .map(([key, [label]]) => `<label title="${label}"><input type="radio" name="icon" value="${key}" aria-label="${label}" />${projectIcon(key)}</label>`)
    .join("");
  if (project) {
    form.elements.kind.value = projectKindLabel(project.kind);
    form.elements.name.value = project.name;
    form.elements.budget.value = project.budget || "";
  }
  selectProjectIcon(project?.icon || "folder");
  $("projectModalTitle").textContent = project ? "Editar sección" : "Nueva sección";
  $("projectFormSubmit").textContent = project ? "Guardar cambios" : "Crear sección";
  $("projectFormStatus").textContent = "";
  openModal("projectModal");
  form.elements.name.focus();
}

function startNewSection() {
  if (state.projectKinds.length) openProjectForm();
  else toast("Reinicia el servidor para poder crear secciones.", { type: "error" });
}
$("newSectionBtn").addEventListener("click", startNewSection);
$("navNewSectionBtn").addEventListener("click", startNewSection);
$("dashboardSectionCards").addEventListener("click", (event) => {
  const card = event.target.closest("[data-section-view], [data-section-new]");
  if (!card) return;
  if (card.dataset.sectionView) setActiveView(card.dataset.sectionView);
  else startNewSection();
});
$("projectEditBtn").addEventListener("click", () => state.project && openProjectForm(state.project));
// Al elegir un tipo sugerido se propone su icono.
$("projectForm").elements.kind.addEventListener("input", (event) => {
  const kind = (state.projectKinds || []).find((item) => item.label === event.target.value);
  if (kind) selectProjectIcon(KIND_ICONS[kind.key]);
});

$("projectForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const id = form.dataset.id;
  const data = Object.fromEntries(new FormData(form).entries());
  try {
    const result = await api(id ? `/api/projects/${id}` : "/api/projects", jsonRequest(id ? "PUT" : "POST", data));
    closeModals();
    refreshProjectNav(result.projects);
    setActiveView(`project-${result.id}`);
    await loadDueSoon();
    toast(id ? "Sección actualizada." : "Sección creada. La encuentras en el menú.", { type: "success" });
  } catch (error) {
    $("projectFormStatus").textContent = readableError(error);
  }
});

$("projectDeleteBtn").addEventListener("click", async () => {
  const project = state.project;
  if (!project) return;
  const ok = await askDialog({
    title: "Eliminar sección",
    message: `Se eliminará «${project.name}» con sus gastos y documentos. Los abonos ya anotados se quedan en Movimientos.`,
    confirmLabel: "Eliminar sección",
    danger: true,
  });
  if (!ok) return;
  try {
    const result = await api(`/api/projects/${project.id}`, { method: "DELETE" });
    state.project = null;
    refreshProjectNav(result.projects);
    setActiveView("summaryView");
    await loadDueSoon();
    toast("Sección eliminada.");
  } catch (error) {
    toast(readableError(error), { type: "error" });
  }
});

// Nombre e icono propios de las secciones del sistema, y quitarlas del menu (sin borrar datos).
const ORIGINAL_VIEW_LOOK = Object.fromEntries(
  navButtons().map((button) => [
    button.dataset.view,
    { name: button.querySelector(".nav-label").textContent, icon: button.querySelector("svg").outerHTML },
  ]),
);

function applyViewLabels(labels) {
  EDITABLE_VIEWS.forEach((view) => {
    const button = navMenuEl.querySelector(`[data-view="${view}"]`);
    const name = labels[view]?.name || ORIGINAL_VIEW_LOOK[view].name;
    button.querySelector(".nav-label").textContent = name;
    button.title = name;
    button.querySelector("svg").outerHTML = labels[view]?.icon ? projectIcon(labels[view].icon) : ORIGINAL_VIEW_LOOK[view].icon;
  });
}

async function saveViewLabel(view, label) {
  const labels = { ...state.profile?.preferences?.viewLabels };
  if (label.name || label.icon) labels[view] = label;
  else delete labels[view];
  if (!(await savePreferences({ viewLabels: labels }))) return;
  applyViewLabels(labels);
  applyHiddenViews(state.profile.preferences.hiddenViews || []);
  closeModals();
  setActiveView(view);
  toast("Sección actualizada.", { type: "success" });
}

async function setViewHidden(view, hide) {
  const others = (state.profile?.preferences?.hiddenViews || []).filter((item) => item !== view);
  const hidden = hide ? [...others, view] : others;
  if (!(await savePreferences({ hiddenViews: hidden }))) return false;
  applyHiddenViews(hidden);
  setActiveView(hide ? "summaryView" : view);
  return true;
}

$("viewEditBtn").addEventListener("click", () => {
  const view = state.activeView;
  const form = $("viewForm");
  const custom = state.profile?.preferences?.viewLabels?.[view] || {};
  form.dataset.view = view;
  form.elements.name.value = custom.name || ORIGINAL_VIEW_LOOK[view].name;
  const options = [["", "Original", ORIGINAL_VIEW_LOOK[view].icon]].concat(
    Object.entries(PROJECT_ICONS).map(([key, [label]]) => [key, label, projectIcon(key)]),
  );
  $("viewIconOptions").innerHTML = options
    .map(
      ([key, label, svg]) =>
        `<label title="${label}"><input type="radio" name="icon" value="${key}" aria-label="${label}"${key === (custom.icon || "") ? " checked" : ""} />${svg}</label>`,
    )
    .join("");
  openModal("viewModal");
  form.elements.name.focus();
});

$("viewForm").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const view = form.dataset.view;
  const name = form.elements.name.value.trim();
  const icon = new FormData(form).get("icon");
  saveViewLabel(view, {
    ...(name !== ORIGINAL_VIEW_LOOK[view].name && { name }),
    ...(icon && { icon }),
  });
});

$("viewResetBtn").addEventListener("click", () => saveViewLabel($("viewForm").dataset.view, {}));

$("viewRemoveBtn").addEventListener("click", async () => {
  const view = state.activeView;
  const name = $("viewTitle").textContent;
  const ok = await askDialog({
    title: "Quitar del menú",
    message: `«${name}» dejará de mostrarse. No se borra ningún dato y puedes volver a ponerla en Perfil > Apariencia.`,
    confirmLabel: "Quitar",
    danger: true,
  });
  if (ok && (await setViewHidden(view, true))) {
    toast(`Quitaste «${name}» del menú.`, { type: "info", actionLabel: "Deshacer", onAction: () => setViewHidden(view, false) });
  }
});
