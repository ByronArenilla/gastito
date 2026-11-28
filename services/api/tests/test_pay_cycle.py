"""Mes por día de pago y quincenas.

Con pago el 25, diciembre va del 25 de noviembre al 24 de diciembre: un gasto
del 27 de noviembre cuenta en diciembre. Un gasto también puede ir en un
rubro del mes siguiente, si ya estaba planeado allá. Con quincenas, el plan
sigue siendo del mes, pero cada ingreso y cada rubro va en una de las dos.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient

from app import dates
from app.dates import Cycle

Login = Callable[[str], dict[str, str]]

# El 28 de noviembre de 2026 a mediodía en Bogotá.
NOVEMBER_28 = datetime(2026, 11, 28, 17, 0, tzinfo=UTC)


# --- El ciclo, sin base de datos ---


@pytest.mark.parametrize(
    ("day", "period", "start", "end"),
    [
        # Mes calendario: el de siempre.
        (1, "2026-11", date(2026, 11, 1), date(2026, 12, 1)),
        # Pago el 25: se llama como el mes en que termina (tiene más días).
        (25, "2026-12", date(2026, 11, 25), date(2026, 12, 25)),
        (25, "2027-01", date(2026, 12, 25), date(2027, 1, 25)),
        # Pago el 5: se llama como el mes en que empieza.
        (5, "2026-10", date(2026, 10, 5), date(2026, 11, 5)),
        # El 15 todavía se llama por el mes en que empieza; el 16, por el otro.
        (15, "2026-10", date(2026, 10, 15), date(2026, 11, 15)),
        (16, "2026-11", date(2026, 10, 16), date(2026, 11, 16)),
        # Pago el 31: en febrero es su último día.
        (31, "2027-02", date(2027, 1, 31), date(2027, 2, 28)),
        (31, "2027-03", date(2027, 2, 28), date(2027, 3, 31)),
    ],
)
def test_the_bounds_of_a_cycle(day: int, period: str, start: date, end: date) -> None:
    assert Cycle(day).bounds(period) == (start, end)


@pytest.mark.parametrize(
    ("day", "spent_on", "period"),
    [
        (1, date(2026, 11, 27), "2026-11"),
        (25, date(2026, 11, 24), "2026-11"),
        (25, date(2026, 11, 25), "2026-12"),
        (25, date(2026, 11, 27), "2026-12"),
        (25, date(2026, 12, 31), "2027-01"),
        (5, date(2026, 11, 4), "2026-10"),
        (5, date(2026, 11, 5), "2026-11"),
    ],
)
def test_the_cycle_of_a_day(day: int, spent_on: date, period: str) -> None:
    assert Cycle(day).period_of(spent_on) == period


def test_the_cycles_follow_each_other_without_gaps() -> None:
    for day in range(1, 32):
        cycle = Cycle(day)
        period = "2026-01"
        for _ in range(24):
            following = dates.shift_period(period, 1)
            assert cycle.bounds(period)[1] == cycle.bounds(following)[0]
            period = following


@pytest.mark.parametrize(
    ("day", "second", "period", "half_start"),
    [
        (1, 16, "2026-11", date(2026, 11, 16)),
        (25, 10, "2026-12", date(2026, 12, 10)),
        (15, 30, "2026-11", date(2026, 11, 30)),
        # En febrero, el 30 es el 28.
        (15, 30, "2027-02", date(2027, 2, 28)),
    ],
)
def test_the_second_half_starts_on_its_day(
    day: int, second: int, period: str, half_start: date
) -> None:
    cycle = Cycle(day, second)
    assert cycle.half_start(period) == half_start
    assert cycle.half_of(period, half_start) == 2
    assert cycle.half_of(period, cycle.bounds(period)[0]) == 1


def test_a_monthly_cycle_has_no_halves() -> None:
    assert Cycle(25).half_start("2026-12") is None
    assert Cycle(25).half_of("2026-12", date(2026, 12, 20)) == 1


def test_the_card_due_month_follows_the_cycle() -> None:
    # Corte el 15 y pago el 28: una compra del 10 de noviembre se paga el 28
    # de noviembre, que con pago el 25 es de diciembre.
    assert dates.first_due_period(date(2026, 11, 10), 15, 28) == "2026-11"
    assert dates.first_due_period(date(2026, 11, 10), 15, 28, Cycle(25)) == "2026-12"


# --- Por HTTP ---


class Space:
    """Espacio "Casa" con su día de pago, sus categorías y atajos."""

    def __init__(self, client: TestClient, headers: dict[str, str]) -> None:
        self.client = client
        self.headers = headers
        self.id = client.post("/spaces", json={"name": "Casa"}, headers=headers).json()[
            "id"
        ]
        self.url = f"/spaces/{self.id}"
        self.categories = {
            row["name"]: row["id"]
            for row in client.get(f"{self.url}/categories", headers=headers).json()
        }

    def patch(self, **fields: object):
        return self.client.patch(self.url, json=fields, headers=self.headers)

    def post(self, path: str, **fields: object) -> dict:
        response = self.client.post(
            f"{self.url}/{path}", json=fields, headers=self.headers
        )
        assert response.status_code == 201, response.text
        return response.json()

    def get(self, path: str, **params: str):
        return self.client.get(
            f"{self.url}/{path}", params=params, headers=self.headers
        ).json()

    def item(self, period: str, name: str, amount: int, half: int = 1) -> dict:
        return self.post(
            "budget-items",
            period=period,
            name=name,
            category_id=self.categories["Comida"],
            amount=amount,
            half=half,
        )

    def expense(self, spent_on: str, amount: int, **fields: object):
        body = {"amount": amount, "payment_type": "debit", "spent_on": spent_on}
        if "budget_item_id" not in fields:
            body["category_id"] = self.categories["Comida"]
        return self.client.post(
            f"{self.url}/expenses", json=body | fields, headers=self.headers
        )


@pytest.fixture
def casa(client: TestClient, login: Login, monkeypatch: pytest.MonkeyPatch) -> Space:
    monkeypatch.setattr(dates, "now", lambda: NOVEMBER_28)
    return Space(client, login("ana@example.com"))


def test_a_new_space_uses_the_calendar_month(casa: Space) -> None:
    space = casa.client.get("/spaces", headers=casa.headers).json()[-1]

    assert space["cycle_day"] == 1
    assert space["second_half_day"] is None


def test_setting_the_pay_day(casa: Space) -> None:
    response = casa.patch(cycle_day=25)

    assert response.status_code == 200
    assert response.json() == {
        "id": casa.id,
        "name": "Casa",
        "cycle_day": 25,
        "second_half_day": None,
    }


@pytest.mark.parametrize("value", [0, 32, "25", True, None])
def test_an_invalid_pay_day_is_rejected(casa: Space, value: object) -> None:
    assert casa.patch(cycle_day=value).status_code == 422


def test_the_two_pay_days_must_be_apart(casa: Space) -> None:
    response = casa.patch(cycle_day=25, second_half_day=30)

    assert response.status_code == 422
    assert "al menos a 10 días" in response.json()["detail"]
    assert casa.patch(cycle_day=25, second_half_day=10).status_code == 200


def test_null_goes_back_to_planning_by_month(casa: Space) -> None:
    casa.patch(cycle_day=25, second_half_day=10)

    response = casa.patch(second_half_day=None)

    assert response.json()["second_half_day"] is None
    assert response.json()["cycle_day"] == 25


def test_another_space_cannot_be_changed(
    casa: Space, client: TestClient, login: Login
) -> None:
    bea = login("bea@example.com")

    response = client.patch(casa.url, json={"cycle_day": 25}, headers=bea)

    assert response.status_code == 404


def test_an_expense_after_pay_day_counts_in_the_next_month(casa: Space) -> None:
    casa.patch(cycle_day=25)

    expense = casa.expense("2026-11-27", 180_000).json()

    assert expense["period"] == "2026-12"
    assert [row["id"] for row in casa.get("expenses", period="2026-12")] == [
        expense["id"]
    ]
    assert casa.get("expenses", period="2026-11") == []
    assert casa.get("summary", period="2026-12")["total"]["spent_unplanned"] == 180_000


def test_the_current_month_follows_the_pay_day(casa: Space) -> None:
    # Hoy es 28 de noviembre.
    assert casa.get("summary")["period"] == "2026-11"
    casa.patch(cycle_day=25)

    summary = casa.get("summary")

    assert summary["period"] == "2026-12"
    assert summary["starts_on"] == "2026-11-25"
    assert summary["ends_on"] == "2026-12-24"


def test_an_item_without_period_goes_to_the_current_cycle(casa: Space) -> None:
    casa.patch(cycle_day=25)

    item = casa.post(
        "budget-items",
        name="Mercado",
        category_id=casa.categories["Comida"],
        amount=600_000,
    )

    assert item["period"] == "2026-12"


def test_a_planned_expense_of_the_next_month_counts_there(casa: Space) -> None:
    # Pago el 25. El 20 de noviembre (ciclo de noviembre) se compra un regalo
    # que ya estaba en el plan de diciembre.
    casa.patch(cycle_day=25)
    regalos = casa.item("2026-12", "Regalos", 300_000)

    response = casa.expense("2026-11-20", 90_000, budget_item_id=regalos["id"])

    assert response.status_code == 201
    assert response.json()["period"] == "2026-12"
    december = casa.get("summary", period="2026-12")
    assert december["budget_items"][0]["spent"] == 90_000
    assert casa.get("summary", period="2026-11")["total"]["spent"] == 0


def test_an_item_two_months_ahead_is_rejected(casa: Space) -> None:
    enero = casa.item("2027-01", "Regalos", 300_000)

    response = casa.expense("2026-11-20", 90_000, budget_item_id=enero["id"])

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "El rubro «Regalos» es de 2027-01 y el gasto es de 2026-11. Elige un rubro "
        "de 2026-11 o de 2026-12, o regístralo como no planeado."
    )


def test_editing_the_item_moves_the_expense_to_its_month(casa: Space) -> None:
    noviembre = casa.item("2026-11", "Mercado", 600_000)
    diciembre = casa.item("2026-12", "Mercado", 600_000)
    expense = casa.expense("2026-11-20", 90_000, budget_item_id=noviembre["id"]).json()
    assert expense["period"] == "2026-11"

    response = casa.client.patch(
        f"{casa.url}/expenses/{expense['id']}",
        json={"budget_item_id": diciembre["id"]},
        headers=casa.headers,
    )

    assert response.json()["period"] == "2026-12"
    response = casa.client.patch(
        f"{casa.url}/expenses/{expense['id']}",
        json={"budget_item_id": None},
        headers=casa.headers,
    )
    assert response.json()["period"] == "2026-11"


def test_changing_the_pay_day_does_not_move_what_was_registered(
    casa: Space,
) -> None:
    expense = casa.expense("2026-11-27", 180_000).json()
    assert expense["period"] == "2026-11"

    casa.patch(cycle_day=25)

    assert [row["id"] for row in casa.get("expenses", period="2026-11")] == [
        expense["id"]
    ]
    # Editar algo que no es la fecha ni el rubro tampoco lo mueve.
    response = casa.client.patch(
        f"{casa.url}/expenses/{expense['id']}",
        json={"amount": 200_000},
        headers=casa.headers,
    )
    assert response.json()["period"] == "2026-11"


def test_a_card_purchase_is_due_in_the_cycle_of_its_due_day(casa: Space) -> None:
    casa.patch(cycle_day=25)
    card = casa.post("cards", name="Visa", cutoff_day=15, due_day=28)

    purchase = casa.expense(
        "2026-11-10",
        1_200_000,
        payment_type="credit",
        card_id=card["id"],
        installments=3,
        description="Televisor",
    ).json()

    # Se paga el 28 de noviembre, que ya es del ciclo de diciembre.
    assert purchase["first_due_period"] == "2026-12"
    assert casa.get("summary", period="2026-12")["total"]["debts"] == 400_000


def test_a_withdrawal_counts_in_the_cycle_of_its_day(casa: Space) -> None:
    casa.patch(cycle_day=25)
    casa.post(
        "budget-items",
        period="2026-12",
        name="Ahorro",
        category_id=casa.categories["Ahorro"],
        amount=500_000,
    )

    withdrawal = casa.post("savings-withdrawals", amount=100_000, spent_on="2026-11-26")

    assert withdrawal["period"] == "2026-12"
    assert casa.get("summary", period="2026-12")["total"]["withdrawn"] == 100_000


# --- Quincenas ---


def test_a_monthly_space_has_no_halves(casa: Space) -> None:
    assert casa.get("summary", period="2026-11")["halves"] == []


def test_each_half_has_its_incomes_items_and_expenses(casa: Space) -> None:
    # Pagos el 1 y el 16: quincenas del 1 al 15 y del 16 al 30 de noviembre.
    casa.patch(cycle_day=1, second_half_day=16)
    casa.post("incomes", period="2026-11", name="Sueldo 1", amount=1_500_000)
    casa.post("incomes", period="2026-11", name="Sueldo 2", amount=1_500_000, half=2)
    arriendo = casa.item("2026-11", "Arriendo", 1_000_000)
    mercado = casa.item("2026-11", "Mercado", 300_000, half=2)
    casa.expense("2026-11-03", 1_000_000, budget_item_id=arriendo["id"])
    casa.expense("2026-11-10", 50_000)  # Sin rubro, en la primera.
    casa.expense("2026-11-20", 120_000, budget_item_id=mercado["id"])
    casa.expense("2026-11-21", 30_000)  # Sin rubro, en la segunda.

    first, second = casa.get("summary", period="2026-11")["halves"]

    assert first == {
        "half": 1,
        "starts_on": "2026-11-01",
        "ends_on": "2026-11-15",
        "carried": 0,
        "income": 1_500_000,
        "planned": 1_000_000,
        "plan_spent": 1_000_000,
        "spent_unplanned": 50_000,
        "debts": 0,
        "left": 450_000,
        "free": 450_000,
    }
    assert second == {
        "half": 2,
        "starts_on": "2026-11-16",
        "ends_on": "2026-11-30",
        # Lo que quedó de la primera pasa a la segunda.
        "carried": 450_000,
        "income": 1_500_000,
        "planned": 300_000,
        "plan_spent": 120_000,
        "spent_unplanned": 30_000,
        "debts": 0,
        "left": 1_800_000,
        "free": 1_620_000,
    }


def test_a_card_debt_goes_in_the_half_of_its_due_day(casa: Space) -> None:
    # Pagos el 25 y el 10; la Visa se paga el 5, en la primera quincena de
    # diciembre (25 nov a 9 dic).
    casa.patch(cycle_day=25, second_half_day=10)
    card = casa.post("cards", name="Visa", cutoff_day=20, due_day=5)
    casa.expense(
        "2026-11-15",
        600_000,
        payment_type="credit",
        card_id=card["id"],
        installments=2,
        description="Nevera",
    )

    first, second = casa.get("summary", period="2026-12")["halves"]

    assert (first["starts_on"], first["ends_on"]) == ("2026-11-25", "2026-12-09")
    assert first["debts"] == 300_000
    assert second["debts"] == 0


def test_the_half_of_an_item_can_be_changed(casa: Space) -> None:
    item = casa.item("2026-11", "Mercado", 300_000)

    response = casa.client.patch(
        f"{casa.url}/budget-items/{item['id']}", json={"half": 2}, headers=casa.headers
    )

    assert response.json()["half"] == 2


@pytest.mark.parametrize("half", [0, 3, "1", None])
def test_an_invalid_half_is_rejected(casa: Space, half: object) -> None:
    response = casa.client.post(
        f"{casa.url}/incomes",
        json={"period": "2026-11", "name": "Sueldo", "amount": 1, "half": half},
        headers=casa.headers,
    )

    assert response.status_code == 422


def test_copying_the_plan_keeps_the_halves(casa: Space) -> None:
    casa.patch(cycle_day=1, second_half_day=16)
    casa.item("2026-10", "Mercado", 300_000, half=2)
    casa.post("incomes", period="2026-10", name="Sueldo", amount=1, half=2)

    response = casa.client.post(
        f"{casa.url}/plan/copy", json={"period": "2026-11"}, headers=casa.headers
    )

    assert response.status_code == 201
    summary = response.json()["summary"]
    assert [row["half"] for row in summary["budget_items"]] == [2]
    assert [row["half"] for row in summary["incomes"]] == [2]


def test_the_second_half_ends_in_the_unassigned_of_the_month(casa: Space) -> None:
    # Lo que le queda a un rubro de la primera quincena ya tiene destino: no
    # pasa a la segunda como plata sin planear.
    casa.patch(cycle_day=1, second_half_day=16)
    casa.post("incomes", period="2026-11", name="Sueldo 1", amount=1_000_000)
    casa.post("incomes", period="2026-11", name="Sueldo 2", amount=1_000_000, half=2)
    mercado = casa.item("2026-11", "Mercado", 400_000)
    casa.expense("2026-11-05", 100_000, budget_item_id=mercado["id"])

    summary = casa.get("summary", period="2026-11")
    first, second = summary["halves"]

    assert (first["left"], first["free"]) == (900_000, 600_000)
    assert second["carried"] == 900_000
    assert second["left"] == summary["total"]["balance"] == 1_900_000
    assert second["free"] == summary["total"]["unassigned_remaining"] == 1_600_000
