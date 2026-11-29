// La barra de filtros de Gastos y del Mes (spec 035): la persona en fichas a
// la vista, un botón "Filtros (n)" que abre el panel con los demás y, debajo,
// una ficha por filtro puesto que se quita con ×. Qué pasa cada fila lo
// decide `filters.js`; esto solo pinta y avisa los cambios.
import { h } from "../dom.js";
import { FIELD_NAMES, activeFields } from "../filters.js";

const ALL = { person: "Todos", category: "Todas", payment: "Todos", card: "Todas", kind: "Todas", item: "Todos" };

/** `fields`: los filtros de la vista, en orden. `options`: las de cada uno
 * (`{ value, label }`). `filters`: los puestos (`{ value, label }` o `null`).
 * `showPerson`: falso con un solo miembro. `onChange(filters)` recibe los
 * nuevos. `state.open` recuerda si el panel estaba abierto al repintar. */
export function filterBar({ id, fields, options, filters, showPerson, onChange, state }) {
  const panelFields = fields.filter((field) => field !== "person");
  const set = (field, value) => onChange({ ...filters, [field]: value }, field);

  const people =
    showPerson &&
    h(
      "div",
      { class: "chips filters__people", role: "group", "aria-label": FIELD_NAMES.person },
      [{ value: null, label: ALL.person }, ...options.person].map((option) =>
        h(
          "button",
          {
            type: "button",
            "aria-pressed": String((filters.person?.value ?? null) === option.value),
            dataset: { focus: `person-${option.value}` },
            onClick: () => set("person", option.value === null ? null : option),
          },
          option.label,
        ),
      ),
    );

  const inPanel = activeFields(filters, panelFields);
  const panelId = `${id}-panel`;
  const toggle = h(
    "button",
    {
      type: "button",
      class: "button button--quiet",
      "aria-expanded": String(Boolean(state.open)),
      "aria-controls": panelId,
      dataset: { focus: "toggle" },
      onClick: () => {
        state.open = !state.open;
        panel.hidden = !state.open;
        toggle.setAttribute("aria-expanded", String(state.open));
      },
    },
    inPanel.length ? `Filtros (${inPanel.length})` : "Filtros",
  );

  const select = (field) => {
    const current = filters[field];
    // El filtro puesto sale aunque este mes no tenga esa opción: así se ve
    // y se puede quitar.
    const choices = [...options[field]];
    if (current && !choices.some((option) => option.value === current.value)) choices.unshift(current);
    if (!choices.length) return null;
    const control = h(
      "select",
      {
        class: "select",
        name: field,
        dataset: { focus: `select-${field}` },
        onChange: () => {
          const index = Number(control.value);
          set(field, Number.isNaN(index) || control.value === "" ? null : choices[index]);
        },
      },
      h("option", { value: "" }, ALL[field]),
      choices.map((option, index) =>
        h("option", { value: String(index), selected: current?.value === option.value }, option.label),
      ),
    );
    return h("label", { class: "field" }, h("span", { class: "label" }, FIELD_NAMES[field]), control);
  };

  const panel = h(
    "div",
    { class: "filters__panel", id: panelId, hidden: !state.open, role: "group", "aria-label": "Filtros" },
    panelFields.map(select),
  );

  const chips = inPanel.map((field) =>
    h(
      "button",
      {
        type: "button",
        class: "filter-chip",
        "aria-label": `Quitar el filtro ${FIELD_NAMES[field]}: ${filters[field].label}`,
        dataset: { focus: `chip-${field}` },
        onClick: () => set(field, null),
      },
      filters[field].label,
      h("span", { "aria-hidden": "true" }, " ×"),
    ),
  );
  const clear =
    activeFields(filters, fields).length > 0 &&
    h(
      "button",
      {
        type: "button",
        class: "button button--link",
        dataset: { focus: "clear" },
        onClick: () => onChange(Object.fromEntries(fields.map((field) => [field, null])), "clear"),
      },
      "Quitar filtros",
    );

  return h(
    "div",
    { class: "filters" },
    people,
    h("div", { class: "cluster filters__bar" }, toggle, chips, clear),
    panel,
  );
}

/** Pone `fresh` en lugar de `old` y devuelve el foco al mismo control, si
 * sigue ahí; si no (se quitó su ficha), al botón "Filtros". */
export function swapBar(old, fresh) {
  const focused = old.contains(document.activeElement) ? document.activeElement.dataset.focus : null;
  old.replaceWith(fresh);
  if (!focused) return;
  const target = fresh.querySelector(`[data-focus="${focused}"]`) ?? fresh.querySelector('[data-focus="toggle"]');
  target?.focus();
}
