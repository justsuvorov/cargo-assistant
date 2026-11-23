from datetime import date
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from app.auth.identity import Identity
from app.jobs.errors import MissingProfileError, SchemaVersionError
from app.jobs.models import Job, Policy
from app.jobs.queue import Snapshot
from app.web.security import identity, policy_of, services

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
_UNDEFINED = date.min.isoformat()


async def context(
    request: Request, who: Identity, policy_id: int, notice: str
) -> dict[str, object]:
    policy = await policy_of(request, who, policy_id)
    shown: dict[str, object] = {
        "page": "policies",
        "policy": policy,
        "notice": notice,
        "job": None,
        "version": None,
        "undefined": _UNDEFINED,
    }
    if policy.job_id is not None:
        async with services(request).database.session() as session:
            job = await session.get(Job, policy.job_id)
        shown["job"] = Snapshot.of(job) if job is not None else None
    try:
        version = await services(request).folio.latest(policy_id)
    except MissingProfileError:
        return shown
    except SchemaVersionError as error:
        return {**shown, "notice": f"Профиль нельзя прочитать: {error}"}
    return {**shown, "version": version}


async def body(
    request: Request, who: Identity, policy_id: int, notice: str = "", status: int = 200
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "policy.html",
        await context(request, who, policy_id, notice),
        status_code=status,
    )


@router.get("/policies", response_class=HTMLResponse)
async def policies(request: Request, who: Annotated[Identity, Depends(identity)]) -> HTMLResponse:
    async with services(request).database.session() as session:
        found = (
            await session.scalars(
                select(Policy).where(Policy.owner == who.id()).order_by(Policy.id.desc())
            )
        ).all()
    return templates.TemplateResponse(
        request,
        "policies.html",
        {
            "page": "policies",
            "policies": found,
        },
    )


@router.get("/policies/{policy_id}", response_class=HTMLResponse)
async def policy(
    policy_id: int, request: Request, who: Annotated[Identity, Depends(identity)]
) -> HTMLResponse:
    return await body(request, who, policy_id)


@router.get("/policies/{policy_id}/body", response_class=HTMLResponse)
async def fragment(
    policy_id: int, request: Request, who: Annotated[Identity, Depends(identity)]
) -> HTMLResponse:
    return templates.TemplateResponse(
        request, "policy_body.html", await context(request, who, policy_id, "")
    )


@router.post("/policies/{policy_id}/rebuild")
async def rebuild(
    policy_id: int, request: Request, who: Annotated[Identity, Depends(identity)]
) -> RedirectResponse:
    await policy_of(request, who, policy_id)
    await services(request).packages.rebuild(policy_id)
    return RedirectResponse(f"/policies/{policy_id}", status_code=303)
