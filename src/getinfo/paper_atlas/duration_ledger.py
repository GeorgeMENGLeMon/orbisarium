from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class DurationSegment(StrictModel):
    session_id: str = Field(min_length=1)
    started_at_utc: AwareDatetime
    ended_at_utc: AwareDatetime
    elapsed_seconds: Decimal = Field(ge=Decimal("0"))
    reason: str = Field(min_length=1)

    @field_validator("ended_at_utc")
    @classmethod
    def ordered(cls, value: datetime, info: object) -> datetime:
        data = getattr(info, "data", {})
        started = data.get("started_at_utc")
        if isinstance(started, datetime) and value < started:
            raise ValueError("duration segment ends before it starts")
        return value


class DurationReservation(StrictModel):
    reservation_id: str = Field(min_length=1)
    attempt_or_import_id: str = Field(min_length=1)
    reserved_seconds: Decimal = Field(gt=Decimal("0"))
    created_at_utc: AwareDatetime
    settled_seconds: Decimal | None = Field(default=None, ge=Decimal("0"))


class DurationLedger(StrictModel):
    downtime_policy: Literal["exclude_suspended_time"] = "exclude_suspended_time"
    consumed_seconds: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    segments: tuple[DurationSegment, ...] = ()
    outstanding_reservations: tuple[DurationReservation, ...] = ()
    last_checkpoint_at_utc: AwareDatetime


def remaining_wall_seconds(
    ledger: DurationLedger,
    maximum: Decimal,
) -> Decimal:
    reserved = sum(
        (
            item.reserved_seconds
            for item in ledger.outstanding_reservations
            if item.settled_seconds is None
        ),
        Decimal("0"),
    )
    return max(Decimal("0"), maximum - ledger.consumed_seconds - reserved)


def reconstruct_runtime_deadline(
    ledger: DurationLedger,
    *,
    max_wall_seconds: Decimal,
    now_monotonic: float,
    now_utc: datetime,
) -> float:
    if now_utc.tzinfo is None:
        raise ValueError("resume audit timestamp must be timezone-aware")
    return now_monotonic + float(
        max(
            Decimal("0"),
            max_wall_seconds - ledger.consumed_seconds,
        )
    )


def reserve_duration(
    ledger: DurationLedger,
    *,
    reservation_id: str,
    attempt_or_import_id: str,
    reserved_seconds: Decimal,
    now_utc: datetime,
) -> DurationLedger:
    if any(
        item.reservation_id == reservation_id
        for item in ledger.outstanding_reservations
    ):
        return ledger
    reservation = DurationReservation(
        reservation_id=reservation_id,
        attempt_or_import_id=attempt_or_import_id,
        reserved_seconds=reserved_seconds,
        created_at_utc=now_utc,
    )
    return ledger.model_copy(
        update={
            "outstanding_reservations": (
                *ledger.outstanding_reservations,
                reservation,
            ),
            "last_checkpoint_at_utc": now_utc,
        }
    )


def settle_duration(
    ledger: DurationLedger,
    *,
    reservation_id: str,
    session_id: str,
    started_at_utc: datetime,
    ended_at_utc: datetime,
    elapsed_seconds: Decimal,
    reason: str,
) -> DurationLedger:
    matched = [
        item
        for item in ledger.outstanding_reservations
        if item.reservation_id == reservation_id
    ]
    if len(matched) != 1:
        raise ValueError("duration reservation is missing")
    segment = DurationSegment(
        session_id=session_id,
        started_at_utc=started_at_utc,
        ended_at_utc=ended_at_utc,
        elapsed_seconds=elapsed_seconds,
        reason=reason,
    )
    remaining = tuple(
        item
        for item in ledger.outstanding_reservations
        if item.reservation_id != reservation_id
    )
    return ledger.model_copy(
        update={
            "consumed_seconds": ledger.consumed_seconds + elapsed_seconds,
            "segments": (*ledger.segments, segment),
            "outstanding_reservations": remaining,
            "last_checkpoint_at_utc": ended_at_utc,
        }
    )


__all__ = [
    "DurationLedger",
    "DurationReservation",
    "DurationSegment",
    "reconstruct_runtime_deadline",
    "remaining_wall_seconds",
    "reserve_duration",
    "settle_duration",
]
