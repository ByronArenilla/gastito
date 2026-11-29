// Mes por día de pago y quincenas, sin DOM. Es la misma regla de la API
// (`app/dates.py`, `Cycle`): el mes de un espacio va de su día de pago al
// mismo día del mes siguiente, y se llama como el mes que tiene más días del
// ciclo. Con pago el 25, diciembre va del 25 de noviembre al 24 de diciembre.
//
// La web solo lo usa para saber qué rubros ofrecer al elegir una fecha; el
// mes en que cuenta cada gasto lo decide y lo guarda la API.
import { formatDayShort, periodOf, shiftPeriod } from "./format.js";

// Hasta este día, el ciclo se llama como el mes en que empieza.
const LAST_DAY_NAMED_BY_START = 15;

function iso(year, month, day) {
  return `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

/** El día `day` del mes o, si no lo tiene (un 31 en abril), su último día. */
function dayInMonth(year, month, day) {
  const last = new Date(Date.UTC(year, month, 0)).getUTCDate();
  return iso(year, month, Math.min(day, last));
}

/** Primer día del ciclo `period` y primer día del siguiente, como `AAAA-MM-DD`. */
export function cycleBounds(period, cycleDay = 1) {
  const named = cycleDay > LAST_DAY_NAMED_BY_START ? shiftPeriod(period, -1) : period;
  const [year, month] = named.split("-").map(Number);
  const [nextYear, nextMonth] = shiftPeriod(named, 1).split("-").map(Number);
  return [dayInMonth(year, month, cycleDay), dayInMonth(nextYear, nextMonth, cycleDay)];
}

/** El ciclo `AAAA-MM` al que pertenece un día `AAAA-MM-DD`. */
export function cyclePeriodOf(day, cycleDay = 1) {
  const period = periodOf(day);
  const [start, end] = cycleBounds(period, cycleDay);
  if (day < start) return shiftPeriod(period, -1);
  if (day >= end) return shiftPeriod(period, 1);
  return period;
}

/** `2026-11-25` y `2026-12-24` → `25 nov – 24 dic`. */
export function rangeText(startsOn, endsOn) {
  return `${formatDayShort(startsOn)} – ${formatDayShort(endsOn)}`;
}

export const HALF_NAMES = { 1: "1.ª quincena", 2: "2.ª quincena" };

/** Si el espacio planea por quincenas. */
export function hasHalves(space) {
  return space?.second_half_day != null;
}

/** Cómo se explica el ciclo del espacio en sus ajustes. */
export function cycleText(space) {
  const day = space?.cycle_day ?? 1;
  const month =
    day === 1
      ? "Cada presupuesto va del 1 al último día del mes."
      : `Cada presupuesto va del ${day} al ${day - 1} del mes siguiente.`;
  return hasHalves(space)
    ? `${month} Se planea por quincenas: la segunda empieza el ${space.second_half_day}.`
    : `${month} Se planea por mes.`;
}

// Días mínimos entre los dos pagos, como en la API.
export const MIN_HALF_DAYS = 10;

/** Días entre dos días de pago por el lado más corto del mes. */
export function halfDaysApart(first, second) {
  const gap = Math.abs(first - second);
  return Math.min(gap, 31 - gap);
}

/** Lo que Planear dice de cómo planea el espacio, en una línea:
 * "Planeas por quincenas · pagos el 25 y el 10". */
export function planningText(space) {
  const day = space?.cycle_day ?? 1;
  if (hasHalves(space)) return `Planeas por quincenas · pagos el ${day} y el ${space.second_half_day}`;
  return day === 1 ? "Planeas por mes · del 1 al último día" : `Planeas por mes · te pagan el ${day}`;
}

/** Los gastos de la vista previa agrupados por el mes de `key`
 * (`to_period` o `from_period`), en el orden en que aparecen, con su total. */
export function groupMoves(rows, key) {
  const groups = new Map();
  for (const row of rows) {
    const group = groups.get(row[key]) ?? { period: row[key], rows: [], total: 0 };
    group.rows.push(row);
    group.total += row.amount;
    groups.set(row[key], group);
  }
  return [...groups.values()];
}
