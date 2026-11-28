"""Reloj y periodos de la API (principio 7).

Los instantes van en UTC; "hoy" y el mes de un gasto se calculan en la zona
configurada en `TZ`. Los tests fijan el reloj sustituyendo `now` con
`monkeypatch`, así que el resto del código debe llamarlo como `dates.now()`
o a través de `today()`, nunca importarlo con `from app.dates import now`.
"""

import calendar
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.config import settings

# Solo dígitos ASCII: `\d` también aceptaría dígitos de otros alfabetos.
PERIOD_PATTERN = re.compile(r"([0-9]{4})-([0-9]{2})")


def now() -> datetime:
    """El instante actual en UTC. Es el único punto que los tests sustituyen."""
    return datetime.now(UTC)


def today() -> date:
    """El día de hoy en `TZ`, no en la zona del proceso como `date.today()`."""
    return now().astimezone(ZoneInfo(settings.tz)).date()


def period_of(day: date) -> str:
    """El periodo `YYYY-MM` al que pertenece un día."""
    return f"{day.year:04d}-{day.month:02d}"


def period_bounds(period: str) -> tuple[date, date]:
    """Primer día del periodo y primer día del periodo siguiente.

    Se filtra con `start <= spent_on < end`, así que no importa cuántos días
    tenga el mes. Lanza `ValueError` si `period` no es un mes `YYYY-MM`.
    """
    match = PERIOD_PATTERN.fullmatch(period)
    if match is None or not 1 <= int(match[2]) <= 12:
        raise ValueError(f"Periodo inválido: {period!r}. Usa el formato AAAA-MM.")
    year, month = int(match[1]), int(match[2])
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return start, end


def previous_period(period: str) -> str:
    """El periodo anterior: de `2026-01` sale `2025-12` (spec 008, RF-13).

    Lanza `ValueError` si `period` no es un mes `YYYY-MM`.
    """
    start, _ = period_bounds(period)
    if start.month == 1:
        return period_of(date(start.year - 1, 12, 1))
    return period_of(date(start.year, start.month - 1, 1))


def shift_period(period: str, months: int) -> str:
    """El periodo `months` meses después (o antes, si es negativo): de
    `2026-11` y `2` sale `2027-01` (spec 009, RF-13).

    Lanza `ValueError` si `period` no es un mes `YYYY-MM`.
    """
    start, _ = period_bounds(period)
    # Meses contados desde el año 0: así se suma sin pensar en cambios de año.
    year, month_index = divmod(start.year * 12 + start.month - 1 + months, 12)
    return f"{year:04d}-{month_index + 1:02d}"


def _day_in_month(year: int, month: int, day: int) -> date:
    """El día `day` del mes o, si el mes no lo tiene (un 31 en abril), su
    último día (decisión 12 de la 009)."""
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day, last_day))


def _next_month(day: date) -> tuple[int, int]:
    return (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)


def first_due_period(
    spent_on: date, cutoff_day: int, due_day: int, cycle: "Cycle | None" = None
) -> str:
    """Mes de pago de la primera cuota de una compra con tarjeta (spec 009,
    decisión 12, RF-13).

    La compra entra en el primer corte en su fecha o después (una compra el
    mismo día de corte entra en ese corte), y se paga en el primer día límite
    estrictamente después de ese corte. El mes es el ciclo del espacio en que
    cae ese día límite: con pago el 25, un límite el 28 de noviembre se paga
    con la plata de diciembre.
    """
    cutoff = _day_in_month(spent_on.year, spent_on.month, cutoff_day)
    if cutoff < spent_on:
        cutoff = _day_in_month(*_next_month(spent_on), cutoff_day)

    due = _day_in_month(cutoff.year, cutoff.month, due_day)
    if due <= cutoff:
        due = _day_in_month(*_next_month(cutoff), due_day)
    return (cycle or CALENDAR).period_of(due)


def first_day_numbered(start: date, day: int) -> date:
    """El primer día igual o posterior a `start` con número `day` (o el último
    del mes si no lo tiene): desde el 25 nov, el día 5 es el 5 dic."""
    candidate = _day_in_month(start.year, start.month, day)
    if candidate < start:
        candidate = _day_in_month(*_next_month(start), day)
    return candidate


def _previous_month(year: int, month: int) -> tuple[int, int]:
    return (year - 1, 12) if month == 1 else (year, month - 1)


# Hasta este día de pago, el ciclo se llama como el mes en que empieza; desde
# el siguiente, como el mes en que termina: así se llama como el mes que
# tiene más días del ciclo (pago el 25: del 25 oct al 24 nov es noviembre).
LAST_DAY_NAMED_BY_START = 15

# Días mínimos entre los dos pagos de una quincena: con menos, una de las dos
# quincenas quedaría casi vacía.
MIN_HALF_DAYS = 10


@dataclass(frozen=True)
class Cycle:
    """Ciclo del mes de un espacio: de un día de pago al siguiente.

    `day` es el día en que empieza el mes (1 es el mes calendario). Con
    `second_day`, el mes se parte en dos quincenas y la segunda empieza ese
    día. Un día que el mes no tiene (31 en abril) es su último día, como en
    las tarjetas (decisión 12 de la 009).

    El periodo sigue siendo `YYYY-MM`: es el nombre del ciclo, no sus días.
    """

    day: int = 1
    second_day: int | None = None

    def bounds(self, period: str) -> tuple[date, date]:
        """Primer día del ciclo y primer día del siguiente (se filtra con
        `start <= día < end`). Lanza `ValueError` si `period` no es un mes."""
        month_start, _ = period_bounds(period)
        year, month = month_start.year, month_start.month
        if self.day > LAST_DAY_NAMED_BY_START:
            year, month = _previous_month(year, month)
        start = _day_in_month(year, month, self.day)
        end = _day_in_month(*_next_month(date(year, month, 1)), self.day)
        return start, end

    def period_of(self, day: date) -> str:
        """El ciclo al que pertenece un día. Un ciclo dura cerca de un mes,
        así que está a lo sumo a un mes del mes calendario del día."""
        period = period_of(day)
        start, end = self.bounds(period)
        if day < start:
            return previous_period(period)
        if day >= end:
            return shift_period(period, 1)
        return period

    def current(self) -> str:
        """El ciclo de hoy en `TZ`."""
        return self.period_of(today())

    def half_start(self, period: str) -> date | None:
        """Primer día de la segunda quincena del ciclo; `None` si es mensual."""
        if self.second_day is None:
            return None
        start, end = self.bounds(period)
        candidate = _day_in_month(start.year, start.month, self.second_day)
        if candidate <= start:
            candidate = _day_in_month(*_next_month(start), self.second_day)
        # Con los días ya validados no pasa; es una defensa por si acaso.
        return min(candidate, end - timedelta(days=1))

    def half_of(self, period: str, day: date) -> int:
        """1 o 2: la quincena del ciclo en que cae `day`. Mensual, siempre 1."""
        second = self.half_start(period)
        return 2 if second is not None and day >= second else 1


CALENDAR = Cycle()


# Días mínimos de un mes al mover su fecha de inicio: con menos, el mes
# anterior o el nuevo quedarían casi vacíos.
MIN_MONTH_DAYS = 7


@dataclass(frozen=True)
class MonthCalendar(Cycle):
    """El ciclo del espacio con la fecha de inicio que se eligió en algunos
    meses (`starts`, de periodo a día). Un mes sin fecha elegida empieza el
    día de pago. Así cada mes puede empezar cuando de verdad se cerró el
    anterior: con pago el 26, diciembre puede empezar el 30 de noviembre si
    ese mes se planeó el 30.
    """

    starts: dict[str, date] = field(default_factory=dict, compare=False, hash=False)

    def suggested_start(self, period: str) -> date:
        """El inicio por el día de pago, sin la fecha elegida."""
        return Cycle.bounds(self, period)[0]

    def start_of(self, period: str) -> date:
        return self.starts.get(period) or self.suggested_start(period)

    def bounds(self, period: str) -> tuple[date, date]:
        period_bounds(period)  # Valida el formato.
        return self.start_of(period), self.start_of(shift_period(period, 1))

    def period_of(self, day: date) -> str:
        """El mes al que pertenece un día. Una fecha elegida mueve el corte
        unos días, así que basta con mirar los meses vecinos."""
        period = Cycle.period_of(self, day)
        for _ in range(3):
            start, end = self.bounds(period)
            if day < start:
                period = previous_period(period)
            elif day >= end:
                period = shift_period(period, 1)
            else:
                break
        return period

    def check_start(self, period: str, starts_on: date) -> None:
        """Lanza `ValueError` con el porqué si `period` no puede empezar en
        `starts_on`: debe caer entre el día 1 del mes anterior y el último de
        su mes, y dejar al menos `MIN_MONTH_DAYS` días a este mes y al
        anterior."""
        _, month_end = period_bounds(period)
        previous_start = self.start_of(previous_period(period))
        next_start = self.start_of(shift_period(period, 1))
        earliest = max(
            period_bounds(previous_period(period))[0],
            previous_start + timedelta(days=MIN_MONTH_DAYS),
        )
        latest = min(
            month_end - timedelta(days=1),
            next_start - timedelta(days=MIN_MONTH_DAYS),
        )
        if not earliest <= starts_on <= latest:
            raise ValueError(
                f"Los gastos pueden empezar a contar en {month_label(period)} "
                f"entre el {earliest.day} de {MONTH_NAMES[earliest.month - 1]} "
                f"y el {latest.day} de {MONTH_NAMES[latest.month - 1]}."
            )


def half_days_apart(first: int, second: int) -> int:
    """Días entre dos días de pago, contando por el lado más corto del mes:
    el 25 y el 10 están a 15 días; el 30 y el 2, a 3."""
    gap = abs(first - second)
    return min(gap, 31 - gap)


MONTH_NAMES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)


def month_label(period: str) -> str:
    """El periodo como se dice en los mensajes: de `2026-08` sale `agosto de
    2026` (spec 013).

    Lanza `ValueError` si `period` no es un mes `YYYY-MM`.
    """
    start, _ = period_bounds(period)
    return f"{MONTH_NAMES[start.month - 1]} de {start.year}"
