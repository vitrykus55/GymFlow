"""Fill the upcoming workout window from a dedicated backend process."""

import argparse
import logging
import signal
from dataclasses import dataclass
from threading import Event

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import SessionLocal
from app.models.program_assignment import ProgramAssignment
from app.services import recurrence
from app.services.program_assignments import lock_assignment
from app.services.program_scheduling import materialize_window

logger = logging.getLogger(__name__)
DEFAULT_BATCH_SIZE = 100
DEFAULT_INTERVAL_SECONDS = 60


@dataclass(slots=True)
class GenerationPass:
    scanned: int = 0
    processed: int = 0
    created: int = 0
    deferred: int = 0
    failed: int = 0


def run_generation_pass(
    sessions: sessionmaker[Session] = SessionLocal,
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
    stop: Event | None = None,
) -> GenerationPass:
    if not 1 <= batch_size <= 1000:
        raise ValueError("Batch size must be between 1 and 1000.")
    result = GenerationPass()
    with sessions() as db:
        last_id = db.scalar(
            select(func.max(ProgramAssignment.id)).where(ProgramAssignment.status == "active")
        )
    if last_id is None:
        return result

    cursor = 0
    while cursor < last_id and not (stop and stop.is_set()):
        with sessions() as db:
            candidates = db.execute(
                select(ProgramAssignment.id, ProgramAssignment.group_id)
                .where(
                    ProgramAssignment.status == "active",
                    ProgramAssignment.id > cursor,
                    ProgramAssignment.id <= last_id,
                )
                .order_by(ProgramAssignment.id)
                .limit(batch_size)
            ).all()
        if not candidates:
            break

        for assignment_id, group_id in candidates:
            if stop and stop.is_set():
                return result
            result.scanned += 1
            cursor = assignment_id
            try:
                with sessions.begin() as db:
                    locked = lock_assignment(db, assignment_id, group_id, skip_locked=True)
                    if locked is None:
                        result.deferred += 1
                        continue
                    assignment, group = locked
                    if assignment.status != "active" or (group and group.archived_at is not None):
                        result.deferred += 1
                        continue
                    created = materialize_window(
                        db, assignment, recurrence.now_utc(), allow_late_starts=True
                    )
            except Exception as exc:
                result.failed += 1
                logger.warning(
                    "Workout generation failed for assignment %s (%s)",
                    assignment_id,
                    type(exc).__name__,
                )
            else:
                result.processed += 1
                result.created += created
    return result


def _report_pass(batch_size: int, stop: Event) -> int:
    try:
        result = run_generation_pass(batch_size=batch_size, stop=stop)
    except Exception as exc:
        # Database exceptions can include connection details or SQL parameters.
        logger.error("Workout generation pass failed (%s)", type(exc).__name__)
        return 1
    logger.info(
        "Workout generation pass: scanned=%s processed=%s created=%s deferred=%s failed=%s",
        result.scanned,
        result.processed,
        result.created,
        result.deferred,
        result.failed,
    )
    return int(result.failed != 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Run one generation pass and exit.")
    parser.add_argument("--interval-seconds", type=int, default=DEFAULT_INTERVAL_SECONDS)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    args = parser.parse_args()
    if args.interval_seconds < 1:
        parser.error("--interval-seconds must be positive.")
    if not 1 <= args.batch_size <= 1000:
        parser.error("--batch-size must be between 1 and 1000.")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stop = Event()

    def request_stop(_signum: int, _frame: object) -> None:
        stop.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    if args.once:
        return _report_pass(args.batch_size, stop)
    logger.info("Workout scheduler started (interval=%ss)", args.interval_seconds)
    while not stop.is_set():
        _report_pass(args.batch_size, stop)
        stop.wait(args.interval_seconds)
    logger.info("Workout scheduler stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
