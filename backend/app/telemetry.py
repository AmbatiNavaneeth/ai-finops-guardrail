"""
Telemetry recording service.

FAIL OPEN, deliberately: a telemetry write failure must NEVER cause a
real request to fail or return an error to the client. Recording what
happened is important, but it is strictly secondary to actually serving
the request. Any exception here is logged and swallowed.
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.models.telemetry import RequestLog

logger = logging.getLogger("app.telemetry")


def record_request(db: Session, **fields) -> None:
    try:
        row = RequestLog(**fields)
        db.add(row)
        db.commit()
    except Exception:
        logger.exception("Failed to record telemetry for a request; the response to the client was not affected.")
        db.rollback()