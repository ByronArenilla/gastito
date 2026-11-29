// Gastos del mes, sin DOM (spec 011, RF-17 a RF-19): agrupar por día, total,
// "solo los míos" y el texto de cada gasto.
import { formatMonthShort } from "./format.js";

/** Agrupa por día conservando el orden de la API (del día más reciente al
 * más antiguo; a igual día, el registrado después primero). */
export function groupByDay(expenses) {
  const groups = [];
  for (const expense of expenses) {
    const last = groups[groups.length - 1];
    if (last?.day === expense.spent_on) last.expenses.push(expense);
    else groups.push({ day: expense.spent_on, expenses: [expense] });
  }
  return groups;
}

export function totalOf(expenses) {
  return expenses.reduce(
    (total, expense) => total + (expense.kind === "withdrawal" ? 0 : expense.amount),
    0,
  );
}

/** Los que registró quien usa la app (RF-19). */
export function onlyMine(expenses, userId) {
  return expenses.filter((expense) => expense.created_by === userId);
}

function shortMonth(period) {
  return formatMonthShort(period).split(" ")[0];
}

function paidWith(expense, names) {
  if (expense.payment_type === "debit") return "Débito";
  if (expense.card_id === null) return "Crédito";
  const card = names.cards.get(expense.card_id) ?? "Tarjeta";
  const month = shortMonth(expense.first_due_period);
  if (!expense.is_debt) return `${card} · del mes · se paga en ${month}`;
  return expense.installments > 1
    ? `${card} · deuda · ${expense.installments} cuotas desde ${month}`
    : `${card} · deuda · 1 cuota en ${month}`;
}

/** Quién lo registró, si no fue quien usa la app (RF-18). Con las personas
 * del espacio (`names.people`, spec 035), por su nombre. */
function author(row, userId, names) {
  if (row.created_by === userId) return null;
  return names?.people ? `registró ${names.people.nameOf(row.created_by)}` : "registró otro miembro";
}

/** Nombre y la línea de abajo: categoría, cómo se pagó y si lo registró otro
 * miembro (RF-18). El nombre es el rubro, con su detalle si lo tiene ("Viaje ·
 * Hospedaje"; spec 033, RF-10); sin rubro, la descripción o la categoría. */
export function describeExpense(expense, names, userId) {
  const category = names.categories.get(expense.category_id) ?? "Sin categoría";
  const item = expense.budget_item_id !== null && names.items.get(expense.budget_item_id);
  const name = item
    ? [item, expense.description].filter(Boolean).join(" · ")
    : expense.description || category;
  const parts = [category, paidWith(expense, names), author(expense, userId, names)];
  return { name, meta: parts.filter(Boolean).join(" · ") };
}

// --- Retiros de ahorro (spec 013, RF-35) ---

/** Gastos y retiros del mes en una sola lista, del día más reciente al más
 * antiguo y, a igual día, del registrado después al registrado antes. Cada
 * fila lleva `kind`: "expense" o "withdrawal"; un gasto, su clase en
 * `planKind`. */
export function mergeWithdrawals(expenses, withdrawals) {
  const rows = [
    // `kind` distingue gasto de retiro; la clase del gasto que da la API
    // (con rubro, no planeado o deuda) queda en `planKind` (spec 035).
    ...expenses.map((expense) => ({ ...expense, kind: "expense", planKind: expense.kind })),
    ...withdrawals.map((withdrawal) => ({ ...withdrawal, kind: "withdrawal" })),
  ];
  return rows.sort(
    (a, b) =>
      b.spent_on.localeCompare(a.spent_on) || (b.created_at ?? "").localeCompare(a.created_at ?? ""),
  );
}

/** Lo retirado del ahorro en la lista. `totalOf` suma solo los gastos. */
export function withdrawnOf(rows) {
  return rows.reduce((total, row) => total + (row.kind === "withdrawal" ? row.amount : 0), 0);
}

/** "Retiro de ahorro" y debajo su nota (o "Ahorro") y si lo registró otro
 * miembro. */
export function describeWithdrawal(withdrawal, userId, names) {
  const parts = [withdrawal.description || "Ahorro", author(withdrawal, userId, names)];
  return { name: "Retiro de ahorro", meta: parts.filter(Boolean).join(" · ") };
}
