from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

DEMO_DIR = Path(__file__).parent
VERSIONS = {"v1": "v1_login.html", "v2": "v2_login.html"}

router = APIRouter(prefix="/demo", tags=["demo"])


class LoginRequest(BaseModel):
    email: str
    password: str


def _version(version: str) -> str:
    if version not in VERSIONS:
        raise HTTPException(status_code=404, detail="Unknown demo version")
    return version


@router.get("/static/{name}")
def static(name: str) -> FileResponse:
    if name not in {"style.css", "login.js"}:
        raise HTTPException(status_code=404)
    return FileResponse(DEMO_DIR / name)


@router.post("/api/login")
def login(body: LoginRequest) -> dict:
    if not body.email or not body.password:
        raise HTTPException(status_code=400, detail="Missing credentials")
    return {"ok": True, "email": body.email}


@router.get("/{version}/login")
def login_page(version: str) -> FileResponse:
    return FileResponse(DEMO_DIR / VERSIONS[_version(version)])


@router.get("/{version}/welcome")
def welcome_page(version: str) -> FileResponse:
    _version(version)
    return FileResponse(DEMO_DIR / "welcome.html")
