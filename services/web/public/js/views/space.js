// Ajustes del espacio (`/espacio`; spec 011, RF-23 a RF-26): sus categorías,
// compartirlo, crear otro y salir de uno compartido. Pasar de un espacio a
// otro, la cuenta y la guía para fijar la app viven en el perfil
// (profile.js) y en Mi cuenta (account.js).
import { categoryRequest } from "../categories.js";
import { HALF_NAMES, MIN_HALF_DAYS, cycleBounds, cyclePeriodOf, halfDaysApart, rangeText } from "../cycle.js";
import { h } from "../dom.js";
import { formatMonth } from "../format.js";
import { needsVerification } from "../profile.js";
import { createSpace, leaveSpace, shareInvitation } from "../spaces.js";
import { OFFLINE_SAVE, clearErrors, field, formError, nameConflict, setBusy, showErrors } from "./form.js";

/** Al cambiar de espacio, lo escrito en Registrar y el mes de Gastos eran del
 * espacio anterior. */
function switchTo(app, space, message) {
  app.useSpace(space);
  app.drafts.clear("record");
  app.drafts.clear("period");
  app.navigate("/espacio", { replace: true });
  if (message) app.notices.show({ text: message, seconds: 6 });
}

function currentSection(app) {
  return h(
    "section",
    { class: "stack", "aria-labelledby": "space-title" },
    h("p", { class: "label" }, "Ajustes del espacio"),
    h("h1", { id: "space-title" }, app.space.name),
    app.spaces.length > 1 &&
      h("p", { class: "muted" }, "Para pasar a otro de tus espacios, abre tu perfil."),
  );
}

/** El día del segundo pago que se propone: unos 15 días después del primero
 * (el 1 → el 16; el 25 → el 10; el 15 → el 30). */
function suggestedSecondDay(day) {
  return ((day + 14) % 30) + 1;
}

/** El primer día con número `day` desde `start` (o el último del mes si no lo
 * tiene), como en la API. */
function firstDayNumbered(start, day) {
  const [year, month] = start.split("-").map(Number);
  const inMonth = (y, m) => {
    const last = new Date(Date.UTC(y, m, 0)).getUTCDate();
    return `${String(y).padStart(4, "0")}-${String(m).padStart(2, "0")}-${String(Math.min(day, last)).padStart(2, "0")}`;
  };
  const candidate = inMonth(year, month);
  if (candidate > start) return candidate;
  return month === 12 ? inMonth(year + 1, 1) : inMonth(year, month + 1);
}

function dayBefore(iso) {
  const date = new Date(`${iso}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() - 1);
  return date.toISOString().slice(0, 10);
}

/** Cómo queda el mes de hoy con los días elegidos, para verlo antes de
 * guardar: "Diciembre 2026: 25 nov – 24 dic". */
function cyclePreview(cycleDay, secondDay) {
  const today = new Date().toLocaleDateString("en-CA");
  const period = cyclePeriodOf(today, cycleDay);
  const [start, end] = cycleBounds(period, cycleDay);
  const name = formatMonth(period);
  const lines = [`${name.charAt(0).toUpperCase()}${name.slice(1)}: ${rangeText(start, dayBefore(end))}`];
  if (secondDay !== null) {
    const second = firstDayNumbered(start, secondDay);
    lines.push(
      `${HALF_NAMES[1]}: ${rangeText(start, dayBefore(second))} · ${HALF_NAMES[2]}: ${rangeText(second, dayBefore(end))}`,
    );
  }
  return lines;
}

/** El mes del espacio (día de pago) y si se planea por quincenas. Con
 * `back`, quien llegó desde Planear vuelve con un toque. */
function cycleSection(app, { back = null } = {}) {
  const days = (selected) =>
    Array.from({ length: 31 }, (_, index) =>
      h("option", { value: String(index + 1), selected: index + 1 === selected }, `Día ${index + 1}`),
    );
  const cycleDay = h("select", { class: "select", name: "cycle_day" }, days(app.space.cycle_day ?? 1));
  const planning = h(
    "select",
    { class: "select", name: "planning" },
    h("option", { value: "month", selected: app.space.second_half_day == null }, "Por mes"),
    h("option", { value: "halves", selected: app.space.second_half_day != null }, "Por quincenas"),
  );
  const secondDay = h(
    "select",
    { class: "select", name: "second_half_day" },
    days(app.space.second_half_day ?? suggestedSecondDay(app.space.cycle_day ?? 1)),
  );
  const secondRow = field({
    id: "second-day",
    label: "Segundo pago",
    control: secondDay,
    hint: "Día en que empieza la segunda quincena.",
  });
  const preview = h("div", { class: "info", "aria-live": "polite" });
  const submit = h("button", { class: "button button--quiet", type: "submit", "data-sends": true }, "Guardar");
  const goBack =
    back &&
    h("a", { class: "button button--link", href: back }, back === "/mes/planear" ? "Volver a Planear" : "Volver");

  const chosen = () => ({
    cycle_day: Number(cycleDay.value),
    second_half_day: planning.value === "halves" ? Number(secondDay.value) : null,
  });
  function paint() {
    secondRow.hidden = planning.value !== "halves";
    const { cycle_day: day, second_half_day: second } = chosen();
    const tooClose = second !== null && halfDaysApart(day, second) < MIN_HALF_DAYS;
    preview.replaceChildren(
      ...(tooClose
        ? [h("p", {}, `Los dos pagos deben estar al menos a ${MIN_HALF_DAYS} días.`)]
        : cyclePreview(day, second).map((line) => h("p", {}, line))),
    );
  }
  cycleDay.addEventListener("change", () => {
    // Al cambiar el primer pago, el segundo se mueve con él si no se había
    // planeado por quincenas todavía.
    if (app.space.second_half_day == null) secondDay.value = String(suggestedSecondDay(Number(cycleDay.value)));
    paint();
  });
  planning.addEventListener("change", paint);
  secondDay.addEventListener("change", paint);

  const form = h(
    "form",
    {
      class: "stack",
      novalidate: true,
      onSubmit: async (event) => {
        event.preventDefault();
        clearErrors(form);
        if (!app.connection.online()) return showErrors(form, { message: OFFLINE_SAVE });
        setBusy(submit, true, "Guardando…");
        try {
          const space = await app.api.patch(`/spaces/${app.space.id}`, chosen());
          app.spaces = app.spaces.map((row) => (row.id === space.id ? space : row));
          app.useSpace(space);
          // El mes elegido y lo escrito en Registrar eran del ciclo anterior.
          app.drafts.clear("period");
          app.drafts.clear("record");
          app.notices.show({
            text: "Guardado. Lo que ya registraste se queda en el mes en que estaba.",
            seconds: back ? 15 : 8,
            action: back && { label: "Volver a Planear", onClick: () => app.navigate(back) },
          });
        } catch (error) {
          showErrors(form, error);
        } finally {
          setBusy(submit, false, "Guardando…");
        }
      },
    },
    h("h2", {}, "Mes y quincenas"),
    h(
      "p",
      { class: "muted" },
      "Si te pagan el 25, cada presupuesto va del 25 al 24 del mes siguiente: un gasto del 27 de noviembre cuenta en diciembre.",
    ),
    formError(),
    h(
      "div",
      { class: "rows" },
      field({ id: "cycle-day", label: "Día de pago", control: cycleDay, hint: "Con el día 1, cada presupuesto es un mes calendario." }),
      field({ id: "planning", label: "Planeas", control: planning }),
      secondRow,
    ),
    preview,
    h("div", { class: "cluster" }, submit, goBack),
  );
  form.id = "cycle-settings";
  paint();
  return form;
}

function shareSection(app) {
  // Una cuenta con el correo sin confirmar no comparte (spec 032, RF-8 y
  // RF-17): se explica aquí en lugar de dejar que el botón falle.
  if (needsVerification(app.me)) {
    return h(
      "section",
      { class: "stack", "aria-labelledby": "share-title" },
      h("h2", { id: "share-title" }, "Compartir"),
      h(
        "p",
        { class: "info" },
        "Para compartir este espacio, primero confirma tu correo. Es un enlace que te enviamos y abres.",
      ),
      h("div", {}, h("a", { class: "button button--quiet", href: "/cuenta" }, "Confirmar en Mi cuenta")),
    );
  }
  const status = h("p", { class: "muted", "aria-live": "polite" });
  const manual = h("input", { class: "input", readonly: true, hidden: true, "aria-label": "Enlace de invitación" });
  const button = h(
    "button",
    {
      type: "button",
      class: "button",
      "data-sends": true,
      onClick: async () => {
        if (!app.connection.online()) {
          status.textContent = OFFLINE_SAVE;
          return;
        }
        setBusy(button, true, "Preparando el enlace…");
        try {
          const { how, url } = await shareInvitation(app, app.space, {
            share: navigator.share ? (data) => navigator.share(data) : null,
            copy: (text) => navigator.clipboard.writeText(text),
          });
          manual.hidden = how !== "manual";
          manual.value = url;
          status.textContent = {
            shared: "Enlace compartido. Es de un solo uso y caduca en 24 horas.",
            copied: "Enlace copiado. Pégalo en un mensaje: es de un solo uso y caduca en 24 horas.",
            cancelled: "No se compartió. El enlace que se preparó caduca solo en 24 horas.",
            manual: "Copia este enlace y envíalo: es de un solo uso y caduca en 24 horas.",
          }[how];
          if (how === "manual") manual.select();
        } catch (error) {
          status.textContent = error.message;
        } finally {
          setBusy(button, false, "Preparando el enlace…");
        }
      },
    },
    `Compartir «${app.space.name}»`,
  );
  return h(
    "section",
    { class: "stack", "aria-labelledby": "share-title" },
    h("h2", { id: "share-title" }, "Compartir"),
    h(
      "p",
      { class: "muted" },
      "Quien abra el enlace verá el nombre del espacio y podrá unirse con su cuenta. Los miembros comparten el presupuesto.",
    ),
    h("div", {}, button),
    manual,
    status,
  );
}

function createSection(app) {
  const name = h("input", { class: "input", name: "name", autocomplete: "off", maxlength: 100 });
  const submit = h("button", { class: "button button--quiet", type: "submit", "data-sends": true }, "Crear espacio");
  const form = h(
    "form",
    {
      class: "stack",
      novalidate: true,
      onSubmit: async (event) => {
        event.preventDefault();
        if (!app.connection.online()) return showErrors(form, { message: OFFLINE_SAVE });
        setBusy(submit, true, "Creando…");
        try {
          const space = await createSpace(app, name.value.trim());
          app.spaces = [...app.spaces, space];
          switchTo(app, space, `Creaste «${space.name}» y ahora estás en él.`);
        } catch (error) {
          showErrors(form, error);
          setBusy(submit, false, "Creando…");
        }
      },
    },
    h("h2", {}, "Crear otro espacio"),
    h("p", { class: "muted" }, "Para un presupuesto aparte: un viaje, la casa de alguien más."),
    formError(),
    h("div", { class: "rows" }, field({ id: "space-name-input", label: "Nombre", control: name })),
    h("div", {}, submit),
  );
  return form;
}

function leaveSection(app) {
  const button = h(
    "button",
    {
      type: "button",
      class: "button button--danger",
      "data-sends": true,
      onClick: async () => {
        const space = app.space;
        const confirmed = await app.confirm({
          title: `¿Salir de «${space.name}»?`,
          body: "Lo que registraste se queda en el espacio. Para volver, alguien tendrá que compartirte un enlace nuevo.",
          confirmLabel: `Salir de «${space.name}»`,
          danger: true,
        });
        if (!confirmed) return;
        try {
          const next = await leaveSpace(app, space, app.spaces);
          app.spaces = app.spaces.filter((candidate) => candidate.id !== space.id);
          switchTo(app, next, `Saliste de «${space.name}». Ahora estás en «${next.name}».`);
        } catch (error) {
          app.notices.show({ text: error.message, kind: "error", seconds: 0 });
        }
      },
    },
    `Salir de «${app.space.name}»`,
  );
  return h(
    "section",
    { class: "stack", "aria-labelledby": "leave-title" },
    h("h2", { id: "leave-title" }, "Salir del espacio"),
    h("div", {}, button),
  );
}

/** Las categorías del espacio: verlas, crear y eliminar (spec 012, RF-28 y
 * RF-29). Eliminar archiva: lo que ya la tiene la conserva, y crearla de
 * nuevo con el mismo nombre la restaura (spec 008). */
function categoriesSection(app, { back = null } = {}) {
  const base = `/spaces/${app.space.id}/categories`;
  // Quien llegó desde la lista de categorías de un gasto vuelve con un toque.
  const goBack = back && {
    label: back === "/registrar" ? "Volver a Registrar" : "Volver al gasto",
    onClick: () => app.navigate(back),
  };
  const list = h("ul", { class: "rows", "aria-label": "Categorías" }, h("li", { class: "loading", "aria-hidden": "true" }));
  const name = h("input", { class: "input", name: "name", autocomplete: "off", maxlength: 50 });
  const busyLabel = "Creando…";
  const submit = h("button", { class: "button button--quiet", type: "submit", "data-sends": true }, "Crear categoría");

  async function load() {
    try {
      const categories = await app.api.get(base);
      list.replaceChildren(
        ...categories.map((category) =>
          h(
            "li",
            { class: "entry" },
            h("span", {}, category.name),
            h(
              "button",
              {
                type: "button",
                class: "button button--link",
                "data-sends": true,
                "aria-label": `Eliminar «${category.name}»`,
                onClick: () => remove(category),
              },
              "Eliminar",
            ),
          ),
        ),
      );
      app.refreshSending();
    } catch (error) {
      list.replaceChildren(h("li", { class: "error", role: "alert" }, error.message));
    }
  }

  async function remove(category) {
    if (!app.connection.online()) return;
    const confirmed = await app.confirm({
      title: `¿Eliminar «${category.name}»?`,
      body: "Los rubros y los gastos que ya la tienen la conservan. Para usarla de nuevo, créala con el mismo nombre.",
      confirmLabel: "Eliminar categoría",
      danger: true,
    });
    if (!confirmed) return;
    try {
      const result = await app.api.del(`${base}/${category.id}`);
      // El mensaje de la API dice qué pasa con sus rubros (decisión 19).
      app.notices.show({ text: result.message, seconds: 0 });
      await load();
    } catch (error) {
      app.notices.show({ text: error.message, kind: "error", seconds: 0 });
    }
  }

  const form = h(
    "form",
    {
      class: "stack",
      novalidate: true,
      onSubmit: async (event) => {
        event.preventDefault();
        if (!app.connection.online()) return showErrors(form, { message: OFFLINE_SAVE });
        const request = categoryRequest(name.value);
        if (request.missing.length) {
          const message = "Escribe el nombre de la categoría.";
          return showErrors(form, { message, fields: { name: message } });
        }
        setBusy(submit, true, busyLabel);
        try {
          const category = await app.api.post(base, request.body);
          app.notices.show({
            text: `Categoría «${category.name}» lista para usar.`,
            seconds: goBack ? 15 : 6,
            action: goBack,
          });
          clearErrors(form);
          name.value = "";
          await load();
        } catch (error) {
          showErrors(form, nameConflict(error));
        } finally {
          setBusy(submit, false, busyLabel);
        }
      },
    },
    formError(),
    h("div", { class: "rows" }, field({ id: "category-name", label: "Nueva", control: name })),
    h("div", {}, submit),
  );

  load();
  return h(
    "section",
    { class: "stack", "aria-labelledby": "categories-title" },
    h("h2", { id: "categories-title" }, "Categorías"),
    h("p", { class: "muted" }, "Agrupan los rubros y los gastos del espacio."),
    list,
    form,
  );
}

export async function renderSpace(main, app) {
  // La lista de espacios puede haber cambiado en otro dispositivo.
  await app.loadAccount();
  // "Crear categoría" en la lista de un gasto trae aquí, directo al campo.
  const focus = app.drafts.get("space-focus");
  app.drafts.clear("space-focus");
  const toCategories = focus?.section === "categories";
  // "Cambiar día de pago o quincenas" en Planear trae aquí, a su sección.
  const toCycle = focus?.section === "cycle";
  main.append(
    h(
      "div",
      { class: "screen spaced" },
      currentSection(app),
      cycleSection(app, { back: toCycle ? focus.back : null }),
      categoriesSection(app, { back: toCategories ? focus.back : null }),
      shareSection(app),
      createSection(app),
      app.spaces.length > 1 && leaveSection(app),
    ),
  );
  if (toCycle) {
    const section = main.querySelector("#cycle-settings");
    section?.scrollIntoView({ block: "start" });
    section?.querySelector("select")?.focus({ preventScroll: true });
  }
  if (toCategories) {
    const name = main.querySelector("#category-name");
    name?.scrollIntoView({ block: "center" });
    name?.focus({ preventScroll: true });
  }
}
