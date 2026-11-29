"""Fecha de inicio de cada mes.

Con pago el 26, diciembre empieza por defecto el 26 de noviembre. Si ese mes
se planea el 30, se elige que diciembre empiece el 30: los gastos sin rubro
del 26 al 29 vuelven a noviembre, y noviembre termina el 29.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient

from app import dates
from app.dates import MonthCalendar

Login = Callable[[str], dict[str, str]]

NOVEMBER_30 = datetime(2026, 11, 30, 17, 0, tzinfo=UTC)


# --- El calendario, sin base de datos ---


def test_a_chosen_start_moves_the_boundary() -> None:
    calendar = MonthCalendar(26, None, {"2026-12": date(2026, 11, 30)})

    assert calendar.bounds("2026-11") == (date(2026, 10, 26), date(2026, 11, 30))
    assert calendar.bounds("2026-12") == (date(2026, 11, 30), date(2026, 12, 26))
    assert calendar.period_of(date(2026, 11, 29)) == "2026-11"
    assert calendar.period_of(date(2026, 11, 30)) == "2026-12"
    assert calendar.suggested_start("2026-12") == date(2026, 11, 26)


def test_the_halves_start_from_the_chosen_day() -> None:
    calendar = MonthCalendar(26, 11, {"2026-12": date(2026, 11, 30)})

    assert calendar.half_start("2026-12") == date(2026, 12, 11)
    assert calendar.half_of("2026-12", date(2026, 11, 30)) == 1


@pytest.mark.parametrize(
    "starts_on",
    [
        date(2026, 10, 31),  # Antes del 1 del mes anterior.
        date(2026, 10, 30),
        date(2026, 11, 1),  # Noviembre quedaría con 6 días (empieza el 26 oct).
        date(2026, 12, 20),  # Diciembre quedaría con 6 días (enero, el 26 dic).
    ],
)
def test_a_start_too_far_is_rejected(starts_on: date) -> None:
    with pytest.raises(ValueError, match="empezar a contar en diciembre de 2026 entre"):
        MonthCalendar(26).check_start("2026-12", starts_on)


# --- Por HTTP ---


class Casa:
    def __init__(self, client: TestClient, headers: dict[str, str]) -> None:
        self.client, self.headers = client, headers
        self.id = client.post("/spaces", json={"name": "Casa"}, headers=headers).json()[
            "id"
        ]
        self.url = f"/spaces/{self.id}"
        client.patch(self.url, json={"cycle_day": 26}, headers=headers)
        self.categories = {
            row["name"]: row["id"]
            for row in client.get(f"{self.url}/categories", headers=headers).json()
        }

    def expense(self, spent_on: str, amount: int, **fields: object) -> dict:
        body = {"amount": amount, "payment_type": "debit", "spent_on": spent_on}
        if "budget_item_id" not in fields:
            body["category_id"] = self.categories["Comida"]
        response = self.client.post(
            f"{self.url}/expenses", json=body | fields, headers=self.headers
        )
        assert response.status_code == 201, response.text
        return response.json()

    def item(self, period: str, name: str, amount: int, category: str = "Comida"):
        return self.client.post(
            f"{self.url}/budget-items",
            json={
                "period": period,
                "name": name,
                "category_id": self.categories[category],
                "amount": amount,
            },
            headers=self.headers,
        ).json()

    def get(self, path: str, **params: str):
        return self.client.get(
            f"{self.url}/{path}", params=params, headers=self.headers
        )

    def start(self, period: str, starts_on: str):
        return self.client.put(
            f"{self.url}/months/{period}/start",
            json={"starts_on": starts_on},
            headers=self.headers,
        )

    def listed(self, period: str) -> list[str]:
        return [row["spent_on"] for row in self.get("expenses", period=period).json()]


@pytest.fixture
def casa(client: TestClient, login: Login, monkeypatch: pytest.MonkeyPatch) -> Casa:
    monkeypatch.setattr(dates, "now", lambda: NOVEMBER_30)
    return Casa(client, login("ana@example.com"))


def test_a_month_starts_on_pay_day_by_default(casa: Casa) -> None:
    assert casa.get("months/2026-12").json() == {
        "period": "2026-12",
        "starts_on": "2026-11-26",
        "ends_on": "2026-12-25",
        "suggested_starts_on": "2026-11-26",
        "chosen": False,
        "previous_period": "2026-11",
    }


@pytest.fixture
def before_planning(casa: Casa) -> dict:
    """Del 26 al 29 de noviembre, antes de planear diciembre: tres gastos sin
    rubro y uno que ya iba en un rubro de diciembre."""
    regalos = casa.item("2026-12", "Regalos", 300_000, "Otros")
    return {
        "taxi": casa.expense("2026-11-26", 25_000, description="Taxi"),
        "mercado": casa.expense("2026-11-27", 180_000),
        "regalo": casa.expense("2026-11-28", 90_000, budget_item_id=regalos["id"]),
        "farmacia": casa.expense("2026-11-29", 45_000, description="Farmacia"),
        "hoy": casa.expense("2026-11-30", 10_000, description="Pan"),
    }


def test_the_preview_says_what_changes_month(casa: Casa, before_planning: dict) -> None:
    response = casa.get("months/2026-12/start-preview", starts_on="2026-11-30")

    assert response.status_code == 200
    assert response.json() == {
        "period": "2026-12",
        "starts_on": "2026-11-30",
        "previous_ends_on": "2026-11-29",
        "moving": [
            {
                "id": before_planning["taxi"]["id"],
                "spent_on": "2026-11-26",
                "amount": 25_000,
                "name": "Taxi",
                "from_period": "2026-12",
                "to_period": "2026-11",
            },
            {
                "id": before_planning["mercado"]["id"],
                "spent_on": "2026-11-27",
                "amount": 180_000,
                "name": "Comida",
                "from_period": "2026-12",
                "to_period": "2026-11",
            },
            {
                "id": before_planning["farmacia"]["id"],
                "spent_on": "2026-11-29",
                "amount": 45_000,
                "name": "Farmacia",
                "from_period": "2026-12",
                "to_period": "2026-11",
            },
        ],
        "kept": [
            {
                "id": before_planning["regalo"]["id"],
                "spent_on": "2026-11-28",
                "amount": 90_000,
                "name": "Regalos",
                "from_period": "2026-12",
                "to_period": "2026-11",
            }
        ],
        "moving_withdrawals": 0,
    }
    # La vista previa no cambia nada.
    assert "2026-11-26" in casa.listed("2026-12")


def test_starting_later_sends_those_days_back(
    casa: Casa, before_planning: dict
) -> None:
    response = casa.start("2026-12", "2026-11-30")

    assert response.status_code == 200
    assert response.json()["moved"] == 3
    assert response.json()["month"]["chosen"] is True
    assert casa.listed("2026-11") == ["2026-11-29", "2026-11-27", "2026-11-26"]
    # El que iba en un rubro de diciembre sigue en diciembre.
    assert casa.listed("2026-12") == ["2026-11-30", "2026-11-28"]
    november = casa.get("summary", period="2026-11").json()
    assert (november["starts_on"], november["ends_on"]) == ("2026-10-26", "2026-11-29")
    assert november["total"]["spent_unplanned"] == 250_000


def test_new_expenses_follow_the_chosen_start(casa: Casa) -> None:
    casa.start("2026-12", "2026-11-30")

    assert casa.expense("2026-11-29", 1_000)["period"] == "2026-11"
    assert casa.expense("2026-11-30", 1_000)["period"] == "2026-12"
    # Hoy es 30 de noviembre: el mes actual es diciembre.
    assert casa.get("summary").json()["period"] == "2026-12"


def test_starting_earlier_brings_those_days_in(casa: Casa) -> None:
    casa.expense("2026-11-22", 30_000)
    casa.expense("2026-11-25", 40_000)
    casa.expense("2026-11-20", 50_000)

    response = casa.start("2026-12", "2026-11-22")

    assert response.json()["moved"] == 2
    assert casa.listed("2026-12") == ["2026-11-25", "2026-11-22"]
    assert casa.listed("2026-11") == ["2026-11-20"]


def test_going_back_to_pay_day_undoes_it(casa: Casa, before_planning: dict) -> None:
    casa.start("2026-12", "2026-11-30")

    response = casa.start("2026-12", "2026-11-26")

    assert response.json()["moved"] == 3
    assert response.json()["month"]["chosen"] is False
    assert casa.listed("2026-11") == []


def test_an_invalid_start_is_rejected_and_moves_nothing(
    casa: Casa, before_planning: dict
) -> None:
    response = casa.start("2026-12", "2026-12-24")

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Los gastos pueden empezar a contar en diciembre de 2026 entre el 2 de "
        "noviembre y el 19 de diciembre."
    )
    assert casa.start("2026-12", "2026-11-31").status_code == 422
    assert casa.get("months/2026-13").status_code == 422
    assert casa.listed("2026-11") == []


def test_a_withdrawal_cannot_land_where_nothing_was_saved(casa: Casa) -> None:
    casa.item("2026-12", "Ahorro", 100_000, "Ahorro")
    response = casa.client.post(
        f"{casa.url}/savings-withdrawals",
        json={"amount": 50_000, "spent_on": "2026-11-27"},
        headers=casa.headers,
    )
    assert response.json()["period"] == "2026-12"

    response = casa.start("2026-12", "2026-11-30")

    assert response.status_code == 422
    assert "En noviembre de 2026 no apartaste nada en Ahorro" in response.text
    assert casa.get("months/2026-12").json()["chosen"] is False


def test_another_space_cannot_be_changed(
    casa: Casa, client: TestClient, login: Login
) -> None:
    bea = login("bea@example.com")

    response = client.put(
        f"{casa.url}/months/2026-12/start",
        json={"starts_on": "2026-11-30"},
        headers=bea,
    )

    assert response.status_code == 404


# --- Gastos registrados antes de poner el día de pago ---


@pytest.fixture
def legacy(client: TestClient, login: Login, monkeypatch: pytest.MonkeyPatch) -> Casa:
    """Gastos registrados con el mes calendario (día de pago 1), como los que
    había al desplegar la 0010; después se pone el día de pago 26."""
    monkeypatch.setattr(dates, "now", lambda: NOVEMBER_30)
    casa = Casa(client, login("ana@example.com"))
    casa.client.patch(casa.url, json={"cycle_day": 1}, headers=casa.headers)
    for day in ("2026-10-20", "2026-10-27", "2026-11-26", "2026-11-27", "2026-11-28"):
        casa.expense(day, 1_000, description=day)
    casa.client.patch(casa.url, json={"cycle_day": 26}, headers=casa.headers)
    return casa


def test_choosing_a_start_places_older_expenses_by_their_date(legacy: Casa) -> None:
    preview = legacy.get("months/2026-12/start-preview", starts_on="2026-11-28")

    assert [
        (row["spent_on"], row["from_period"], row["to_period"])
        for row in preview.json()["moving"]
    ] == [
        ("2026-10-27", "2026-10", "2026-11"),
        ("2026-11-28", "2026-11", "2026-12"),
    ]

    response = legacy.start("2026-12", "2026-11-28")

    assert response.json()["moved"] == 2
    # Octubre empieza el 26 de septiembre: el 20 de octubre sigue allí.
    assert legacy.listed("2026-10") == ["2026-10-20"]
    assert legacy.listed("2026-11") == ["2026-11-27", "2026-11-26", "2026-10-27"]
    assert legacy.listed("2026-12") == ["2026-11-28"]


def test_the_pay_day_itself_can_be_saved_to_place_them(legacy: Casa) -> None:
    # Sin cambiar la fecha sugerida (26 nov), guardar solo acomoda.
    response = legacy.start("2026-12", "2026-11-26")

    assert response.json()["moved"] == 4
    assert response.json()["month"]["chosen"] is False
    assert legacy.listed("2026-11") == ["2026-10-27"]
    assert legacy.listed("2026-12") == ["2026-11-28", "2026-11-27", "2026-11-26"]
    # Ya está todo en su sitio: no queda nada por mover.
    preview = legacy.get("months/2026-12/start-preview", starts_on="2026-11-26")
    assert preview.json()["moving"] == []


def test_a_withdrawal_can_move_where_there_is_room(casa: Casa) -> None:
    casa.item("2026-11", "Ahorro", 100_000, "Ahorro")
    casa.item("2026-12", "Ahorro", 100_000, "Ahorro")
    casa.client.post(
        f"{casa.url}/savings-withdrawals",
        json={"amount": 50_000, "spent_on": "2026-11-27"},
        headers=casa.headers,
    )

    response = casa.start("2026-12", "2026-11-30")

    assert response.status_code == 200
    assert response.json()["moved"] == 1
    november = casa.get("summary", period="2026-11").json()
    assert november["total"]["withdrawn"] == 50_000
