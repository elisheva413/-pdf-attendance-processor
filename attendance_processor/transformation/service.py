"""
transformation/service.py
==========================
TransformationService — applies row-level jitter and rebuilds the summary.
"""

from __future__ import annotations

import logging
from typing import Optional, Protocol

from attendance_processor.registry import TypeRegistry
from domain.errors import TransformationError
from domain.models import AttendanceReport, AttendanceRow, ReportSummary

logger = logging.getLogger(__name__)


class TransformationObserver(Protocol):
    """Observer interface for transformation row-level events."""

    def on_row_transformed(
        self,
        report_type: str,
        original: AttendanceRow,
        transformed: AttendanceRow,
    ) -> None: ...

    def on_row_fallback(
        self,
        report_type: str,
        original: AttendanceRow,
        error: Exception,
    ) -> None: ...


class TransformationService:
    """
    Applies report-type-aware jitter to every row and returns a new report.

    Inject a custom TypeRegistry for testing or to support extra types.
    """

    def __init__(
        self,
        registry: TypeRegistry | None = None,
        observers: list[TransformationObserver] | None = None,
    ) -> None:
        self._registry = registry or TypeRegistry.default()
        self._observers: list[TransformationObserver] = list(observers or [])

    def add_observer(self, observer: TransformationObserver) -> None:
        self._observers.append(observer)

    def remove_observer(self, observer: TransformationObserver) -> None:
        self._observers = [o for o in self._observers if o is not observer]

    def _notify_transformed(
        self,
        report_type: str,
        original: AttendanceRow,
        transformed: AttendanceRow,
    ) -> None:
        for obs in self._observers:
            try:
                obs.on_row_transformed(report_type, original, transformed)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Observer failed on transformed event: %s", exc)

    def _notify_fallback(
        self,
        report_type: str,
        original: AttendanceRow,
        error: Exception,
    ) -> None:
        for obs in self._observers:
            try:
                obs.on_row_fallback(report_type, original, error)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Observer failed on fallback event: %s", exc)

    def transform(self, report: AttendanceReport) -> AttendanceReport:
        logger.debug("TransformationService.transform: starting  type=%s  rows=%d",
                    report.report_type, len(report.rows))

        rules    = self._registry.get_rules(report.report_type)
        strategy = self._registry.get_strategy(report.report_type)
        new_rows: list[AttendanceRow] = []
        for row in report.rows:
            try:
                transformed = strategy.transform_row(row, rules)
                new_rows.append(transformed)
                self._notify_transformed(report.report_type, row, transformed)
            except TransformationError as exc:
                logger.warning(
                    "Transformation fallback for %s (%s): %s",
                    row.row_date,
                    report.report_type,
                    exc,
                )
                new_rows.append(row)
                self._notify_fallback(report.report_type, row, exc)

        new_rows_tuple = tuple(new_rows)
        new_summary = _rebuild_summary(report.summary, new_rows_tuple)

        logger.debug("TransformationService.transform: done  type=%s  rows=%d  total_h=%.2f",
                    report.report_type, len(new_rows_tuple), new_summary.total_hours or 0)

        return AttendanceReport(
            report_type=report.report_type,
            rows=new_rows_tuple,
            summary=new_summary,
        )


def _rebuild_summary(
    original: ReportSummary,
    rows: tuple[AttendanceRow, ...],
) -> ReportSummary:
    """Recompute totals from transformed rows; preserve financial fields."""

    def _sum_ot(attr: str) -> Optional[float]:
        vals = [getattr(r.overtime, attr) for r in rows if r.overtime is not None]
        return round(sum(v for v in vals if v is not None), 2) if vals else None

    return ReportSummary(
        total_days       = len(rows),
        total_hours      = round(sum(r.total_hours for r in rows), 2),
        ot_100           = _sum_ot("regular_ot"),
        ot_125           = _sum_ot("band_125"),
        ot_150           = _sum_ot("band_150"),
        ot_shabbat       = _sum_ot("weekend_ot"),
        travel_allowance = original.travel_allowance,
        hourly_rate      = original.hourly_rate,
        total_pay        = original.total_pay,
    )
