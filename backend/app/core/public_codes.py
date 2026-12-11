from uuid import uuid4

from sqlalchemy.exc import IntegrityError

PUBLIC_CODE_SUFFIX = r"[0-9a-f]{32}"
USER_CODE_PATTERN = rf"^usr_{PUBLIC_CODE_SUFFIX}$"
GROUP_CODE_PATTERN = rf"^grp_{PUBLIC_CODE_SUFFIX}$"
PROGRAM_CODE_PATTERN = rf"^prg_{PUBLIC_CODE_SUFFIX}$"
PUBLIC_CODE_LENGTH = 36
PUBLIC_CODE_ATTEMPTS = 3


def new_user_code() -> str:
    return f"usr_{uuid4().hex}"


def new_group_code() -> str:
    return f"grp_{uuid4().hex}"


def new_program_code() -> str:
    return f"prg_{uuid4().hex}"


def normalize_public_code(value: object) -> object:
    return value.strip().lower() if isinstance(value, str) else value


def is_unique_violation(error: IntegrityError, constraint: str) -> bool:
    diagnostics = getattr(error.orig, "diag", None)
    return (
        getattr(error.orig, "sqlstate", None) == "23505"
        and getattr(diagnostics, "constraint_name", None) == constraint
    )
