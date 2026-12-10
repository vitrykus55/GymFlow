from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.routing import APIRoute
from pydantic import BeforeValidator, StringConstraints
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.public_codes import PROGRAM_CODE_PATTERN, normalize_public_code
from app.db.session import get_db
from app.models.user import User
from app.schemas.programs import (
    PreviewRequest,
    ProgramCreate,
    ProgramEdit,
    ProgramErrorResponse,
    ProgramPage,
    ProgramPreview,
    ProgramResponse,
    VersionCommand,
)
from app.services import programs


class ProgramRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def program_handler(request: Request) -> Response:
            try:
                return await handler(request)
            except programs.ProgramError as exc:
                raise HTTPException(exc.status_code, detail=exc.detail) from exc

        return program_handler


def program_errors(**statuses: str) -> dict[int, dict[str, Any]]:
    codes = {
        "unauthorized": 401,
        "forbidden": 403,
        "missing": 404,
        "conflict": 409,
        "unavailable": 503,
    }
    return {
        codes[name]: {"model": ProgramErrorResponse, "description": description}
        for name, description in statuses.items()
    }


PROGRAM_AUTH = program_errors(unauthorized="A valid Bearer access token is required.")
PRIVATE_PROGRAM = "The template does not exist or is private to another user."
PROGRAM_CONFLICT = "The template version is stale, or the template is archived."
router = APIRouter(
    prefix="/workout-programs",
    tags=["workout programs"],
    route_class=ProgramRoute,
    responses=PROGRAM_AUTH,
)

Actor = Annotated[User, Depends(get_current_user)]
Database = Annotated[Session, Depends(get_db)]
PageLimit = Annotated[int, Query(ge=1, le=100, description="Maximum items per page.")]
PageOffset = Annotated[int, Query(ge=0, le=2_147_483_647, description="Number of items to skip.")]
TemplateCode = Annotated[
    str,
    StringConstraints(pattern=PROGRAM_CODE_PATTERN),
    BeforeValidator(normalize_public_code),
]


@router.get("")
def list_templates(
    actor: Actor, db: Database, limit: PageLimit = 20, offset: PageOffset = 0
) -> ProgramPage:
    """List the caller's templates in creation order, including archived templates."""
    templates = programs.list_programs(db, actor.id, limit + 1, offset)
    return ProgramPage(
        items=[ProgramResponse.model_validate(template) for template in templates[:limit]],
        limit=limit,
        offset=offset,
        has_more=len(templates) > limit,
    )


@router.post(
    "",
    status_code=201,
    responses=program_errors(unavailable="Program code allocation failed. Retry the request."),
)
def create_template(request: ProgramCreate, actor: Actor, db: Database) -> ProgramResponse:
    """Create a private template and all of its ordered cycle items. Omit new item keys."""
    return ProgramResponse.model_validate(programs.create_program(db, actor.id, request))


@router.get("/{program_code}", responses=program_errors(missing=PRIVATE_PROGRAM))
def read_template(program_code: TemplateCode, actor: Actor, db: Database) -> ProgramResponse:
    """Read the caller's template using its immutable public code."""
    return ProgramResponse.model_validate(programs.get_program(db, actor.id, program_code))


@router.put(
    "/{program_code}", responses=program_errors(missing=PRIVATE_PROGRAM, conflict=PROGRAM_CONFLICT)
)
def edit_template(
    program_code: TemplateCode, request: ProgramEdit, actor: Actor, db: Database
) -> ProgramResponse:
    """Replace a template's metadata and pattern, retaining items identified by their keys."""
    return ProgramResponse.model_validate(
        programs.edit_program(db, actor.id, program_code, request)
    )


@router.post(
    "/{program_code}/archive",
    responses=program_errors(missing=PRIVATE_PROGRAM, conflict="The template version is stale."),
)
def archive_template(
    program_code: TemplateCode, request: VersionCommand, actor: Actor, db: Database
) -> ProgramResponse:
    """Archive a private template at the supplied version."""
    return ProgramResponse.model_validate(
        programs.archive_program(db, actor.id, program_code, request)
    )


@router.post("/{program_code}/preview", responses=program_errors(missing=PRIVATE_PROGRAM))
def preview_template(
    program_code: TemplateCode, request: PreviewRequest, actor: Actor, db: Database
) -> ProgramPreview:
    """Preview nominal starts and elapsed ends in UTC without creating calendar events."""
    return programs.preview_program(db, actor.id, program_code, request)
