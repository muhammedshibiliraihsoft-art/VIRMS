from decimal import Decimal
import hashlib
import json


def additional_salary_credit(*, balance_before, earnings_change):
    """Return only the new excess caused by an earnings correction."""
    before = Decimal(balance_before)
    after = before + Decimal(earnings_change)
    return max(Decimal("0.00"), max(Decimal("0.00"), -after) - max(Decimal("0.00"), -before))


def absence_credit_preview(*, totals, attendance_amount, overtime_amount):
    reduction = Decimal(attendance_amount) + Decimal(overtime_amount)
    additional = additional_salary_credit(balance_before=totals["balance_due"], earnings_change=-reduction)
    return {
        "paid_total": format(totals["paid_total"], ".2f"),
        "earned_total": format(totals["earned_total"], ".2f"),
        "open_credit": format(totals["open_salary_credit"], ".2f"),
        "before_balance": format(totals["balance_due"], ".2f"),
        "after_balance": format(totals["balance_due"] - reduction, ".2f"),
        "additional_credit": format(additional, ".2f"),
    }


def attendance_salary_preview(*, person_id, attendance_date, attendance, status, worked_hours, earned, totals):
    before_earned = attendance.earned_amount if attendance else Decimal("0.00")
    change = Decimal(earned) - before_earned
    additional = additional_salary_credit(balance_before=totals["balance_due"], earnings_change=change)
    values = {
        "person_id": str(person_id),
        "attendance_date": attendance_date.isoformat(),
        "attendance_version": attendance.revision_version if attendance else 0,
        "status": status,
        "worked_hours": format(worked_hours, ".2f") if worked_hours is not None else None,
        "new_earned": format(earned, ".2f"),
        "earned_total": format(totals["earned_total"], ".2f"),
        "paid_total": format(totals["paid_total"], ".2f"),
        "open_credit": format(totals["open_salary_credit"], ".2f"),
        "before_balance": format(totals["balance_due"], ".2f"),
        "after_balance": format(totals["balance_due"] + change, ".2f"),
        "additional_credit": format(additional, ".2f"),
        "requires_review": bool(attendance and change and totals["paid_total"] > 0),
    }
    token = hashlib.sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {**values, "token": token}


def overtime_credit_preview(*, entry, totals, replacement_amount, hours, hourly_rate, is_void):
    previous = Decimal("0.00") if entry.is_void else entry.earned_amount
    change = replacement_amount - previous
    extra = additional_salary_credit(balance_before=totals["balance_due"], earnings_change=change)
    values = {
        "overtime_id": str(entry.pk),
        "version": entry.version,
        "hours": format(hours, ".2f"),
        "hourly_rate": format(hourly_rate, ".2f"),
        "is_void": is_void,
        "earned_total": format(totals["earned_total"], ".2f"),
        "paid_total": format(totals["paid_total"], ".2f"),
        "open_credit": format(totals["open_salary_credit"], ".2f"),
        "before_balance": format(totals["balance_due"], ".2f"),
        "after_balance": format(totals["balance_due"] + change, ".2f"),
        "additional_credit": format(extra, ".2f"),
    }
    digest = hashlib.sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {**values, "token": digest}
