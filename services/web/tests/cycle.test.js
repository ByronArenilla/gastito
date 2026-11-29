// Mes por día de pago y quincenas (`cycle.js`): la misma regla de la API.
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  cycleBounds,
  cyclePeriodOf,
  cycleText,
  groupMoves,
  halfDaysApart,
  hasHalves,
  planningText,
  rangeText,
} from "../public/js/cycle.js";

test("con el día 1 es el mes calendario", () => {
  assert.deepEqual(cycleBounds("2026-11"), ["2026-11-01", "2026-12-01"]);
  assert.equal(cyclePeriodOf("2026-11-27"), "2026-11");
});

test("con pago el 25, el mes se llama como el mes en que termina", () => {
  assert.deepEqual(cycleBounds("2026-12", 25), ["2026-11-25", "2026-12-25"]);
  assert.deepEqual(cycleBounds("2027-01", 25), ["2026-12-25", "2027-01-25"]);
  assert.equal(cyclePeriodOf("2026-11-24", 25), "2026-11");
  assert.equal(cyclePeriodOf("2026-11-25", 25), "2026-12");
  assert.equal(cyclePeriodOf("2026-12-31", 25), "2027-01");
});

test("con pago el 5, el mes se llama como el mes en que empieza", () => {
  assert.deepEqual(cycleBounds("2026-10", 5), ["2026-10-05", "2026-11-05"]);
  assert.equal(cyclePeriodOf("2026-11-04", 5), "2026-10");
});

test("un día que el mes no tiene es su último día", () => {
  assert.deepEqual(cycleBounds("2027-02", 31), ["2027-01-31", "2027-02-28"]);
  assert.deepEqual(cycleBounds("2027-03", 31), ["2027-02-28", "2027-03-31"]);
});

test("los ciclos se siguen sin huecos", () => {
  for (let day = 1; day <= 31; day += 1) {
    let period = "2026-01";
    for (let index = 0; index < 24; index += 1) {
      const [year, month] = period.split("-").map(Number);
      const next = month === 12 ? `${year + 1}-01` : `${year}-${String(month + 1).padStart(2, "0")}`;
      assert.equal(cycleBounds(period, day)[1], cycleBounds(next, day)[0]);
      period = next;
    }
  }
});

test("el rango, las quincenas y el texto de los ajustes", () => {
  assert.equal(rangeText("2026-11-25", "2026-12-24"), "25 nov – 24 dic");
  assert.equal(halfDaysApart(25, 10), 15);
  assert.equal(halfDaysApart(30, 2), 3);
  assert.equal(hasHalves({ cycle_day: 1, second_half_day: null }), false);
  assert.equal(hasHalves({ cycle_day: 1, second_half_day: 16 }), true);
  assert.equal(cycleText({ cycle_day: 25, second_half_day: 10 }), "Cada presupuesto va del 25 al 24 del mes siguiente. Se planea por quincenas: la segunda empieza el 10.");
});

test("lo que Planear dice de cómo planea el espacio", () => {
  assert.equal(planningText({ cycle_day: 1, second_half_day: null }), "Planeas por mes · del 1 al último día");
  assert.equal(planningText({ cycle_day: 25, second_half_day: null }), "Planeas por mes · te pagan el 25");
  assert.equal(planningText({ cycle_day: 25, second_half_day: 10 }), "Planeas por quincenas · pagos el 25 y el 10");
});

test("la vista previa agrupa los gastos por el mes al que van", () => {
  const rows = [
    { spent_on: "2026-10-27", amount: 1000, from_period: "2026-10", to_period: "2026-11" },
    { spent_on: "2026-11-28", amount: 2000, from_period: "2026-11", to_period: "2026-12" },
    { spent_on: "2026-10-29", amount: 3000, from_period: "2026-10", to_period: "2026-11" },
  ];

  assert.deepEqual(
    groupMoves(rows, "to_period").map((group) => [group.period, group.rows.length, group.total]),
    [
      ["2026-11", 2, 4000],
      ["2026-12", 1, 2000],
    ],
  );
});
