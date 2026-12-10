"""Independent standalone CLI runner for CareLoop AI Autonomous Recovery Worker."""

from __future__ import annotations

import argparse
import logging
import pathlib
import signal
import sys
import threading

BACKEND_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.database import close_db_pool, init_db_pool
from app.services.recovery_worker import RecoveryWorkerConfig, run_recovery_sweep
from app.services.reminder_worker import run_reminder_sweep


def main() -> None:
    parser = argparse.ArgumentParser(description="CareLoop AI Autonomous Recovery Worker")
    parser.add_argument("--once", action="store_true", help="Run one bounded sweep and exit.")
    parser.add_argument("--worker-id", type=str, default=None, help="Explicit worker identifier.")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    stop_event = threading.Event()

    def _handle_signal(_signum: int, _frame: object) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    init_db_pool()
    config = RecoveryWorkerConfig.from_settings(worker_id=args.worker_id)
    try:
        if args.once:
            res = run_recovery_sweep(config=config)
            rem = run_reminder_sweep(worker_id=config.worker_id, batch_size=config.batch_size)
            print(
                f"sweep_once claimed={res.claimed} recovered={res.recovered_verified} retry={res.scheduled_retry} "
                f"escalated={res.escalated} rem_claimed={rem.claimed} rem_sent={rem.sent_in_app} duration_ms={res.duration_ms}"
            )
            return
        while not stop_event.is_set():
            run_recovery_sweep(config=config)
            try:
                run_reminder_sweep(worker_id=config.worker_id, batch_size=config.batch_size)
            except Exception as exc:
                logging.getLogger("careloop.reminder_worker").warning("Reminder sweep error: %s", type(exc).__name__)
            stop_event.wait(timeout=config.poll_seconds)
    finally:
        close_db_pool()


if __name__ == "__main__":
    main()
