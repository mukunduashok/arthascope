"""Owner login: PIN, passkeys and sign-out. Everything else in the API requires the session this sets up."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from app.api.deps import SESSION_COOKIE, SessionDep, require_login
from app.domain import auth, passkeys

PinField = Annotated[str, Field(pattern=r"^\d{6}$")]
COOKIE_MAX_AGE = 30 * 24 * 3600  # the server's idle timeout (auth.SESSION_IDLE) is the real limit

router = APIRouter(prefix="/api/auth", tags=["auth"])
protected = APIRouter(prefix="/api/auth", tags=["auth"], dependencies=[Depends(require_login)])


class AuthStatus(BaseModel):
    setup_required: bool
    signed_in: bool
    has_passkeys: bool  # lets the sign-in screen offer fingerprint / face unlock


class PinIn(BaseModel):
    pin: PinField


class ChangePinIn(BaseModel):
    current_pin: PinField
    new_pin: PinField


class PasskeyOut(BaseModel):
    id: int
    name: str
    created_at: datetime
    last_used_at: datetime | None


class PasskeyRegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    credential: dict[str, Any]


class PasskeyLoginIn(BaseModel):
    credential: dict[str, Any]


def _is_https(request: Request) -> bool:
    return (request.headers.get("x-forwarded-proto") or request.url.scheme) == "https"


def _origin(request: Request) -> str:
    scheme = "https" if _is_https(request) else "http"
    return f"{scheme}://{request.headers['host']}"


def _rp_id(request: Request) -> str:
    return request.url.hostname or ""


def _status(session: SessionDep, *, signed_in: bool) -> AuthStatus:
    return AuthStatus(
        setup_required=not auth.is_setup(session),
        signed_in=signed_in,
        has_passkeys=bool(passkeys.list_passkeys(session)),
    )


def _sign_in(request: Request, response: Response, session: SessionDep) -> None:
    token = auth.start_session(session)
    session.commit()
    # Lax, not Strict: the Gmail sign-in returns here from google.com and must still carry the login.
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=_is_https(request),
        path="/",
    )


@router.get("/status")
def get_status(request: Request, session: SessionDep) -> AuthStatus:
    return _status(session, signed_in=auth.is_signed_in(session, request.cookies.get(SESSION_COOKIE)))


@router.post("/setup")
def setup(body: PinIn, request: Request, response: Response, session: SessionDep) -> AuthStatus:
    """First run: choose the PIN. Refused once one exists (reset it from the host:
    `python -m app.cli reset-pin`)."""
    if auth.is_setup(session):
        raise HTTPException(status.HTTP_409_CONFLICT, "A PIN is already set")
    auth.set_pin(session, body.pin)
    _sign_in(request, response, session)
    return _status(session, signed_in=True)


@router.post("/login")
def login(body: PinIn, request: Request, response: Response, session: SessionDep) -> AuthStatus:
    if not auth.is_setup(session):
        raise HTTPException(status.HTTP_409_CONFLICT, "Set a PIN first")
    try:
        ok = auth.check_pin(session, body.pin)
    except auth.LockedError as locked:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, str(locked), headers={"Retry-After": str(locked.retry_after)}
        ) from None
    session.commit()  # also records a wrong try
    if not ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong PIN")
    _sign_in(request, response, session)
    return _status(session, signed_in=True)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response, session: SessionDep) -> None:
    auth.end_session(session, request.cookies.get(SESSION_COOKIE))
    session.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.post("/passkeys/login-options")
def passkey_login_options(request: Request, session: SessionDep) -> dict[str, Any]:
    if not passkeys.list_passkeys(session):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No passkeys registered")
    return passkeys.login_options(session, rp_id=_rp_id(request))


@router.post("/passkeys/login")
def passkey_login(
    body: PasskeyLoginIn, request: Request, response: Response, session: SessionDep
) -> AuthStatus:
    try:
        passkeys.verify_login(session, body.credential, rp_id=_rp_id(request), origin=_origin(request))
    except passkeys.PasskeyError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from None
    _sign_in(request, response, session)
    return _status(session, signed_in=True)


@protected.post("/pin")
def change_pin(body: ChangePinIn, request: Request, response: Response, session: SessionDep) -> AuthStatus:
    """Change the PIN. Signs every other browser out; this one stays signed in."""
    try:
        ok = auth.check_pin(session, body.current_pin)
    except auth.LockedError as locked:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, str(locked), headers={"Retry-After": str(locked.retry_after)}
        ) from None
    session.commit()
    if not ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong current PIN")
    auth.set_pin(session, body.new_pin)
    _sign_in(request, response, session)
    return _status(session, signed_in=True)


@protected.get("/passkeys")
def list_passkeys(session: SessionDep) -> list[PasskeyOut]:
    return [
        PasskeyOut(id=p.id, name=p.name, created_at=p.created_at, last_used_at=p.last_used_at)
        for p in passkeys.list_passkeys(session)
    ]


@protected.post("/passkeys/register-options")
def passkey_register_options(request: Request, session: SessionDep) -> dict[str, Any]:
    return passkeys.registration_options(session, rp_id=_rp_id(request))


@protected.post("/passkeys", status_code=status.HTTP_201_CREATED)
def register_passkey(body: PasskeyRegisterIn, request: Request, session: SessionDep) -> PasskeyOut:
    try:
        p = passkeys.register(
            session, body.credential, name=body.name.strip(), rp_id=_rp_id(request), origin=_origin(request)
        )
    except passkeys.PasskeyError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    session.commit()
    return PasskeyOut(id=p.id, name=p.name, created_at=p.created_at, last_used_at=p.last_used_at)


@protected.delete("/passkeys/{passkey_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_passkey(passkey_id: int, session: SessionDep) -> None:
    if not passkeys.remove_passkey(session, passkey_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown passkey")
    session.commit()
