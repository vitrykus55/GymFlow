from fastapi import APIRouter

from app.api.routes import (
    auth,
    calendar,
    group_invites,
    group_messages,
    groups,
    health,
    membership_types,
    memberships,
    program_assignments,
    programs,
    users,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(calendar.router)
api_router.include_router(groups.router)
api_router.include_router(groups.my_router)
api_router.include_router(group_invites.router)
api_router.include_router(group_messages.router)
api_router.include_router(health.router)
api_router.include_router(membership_types.router)
api_router.include_router(memberships.router)
api_router.include_router(program_assignments.router)
api_router.include_router(program_assignments.group_router)
api_router.include_router(programs.router)
api_router.include_router(users.router)
