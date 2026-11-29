// Personas y filtros de Gastos y del Mes (spec 035).
import assert from "node:assert/strict";
import test from "node:test";

import { buildDashboard } from "../public/js/dashboard.js";
import { mergeWithdrawals } from "../public/js/expenses-list.js";
import {
  EXPENSE_FIELDS,
  MONTH_FIELDS,
  SHARED,
  activeFields,
  blankFilters,
  expenseOptions,
  filterBoard,
  filterEntries,
  monthOptions,
  paymentOf,
  peopleOf,
} from "../public/js/filters.js";

const BYRON = 1;
const ANA = 2;
const MEMBERS = [
  { id: BYRON, name: "Byron", current: true },
  { id: ANA, name: "Ana", current: true },
];
const people = peopleOf(MEMBERS);

const filter = (fields, values) => {
  const filters = blankFilters(fields);
  for (const [field, value] of Object.entries(values)) filters[field] = { value, label: String(value) };
  return filters;
};

// Diciembre de Byron y Ana: el gimnasio es de Ana, pero lo registró Byron.
const EXPENSES = [
  { id: 1, amount: 210000, payment_type: "debit", card_id: null, category_id: 10, budget_item_id: 100, kind: "item", created_by: BYRON, spent_on: "2026-12-05", description: "D1" },
  { id: 2, amount: 90000, payment_type: "credit", card_id: 7, category_id: 11, budget_item_id: 101, kind: "item", created_by: BYRON, spent_on: "2026-12-04", description: null },
  { id: 3, amount: 120000, payment_type: "debit", card_id: null, category_id: 12, budget_item_id: 102, kind: "item", created_by: BYRON, spent_on: "2026-12-03", description: null },
  { id: 4, amount: 45000, payment_type: "credit", card_id: 8, category_id: 13, budget_item_id: null, kind: "unplanned", created_by: ANA, spent_on: "2026-12-02", description: "Almuerzo" },
  { id: 5, amount: 240000, payment_type: "credit", card_id: 7, category_id: 14, budget_item_id: null, kind: "debt", created_by: ANA, spent_on: "2026-12-01", description: "Zapatos" },
  { id: 6, amount: 30000, payment_type: "credit", card_id: null, category_id: 13, budget_item_id: null, kind: "unplanned", created_by: BYRON, spent_on: "2026-12-01", description: "Taxi" },
];
const WITHDRAWALS = [{ id: 9, amount: 50000, spent_on: "2026-12-06", created_by: ANA, description: null }];

const NAMES = {
  items: new Map([[100, "Mercado"], [101, "Gasolina"], [102, "Gimnasio"]]),
  categories: new Map([[10, "Hogar"], [11, "Transporte"], [12, "Salud"], [13, "Comida"], [14, "Ropa"]]),
  cards: new Map([[7, "Visa"], [8, "Master"]]),
};

test("con un solo miembro no se muestra nada de personas", () => {
  assert.equal(peopleOf([MEMBERS[0]]).shared, false);
  assert.equal(people.shared, true);
  // Quien salió no cuenta como miembro, pero conserva su nombre.
  const left = peopleOf([MEMBERS[0], { id: ANA, name: "Ana", current: false }]);
  assert.equal(left.shared, false);
  assert.equal(left.nameOf(ANA), "Ana");
  assert.equal(peopleOf([{ id: 3, name: null, current: true }]).nameOf(3), "Sin nombre");
});

test("el tipo de pago: débito, crédito sin tarjeta o tarjeta", () => {
  assert.deepEqual(EXPENSES.map(paymentOf), ["debit", "card", "debit", "card", "card", "credit"]);
});

test("la persona de un gasto es quien lo registró, no la del rubro", () => {
  const rows = mergeWithdrawals(EXPENSES, WITHDRAWALS);

  const ana = filterEntries(rows, filter(EXPENSE_FIELDS, { person: ANA }));

  // El gimnasio (rubro de Ana) lo registró Byron: no sale.
  assert.deepEqual(
    ana.map((row) => [row.kind, row.id]),
    [["withdrawal", 9], ["expense", 4], ["expense", 5]],
  );
});

test("los filtros de Gastos se suman", () => {
  const rows = mergeWithdrawals(EXPENSES, WITHDRAWALS);
  const ids = (values) => filterEntries(rows, filter(EXPENSE_FIELDS, values)).map((row) => row.id);

  assert.deepEqual(ids({ category: 13 }), [4, 6]);
  assert.deepEqual(ids({ payment: "card" }), [2, 4, 5]);
  assert.deepEqual(ids({ payment: "credit" }), [6]);
  assert.deepEqual(ids({ card: 7 }), [2, 5]);
  assert.deepEqual(ids({ kind: "unplanned" }), [4, 6]);
  assert.deepEqual(ids({ item: 102 }), [3]);
  assert.deepEqual(ids({ card: 7, person: ANA }), [5]);
  assert.deepEqual(ids({ category: 13, person: BYRON, payment: "credit" }), [6]);
});

test("un retiro de ahorro solo sale sin filtros o con el de persona", () => {
  const rows = mergeWithdrawals(EXPENSES, WITHDRAWALS);
  const withdrawals = (values) =>
    filterEntries(rows, filter(EXPENSE_FIELDS, values)).filter((row) => row.kind === "withdrawal").length;

  assert.equal(withdrawals({}), 1);
  assert.equal(withdrawals({ person: ANA }), 1);
  assert.equal(withdrawals({ person: BYRON }), 0);
  assert.equal(withdrawals({ category: 13 }), 0);
});

test("las opciones de Gastos son las que tiene el mes", () => {
  const rows = mergeWithdrawals(EXPENSES, WITHDRAWALS);

  const options = expenseOptions(rows, NAMES, people);

  assert.deepEqual(options.person.map((row) => row.label), ["Byron", "Ana"]);
  assert.deepEqual(options.category.map((row) => row.label), ["Comida", "Hogar", "Ropa", "Salud", "Transporte"]);
  assert.deepEqual(options.payment.map((row) => row.value), ["debit", "credit", "card"]);
  assert.deepEqual(options.card.map((row) => row.label), ["Master", "Visa"]);
  assert.deepEqual(options.kind.map((row) => row.value), ["item", "unplanned", "debt"]);
  assert.deepEqual(options.item.map((row) => row.label), ["Gasolina", "Gimnasio", "Mercado"]);
});

test("quien salió del espacio sale entre las personas solo si registró algo", () => {
  const left = peopleOf([MEMBERS[0], { id: ANA, name: "Ana", current: false }, { id: 3, name: "Cata", current: false }]);
  const options = expenseOptions(mergeWithdrawals(EXPENSES, []), NAMES, left);

  assert.deepEqual(options.person.map((row) => row.label), ["Byron", "Ana"]);
});

test("activeFields dice qué filtros están puestos, en su orden", () => {
  assert.deepEqual(activeFields(filter(EXPENSE_FIELDS, { item: 1, person: ANA }), EXPENSE_FIELDS), ["person", "item"]);
  assert.deepEqual(activeFields(blankFilters(EXPENSE_FIELDS), EXPENSE_FIELDS), []);
});

// --- Mes ---

function december() {
  const item = (id, name, category_id, planned, spent, assignee_id) => ({
    id,
    name,
    category_id,
    planned,
    spent,
    remaining: planned - spent,
    half: 1,
    assignee_id,
  });
  return {
    period: "2026-12",
    halves: [],
    incomes: [
      { id: 1, name: "Salario", amount: 3200000, half: 1, assignee_id: BYRON },
      { id: 2, name: "Salario Ana", amount: 2400000, half: 1, assignee_id: ANA },
      { id: 3, name: "Arriendo del local", amount: 500000, half: 1, assignee_id: null },
    ],
    budget_items: [
      item(100, "Mercado", 10, 800000, 210000, null),
      item(101, "Gasolina", 11, 300000, 90000, BYRON),
      item(102, "Gimnasio", 12, 120000, 120000, ANA),
      item(103, "Celular", 10, 60000, 0, ANA),
    ],
    categories: [
      { category_id: 10, name: "Hogar", planned: 860000, spent: 210000, deleted: false },
      { category_id: 11, name: "Transporte", planned: 300000, spent: 90000, deleted: false },
      { category_id: 12, name: "Salud", planned: 120000, spent: 120000, deleted: false },
      { category_id: 13, name: "Comida", planned: 0, spent: 75000, deleted: false },
    ],
    debts: [
      { card_id: 7, name: "Visa", deleted: false, installments: [], prepayments: [], estimated: 80000, statement: null, amount: 80000, month_expenses: [], to_pay: 80000 },
      { card_id: 8, name: "Master", deleted: false, installments: [], prepayments: [], estimated: 0, statement: null, amount: 0, month_expenses: [], to_pay: 45000 },
    ],
    total: {
      income: 6100000,
      planned: 1360000,
      debts: 80000,
      spent: 495000,
      unassigned: 4740000,
      balance: 0,
      cards_to_pay: 125000,
      plan_spent: 420000,
      plan_remaining: 940000,
      spent_unplanned: 75000,
      unassigned_remaining: 4665000,
    },
  };
}

const monthExpenses = EXPENSES.filter((row) => row.kind !== "debt");

function filtered(values) {
  const summary = december();
  const board = buildDashboard(summary, monthExpenses);
  return filterBoard(board, summary, filter(MONTH_FIELDS, values));
}

const itemNames = (view) => view.categories.flatMap((block) => block.items.map((item) => item.name));

test("sin filtros el Mes no cambia", () => {
  assert.equal(filtered({}), null);
});

test("por persona: sus rubros, sus ingresos y lo que registró fuera del plan", () => {
  const ana = filtered({ person: ANA });

  assert.deepEqual(itemNames(ana), ["Celular", "Gimnasio"]);
  assert.deepEqual(ana.unplanned.rows.map((row) => row.id), [4]);
  assert.deepEqual(ana.subtotal, {
    income: 2400000,
    planned: 180000,
    spent: 120000,
    remaining: 60000,
    unplanned: 45000,
    byPayment: false,
  });
  // Las tarjetas no son de una persona: no salen.
  assert.deepEqual(ana.cards, []);
});

test("compartido: los rubros sin persona; fuera del plan no hay gastos compartidos", () => {
  const shared = filtered({ person: SHARED });

  assert.deepEqual(itemNames(shared), ["Mercado"]);
  assert.deepEqual(shared.unplanned.rows, []);
  assert.equal(shared.subtotal.income, 500000);
});

test("por categoría: sus rubros y sus gastos fuera del plan", () => {
  const hogar = filtered({ category: 10 });
  const comida = filtered({ category: 13 });

  assert.deepEqual(itemNames(hogar), ["Mercado", "Celular"]);
  assert.equal(hogar.subtotal.income, null);
  assert.deepEqual(itemNames(comida), []);
  assert.deepEqual(comida.unplanned.rows.map((row) => row.id), [4, 6]);
});

test("por tarjeta: los rubros con gastos en ella, solo esos gastos y su tarjeta", () => {
  const visa = filtered({ card: 7 });

  assert.deepEqual(itemNames(visa), ["Gasolina"]);
  assert.deepEqual(visa.subtotal, {
    income: null,
    planned: 300000,
    spent: 90000,
    remaining: 210000,
    unplanned: 0,
    byPayment: true,
  });
  assert.deepEqual(visa.cards.map((card) => card.name), ["Visa"]);
});

test("por tipo de pago: débito esconde las tarjetas", () => {
  const debit = filtered({ payment: "debit" });

  assert.deepEqual(itemNames(debit), ["Mercado", "Gimnasio"]);
  assert.equal(debit.subtotal.spent, 330000);
  assert.deepEqual(debit.cards, []);
  assert.deepEqual(filtered({ payment: "credit" }).unplanned.rows.map((row) => row.id), [6]);
});

test("las opciones del Mes incluyen Compartido y las tarjetas del mes", () => {
  const summary = december();
  const board = buildDashboard(summary, monthExpenses);

  const options = monthOptions(board, summary, monthExpenses, people);

  assert.deepEqual(options.person.map((row) => row.label), ["Byron", "Ana", "Compartido"]);
  assert.deepEqual(options.category.map((row) => row.label), ["Comida", "Hogar", "Salud", "Transporte"]);
  assert.deepEqual(options.card.map((row) => row.label), ["Master", "Visa"]);
});
