// Pestaña Gastos (spec 011, RF-17 a RF-22): los gastos del mes por fecha de
// compra, con flechas de mes y el total. Cada gasto abre su edición en
// `/gastos/<id>`. Desde la spec 013, también los retiros de ahorro, que abren
// `/retiros/<id>` (RF-35). Desde la 035, filtros por persona (quien lo
// registró), categoría, tipo de pago, tarjeta, clase y rubro, que reemplazan
// "Solo los míos"; el total pasa a ser el de lo filtrado.
import { h, replace } from "../dom.js";
import {
  describeExpense,
  describeWithdrawal,
  groupByDay,
  mergeWithdrawals,
  totalOf,
  withdrawnOf,
} from "../expenses-list.js";
import { EXPENSE_FIELDS, activeFields, blankFilters, expenseOptions, filterEntries, peopleOf } from "../filters.js";
import { formatDay, formatMonth, formatPesos, shiftPeriod } from "../format.js";
import { filterBar, swapBar } from "./filter-bar.js";

export async function renderExpenses(main, app) {
  const base = `/spaces/${app.space.id}`;
  let period = app.drafts.get("period");
  // Los filtros duran mientras la app esté abierta (decisión 6).
  let filters = app.drafts.get("expenses-filters") ?? blankFilters(EXPENSE_FIELDS);
  const [cards, members] = await Promise.all([app.api.get(`${base}/cards`), app.api.get(`${base}/members`)]);
  const people = peopleOf(members);
  if (!period) period = (await app.api.get(`${base}/summary`)).period;

  const title = h("h2", { class: "label", "aria-live": "polite" });
  const previous = h(
    "button",
    { type: "button", "aria-label": "Mes anterior", onClick: () => move(-1) },
    "‹",
  );
  const next = h(
    "button",
    { type: "button", "aria-label": "Mes siguiente", onClick: () => move(1) },
    "›",
  );
  let bar = h("div");
  const barState = { open: false };
  const list = h("div", { class: "stack" });
  // Lo del mes que se está viendo, para volver a filtrar sin pedirlo otra vez.
  let month = null;

  main.classList.add("main--wide");
  main.append(
    h(
      "div",
      { class: "screen" },
      h(
        "div",
        { class: "screen__head" },
        h("h1", {}, "Gastos"),
        h("div", { class: "month-switch" }, previous, title, next),
      ),
      bar,
      list,
    ),
  );

  function move(months) {
    period = shiftPeriod(period, months);
    app.drafts.set("period", period);
    // Los rubros son de cada mes: el de otro mes no tiene gastos aquí.
    if (filters.item) setFilters({ ...filters, item: null }, false);
    load();
  }

  function setFilters(fresh, repaint = true) {
    filters = fresh;
    app.drafts.set("expenses-filters", filters);
    if (repaint && month) paint();
  }

  async function load() {
    title.textContent = formatMonth(period);
    app.setMonth(period);
    list.replaceChildren(h("div", { class: "loading", "aria-hidden": "true" }));
    try {
      const [expenses, withdrawals, summary] = await Promise.all([
        app.api.get(`${base}/expenses`, { period }),
        app.api.get(`${base}/savings-withdrawals`, { period }),
        app.api.get(`${base}/summary`, { period }),
      ]);
      const names = {
        items: new Map(summary.budget_items.map((item) => [item.id, item.name])),
        categories: new Map(summary.categories.map((row) => [row.category_id, row.name])),
        cards: new Map(cards.map((card) => [card.id, card.name])),
        people,
      };
      month = { rows: mergeWithdrawals(expenses, withdrawals), names };
      paint();
    } catch (error) {
      month = null;
      list.replaceChildren(h("p", { class: "error", role: "alert" }, error.message));
    }
  }

  function paint() {
    const fresh = filterBar({
      id: "expenses-filters",
      fields: EXPENSE_FIELDS,
      options: expenseOptions(month.rows, month.names, people),
      filters,
      showPerson: people.shared,
      state: barState,
      onChange: (changed) => setFilters(changed),
    });
    swapBar(bar, fresh);
    bar = fresh;
    paintList(filterEntries(month.rows, filters));
  }

  function paintList(shown) {
    const filtered = activeFields(filters, EXPENSE_FIELDS).length > 0;
    if (!shown.length) {
      // Vacío: qué falta y la acción para resolverlo (RF-22).
      list.replaceChildren(
        filtered
          ? h(
              "p",
              { class: "empty" },
              `No hay gastos con estos filtros en ${formatMonth(period)}. `,
              h(
                "button",
                { type: "button", class: "button button--link", onClick: () => setFilters(blankFilters(EXPENSE_FIELDS)) },
                "Quitar filtros",
              ),
            )
          : h(
              "p",
              { class: "empty" },
              `No hay gastos en ${formatMonth(period)}. `,
              h("a", { href: "/registrar" }, "Registrar uno"),
            ),
      );
      return;
    }
    const withdrawn = withdrawnOf(shown);
    replace(
      list,
      h(
        "div",
        { class: "total", "aria-live": "polite" },
        h("span", {}, filtered ? "Total filtrado" : `Total de ${formatMonth(period)}`),
        h(
          "span",
          { class: "figure" },
          formatPesos(totalOf(shown)),
          filtered && h("span", { class: "muted" }, ` de ${formatPesos(totalOf(month.rows))}`),
        ),
      ),
      withdrawn > 0 &&
        h(
          "div",
          { class: "total total--withdrawn" },
          h("span", {}, "Retirado del ahorro"),
          h("span", { class: "figure" }, `+${formatPesos(withdrawn)}`),
        ),
      groupByDay(shown).map((group) =>
        h(
          "section",
          { "aria-label": formatDay(group.day) },
          h("h3", { class: "day label" }, formatDay(group.day)),
          group.expenses.map((row) => {
            const withdrawal = row.kind === "withdrawal";
            const { name, meta } = withdrawal
              ? describeWithdrawal(row, app.me.id, month.names)
              : describeExpense(row, month.names, app.me.id);
            return h(
              "a",
              { class: "entry", href: withdrawal ? `/retiros/${row.id}` : `/gastos/${row.id}` },
              h("span", {}, name),
              h("span", { class: "figure" }, `${withdrawal ? "+" : ""}${formatPesos(row.amount)}`),
              h("span", { class: "entry__meta" }, meta),
            );
          }),
        ),
      ),
    );
  }

  await load();
}
