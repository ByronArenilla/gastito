"""Dependencias de FastAPI: quién llama y a qué espacio puede acceder.

Toda ruta protegida depende de `current_user` (o de `current_session`): si la
petición no trae una sesión válida, FastAPI responde `401` antes de ejecutar
la ruta, así que la operación nunca llega a empezar (RF-10, RF-11).

Toda ruta que recibe un `space_id` depende de `member_space`: es la pieza que
sostiene el aislamiento entre espacios (principio 5, RF-29, RF-30, RF-32).
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import dates
from app.db import get_db
from app.models import Membership, Space, User
from app.models import Session as SessionRow
from app.schemas import PERIOD_FORMAT_MESSAGE
from app.security import SESSION_LIFETIME, SESSION_RENEW_AFTER, hash_token

# auto_error=False: sin cabecera devuelve None y el 401 lo decide esta capa,
# con el mismo mensaje para todos los casos. Además, declara el esquema en
# /docs, que muestra el botón "Authorize" para probar las rutas protegidas.
bearer = HTTPBearer(auto_error=False)

UNAUTHORIZED = HTTPException(
    status.HTTP_401_UNAUTHORIZED,
    "Sesión no válida o caducada. Inicia sesión de nuevo.",
    headers={"WWW-Authenticate": "Bearer"},
)


EMAIL_NOT_VERIFIED = (
    "Confirma tu correo para compartir un espacio. Pide el enlace en Mi cuenta."
)


def current_session(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Annotated[Session, Depends(get_db)],
) -> SessionRow:
    """Sesión vigente que respalda el token de la cabecera `Authorization`."""
    if credentials is None:
        raise UNAUTHORIZED
    session = db.scalar(
        select(SessionRow).where(
            SessionRow.token_hash == hash_token(credentials.credentials)
        )
    )
    # Una sesión caducada se rechaza sin borrarla: una petición sin sesión
    # válida no modifica nada (RF-11).
    now = datetime.now(UTC)
    if session is None or session.expires_at <= now:
        raise UNAUTHORIZED
    # Expiración deslizante (spec 011, RF-5): usarla la renueva a 90 días.
    # Solo si se renovó hace más de un día, para no escribir en cada petición.
    if session.expires_at - now < SESSION_LIFETIME - SESSION_RENEW_AFTER:
        session.expires_at = now + SESSION_LIFETIME
        db.commit()
    return session


def current_user(
    session: Annotated[SessionRow, Depends(current_session)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    """Usuario al que pertenece la sesión de la petición."""
    return db.get_one(User, session.user_id)


def verified_user(user: Annotated[User, Depends(current_user)]) -> User:
    """Quien llama, solo si confirmó su correo (spec 032, RF-8). Lo usan las
    rutas de compartir: invitar a un espacio y unirse a uno. Una cuenta nueva
    siempre pasa; una anterior a la spec, cuando confirme."""
    if not user.email_verified:
        raise HTTPException(status.HTTP_403_FORBIDDEN, EMAIL_NOT_VERIFIED)
    return user


SPACE_NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Espacio no encontrado.")


def member_space(
    space_id: int,
    user: Annotated[User, Depends(current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Space:
    """Espacio indicado en la ruta, solo si quien llama es miembro.

    Un espacio ajeno responde igual que uno inexistente, `404` y no `403`:
    así la respuesta no revela qué espacios existen (RF-30).
    """
    space = db.scalar(
        select(Space)
        .join(Membership, Membership.space_id == Space.id)
        .where(Space.id == space_id, Membership.user_id == user.id)
    )
    if space is None:
        raise SPACE_NOT_FOUND
    return space


INVALID_PERIOD = HTTPException(
    status.HTTP_422_UNPROCESSABLE_CONTENT, PERIOD_FORMAT_MESSAGE
)


def requested_period(
    space: Annotated[Space, Depends(member_space)], period: str | None = None
) -> str:
    """Periodo `?period=YYYY-MM` de la consulta, por defecto el actual en `TZ`
    con el día de pago del espacio.

    La comparten el listado de gastos (RF-10 y RF-11 de la 003) y el resumen
    (RF-15 de la 004), así que un periodo mal escrito recibe en las dos el
    mismo `422`.
    """
    if period is None:
        return space.cycle.current()
    try:
        dates.period_bounds(period)
    except ValueError:
        raise INVALID_PERIOD from None
    return period


# --- Reportes (spec 013) ---

NOT_CLOSED_PERIOD = HTTPException(
    status.HTTP_422_UNPROCESSABLE_CONTENT, "Elige un mes ya cerrado."
)
INVALID_WINDOW = HTTPException(
    status.HTTP_422_UNPROCESSABLE_CONTENT,
    "La ventana debe ser de 1, 3, 6 o 12 meses.",
)
WINDOWS = {"1": 1, "3": 3, "6": 6, "12": 12}


def requested_report_period(
    space: Annotated[Space, Depends(member_space)], period: str | None = None
) -> str:
    """Mes `?period=YYYY-MM` de los reportes, por defecto el anterior al
    actual en `TZ`. Solo un mes ya cerrado (RF-3): el actual está a medias y
    lo muestra "Este mes"."""
    current = space.cycle.current()
    if period is None:
        return dates.previous_period(current)
    try:
        dates.period_bounds(period)
    except ValueError:
        raise INVALID_PERIOD from None
    if period >= current:
        raise NOT_CLOSED_PERIOD
    return period


def requested_window(months: str | None = None) -> int:
    """Ventana `?months=` de "¿Estoy ahorrando?": 1, 3, 6 o 12, por defecto 1
    (RF-2, RF-5). Se recibe como texto para responder en español también a
    `?months=abc`; con `int`, FastAPI respondería con su mensaje en inglés."""
    if months is None:
        return 1
    if months not in WINDOWS:
        raise INVALID_WINDOW
    return WINDOWS[months]
