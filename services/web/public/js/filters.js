// Personas y filtros de Gastos y del Mes (spec 035), sin DOM. Solo eligen qué
// filas se ven y suman lo que ya calculó la API: ninguna regla de negocio
// vive aquí (principio 10).
//
// Decisiones del 2026-11-28:
// - La persona de un gasto es quien lo registró (`created_by`); la de un
//   rubro o un ingreso, la que se le asignó, o ninguna (compartido).
// - Con un solo miembro en el espacio no hay etiquetas ni filtro de persona.
// - Un filtro guarda su valor y su texto (`{ value, label }`): así su ficha
//   se lee igual aunque el mes que se ve ya no tenga esa opción.

/** El valor de "Compartido" en el filtro de persona del Mes. */
export const SHARED = "shared";

export const PAYMENT_NAMES = { debit: "Débito", credit: "Crédito sin tarjeta", card: "Tarjeta" };
export const KIND_NAMES = { item: "En el plan", unplanned: "Fuera del plan", debt: "Deuda de tarjeta" };

/** Los filtros de cada vista, en el orden en que salen en el panel. */
export const EXPENSE_FIELDS = ["person", "category", "payment", "card", "kind", "item"];
export const MONTH_FIELDS = ["person", "category", "payment", "card"];

export const FIELD_NAMES = {
  person: "Persona",
  category: "Categoría",
  payment: "Tipo de pago",
  card: "Tarjeta",
  kind: "Clase",
  item: "Rubro",
};

/** Las personas del espacio según `GET /members`: `shared` dice si hay más
 * de un miembro (si no, no se muestra nada de personas). */
export function peopleOf(members) {
  const names = new Map(members.map((member) => [member.id, member.name || "Sin nombre"]));
  const current = members.filter((member) => member.current);
  return {
    shared: current.length > 1,
    current,
    all: members,
    nameOf: (id) => names.get(id) ?? "Otro miembro",
  };
}

export function blankFilters(fields) {
  return Object.fromEntries(fields.map((field) => [field, null]));
}

/** Los filtros puestos, en el orden de `fields`. */
export function activeFields(filters, fields) {
  return fields.filter((field) => filters[field] !== null && filters[field] !== undefined);
}

const valueOf = (filters, field) => filters[field]?.value ?? null;

/** "debit", "credit" (crédito sin tarjeta) o "card". */
export function paymentOf(expense) {
  if (expense.payment_type === "debit") return "debit";
  return expense.card_id === null || expense.card_id === undefined ? "credit" : "card";
}

/** La clase de un gasto para el filtro: la que dice la API (`kind`). En la
 * lista de Gastos, `mergeWithdrawals` la guarda en `planKind`. */
const kindOf = (expense) => expense.planKind ?? expense.kind;

function matchesPayment(expense, filters) {
  const payment = valueOf(filters, "payment");
  const card = valueOf(filters, "card");
  if (payment !== null && paymentOf(expense) !== payment) return false;
  return card === null || expense.card_id === card;
}

/** Si un gasto pasa los filtros de Gastos. */
export function matchesExpense(expense, filters) {
  const person = valueOf(filters, "person");
  const category = valueOf(filters, "category");
  const kind = valueOf(filters, "kind");
  const item = valueOf(filters, "item");
  if (person !== null && expense.created_by !== person) return false;
  if (category !== null && expense.category_id !== category) return false;
  if (kind !== null && kindOf(expense) !== kind) return false;
  if (item !== null && expense.budget_item_id !== item) return false;
  return matchesPayment(expense, filters);
}

/** Las filas de Gastos (gastos y retiros, de `mergeWithdrawals`) que pasan
 * los filtros. Un retiro de ahorro no tiene categoría, pago, clase ni rubro:
 * con cualquiera de esos filtros puesto no sale; con el de persona, sale si
 * lo registró esa persona. */
export function filterEntries(rows, filters) {
  const onlyPerson = activeFields(filters, EXPENSE_FIELDS).every((field) => field === "person");
  const person = valueOf(filters, "person");
  return rows.filter((row) =>
    row.kind === "withdrawal"
      ? onlyPerson && (person === null || row.created_by === person)
      : matchesExpense(row, filters),
  );
}

const byLabel = (a, b) => a.label.localeCompare(b.label, "es");

function uniqueOptions(rows, pick, label) {
  const seen = new Map();
  for (const row of rows) {
    const value = pick(row);
    if (value !== null && value !== undefined && !seen.has(value)) seen.set(value, label(value));
  }
  return [...seen].map(([value, text]) => ({ value, label: text })).sort(byLabel);
}

/** Las opciones de cada filtro de Gastos, con lo que tiene el mes: así
 * nunca se ofrece algo que deja la lista vacía. `names` son los mapas de
 * nombres de la vista (`items`, `categories`, `cards`). */
export function expenseOptions(rows, names, people) {
  const expenses = rows.filter((row) => row.kind !== "withdrawal");
  const authors = new Set(rows.map((row) => row.created_by));
  return {
    person: people.all
      .filter((member) => member.current || authors.has(member.id))
      .map((member) => ({ value: member.id, label: people.nameOf(member.id) })),
    category: uniqueOptions(
      expenses,
      (row) => row.category_id,
      (id) => names.categories.get(id) ?? "Sin categoría",
    ),
    payment: Object.keys(PAYMENT_NAMES)
      .filter((key) => expenses.some((row) => paymentOf(row) === key))
      .map((key) => ({ value: key, label: PAYMENT_NAMES[key] })),
    card: uniqueOptions(
      expenses,
      (row) => row.card_id,
      (id) => names.cards.get(id) ?? "Tarjeta",
    ),
    kind: Object.keys(KIND_NAMES)
      .filter((key) => expenses.some((row) => kindOf(row) === key))
      .map((key) => ({ value: key, label: KIND_NAMES[key] })),
    item: uniqueOptions(
      expenses,
      (row) => row.budget_item_id,
      (id) => names.items.get(id) ?? "Rubro",
    ),
  };
}

// --- Mes ---

/** Las opciones de los filtros del Mes. `board` es el de `buildDashboard`;
 * `summary`, el resumen de la API. Persona ofrece "Compartido" para los
 * rubros sin persona. */
export function monthOptions(board, summary, expenses, people) {
  const named = new Set([
    ...summary.budget_items.map((row) => row.assignee_id),
    ...summary.incomes.map((row) => row.assignee_id),
    ...expenses.map((row) => row.created_by),
  ]);
  const categories = new Map(summary.categories.map((row) => [row.category_id, row.name]));
  const shown = new Set([
    ...board.categories.map((category) => category.id),
    ...(board.unplanned?.rows ?? []).map((row) => row.categoryId),
  ]);
  const cardNames = new Map(board.cards.map((card) => [card.id, card.name]));
  return {
    person: [
      ...people.all
        .filter((member) => member.current || named.has(member.id))
        .map((member) => ({ value: member.id, label: people.nameOf(member.id) })),
      { value: SHARED, label: "Compartido" },
    ],
    category: [...shown]
      .map((id) => ({ value: id, label: categories.get(id) ?? "Sin categoría" }))
      .sort(byLabel),
    payment: Object.entries(PAYMENT_NAMES).map(([value, label]) => ({ value, label })),
    card: uniqueOptions(
      [...expenses.filter((row) => row.card_id !== null), ...board.cards.map((card) => ({ card_id: card.id }))],
      (row) => row.card_id,
      (id) => cardNames.get(id) ?? "Tarjeta",
    ),
  };
}

const sum = (rows, pick) => rows.reduce((total, row) => total + pick(row), 0);

/** El Mes con los filtros puestos (decisiones 5 y 8). Devuelve las piezas
 * que cambian; la cifra principal, las quincenas y los anillos siguen siendo
 * del mes completo. `null` si no hay filtros.
 *
 * - Persona: los rubros asignados a esa persona (o los compartidos, con
 *   `SHARED`), y fuera del plan, lo que registró.
 * - Categoría: sus rubros y sus gastos fuera del plan.
 * - Tipo de pago y tarjeta: dentro de cada rubro y fuera del plan, solo esos
 *   gastos; un rubro sin ninguno no sale. Tarjetas muestra solo la elegida.
 *
 * `subtotal` suma lo que queda a la vista: lo planeado en esos rubros, lo
 * gastado en ellos (el de la API, o la suma de los gastos que pasan el
 * filtro de pago) y lo gastado fuera del plan. Con persona, también sus
 * ingresos. */
export function filterBoard(board, summary, filters) {
  const active = activeFields(filters, MONTH_FIELDS);
  if (!active.length) return null;
  const person = valueOf(filters, "person");
  const category = valueOf(filters, "category");
  const byPayment = valueOf(filters, "payment") !== null || valueOf(filters, "card") !== null;
  const assigned = (row) => (person === SHARED ? row.assigneeId === null : row.assigneeId === person);

  const categories = board.categories
    .filter((block) => category === null || block.id === category)
    .map((block) => ({
      ...block,
      // Lo retirado del ahorro es del espacio, no de un rubro ni de un pago.
      withdrawn: person === null && !byPayment ? block.withdrawn : 0,
      items: block.items
        .filter((item) => person === null || assigned(item))
        .map((item) =>
          byPayment ? { ...item, expenses: item.expenses.filter((row) => matchesPayment(row, filters)) } : item,
        )
        .filter((item) => !byPayment || item.expenses.length > 0),
    }))
    .filter((block) => block.items.length > 0);

  const unplannedRows = (board.unplanned?.rows ?? []).filter(
    (row) =>
      (person === null || (person !== SHARED && row.createdBy === person)) &&
      (category === null || row.categoryId === category) &&
      matchesPayment(row, filters),
  );

  const card = valueOf(filters, "card");
  const payment = valueOf(filters, "payment");
  const showCards = person === null && category === null && (payment === null || payment === "card");
  const cards = showCards ? board.cards.filter((row) => card === null || row.id === card) : [];

  const items = categories.flatMap((block) => block.items);
  const planned = sum(items, (item) => item.planned);
  const spent = byPayment
    ? sum(items, (item) => sum(item.expenses, (row) => row.amount))
    : sum(items, (item) => item.spent);
  const income =
    person === null
      ? null
      : sum(
          summary.incomes.filter((row) =>
            person === SHARED ? row.assignee_id === null : row.assignee_id === person,
          ),
          (row) => row.amount,
        );
  return {
    active,
    categories,
    unplanned: board.unplanned ? { ...board.unplanned, rows: unplannedRows } : null,
    cards,
    subtotal: {
      income,
      planned,
      spent,
      remaining: planned - spent,
      unplanned: sum(unplannedRows, (row) => row.amount),
      byPayment,
    },
  };
}
