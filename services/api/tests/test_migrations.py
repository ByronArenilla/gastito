"""Migraciones con Alembic (spec 008, RF-31 a RF-37).

Cada test usa una base SQLite en un archivo propio: las migraciones abren y
cierran conexiones, y una base en memoria se perdería entre una y otra.
"""

from collections.abc import Iterator

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.db import (
    MigrationError,
    alembic_config,
    build_engine,
    check_sqlite_foreign_keys,
    run_migrations,
    set_sqlite_foreign_keys,
)
from app.models import Base
from tests import old_schemas

HEAD = "0011"


@pytest.fixture
def file_engine(tmp_path) -> Iterator[Engine]:
    engine = build_engine(f"sqlite:///{tmp_path / 'gastito.db'}")
    yield engine
    engine.dispose()


def execute(engine: Engine, statements: list[str]) -> None:
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))


def schema_diff(engine: Engine) -> list:
    """Diferencias entre la base y los modelos; vacía si coinciden (RF-36)."""
    with engine.connect() as connection:
        return compare_metadata(MigrationContext.configure(connection), Base.metadata)


def version(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def tables(engine: Engine) -> set[str]:
    return set(inspect(engine).get_table_names())


def snapshot(engine: Engine, columns: dict[str, list[str]]) -> dict[str, list]:
    """Filas de cada tabla, solo con las columnas indicadas y en orden de `id`.

    Se leen las columnas que tenía la tabla antes de migrar: una columna nueva
    no cuenta como dato cambiado.
    """
    with engine.connect() as connection:
        return {
            table: connection.execute(
                text(f"SELECT {', '.join(names)} FROM {table} ORDER BY id")
            ).all()
            for table, names in columns.items()
        }


def kept(
    engine: Engine, columns: dict[str, list[str]], before: dict[str, list]
) -> dict[str, list]:
    """Las filas que había antes de migrar, tal como están ahora.

    Ninguna migración cambia ni borra filas (RF-35 de la 008); la 0006 sí
    añade una categoría "Ahorro" por espacio (RF-30 de la 013), así que las
    filas nuevas no cuentan aquí: las prueba su propio test.
    """
    after = snapshot(engine, columns)
    result = {}
    for table, old_rows in before.items():
        position = columns[table].index("id")
        ids = {row[position] for row in old_rows}
        result[table] = [row for row in after[table] if row[position] in ids]
    return result


def preserved_columns(engine: Engine) -> dict[str, list[str]]:
    inspector = inspect(engine)
    return {
        table: [column["name"] for column in inspector.get_columns(table)]
        for table in old_schemas.PRESERVED_TABLES
    }


# --- Base vacía (RF-31, RF-36) ---


def test_an_empty_database_ends_with_the_schema_of_the_models(
    file_engine: Engine,
) -> None:
    run_migrations(file_engine)

    assert version(file_engine) == HEAD
    assert schema_diff(file_engine) == []
    assert not tables(file_engine) & old_schemas.TELEGRAM_TABLES


def test_migrating_twice_changes_nothing(file_engine: Engine) -> None:
    # Las filas de `BASE_ROWS` son de antes de la 0010 (sin el mes guardado
    # de cada gasto): se ponen en la 0009 y la 0010 las completa.
    migrate_to(file_engine, "0009")
    execute(file_engine, old_schemas.BASE_ROWS)
    run_migrations(file_engine)
    columns = preserved_columns(file_engine)
    before = snapshot(file_engine, columns)

    run_migrations(file_engine)

    assert version(file_engine) == HEAD
    assert kept(file_engine, columns, before) == before
    assert schema_diff(file_engine) == []


# --- Bases creadas con `create_all`, sin Alembic (RF-32, RF-34, RF-35) ---


def test_a_database_from_the_007_is_adopted_without_losing_data(
    file_engine: Engine,
) -> None:
    # Una base en uso que viene de la 005: datos, presupuestos y las tablas
    # del bot con filas, sin `alembic_version`.
    execute(
        file_engine,
        old_schemas.SCHEMA_007
        + old_schemas.BASE_ROWS
        + old_schemas.BUDGET_ROWS
        + old_schemas.TELEGRAM_ROWS,
    )
    columns = preserved_columns(file_engine)
    before = snapshot(file_engine, columns)
    assert version(file_engine) is None

    run_migrations(file_engine)

    assert version(file_engine) == HEAD
    assert kept(file_engine, columns, before) == before
    assert not tables(file_engine) & old_schemas.TELEGRAM_TABLES
    assert schema_diff(file_engine) == []


def test_existing_categories_stay_active_and_expenses_unplanned(
    file_engine: Engine,
) -> None:
    # La 0002 solo añade (plan 008, expandir): toda categoría que ya existía
    # queda activa y todo gasto queda sin rubro (RF-33, RF-39).
    execute(file_engine, old_schemas.SCHEMA_007 + old_schemas.BASE_ROWS)

    run_migrations(file_engine)

    with file_engine.connect() as connection:
        # Solo la que ya existía: la 0006 añade "Ahorro" (spec 013).
        deleted = connection.execute(
            text("SELECT deleted_at FROM categories WHERE id = 1")
        ).all()
        items = connection.execute(text("SELECT budget_item_id FROM expenses")).all()
    assert deleted == [(None,)]
    assert items == [(None,)]


def test_a_database_from_the_003_gets_the_tables_it_lacks(
    file_engine: Engine,
) -> None:
    execute(file_engine, old_schemas.SCHEMA_003 + old_schemas.BASE_ROWS)
    columns = preserved_columns(file_engine)
    before = snapshot(file_engine, columns)

    run_migrations(file_engine)

    assert version(file_engine) == HEAD
    assert kept(file_engine, columns, before) == before
    assert schema_diff(file_engine) == []


# --- Fallos (RF-37) ---


def test_a_failing_migration_names_it_and_stops(
    file_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_upgrade(_config: object, revision: str) -> None:
        raise RuntimeError("tabla rota")

    monkeypatch.setattr(command, "upgrade", broken_upgrade)

    with pytest.raises(MigrationError, match="0001") as error:
        run_migrations(file_engine)

    assert "tabla rota" in str(error.value)
    assert version(file_engine) is None


def test_the_api_does_not_start_if_a_migration_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi.testclient import TestClient

    import app.main

    def failing(_engine: Engine) -> None:
        raise MigrationError("Falló la migración 0001: tabla rota")

    monkeypatch.setattr(app.main, "run_migrations", failing)

    # `with` ejecuta el `lifespan`, que es donde la API migra al arrancar.
    with pytest.raises(MigrationError), TestClient(app.main.app):
        pass


def test_the_copied_expenses_table_keeps_its_constraints(file_engine: Engine) -> None:
    # En SQLite, la 0002 copia `expenses` para añadir la clave foránea (modo
    # batch). `compare_metadata` no compara las CHECK, así que se prueban:
    # la copia debe seguir rechazando montos y tipos inválidos, y borrar el
    # espacio debe seguir borrando sus gastos.
    execute(file_engine, old_schemas.SCHEMA_007 + old_schemas.BASE_ROWS)
    run_migrations(file_engine)
    insert = (
        "INSERT INTO expenses (space_id, category_id, created_by, amount,"
        " payment_type, spent_on, created_at)"
        " VALUES (1, 1, 1, {amount}, '{payment_type}', '2026-09-16',"
        " '2026-09-16 10:00:00')"
    )

    for amount, payment_type in ((0, "debit"), (20000, "cash")):
        with pytest.raises(IntegrityError):
            execute(
                file_engine, [insert.format(amount=amount, payment_type=payment_type)]
            )
    with pytest.raises(IntegrityError):
        execute(file_engine, ["UPDATE expenses SET budget_item_id = 999 WHERE id = 1"])
    execute(file_engine, ["DELETE FROM spaces WHERE id = 1"])

    with file_engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM expenses")) == 0


# --- Presupuestos de la 004 convertidos en rubros (RF-33, RF-35) ---


def rows(engine: Engine, query: str) -> list:
    with engine.connect() as connection:
        return connection.execute(text(query)).all()


def test_each_budget_with_an_amount_becomes_an_item_of_its_month(
    file_engine: Engine,
) -> None:
    # Criterio 8: 400.000 para Comida desde 2026-09, y quitado desde 2026-12.
    execute(
        file_engine,
        old_schemas.SCHEMA_007 + old_schemas.BASE_ROWS + old_schemas.BUDGET_ROWS,
    )
    columns = preserved_columns(file_engine)
    before = snapshot(file_engine, columns)

    run_migrations(file_engine)

    items = rows(
        file_engine,
        "SELECT space_id, period_start, name, name_key, category_id, amount,"
        " created_at FROM budget_items",
    )
    assert items == [
        (1, "2026-09-01", "Comida", "comida", 1, 400000, "2026-09-01 10:00:00")
    ]
    # La fila que quitaba el presupuesto no crea nada.
    assert rows(file_engine, "SELECT budget_item_id FROM expenses") == [(None,)]
    assert "budgets" not in tables(file_engine)
    assert kept(file_engine, columns, before) == before
    assert schema_diff(file_engine) == []


def test_budgets_of_several_spaces_and_categories_are_all_converted(
    file_engine: Engine,
) -> None:
    execute(
        file_engine,
        old_schemas.SCHEMA_007
        + old_schemas.BASE_ROWS
        + [
            "INSERT INTO spaces (id, name, created_at)"
            " VALUES (2, 'Casa', '2026-09-01 10:00:00')",
            "INSERT INTO categories (id, space_id, name, name_key, created_at)"
            " VALUES (2, 1, 'Acción', 'accion', '2026-09-01 10:00:00')",
            "INSERT INTO categories (id, space_id, name, name_key, created_at)"
            " VALUES (3, 2, 'Comida', 'comida', '2026-09-01 10:00:00')",
            "INSERT INTO budgets (space_id, category_id, starts_on, amount,"
            " updated_at) VALUES (1, 1, '2026-10-01', 500000, '2026-10-01 10:00:00')",
            "INSERT INTO budgets (space_id, category_id, starts_on, amount,"
            " updated_at) VALUES (1, 2, '2026-10-01', 90000, '2026-10-01 10:00:00')",
            "INSERT INTO budgets (space_id, category_id, starts_on, amount,"
            " updated_at) VALUES (2, 3, '2026-10-01', 700000, '2026-10-01 10:00:00')",
        ],
    )

    run_migrations(file_engine)

    assert rows(
        file_engine,
        "SELECT space_id, period_start, name, category_id, amount FROM budget_items"
        " ORDER BY space_id, category_id",
    ) == [
        (1, "2026-10-01", "Comida", 1, 500000),
        (1, "2026-10-01", "Acción", 2, 90000),
        (2, "2026-10-01", "Comida", 3, 700000),
    ]


def test_a_database_without_budgets_converts_nothing(file_engine: Engine) -> None:
    # Una base de la 003: la 0001 crea `budgets` vacía y la 0003 la quita.
    execute(file_engine, old_schemas.SCHEMA_003 + old_schemas.BASE_ROWS)

    run_migrations(file_engine)

    assert rows(file_engine, "SELECT COUNT(*) FROM budget_items") == [(0,)]
    assert "budgets" not in tables(file_engine)


# --- Tarjetas y cuotas (spec 009, RF-45) ---


def test_existing_expenses_stay_without_card(file_engine: Engine) -> None:
    # Criterio 11 de la 009: los gastos a crédito y a débito que ya existían
    # quedan iguales y sin tarjeta (decisión 8).
    execute(
        file_engine,
        old_schemas.SCHEMA_007
        + old_schemas.BASE_ROWS
        + [
            "INSERT INTO expenses (id, space_id, category_id, created_by, amount,"
            " payment_type, spent_on, description, created_at)"
            " VALUES (2, 1, 1, 1, 90000, 'credit', '2026-10-02', NULL,"
            " '2026-10-02 18:00:00')"
        ],
    )
    columns = preserved_columns(file_engine)
    before = snapshot(file_engine, columns)

    run_migrations(file_engine)

    assert kept(file_engine, columns, before) == before
    assert rows(
        file_engine,
        "SELECT id, payment_type, card_id, installments, first_due_start"
        " FROM expenses ORDER BY id",
    ) == [(1, "debit", None, None, None), (2, "credit", None, None, None)]
    assert {"cards", "card_statements", "prepayments"} <= tables(file_engine)
    assert schema_diff(file_engine) == []


def test_the_expenses_table_checks_the_shape_of_a_card_purchase(
    file_engine: Engine,
) -> None:
    # `compare_metadata` no compara las CHECK: se prueba que la copia de
    # `expenses` que hace la 0004 en SQLite rechaza una compra mal formada.
    execute(file_engine, old_schemas.SCHEMA_007 + old_schemas.BASE_ROWS)
    run_migrations(file_engine)
    execute(
        file_engine,
        [
            "INSERT INTO cards (id, space_id, name, name_key, cutoff_day, due_day,"
            " created_at) VALUES (1, 1, 'Visa', 'visa', 25, 10, '2026-11-01 10:00:00')"
        ],
    )
    insert = (
        "INSERT INTO expenses (space_id, category_id, created_by, amount,"
        " payment_type, spent_on, period_start, created_at, card_id,"
        " installments, first_due_start, is_debt) VALUES (1, 1, 1, 20000,"
        " '{payment_type}', '2026-11-12', '2026-11-01', '2026-11-12 10:00:00', 1,"
        " {installments}, '2026-12-01', true)"
    )

    for payment_type, installments in (("debit", 1), ("credit", 49)):
        with pytest.raises(IntegrityError):
            execute(
                file_engine,
                [insert.format(payment_type=payment_type, installments=installments)],
            )
    execute(file_engine, [insert.format(payment_type="credit", installments=6)])
    assert rows(file_engine, "SELECT COUNT(*) FROM expenses") == [(2,)]


# --- Gasto del mes o deuda (spec 010, RF-12) ---


def migrate_to(engine: Engine, revision: str) -> None:
    """Lleva la base hasta `revision`, no hasta `head`: así se pueden poner
    filas con el esquema de una spec anterior antes de la migración nueva."""
    config = alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, revision)


def test_existing_card_purchases_become_debts(file_engine: Engine) -> None:
    # Criterio 7 de la 010: como las trataba la 009, todas quedan como deuda.
    execute(file_engine, old_schemas.SCHEMA_007 + old_schemas.BASE_ROWS)
    migrate_to(file_engine, "0004")
    purchase = (
        "INSERT INTO expenses (id, space_id, category_id, created_by, amount,"
        " payment_type, spent_on, created_at, card_id, installments,"
        " first_due_start) VALUES ({id}, 1, 1, 1, {amount}, 'credit',"
        " '2026-11-12', '2026-11-12 10:00:00', 1, {installments}, '2026-12-01')"
    )
    execute(
        file_engine,
        [
            "INSERT INTO cards (id, space_id, name, name_key, cutoff_day, due_day,"
            " created_at) VALUES (1, 1, 'Visa', 'visa', 25, 10,"
            " '2026-11-01 10:00:00')",
            purchase.format(id=2, amount=200000, installments=1),
            purchase.format(id=3, amount=1200000, installments=6),
        ],
    )
    columns = preserved_columns(file_engine)
    before = snapshot(file_engine, columns)

    run_migrations(file_engine)

    assert version(file_engine) == HEAD
    assert kept(file_engine, columns, before) == before
    assert rows(file_engine, "SELECT id, is_debt FROM expenses ORDER BY id") == [
        (1, None),
        (2, 1),
        (3, 1),
    ]
    assert schema_diff(file_engine) == []


def test_copying_expenses_keeps_the_prepayments_pointing_to_them(
    file_engine: Engine,
) -> None:
    # En SQLite, la 0005 copia `expenses` para cambiar su CHECK. Desde la
    # 0004, `prepayments` apunta a `expenses`: con abonos guardados, borrar la
    # tabla vieja no puede romper esa clave foránea ni perder los abonos.
    execute(file_engine, old_schemas.SCHEMA_007 + old_schemas.BASE_ROWS)
    migrate_to(file_engine, "0004")
    execute(
        file_engine,
        [
            "INSERT INTO cards (id, space_id, name, name_key, cutoff_day, due_day,"
            " created_at) VALUES (1, 1, 'Visa', 'visa', 25, 10,"
            " '2026-11-01 10:00:00')",
            "INSERT INTO expenses (id, space_id, category_id, created_by, amount,"
            " payment_type, spent_on, created_at, card_id, installments,"
            " first_due_start) VALUES (2, 1, 1, 1, 1200000, 'credit', '2026-11-12',"
            " '2026-11-12 10:00:00', 1, 6, '2026-12-01')",
            "INSERT INTO prepayments (id, space_id, expense_id, period_start, amount,"
            " reduces, created_by, created_at) VALUES (1, 1, 2, '2026-12-01',"
            " 400000, 'term', 1, '2026-12-01 10:00:00')",
        ],
    )

    run_migrations(file_engine)

    assert version(file_engine) == HEAD
    assert rows(file_engine, "SELECT id, expense_id, amount FROM prepayments") == [
        (1, 2, 400000)
    ]
    # La clave foránea sigue activa después de migrar.
    with pytest.raises(IntegrityError):
        execute(file_engine, ["DELETE FROM expenses WHERE id = 2"])


def test_a_migration_that_breaks_a_foreign_key_fails(file_engine: Engine) -> None:
    # Con las claves desactivadas durante la migración, SQLite no frena una
    # fila huérfana: la comprobación del final sí.
    execute(file_engine, old_schemas.SCHEMA_007 + old_schemas.BASE_ROWS)
    with file_engine.connect() as connection:
        set_sqlite_foreign_keys(connection, enabled=False)
        connection.exec_driver_sql("DELETE FROM users WHERE id = 1")
        connection.commit()

        with pytest.raises(RuntimeError, match="claves foráneas rotas"):
            check_sqlite_foreign_keys(connection)

        set_sqlite_foreign_keys(connection, enabled=True)


# --- Categoría Ahorro (spec 013, RF-30) ---


SPACE_ROWS = [
    "INSERT INTO spaces (id, name, created_at)"
    " VALUES (2, 'Casa', '2026-09-01 10:00:00')",
    "INSERT INTO spaces (id, name, created_at)"
    " VALUES (3, 'Viaje', '2026-09-01 10:00:00')",
    # Casa ya tiene "ahorro" activa, escrita de otra forma.
    "INSERT INTO categories (id, space_id, name, name_key, created_at)"
    " VALUES (2, 2, 'AHORRO', 'ahorro', '2026-09-02 10:00:00')",
    # Viaje la tiene archivada: quien la archivó decidió no usarla.
    "INSERT INTO categories (id, space_id, name, name_key, created_at,"
    " deleted_at) VALUES (3, 3, 'Ahorro', 'ahorro', '2026-09-02 10:00:00',"
    " '2026-09-03 10:00:00')",
]


def savings_categories(engine: Engine) -> list:
    return rows(
        engine,
        "SELECT space_id, name, deleted_at IS NULL FROM categories"
        " WHERE name_key = 'ahorro' ORDER BY space_id",
    )


def test_the_0006_adds_ahorro_only_to_spaces_without_it(file_engine: Engine) -> None:
    execute(file_engine, old_schemas.SCHEMA_007 + old_schemas.BASE_ROWS)
    migrate_to(file_engine, "0005")
    execute(file_engine, SPACE_ROWS)
    columns = preserved_columns(file_engine)
    before = snapshot(file_engine, columns)

    run_migrations(file_engine)

    # Personal no la tenía: la recibe, activa. Casa y Viaje quedan como
    # estaban, sin otra.
    assert savings_categories(file_engine) == [
        (1, "Ahorro", 1),
        (2, "AHORRO", 1),
        (3, "Ahorro", 0),
    ]
    assert kept(file_engine, columns, before) == before
    assert schema_diff(file_engine) == []


def test_migrating_twice_adds_ahorro_once(file_engine: Engine) -> None:
    execute(file_engine, old_schemas.SCHEMA_007 + old_schemas.BASE_ROWS)

    run_migrations(file_engine)
    run_migrations(file_engine)

    assert savings_categories(file_engine) == [(1, "Ahorro", 1)]


# --- Spec 031: nombre de usuario ---


def test_adding_the_user_name_keeps_every_account(file_engine: Engine) -> None:
    # RF-7: la 0008 solo añade `users.name`. Las cuentas que existen quedan
    # sin nombre y con todo lo demás igual.
    execute(file_engine, old_schemas.SCHEMA_007 + old_schemas.BASE_ROWS)
    migrate_to(file_engine, "0007")
    query = "SELECT id, email, password_hash FROM users ORDER BY id"
    before = rows(file_engine, query)
    assert before

    run_migrations(file_engine)

    assert version(file_engine) == HEAD
    assert rows(file_engine, query) == before
    assert rows(file_engine, "SELECT DISTINCT name FROM users") == [(None,)]
    assert schema_diff(file_engine) == []


# --- Spec 032: verificación de correo ---


def test_the_email_verification_tables_keep_every_account(file_engine: Engine) -> None:
    # La 0009 solo añade: las cuentas que existen quedan sin confirmar
    # (decisión 2) y con todo lo demás igual.
    execute(file_engine, old_schemas.SCHEMA_007 + old_schemas.BASE_ROWS)
    migrate_to(file_engine, "0008")
    query = "SELECT id, email, password_hash, name FROM users ORDER BY id"
    before = rows(file_engine, query)
    assert before

    run_migrations(file_engine)

    assert version(file_engine) == HEAD
    assert rows(file_engine, query) == before
    assert rows(file_engine, "SELECT DISTINCT email_verified_at FROM users") == [
        (None,)
    ]
    assert {"pending_registrations", "email_tokens"} <= tables(file_engine)
    assert schema_diff(file_engine) == []


# --- Mes por día de pago y quincenas (0010) ---


def test_the_0010_keeps_every_expense_in_the_month_it_counted(
    file_engine: Engine,
) -> None:
    migrate_to(file_engine, "0009")
    execute(file_engine, old_schemas.BASE_ROWS)
    before = rows(file_engine, "SELECT id, spent_on FROM expenses ORDER BY id")

    run_migrations(file_engine)

    after = rows(
        file_engine, "SELECT id, spent_on, period_start FROM expenses ORDER BY id"
    )
    assert [(id_, spent_on) for id_, spent_on, _ in after] == before
    assert all(period == spent_on[:8] + "01" for _, spent_on, period in after)
    assert rows(
        file_engine, "SELECT DISTINCT cycle_day, second_half_day FROM spaces"
    ) == [(1, None)]
    assert schema_diff(file_engine) == []


# --- Persona de los rubros y los ingresos (0011) ---


def test_the_0011_leaves_every_item_and_income_shared(file_engine: Engine) -> None:
    # Filas puestas ya en la 0010: `migrate_to` no apaga las claves foráneas
    # como `run_migrations`, y copiar `spaces` en la 0010 borraría en cascada
    # lo que se pusiera antes.
    migrate_to(file_engine, "0010")
    execute(
        file_engine,
        old_schemas.BASE_ROWS[:3]
        + [
            "INSERT INTO categories (id, space_id, name, name_key, created_at)"
            " VALUES (1, 1, 'Comida', 'comida', '2026-11-01 00:00:00')",
            "INSERT INTO incomes (id, space_id, period_start, name, name_key,"
            " amount, created_at, half)"
            " VALUES (1, 1, '2026-11-01', 'Salario', 'salario', 3200000,"
            " '2026-11-01 00:00:00', 1)",
            "INSERT INTO budget_items (id, space_id, period_start, name, name_key,"
            " category_id, amount, created_at, half)"
            " VALUES (1, 1, '2026-11-01', 'Mercado', 'mercado', 1, 800000,"
            " '2026-11-01 00:00:00', 1)",
        ],
    )
    before = {
        table: rows(file_engine, f"SELECT id, name, amount FROM {table} ORDER BY id")
        for table in ("budget_items", "incomes")
    }
    assert all(before.values()), "Hacen falta filas en las dos tablas."

    run_migrations(file_engine)

    for table in ("budget_items", "incomes"):
        query = f"SELECT id, name, amount, assignee_id FROM {table} ORDER BY id"
        after = rows(file_engine, query)
        assert [row[:3] for row in after] == before[table]
        assert all(row[3] is None for row in after)
    assert version(file_engine) == HEAD
    assert schema_diff(file_engine) == []
