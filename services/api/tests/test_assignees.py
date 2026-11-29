"""Persona de los rubros y los ingresos, y las personas del espacio (spec 035).

Decisiones del 2026-11-28: un rubro o un ingreso puede asignarse a un miembro
del espacio o quedar compartido (`null`); quien sale del espacio conserva lo
que ya tenía, pero no se le asigna nada nuevo, y al copiar el plan su fila
queda compartida.
"""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

Login = Callable[..., dict[str, str]]
SharedSpace = tuple[int, dict[str, str], dict[str, str]]


def user_id(client: TestClient, headers: dict[str, str]) -> int:
    return client.get("/me", headers=headers).json()["id"]


def category(client: TestClient, headers: dict[str, str], space_id: int) -> int:
    listed = client.get(f"/spaces/{space_id}/categories", headers=headers).json()
    return next(row["id"] for row in listed if row["name"] == "Comida")


def item_body(client, headers, space_id: int, **fields: object) -> dict:
    return {
        "period": "2026-11",
        "name": "Mercado",
        "amount": 800000,
        "category_id": category(client, headers, space_id),
        **fields,
    }


def income_body(**fields: object) -> dict:
    return {"period": "2026-11", "name": "Salario", "amount": 3200000, **fields}


@pytest.fixture(params=["budget-items", "incomes"])
def kind(request: pytest.FixtureRequest) -> str:
    """Las mismas reglas para los rubros y para los ingresos."""
    return request.param


def create(client, headers, space_id: int, kind: str, **fields: object):
    body = (
        item_body(client, headers, space_id, **fields)
        if kind == "budget-items"
        else income_body(**fields)
    )
    return client.post(f"/spaces/{space_id}/{kind}", json=body, headers=headers)


def test_without_assignee_it_is_shared(
    client: TestClient, shared_space: SharedSpace, kind: str
) -> None:
    space_id, ana, _ = shared_space

    response = create(client, ana, space_id, kind)

    assert response.status_code == 201
    assert response.json()["assignee_id"] is None


def test_it_can_be_assigned_to_any_member(
    client: TestClient, shared_space: SharedSpace, kind: str
) -> None:
    space_id, ana, bea = shared_space
    bea_id = user_id(client, bea)

    response = create(client, ana, space_id, kind, assignee_id=bea_id)

    assert response.status_code == 201
    assert response.json()["assignee_id"] == bea_id


def test_someone_outside_the_space_is_rejected(
    client: TestClient, shared_space: SharedSpace, login: Login, kind: str
) -> None:
    space_id, ana, _ = shared_space
    outsider = user_id(client, login("cata@example.com"))

    for assignee in (outsider, 999):
        response = create(client, ana, space_id, kind, assignee_id=assignee)
        assert response.status_code == 422
        assert response.json()["detail"] == (
            "La persona elegida no es miembro de este espacio."
        )


def test_editing_changes_the_assignee_or_shares_it_again(
    client: TestClient, shared_space: SharedSpace, kind: str
) -> None:
    space_id, ana, bea = shared_space
    row = create(client, ana, space_id, kind).json()
    url = f"/spaces/{space_id}/{kind}/{row['id']}"

    bea_id = user_id(client, bea)
    assigned = client.patch(url, json={"assignee_id": bea_id}, headers=ana)
    shared = client.patch(url, json={"assignee_id": None}, headers=ana)

    assert assigned.json()["assignee_id"] == bea_id
    assert shared.status_code == 200
    assert shared.json()["assignee_id"] is None


def test_editing_something_else_keeps_the_assignee(
    client: TestClient, shared_space: SharedSpace, kind: str
) -> None:
    space_id, ana, bea = shared_space
    row = create(client, ana, space_id, kind, assignee_id=user_id(client, bea)).json()

    edited = client.patch(
        f"/spaces/{space_id}/{kind}/{row['id']}", json={"amount": 900000}, headers=ana
    )

    assert edited.json()["assignee_id"] == user_id(client, bea)


def test_whoever_left_keeps_their_rows_but_gets_no_new_ones(
    client: TestClient, shared_space: SharedSpace, kind: str
) -> None:
    space_id, ana, bea = shared_space
    bea_id = user_id(client, bea)
    row = create(client, ana, space_id, kind, assignee_id=bea_id).json()
    url = f"/spaces/{space_id}/{kind}/{row['id']}"
    client.delete(f"/spaces/{space_id}/members/me", headers=bea).raise_for_status()

    # Su fila sigue siendo suya y se edita sin perderla, aun reenviándola.
    edited = client.patch(url, json={"amount": 1, "assignee_id": bea_id}, headers=ana)
    # Pero no se le asigna una fila nueva ni otra que no era suya.
    other = create(client, ana, space_id, kind, name="Otro").json()
    new = create(client, ana, space_id, kind, name="Nuevo", assignee_id=bea_id)
    moved = client.patch(
        f"/spaces/{space_id}/{kind}/{other['id']}",
        json={"assignee_id": bea_id},
        headers=ana,
    )

    assert edited.status_code == 200
    assert edited.json()["assignee_id"] == bea_id
    assert new.status_code == 422
    assert moved.status_code == 422


def test_the_summary_says_whose_each_row_is(
    client: TestClient, shared_space: SharedSpace
) -> None:
    space_id, ana, bea = shared_space
    bea_id = user_id(client, bea)
    create(client, ana, space_id, "budget-items", assignee_id=bea_id)
    create(client, ana, space_id, "budget-items", name="Arriendo")
    create(client, ana, space_id, "incomes", assignee_id=bea_id)

    summary = client.get(
        f"/spaces/{space_id}/summary", params={"period": "2026-11"}, headers=ana
    ).json()

    items = {row["name"]: row["assignee_id"] for row in summary["budget_items"]}
    assert items == {"Mercado": bea_id, "Arriendo": None}
    assert [row["assignee_id"] for row in summary["incomes"]] == [bea_id]


def test_copying_the_plan_keeps_the_assignee_of_current_members(
    client: TestClient, shared_space: SharedSpace, login: Login
) -> None:
    space_id, ana, bea = shared_space
    ana_id, bea_id = user_id(client, ana), user_id(client, bea)
    create(client, ana, space_id, "budget-items", assignee_id=ana_id)
    create(client, ana, space_id, "budget-items", name="Gimnasio", assignee_id=bea_id)
    create(client, ana, space_id, "incomes", assignee_id=bea_id)
    client.delete(f"/spaces/{space_id}/members/me", headers=bea).raise_for_status()

    copied = client.post(
        f"/spaces/{space_id}/plan/copy", json={"period": "2026-12"}, headers=ana
    )

    summary = copied.json()["summary"]
    items = {row["name"]: row["assignee_id"] for row in summary["budget_items"]}
    # Bea salió: su rubro y su ingreso pasan a diciembre como compartidos.
    assert items == {"Mercado": ana_id, "Gimnasio": None}
    assert [row["assignee_id"] for row in summary["incomes"]] == [None]


# --- Personas del espacio ---


def test_the_members_are_listed_in_order_of_arrival(
    client: TestClient, shared_space: SharedSpace
) -> None:
    space_id, ana, bea = shared_space

    response = client.get(f"/spaces/{space_id}/members", headers=bea)

    assert response.status_code == 200
    assert response.json() == [
        {"id": user_id(client, ana), "name": "Ana", "current": True},
        {"id": user_id(client, bea), "name": "Bea", "current": True},
    ]


def test_whoever_left_is_listed_only_while_named_in_the_space(
    client: TestClient, shared_space: SharedSpace, login: Login
) -> None:
    space_id, ana, bea = shared_space
    cata = login("cata@example.com")
    url = client.post(f"/spaces/{space_id}/invitations", headers=ana).json()["url"]
    client.post(
        f"/invitations/{url.rsplit('/', 1)[1]}/redeem", headers=cata
    ).raise_for_status()
    bea_id = user_id(client, bea)
    create(client, ana, space_id, "incomes", assignee_id=bea_id)
    for headers in (bea, cata):
        client.delete(f"/spaces/{space_id}/members/me", headers=headers)

    listed = client.get(f"/spaces/{space_id}/members", headers=ana).json()

    # Bea sigue nombrada en un ingreso; Cata no dejó nada y no sale.
    assert listed == [
        {"id": user_id(client, ana), "name": "Ana", "current": True},
        {"id": bea_id, "name": "Bea", "current": False},
    ]


def test_the_members_of_a_foreign_space_are_not_found(
    client: TestClient, shared_space: SharedSpace, login: Login
) -> None:
    space_id, _, _ = shared_space

    response = client.get(f"/spaces/{space_id}/members", headers=login("cata@x.com"))

    assert response.status_code == 404
