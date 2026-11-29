// Mes y Planear (spec 012). El Mes es el tablero de un periodo. Desde la
// spec 033: lo que queda en el mes, las dos bolsas ("En el plan" y "Sin
// asignar") con sus anillos, los rubros con sus gastos, lo que quedó fuera
// del plan y las tarjetas. Un mes sin plan ofrece copiar el del mes anterior
// o planear en blanco (RF-10, RF-11 de la 012). Planear es el mismo mes en
// modo edición (RF-12 a RF-18 de la 012).
import { buildDashboard, copyNotice } from "../dashboard.js";
import { h, replace } from "../dom.js";
import {
  formatDay,
  formatDayShort,
  formatMonth,
  formatNumber,
  formatPesos,
  monthName,
  parseAmount,
  shiftPeriod,
} from "../format.js";
import { HALF_NAMES, groupMoves, planningText, rangeText } from "../cycle.js";
import {
  halvesProgress,
  missingText,
  needsConfirm,
  planProgress,
  rowRequest,
  statementRequest,
} from "../plan-rows.js";
import { MONTH_FIELDS, blankFilters, filterBoard, monthOptions, peopleOf } from "../filters.js";
import { isSavingsName } from "../withdrawals.js";
import { filterBar } from "./filter-bar.js";
import { OFFLINE_SAVE } from "./form.js";
import { monthTabs } from "./month-tabs.js";

const BUCKET_NAMES = { plan: "En el plan", free: "Sin asignar" };

/** Fija una propiedad CSS desde JavaScript: la CSP no deja escribir `style`
 * en el HTML, pero sí cambiarlo así (plan 012, "Barras"). */
function withVar(element, name, value) {
  element.style.setProperty(name, String(value));
  return element;
}

/** El mes elegido, compartido con Planear y Gastos (decisión 9). Sin elegir,
 * el actual, que dice la API (decisión 10). */
async function loadSummary(app, base) {
  const period = app.drafts.get("period");
  const summary = await app.api.get(`${base}/summary`, period ? { period } : undefined);
  app.drafts.set("period", summary.period);
  return summary;
}

function monthHead(app, title, onMove) {
  const move = (months) => {
    app.drafts.set("period", shiftPeriod(app.drafts.get("period"), months));
    app.notices.dismiss();
    onMove();
  };
  return h(
    "div",
    { class: "screen__head" },
    title,
    h(
      "div",
      { class: "month-switch" },
      h("button", { type: "button", "aria-label": "Mes anterior", onClick: () => move(-1) }, "‹"),
      h("button", { type: "button", "aria-label": "Mes siguiente", onClick: () => move(1) }, "›"),
    ),
  );
}

/** La cifra principal (spec 033, RF-11): lo que queda en el mes, con los
 * ingresos y lo gastado debajo. */
function heroBlock(board) {
  const { totals } = board;
  return h(
    "div",
    { class: "hero" },
    h("h2", { class: "label" }, "Te queda este mes"),
    h("p", { class: totals.balance < 0 ? "hero__figure over" : "hero__figure" }, formatPesos(totals.balance)),
    h(
      "p",
      { class: "hero__note" },
      "Ingresos ",
      h("span", { class: "figure" }, formatNumber(totals.income)),
      " · Gastado ",
      h("span", { class: "figure" }, formatNumber(totals.spent)),
    ),
  );
}

/** El rango de días del mes, si el espacio no usa el mes calendario: con
 * pago el 25, "25 nov – 24 dic". */
function rangeOf(summary) {
  if (!summary.starts_on) return "";
  const calendar = summary.starts_on.endsWith("-01") && summary.ends_on.startsWith(summary.period);
  return calendar ? "" : rangeText(summary.starts_on, summary.ends_on);
}

/** Una quincena del mes: lo que queda en ella, con lo que entró y lo gastado.
 * Lo que sobró de la primera pasa a la segunda. */
function halfBlock(row, today) {
  const current = today >= row.starts_on && today <= row.ends_on;
  const spent = row.plan_spent + row.spent_unplanned;
  return h(
    "article",
    { class: current ? "half half--current" : "half", "aria-current": current ? "date" : null },
    h(
      "h3",
      { class: "label" },
      HALF_NAMES[row.half],
      current && h("span", { class: "half__now" }, "Ahora"),
    ),
    h("p", { class: "half__range" }, rangeText(row.starts_on, row.ends_on)),
    h("p", { class: row.left < 0 ? "half__figure over" : "half__figure" }, formatPesos(row.left)),
    h(
      "p",
      { class: "half__note" },
      row.carried !== 0 && [
        row.carried < 0 ? "Faltó de la 1.ª " : "Viene de la 1.ª ",
        h("span", { class: "figure" }, formatNumber(Math.abs(row.carried))),
        " · ",
      ],
      "Entra ",
      h("span", { class: "figure" }, formatNumber(row.income)),
      " · Gastado ",
      h("span", { class: "figure" }, formatNumber(spent)),
    ),
    h(
      "p",
      { class: row.free < 0 ? "half__note over" : "half__note" },
      row.free < 0 ? "Planeado de más " : "Sin planear ",
      h("span", { class: "figure" }, formatNumber(Math.abs(row.free))),
      row.debts > 0 && [" · Tarjetas ", h("span", { class: "figure" }, formatNumber(row.debts))],
    ),
  );
}

function halvesBlock(summary) {
  if (!summary.halves?.length) return null;
  const today = new Date().toLocaleDateString("en-CA");
  return h(
    "section",
    { class: "stack", "aria-label": "Por quincena" },
    h("div", { class: "halves" }, summary.halves.map((row) => halfBlock(row, today))),
  );
}

/** Una bolsa con su anillo (RF-12). El anillo va oculto al lector de
 * pantalla: las cifras de abajo dicen lo mismo (RF-13). Excedida, lleva la
 * palabra y el rojo (decisión 8). */
function bucketBlock(bucket) {
  const ring = withVar(
    h(
      "div",
      { class: bucket.exceeded ? "ring ring--over" : "ring", "aria-hidden": "true" },
      !bucket.exceeded && h("span", { class: "ring__share" }, `${Math.round(bucket.fill * 100)}%`),
    ),
    "--fill",
    bucket.fill,
  );
  const left = bucket.exceeded
    ? h("p", { class: "bucket__left over" }, `excedido ${formatPesos(-bucket.remaining)}`)
    : h("p", { class: "bucket__left" }, `queda ${formatPesos(bucket.remaining)}`);
  return h(
    "div",
    { class: "bucket" },
    h("h3", { class: "label" }, BUCKET_NAMES[bucket.key]),
    ring,
    left,
    h(
      "p",
      { class: "bucket__note" },
      `gastado ${formatNumber(bucket.spent)} de ${formatNumber(Math.max(bucket.assigned, 0))}`,
    ),
  );
}

/** Las dos bolsas, lado a lado. Con una API anterior a la 033 no salen. */
function bucketsBlock(board) {
  if (!board.buckets) return null;
  return h(
    "section",
    { class: "stack", "aria-label": "Lo planeado y lo sin asignar" },
    h("div", { class: "buckets" }, board.buckets.map(bucketBlock)),
    board.overPlanned > 0 &&
      h("p", { class: "over" }, `Planeas ${formatPesos(board.overPlanned)} más de lo que ingresa.`),
  );
}

/** Lo que se escribe a la derecha de un rubro: lo que le queda, primero
 * (RF-15). Lo excedido lleva palabra y rojo. */
function itemStatus(item) {
  if (item.status === "over") {
    return h("span", { class: "figure over" }, `excedido ${formatPesos(-item.remaining)}`);
  }
  if (item.status === "done") return h("span", { class: "figure muted" }, "completo");
  if (item.status === "saved") return h("span", { class: "figure muted" }, "apartado");
  return h("span", { class: "figure" }, `queda ${formatPesos(item.remaining)}`);
}

/** Un rubro con su medidor (RF-15). Si tiene gastos en el mes es un botón
 * que los despliega ahí mismo (RF-16): fecha, detalle y monto. Todo va en
 * `<span>`, que es lo que un `<button>` admite dentro. */
function itemRow(item, people) {
  // Spec 035: con varios miembros, el nombre de la persona del rubro.
  const name = h(
    "span",
    {},
    item.name,
    people?.shared && item.assigneeId !== null && h("span", { class: "person-tag" }, people.nameOf(item.assigneeId)),
  );
  const meter = h(
    "span",
    { class: item.status === "over" ? "item__meter meter meter--over" : "item__meter meter", "aria-hidden": "true" },
    withVar(h("span", { class: "meter__fill" }), "--fill", item.fill),
  );
  const spent = h("span", {}, `${formatNumber(item.spent)} de ${formatNumber(item.planned)}`);
  const count = item.expenses.length;
  if (!count) {
    return h(
      "div",
      { class: "item" },
      name,
      itemStatus(item),
      meter,
      h("span", { class: "item__note" }, spent),
    );
  }
  const noun = count === 1 ? "1 gasto" : `${count} gastos`;
  const more = h("span", { class: "item__more" }, `ver ${noun}`);
  const list = h(
    "ul",
    { class: "moves", id: `item-${item.id}-expenses`, hidden: true, "aria-label": `Gastos de ${item.name}` },
    item.expenses.map((expense) =>
      h(
        "li",
        {},
        h("time", { datetime: expense.day }, formatDayShort(expense.day)),
        h("span", {}, expense.detail),
        h("span", { class: "figure" }, formatNumber(expense.amount)),
      ),
    ),
  );
  const toggle = h(
    "button",
    {
      type: "button",
      class: "item item__toggle",
      "aria-expanded": "false",
      "aria-controls": list.id,
      onClick: () => {
        const open = list.hidden;
        list.hidden = !open;
        toggle.setAttribute("aria-expanded", String(open));
        more.textContent = open ? "ocultar" : `ver ${noun}`;
      },
    },
    name,
    itemStatus(item),
    meter,
    h("span", { class: "item__note" }, spent, more),
  );
  return h("div", { class: "item-group" }, toggle, list);
}

/** Una categoría es solo el rótulo que agrupa sus rubros (decisión 3). */
function categoryBlock(category, people) {
  return h(
    "section",
    { class: "category", "aria-label": category.name },
    h(
      "div",
      { class: "category__head" },
      h(
        "h3",
        { class: "label" },
        category.name,
        category.deleted && h("span", { class: "muted" }, " · eliminada"),
      ),
    ),
    category.items.map((item) => itemRow(item, people)),
    // Lo retirado del ahorro en el mes (spec 013, RF-36).
    category.withdrawn > 0 &&
      h(
        "div",
        { class: "item" },
        h("span", { class: "muted" }, "Retirado del ahorro"),
        h("span", { class: "figure" }, formatPesos(-category.withdrawn)),
      ),
  );
}

/** "En el plan" (RF-14): los rubros por categoría. Las deudas de tarjetas
 * también son del plan (decisión 6), pero se listan abajo, en Tarjetas. */
function planSection(board, people, filtered = null) {
  const categories = filtered ? filtered.categories : board.categories;
  if (!filtered && !categories.length && !board.totals.debts) return null;
  return h(
    "section",
    { "aria-label": "En el plan" },
    h("div", { class: "section-head" }, h("h2", {}, "En el plan")),
    filtered && !categories.length && h("p", { class: "empty" }, "No hay rubros con estos filtros."),
    categories.map((category) => categoryBlock(category, people)),
    !filtered &&
      board.totals.debts > 0 &&
      h(
        "p",
        { class: "section-note muted" },
        `En el plan también cuentan ${formatPesos(board.totals.debts)} de deudas de tarjetas: están abajo, en Tarjetas.`,
      ),
  );
}

/** "Fuera del plan" (RF-17, RF-18): los gastos sin rubro, que salen de lo que
 * quedó sin asignar. */
function unplannedSection(board, filtered = null) {
  const unplanned = filtered ? filtered.unplanned : board.unplanned;
  if (!unplanned) return null;
  // Con filtros, la cifra es lo que suman las filas a la vista.
  const figure = filtered
    ? formatNumber(filtered.subtotal.unplanned)
    : `${formatNumber(unplanned.spent)} de ${formatNumber(Math.max(unplanned.assigned, 0))}`;
  return h(
    "section",
    { "aria-label": "Fuera del plan" },
    h(
      "div",
      { class: "section-head" },
      h("h2", {}, "Fuera del plan"),
      h("span", { class: "figure muted" }, figure),
    ),
    h("p", { class: "section-note muted" }, "Gastos sin rubro: salen de lo que quedó sin asignar."),
    unplanned.rows.length
      ? h(
          "div",
          { class: "ruled" },
          unplanned.rows.map((row) =>
            h(
              "div",
              { class: "entry entry--static" },
              h("span", {}, row.name),
              h("span", { class: "figure" }, formatPesos(row.amount)),
              h(
                "span",
                { class: "entry__meta" },
                [row.name !== row.category && row.category, formatDayShort(row.day)].filter(Boolean).join(" · "),
              ),
            ),
          ),
        )
      : h(
          "p",
          { class: "empty" },
          filtered
            ? "No hay gastos fuera del plan con estos filtros."
            : `No hay gastos fuera del plan en ${monthName(board.period)}.`,
        ),
  );
}

/** Las tarjetas del mes con lo que hay que pagarles (RF-9). Una archivada
 * enlaza igual a su estado (decisión 18). */
function cardsBlock(board, dueDays, filtered = null) {
  const shown = filtered ? filtered.cards : board.cards;
  if (!shown.length) return null;
  const month = monthName(board.period);
  return h(
    "section",
    { class: "category", "aria-label": "Tarjetas" },
    h(
      "div",
      { class: "category__head" },
      h("h3", { class: "label" }, "Tarjetas"),
      h("span", { class: "figure muted" }, `a pagar en ${month}`),
    ),
    shown.map((card) => {
      const parts = [
        card.deleted ? "eliminada" : dueDays.has(card.id) && `paga el ${dueDays.get(card.id)}`,
        card.hasStatement ? "extracto real" : "estimado",
        `deuda ${formatPesos(card.debt)}`,
        card.monthExpenses > 0 && `gastos del mes ${formatPesos(card.monthExpenses)}`,
      ].filter(Boolean);
      return h(
        "a",
        { class: "entry", href: `/tarjetas/${card.id}` },
        h("span", {}, card.name),
        h("span", { class: "figure" }, formatPesos(card.toPay)),
        h("span", { class: "entry__meta" }, parts.join(" · ")),
      );
    }),
    h(
      "div",
      { class: "total" },
      h("span", {}, "A pagar a tarjetas"),
      h(
        "span",
        { class: "figure" },
        formatPesos(filtered ? shown.reduce((total, card) => total + card.toPay, 0) : board.totals.cardsToPay),
      ),
    ),
  );
}

/** Lo que suman las filas que dejan los filtros (spec 035, decisión 5): la
 * cifra principal y los anillos de arriba siguen siendo del mes completo. */
function filteredBlock(filtered) {
  const { subtotal } = filtered;
  const rows = [
    subtotal.income !== null && ["Ingresos", subtotal.income],
    ["Planeado en estos rubros", subtotal.planned],
    [subtotal.byPayment ? "Gastado en ellos con este pago" : "Gastado en ellos", subtotal.spent],
    ["Queda de estos rubros", subtotal.remaining],
    ["Fuera del plan", subtotal.unplanned],
  ].filter(Boolean);
  return h(
    "section",
    { class: "filtered", "aria-label": "Con estos filtros", "aria-live": "polite" },
    h("h2", { class: "label" }, "Con estos filtros"),
    rows.map(([label, amount]) =>
      h("div", { class: "filtered__row" }, h("span", {}, label), h("span", { class: "figure" }, formatPesos(amount))),
    ),
    h("p", { class: "muted" }, "«Te queda este mes» y los anillos de arriba son del mes completo."),
  );
}

export async function renderMonth(main, app) {
  const base = `/spaces/${app.space.id}`;
  const [cards, members] = await Promise.all([app.api.get(`${base}/cards`), app.api.get(`${base}/members`)]);
  const dueDays = new Map(cards.map((card) => [card.id, card.due_day]));
  const people = peopleOf(members);
  // Los filtros duran mientras la app esté abierta (decisión 6).
  let filters = app.drafts.get("month-filters") ?? blankFilters(MONTH_FIELDS);
  const barState = { open: false };
  let lastSummary = null;

  const title = h("h1", { "aria-live": "polite" });
  const range = h("p", { class: "month-range" });
  const body = h("div", { class: "screen" });
  main.classList.add("main--wide");
  main.append(
    h("div", { class: "screen" }, monthTabs("month"), monthHead(app, h("div", {}, title, range), load), body),
  );

  // Los gastos del mes que se está viendo: copiar el plan no los cambia.
  let expenses = [];

  function paint(summary) {
    lastSummary = summary;
    const board = buildDashboard(summary, expenses);
    const name = monthName(summary.period);
    title.textContent = capitalize(formatMonth(summary.period));
    range.textContent = rangeOf(summary);
    range.hidden = !range.textContent;
    app.setMonth(summary.period);
    if (board.empty) {
      replace(body, emptyBlock(summary.period), cardsBlock(board, dueDays));
      return;
    }
    const filtered = filterBoard(board, summary, filters);
    const bar = filterBar({
      id: "month-filters",
      fields: MONTH_FIELDS,
      options: monthOptions(board, summary, expenses, people),
      filters,
      showPerson: people.shared,
      state: barState,
      onChange: (changed) => {
        filters = changed;
        app.drafts.set("month-filters", filters);
        paint(lastSummary);
      },
    });
    // Repintar con otros filtros no saca el foco del control que se tocó.
    const focused = body.contains(document.activeElement) ? document.activeElement.dataset.focus : null;
    replace(
      body,
      heroBlock(board),
      halvesBlock(summary),
      bucketsBlock(board),
      h("a", { class: "button button--quiet", href: "/mes/planear" }, `Planear ${name}`),
      bar,
      filtered && filteredBlock(filtered),
      planSection(board, people, filtered),
      unplannedSection(board, filtered),
      cardsBlock(board, dueDays, filtered),
    );
    if (focused) (bar.querySelector(`[data-focus="${focused}"]`) ?? bar.querySelector('[data-focus="toggle"]'))?.focus();
  }

  /** Un mes sin plan: copiar el anterior o planear en blanco (RF-10). */
  function emptyBlock(period) {
    const previous = monthName(shiftPeriod(period, -1));
    const copy = h(
      "button",
      {
        type: "button",
        class: "button button--block",
        "data-sends": true,
        onClick: async () => {
          if (!app.connection.online()) return;
          copy.disabled = true;
          try {
            const result = await app.api.post(`${base}/plan/copy`, { period });
            app.notices.show({ text: copyNotice(period, result.skipped), seconds: 0 });
            paint(result.summary);
          } catch (error) {
            copy.disabled = false;
            app.notices.show({ text: error.message, kind: "error", seconds: 0 });
          }
        },
      },
      `Copiar el plan de ${previous}`,
    );
    return h(
      "div",
      { class: "stack" },
      h("p", { class: "empty" }, `${capitalize(monthName(period))} todavía no tiene plan: ni ingresos ni rubros.`),
      copy,
      h("a", { class: "button button--quiet button--block", href: "/mes/planear" }, "Planear en blanco"),
      h(
        "p",
        { class: "muted" },
        `Copiar trae los ingresos y los rubros de ${previous} con sus montos. Los gastos y los extractos no se copian.`,
      ),
    );
  }

  async function load() {
    replace(body, h("div", { class: "loading", "aria-hidden": "true" }));
    try {
      // Con el mes ya elegido, el resumen y sus gastos se piden a la vez; sin
      // elegir, primero el resumen, que dice cuál es el mes actual.
      const chosen = app.drafts.get("period");
      const listExpenses = (period) => app.api.get(`${base}/expenses`, { period });
      const [summary, listed] = await Promise.all([
        loadSummary(app, base),
        chosen ? listExpenses(chosen) : null,
      ]);
      expenses = listed ?? (await listExpenses(summary.period));
      paint(summary);
    } catch (error) {
      replace(body, h("p", { class: "error", role: "alert" }, error.message));
    }
    app.refreshSending();
  }

  await load();
}

function capitalize(text) {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

// --- Planear (RF-12 a RF-18) ---

const FIELD_OF = { name: "name", category_id: "categoryId", amount: "amount", assignee_id: "assigneeId" };

/** Cuánto dura "Guardado" junto al renglón. */
const SAVED_SECONDS = 4;

/** Un renglón de Planear: un `<fieldset>` que se guarda cuando el foco sale
 * de él (decisión 5). `original` es `null` en uno nuevo. */
function planRow(ctx, kind, original, { categories = [] } = {}) {
  const { app, base, period, pending, halves, people } = ctx;
  const isItem = kind === "item";
  const noun = isItem ? "Rubro" : "Ingreso";
  const legend = h("legend", { class: "sr-only" }, original ? `${noun} ${original.name}` : `${noun} nuevo`);
  const name = h("input", {
    class: "input",
    name: "name",
    autocomplete: "off",
    placeholder: isItem ? "Nombre del rubro" : "Nombre del ingreso",
    value: original?.name ?? "",
  });
  const category =
    isItem &&
    h(
      "select",
      { class: "select", name: "categoryId" },
      h("option", { value: "" }, "Categoría"),
      categories.map((option) =>
        h("option", { value: String(option.id), selected: option.id === original?.categoryId }, option.name),
      ),
    );
  // Con quincenas, cada renglón dice en cuál va (1.ª o 2.ª).
  const half =
    halves.length > 0 &&
    h(
      "select",
      { class: "select select--half", name: "half", onChange: () => ctx.onChange() },
      halves.map((row) =>
        h(
          "option",
          { value: String(row.half), selected: row.half === (original?.half ?? 1) },
          `${HALF_NAMES[row.half]} · ${rangeText(row.starts_on, row.ends_on)}`,
        ),
      ),
    );
  // Spec 035: con varios miembros, de quién es el renglón. Se ofrecen los
  // miembros actuales; quien salió solo si el renglón ya era suyo.
  const person =
    people?.shared &&
    h(
      "select",
      { class: "select", name: "assigneeId" },
      h("option", { value: "" }, "Compartido"),
      people.all
        .filter((member) => member.current || member.id === original?.assigneeId)
        .map((member) =>
          h(
            "option",
            { value: String(member.id), selected: member.id === original?.assigneeId },
            member.current ? people.nameOf(member.id) : `${people.nameOf(member.id)} (salió)`,
          ),
        ),
    );
  const amount = h("input", {
    class: "input figure-input",
    name: "amount",
    inputmode: "numeric",
    autocomplete: "off",
    placeholder: "$ 0",
    value: original ? formatNumber(original.amount) : "",
    onInput: () => {
      const value = parseAmount(amount.value);
      amount.value = value === null ? "" : formatNumber(value);
    },
  });
  const status = h("span", { class: "plan-row__status", "aria-live": "polite" });
  const remove = h("button", { type: "button", class: "button button--link", onClick: () => quit() }, "Quitar");
  const label = (text, control, extra = "") => h("label", { class: extra }, h("span", { class: "sr-only" }, text), control);
  const row = h(
    "fieldset",
    {
      class: [isItem ? "plan-row" : "plan-row plan-row--income", half && "plan-row--halves", person && "plan-row--people"]
        .filter(Boolean)
        .join(" "),
    },
    legend,
    label("Nombre", name, "plan-row__name"),
    category && label("Categoría", category),
    half && label("Quincena", half),
    person && label("Persona", person, "plan-row__person"),
    label("Monto", amount),
    remove,
    status,
  );
  let saved = original;
  let timer = null;

  const controls = () => [name, category, half, person, amount].filter(Boolean);
  const values = () => ({
    name: name.value,
    categoryId: category ? category.value : undefined,
    half: half ? half.value : undefined,
    assigneeId: person ? person.value : undefined,
    amount: amount.value,
  });

  function say(text, error = false) {
    clearTimeout(timer);
    status.textContent = text;
    status.classList.toggle("plan-row__status--error", error);
    if (text && !error) timer = setTimeout(() => (status.textContent = ""), SAVED_SECONDS * 1000);
  }

  function markInvalid(fields) {
    for (const control of controls()) control.removeAttribute("aria-invalid");
    for (const field of fields) row.querySelector(`[name="${field}"]`)?.setAttribute("aria-invalid", "true");
  }

  async function save() {
    // Ya hay un envío de este renglón en curso: no se manda otro (RF-18).
    if (row.disabled) return;
    const request = rowRequest(kind, saved, values(), period);
    if (request.missing.length) {
      markInvalid(request.missing.map((word) => ({ nombre: "name", categoría: "categoryId", monto: "amount" })[word]));
      say(missingText(request.missing), true);
      return;
    }
    markInvalid([]);
    if (request.action === "none") return;
    if (!app.connection.online()) {
      say(OFFLINE_SAVE, true);
      return;
    }
    // Un envío por renglón a la vez (RF-18): dos salidas seguidas no crean
    // dos rubros.
    row.disabled = true;
    const path = `${base}/${isItem ? "budget-items" : "incomes"}`;
    try {
      const result =
        request.action === "create"
          ? await app.api.post(path, request.body)
          : await app.api.patch(`${path}/${saved.id}`, request.body);
      saved = {
        id: result.id,
        name: result.name,
        amount: result.amount,
        categoryId: result.category_id,
        half: result.half,
        assigneeId: result.assignee_id ?? null,
        spent: saved?.spent ?? 0,
      };
      legend.textContent = `${noun} ${saved.name}`;
      say("Guardado");
    } catch (error) {
      // El mensaje de la API junto al renglón; lo escrito se queda (RF-13).
      const fields = Object.keys(error.fields ?? {}).map((field) => FIELD_OF[field]).filter(Boolean);
      markInvalid(fields.length ? fields : error.status === 409 ? ["name"] : []);
      say(error.message, true);
    } finally {
      row.disabled = false;
    }
  }

  async function quit() {
    if (!saved) {
      row.remove();
      ctx.onChange();
      return;
    }
    if (!app.connection.online()) {
      say(OFFLINE_SAVE, true);
      return;
    }
    if (isItem && needsConfirm(saved, ctx.savingsIds)) {
      const confirmed = await app.confirm({
        title: `¿Quitar «${saved.name}»?`,
        body: `Sus gastos de ${monthName(period)} (${formatPesos(saved.spent)}) no se borran: quedan sin rubro, en su categoría.`,
        confirmLabel: "Quitar rubro",
        danger: true,
      });
      if (!confirmed) return;
    }
    try {
      await app.api.del(`${base}/${isItem ? "budget-items" : "incomes"}/${saved.id}`);
      row.remove();
      ctx.onChange();
      app.notices.show({ text: `Quitado: ${saved.name}.`, seconds: 6 });
    } catch (error) {
      say(error.message, true);
    }
  }

  row.addEventListener("focusout", (event) => {
    // Cambiar de campo dentro del mismo renglón no guarda a medias.
    if (row.contains(event.relatedTarget)) return;
    const saving = save();
    pending.add(saving);
    saving.finally(() => pending.delete(saving));
  });

  const api = {
    kind,
    element: row,
    focus: () => name.focus(),
    /** Guarda el renglón ya, sin esperar a salir de él (el "+" y Enter).
     * Devuelve "ok", "blank" si es nuevo y sigue vacío, o "error" si le
     * falta algo o la API lo rechazó; entonces el foco va al campo. */
    async commit() {
      const saving = save();
      pending.add(saving);
      saving.finally(() => pending.delete(saving));
      await saving;
      if (status.classList.contains("plan-row__status--error")) {
        (row.querySelector('[aria-invalid="true"]') ?? name).focus();
        return "error";
      }
      return saved ? "ok" : "blank";
    },
    /** El "+" de la lista vive en su último renglón, antes del estado. */
    holdAdd: (button) => row.insertBefore(button, status),
    /** Lo escrito en el monto, se haya guardado o no: la tarjeta de arriba
     * suma lo que se ve en la pantalla. */
    amount: () => parseAmount(amount.value) ?? 0,
    /** La quincena elegida (1 o 2); sin quincenas, 1. */
    half: () => (half ? Number(half.value) : 1),
    hasError: () => status.classList.contains("plan-row__status--error"),
  };

  // Enter en un campo de texto hace lo mismo que el "+": guarda el renglón
  // y, si es el último, abre el siguiente.
  row.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || !(event.target instanceof HTMLInputElement)) return;
    event.preventDefault();
    ctx.onEnter(api);
  });

  return api;
}

/** El extracto real de una tarjeta en el mes (RF-17, decisión 6). */
function statementRow(ctx, card) {
  const { app, base, period, pending } = ctx;
  let saved = card.statement;
  const input = h("input", {
    class: "input figure-input",
    id: `statement-${card.id}`,
    inputmode: "numeric",
    autocomplete: "off",
    placeholder: "Sin extracto",
    value: saved === null ? "" : formatNumber(saved),
    onInput: () => {
      const value = parseAmount(input.value);
      input.value = value === null ? "" : formatNumber(value);
    },
  });
  const status = h("span", { class: "plan-row__status", "aria-live": "polite" });
  const estimate = () =>
    saved === null
      ? `Estimado: ${formatPesos(card.estimated)}.`
      : `Reemplaza lo estimado (${formatPesos(card.estimated)}).`;
  status.textContent = estimate();
  const clear = h(
    "button",
    {
      type: "button",
      class: "button button--link",
      onClick: () => {
        input.value = "";
        send();
      },
    },
    "Quitar extracto",
  );
  const row = h(
    "fieldset",
    { class: "plan-row plan-row--income" },
    h("legend", { class: "sr-only" }, `Extracto de ${card.name}`),
    h(
      "label",
      { class: "plan-row__name", for: input.id },
      h("span", {}, card.name),
      card.deleted && h("span", { class: "muted" }, " · eliminada"),
      h("span", { class: "label" }, " · extracto real"),
    ),
    input,
    clear,
    status,
  );

  async function send() {
    // Deshabilitar el renglón le quita el foco al botón y dispara otro
    // `focusout`: sin esto, "Quitar extracto" se enviaría dos veces.
    if (row.disabled) return;
    const request = statementRequest(saved, input.value);
    if (request.action === "none") return;
    if (!app.connection.online()) {
      status.textContent = OFFLINE_SAVE;
      status.classList.add("plan-row__status--error");
      return;
    }
    row.disabled = true;
    const path = `${base}/cards/${card.id}/statements/${period}`;
    try {
      if (request.action === "put") saved = (await app.api.put(path, request.body)).amount;
      else {
        await app.api.del(path);
        saved = null;
      }
      status.classList.remove("plan-row__status--error");
      status.textContent = `Guardado. ${estimate()}`;
      ctx.onStatement();
    } catch (error) {
      input.setAttribute("aria-invalid", "true");
      status.classList.add("plan-row__status--error");
      status.textContent = error.message;
    } finally {
      row.disabled = false;
    }
  }

  row.addEventListener("focusout", (event) => {
    if (row.contains(event.relatedTarget)) return;
    input.removeAttribute("aria-invalid");
    const saving = send();
    pending.add(saving);
    saving.finally(() => pending.delete(saving));
  });
  return row;
}

const LEFT_LABELS = {
  left: "Queda por planear",
  full: "Queda por planear",
  over: "Te pasas por",
  "no-income": "Queda por planear",
};

/** La tarjeta de Planear: cuánto del ingreso ya está planeado y cuánto
 * queda. Se queda a la vista al bajar por los rubros (`position: sticky`) y
 * se actualiza mientras se escribe. No es `aria-live`: anunciaría cada
 * tecla; un lector de pantalla la lee al llegar a ella. */
function planCard() {
  const planned = h("span", { class: "plan-card__value figure" });
  const plannedNote = h("span", { class: "plan-card__note" });
  const leftLabel = h("span", { class: "label" });
  const left = h("span", { class: "plan-card__value figure" });
  const leftNote = h("span", { class: "plan-card__note" });
  const items = h("span", { class: "plan-card__part plan-card__part--items" });
  const debts = h("span", { class: "plan-card__part plan-card__part--debts" });
  const legend = h("p", { class: "plan-card__legend" });
  // Con quincenas: lo que queda por planear en cada una.
  const halvesLine = h("p", { class: "plan-card__halves", hidden: true });
  const element = h(
    "section",
    { class: "plan-card", "aria-label": "Cuánto llevas planeado", hidden: true },
    h(
      "div",
      { class: "plan-card__figures" },
      h("div", { class: "plan-card__figure" }, h("span", { class: "label" }, "Planeado"), planned, plannedNote),
      h("div", { class: "plan-card__figure plan-card__figure--left" }, leftLabel, left, leftNote),
    ),
    h("div", { class: "plan-card__bar", "aria-hidden": "true" }, items, debts),
    legend,
    halvesLine,
  );

  return {
    element,
    update(progress, halves = []) {
      const { state } = progress;
      halvesLine.hidden = halves.length === 0;
      replace(
        halvesLine,
        ...halves.map((row) =>
          h(
            "span",
            { class: row.left < 0 ? "over" : "" },
            `${HALF_NAMES[row.half]}: `,
            row.left < 0 ? "te pasas por " : "queda ",
            h("span", { class: "figure" }, formatPesos(Math.abs(row.left))),
          ),
        ),
      );
      element.hidden = false;
      element.classList.toggle("plan-card--over", state === "over");
      planned.textContent = formatPesos(progress.planned);
      plannedNote.textContent =
        state === "no-income" ? "todavía sin ingresos" : `de ${formatPesos(progress.income)} de ingresos`;
      leftLabel.textContent = LEFT_LABELS[state];
      left.textContent = state === "no-income" ? "—" : formatPesos(Math.abs(progress.left));
      leftNote.textContent = {
        left: `${progress.percent} % del ingreso planeado`,
        full: "Todo el ingreso tiene destino",
        over: "Planeas más de lo que ingresa",
        "no-income": "Añade tus ingresos para verlo",
      }[state];
      withVar(items, "--grow", progress.shares.items);
      withVar(debts, "--grow", progress.shares.debts);
      // Una parte en cero no se dibuja: dejaría su separación de 2 px sola.
      items.hidden = progress.items === 0;
      debts.hidden = progress.debts === 0;
      element.classList.toggle("plan-card--empty", state === "no-income");
      // Las deudas de las tarjetas ya ocupan parte del ingreso sin ser un
      // rubro: se dicen aparte para que la suma se entienda.
      legend.hidden = progress.debts === 0;
      replace(
        legend,
        h("span", {}, h("span", { class: "swatch swatch--items", "aria-hidden": "true" }), ` Rubros ${formatPesos(progress.items)}`),
        h("span", {}, h("span", { class: "swatch swatch--debts", "aria-hidden": "true" }), ` Deudas de tarjetas ${formatPesos(progress.debts)}`),
      );
    },
    hide() {
      element.hidden = true;
    },
  };
}

/** Cómo planea el espacio (día de pago, por mes o por quincenas) y el botón
 * que lleva a cambiarlo en Espacio, directo a su sección, con regreso a
 * Planear. */
function planSettings(app) {
  return h(
    "div",
    { class: "plan-settings" },
    h("p", {}, planningText(app.space)),
    h(
      "a",
      {
        class: "button button--quiet",
        href: "/espacio",
        onClick: () => app.drafts.set("space-focus", { section: "cycle", back: "/mes/planear" }),
      },
      "Cambiar día de pago o quincenas",
    ),
  );
}

/** "Los gastos cuentan en diciembre desde el…": la fecha desde la que un
 * gasto cuenta en el presupuesto del mes que se planea (no su día 1).
 * Por defecto es el día de pago; si este mes se cerró otro día, se elige
 * aquí. Antes de guardar se ve qué gastos cambian de mes. */
function monthStartBlock(app, base, period, onSaved) {
  const url = `${base}/months/${period}`;
  const input = h("input", { class: "input", type: "date", name: "starts_on" });
  const note = h("p", { class: "muted" });
  const preview = h("div", { class: "month-start__preview", "aria-live": "polite", hidden: true });
  const block = h(
    "section",
    { class: "month-start stack", "aria-labelledby": "month-start-title" },
    h("h2", { class: "label", id: "month-start-title" }, "¿Desde cuándo cuenta este presupuesto?"),
    h(
      "label",
      { class: "month-start__row" },
      h("span", {}, `Los gastos cuentan en ${monthName(period)} desde el`),
      input,
    ),
    note,
    preview,
  );
  let month = null;

  function paintNote() {
    const previous = monthName(month.previous_period);
    const end = new Date(`${month.starts_on}T00:00:00Z`);
    end.setUTCDate(end.getUTCDate() - 1);
    const pay = month.chosen
      ? ` Por tu día de pago sería desde el ${formatDayShort(month.suggested_starts_on)}.`
      : " Es tu día de pago.";
    note.textContent = `Lo que gastaste hasta el ${formatDayShort(end.toISOString().slice(0, 10))} cuenta en ${previous}.${pay}`;
  }

  function reset() {
    input.value = month.starts_on;
    preview.hidden = true;
    preview.replaceChildren();
  }

  const list = (rows) =>
    h(
      "ul",
      { class: "month-start__list" },
      rows.map((row) =>
        h(
          "li",
          {},
          h("span", {}, `${row.name} · ${formatDayShort(row.spent_on)}`),
          h("span", { class: "figure" }, formatPesos(row.amount)),
        ),
      ),
    );

  /** Qué cambia de mes con la fecha escrita. Con la misma fecha que ya
   * tiene el mes, solo aparece si hay gastos fuera de su mes (por ejemplo,
   * los registrados antes de poner el día de pago), para acomodarlos. */
  async function showPreview() {
    if (!input.value) return reset();
    const same = input.value === month.starts_on;
    let result;
    try {
      result = await app.api.get(`${url}/start-preview`, { starts_on: input.value });
    } catch (error) {
      preview.hidden = false;
      replace(preview, h("p", { class: "error" }, error.message));
      return;
    }
    if (input.value !== result.starts_on) return;
    if (same && result.moving.length === 0 && result.moving_withdrawals === 0) {
      preview.hidden = true;
      preview.replaceChildren();
      return;
    }
    const save = h(
      "button",
      {
        type: "button",
        class: "button",
        "data-sends": true,
        onClick: async () => {
          if (!app.connection.online()) return app.notices.show({ text: OFFLINE_SAVE, kind: "error" });
          save.disabled = true;
          try {
            const done = await app.api.put(`${url}/start`, { starts_on: result.starts_on });
            const moved = done.moved === 1 ? "Se movió 1 gasto." : done.moved ? `Se movieron ${done.moved} gastos.` : "";
            app.notices.show({
              text: `Los gastos cuentan en ${monthName(period)} desde el ${formatDay(result.starts_on)}. ${moved}`.trim(),
              seconds: 8,
            });
            onSaved();
          } catch (error) {
            save.disabled = false;
            app.notices.show({ text: error.message, kind: "error", seconds: 0 });
          }
        },
      },
      same ? "Acomodar gastos" : "Guardar fecha",
    );
    const count = (n) => (n === 1 ? "1 gasto" : `${n} gastos`);
    preview.hidden = false;
    replace(
      preview,
      same
        ? h("p", {}, `Con estas fechas, ${count(result.moving.length)} sin rubro están en otro mes del que les toca:`)
        : h(
            "p",
            {},
            result.moving.length ? "Al guardar, cambian de mes estos gastos sin rubro:" : "Ningún gasto sin rubro cambia de mes.",
          ),
      ...groupMoves(result.moving, "to_period").flatMap((group) => [
        h("p", { class: "month-start__group" }, `Pasan a ${monthName(group.period)} (${formatPesos(group.total)}):`),
        list(group.rows),
      ]),
      ...groupMoves(result.kept, "from_period").flatMap((group) => [
        h("p", { class: "muted" }, `Se quedan en ${monthName(group.period)} porque van en un rubro de allá:`),
        list(group.rows),
      ]),
      result.moving_withdrawals > 0 &&
        h("p", { class: "muted" }, `También cambian de mes ${formatPesos(result.moving_withdrawals)} retirados del ahorro.`),
      h(
        "div",
        { class: "cluster" },
        save,
        !same &&
          h(
            "button",
            {
              type: "button",
              class: "button button--link",
              onClick: () => {
                reset();
                showPreview();
              },
            },
            "Cancelar",
          ),
      ),
    );
  }

  input.addEventListener("change", showPreview);
  app.api
    .get(url)
    .then((info) => {
      month = info;
      paintNote();
      reset();
      // Si hay gastos fuera de su mes con estas fechas, se ofrece acomodarlos.
      showPreview();
    })
    .catch((error) => replace(block, h("p", { class: "error" }, error.message)));
  return block;
}

export async function renderPlan(main, app) {
  const base = `/spaces/${app.space.id}`;
  const [categories, cards, members] = await Promise.all([
    app.api.get(`${base}/categories`),
    app.api.get(`${base}/cards`),
    app.api.get(`${base}/members`),
  ]);
  const people = peopleOf(members);
  const title = h("h1", { "aria-live": "polite" });
  const planRange = h("p", { class: "month-range" });
  // La fecha de inicio del mes que se planea; cambia con el mes.
  const startSlot = h("div");
  const body = h("div", { class: "screen" });
  const pending = new Set();
  const progressCard = planCard();
  let rows = [];
  let debtTotal = 0;
  // Las quincenas del mes (vacía si se planea por mes) con la deuda de las
  // tarjetas que vence en cada una, que sale del resumen.
  let halves = [];

  /** Los renglones que siguen en la pantalla: uno quitado ya no cuenta. */
  const liveRows = () => rows.filter((row) => row.element.isConnected);
  const sumOf = (kind) =>
    liveRows().reduce((total, row) => total + (row.kind === kind ? row.amount() : 0), 0);
  const sumOfHalf = (kind, half) =>
    liveRows().reduce((total, row) => total + (row.kind === kind && row.half() === half ? row.amount() : 0), 0);
  const refreshCard = () =>
    progressCard.update(
      planProgress({ income: sumOf("income"), items: sumOf("item"), debts: debtTotal }),
      halvesProgress(
        halves.map((row) => ({
          half: row.half,
          income: sumOfHalf("income", row.half),
          items: sumOfHalf("item", row.half),
          debts: row.debts,
        })),
      ),
    );

  const done = h(
    "button",
    {
      type: "button",
      class: "button",
      onClick: async () => {
        // "Listo" espera lo que se esté guardando; si un renglón quedó con
        // error, se queda para corregirlo.
        if (main.contains(document.activeElement)) document.activeElement.blur();
        await Promise.allSettled([...pending]);
        // Solo los renglones a la vista: uno quitado con un error a medias
        // dejaba "Listo" sin responder.
        const broken = liveRows().find((row) => row.hasError());
        if (broken) {
          broken.focus();
          return;
        }
        app.navigate("/mes");
      },
    },
    "Listo",
  );

  main.classList.add("main--wide");
  main.append(
    h(
      "div",
      { class: "screen" },
      monthHead(app, h("div", {}, h("p", { class: "label" }, "Planear"), title, planRange), load),
      h("div", { class: "cluster" }, done),
      planSettings(app),
      startSlot,
      h("p", { class: "muted" }, "Cada renglón se guarda al salir de él, o con el + de la derecha."),
      body,
      // Al final y fija abajo (CSS): se ve mientras se añaden rubros.
      progressCard.element,
    ),
  );
  // Cada tecla en un monto mueve la tarjeta, antes incluso de guardar.
  body.addEventListener("input", refreshCard);

  function paint(summary) {
    const period = summary.period;
    title.textContent = capitalize(formatMonth(period));
    planRange.textContent = rangeOf(summary);
    planRange.hidden = !planRange.textContent;
    replace(startSlot, monthStartBlock(app, base, period, load));
    app.setMonth(period);
    // Las categorías Ahorro: sus rubros no tienen gastos (spec 013).
    const savingsIds = new Set(
      summary.categories.filter((row) => isSavingsName(row.name)).map((row) => row.category_id),
    );
    debtTotal = summary.total.debts;
    halves = summary.halves ?? [];
    const ctx = {
      app,
      base,
      period,
      pending,
      savingsIds,
      halves,
      people,
      // Quitar un renglón puede dejar la lista sin el del "+".
      onChange: () => {
        placeAdd("income");
        placeAdd("item");
        refreshCard();
      },
      onEnter: (row) => (row === lastOf(row.kind) ? addRow(row.kind) : row.commit()),
      // El extracto real cambia la deuda del mes, y esa cuenta es de la API.
      onStatement: async () => {
        try {
          const fresh = await app.api.get(`${base}/summary`, { period });
          if (app.drafts.get("period") !== period) return;
          debtTotal = fresh.total.debts;
          halves = fresh.halves ?? [];
          refreshCard();
        } catch {
          // La tarjeta se queda con la deuda anterior; el extracto sí se guardó.
        }
      },
    };
    // Las categorías activas; la de un rubro cuya categoría se eliminó sigue
    // en su lista para no cambiarla sin querer (RF-42 de la 008).
    const options = categories.map((row) => ({ id: row.id, name: row.name }));
    for (const row of summary.categories) {
      if (row.deleted) options.push({ id: row.category_id, name: `${row.name} (eliminada)` });
    }
    rows = [];
    const make = (kind, original) => {
      const row = planRow(ctx, kind, original, { categories: options });
      rows.push(row);
      return row;
    };
    const incomes = h(
      "div",
      { class: "plan-rows" },
      summary.incomes.map(
        (row) =>
          make("income", {
            id: row.id,
            name: row.name,
            amount: row.amount,
            half: row.half,
            assigneeId: row.assignee_id ?? null,
          }).element,
      ),
    );
    const items = h(
      "div",
      { class: "plan-rows" },
      summary.budget_items.map(
        (row) =>
          make("item", {
            id: row.id,
            name: row.name,
            categoryId: row.category_id,
            amount: row.planned,
            half: row.half,
            assigneeId: row.assignee_id ?? null,
            spent: row.spent,
          }).element,
      ),
    );
    // El "+" de cada lista va a la derecha de su último renglón: guarda ese
    // renglón y abre el siguiente, así que se siente como "añadir este y
    // seguir". Es un solo botón por lista, que se muda al renglón que quede
    // de último. Una lista nunca queda vacía: siempre hay un renglón en
    // blanco listo para escribir (uno en blanco no se guarda ni da error).
    const addButton = (kind, label) =>
      h(
        "button",
        { type: "button", class: "add", "aria-label": label, title: label, onClick: () => addRow(kind) },
        h("span", { "aria-hidden": "true" }, "+"),
      );
    const lists = {
      income: { list: incomes, button: addButton("income", "Guardar y añadir otro ingreso") },
      item: { list: items, button: addButton("item", "Guardar y añadir otro rubro") },
    };
    const lastOf = (kind) => liveRows().filter((row) => row.kind === kind).at(-1) ?? null;

    function placeAdd(kind) {
      const { list, button } = lists[kind];
      let last = lastOf(kind);
      if (!last) {
        last = make(kind, null);
        list.append(last.element);
      }
      for (const row of rows) {
        if (row.kind === kind) row.element.classList.toggle("plan-row--last", row === last);
      }
      last.holdAdd(button);
    }

    async function addRow(kind) {
      const last = lastOf(kind);
      const result = await last.commit();
      if (result === "error") return;
      // El último sigue en blanco: no hace falta otro, se escribe en ese.
      if (result === "blank") return last.focus();
      const row = make(kind, null);
      lists[kind].list.append(row.element);
      placeAdd(kind);
      row.focus();
      refreshCard();
    }

    // Las tarjetas activas y las archivadas con algo en el mes (RF-17).
    const debts = new Map(summary.debts.map((debt) => [debt.card_id, debt]));
    const statementCards = [
      ...cards.map((card) => ({ id: card.id, name: card.name, deleted: false })),
      ...summary.debts.filter((debt) => debt.deleted).map((debt) => ({ id: debt.card_id, name: debt.name, deleted: true })),
    ].map((card) => ({
      ...card,
      estimated: debts.get(card.id)?.estimated ?? 0,
      statement: debts.get(card.id)?.statement ?? null,
    }));

    replace(
      body,
      h("section", { class: "stack", "aria-labelledby": "plan-incomes" }, h("h2", { class: "label plan-head", id: "plan-incomes" }, "Ingresos"), incomes),
      h("section", { class: "stack", "aria-labelledby": "plan-items" }, h("h2", { class: "label plan-head", id: "plan-items" }, "Rubros"), items),
      statementCards.length > 0 &&
        h(
          "section",
          { class: "stack", "aria-labelledby": "plan-statements" },
          h("h2", { class: "label", id: "plan-statements" }, `Extractos de ${monthName(period)}`),
          statementCards.map((card) => statementRow(ctx, card)),
        ),
    );
    placeAdd("income");
    placeAdd("item");
    refreshCard();
  }

  async function load() {
    // Mientras carga otro mes, la tarjeta no muestra las cifras del anterior.
    progressCard.hide();
    replace(body, h("div", { class: "loading", "aria-hidden": "true" }));
    try {
      paint(await loadSummary(app, base));
    } catch (error) {
      replace(body, h("p", { class: "error", role: "alert" }, error.message));
    }
    app.refreshSending();
  }

  await load();
}
