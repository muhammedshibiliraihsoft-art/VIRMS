from decimal import Decimal
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.models import CompanyRoleGrant, User
from apps.investment.models import Investor
from apps.investment.services import _investor_default_fund_account
from apps.tenants.selectors import current_interval
from apps.vehicles.models import VehicleExpense
from apps.vehicles.services import (
    _expense_effective_state,
    _expense_totals,
    _is_expense_stock_returned,
    create_expense_installment,
)


class Command(BaseCommand):
    help = "Safely settle UNPAID investor-funded VehicleExpense records via canonical installments."

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Actually create VehicleExpensePayment records (default is dry-run).",
        )
        parser.add_argument(
            "--company-id",
            type=str,
            default=None,
            help="Optional Company/Tenant UUID to scope settlement.",
        )

    def _resolve_company_actor(self, tenant_id, cache):
        if tenant_id in cache:
            return cache[tenant_id]
        at = timezone.now()
        grant = (
            CompanyRoleGrant.objects.filter(
                membership__tenant_id=tenant_id,
                membership__user__account_kind=User.AccountKind.COMPANY,
                membership__user__is_active=True,
                role=CompanyRoleGrant.Role.ACCOUNTANT,
                branch__isnull=True,
            )
            .filter(current_interval(at))
            .select_related("membership__user")
            .order_by("created_at")
            .first()
        )
        actor = grant.membership.user if grant is not None else None
        cache[tenant_id] = actor
        return actor

    def handle(self, *args, **options):
        apply_changes = bool(options["apply"])
        company_id = options["company_id"]

        qs = (
            VehicleExpense.objects.filter(reversal__isnull=True)
            .select_related("vehicle", "investor", "branch")
            .prefetch_related("corrections", "corrections__investor")
            .order_by("tenant_id", "effective_at", "created_at", "pk")
        )
        if company_id:
            qs = qs.filter(tenant_id=company_id)

        investor_account_cache = {}
        investor_obj_cache = {}
        actor_cache = {}
        now = timezone.now()

        settled_count = 0
        settled_total = Decimal("0.00")
        skipped_no_investor = 0
        skipped_no_bank = 0
        skipped_no_actor = 0
        failed_count = 0

        for expense in qs:
            if _is_expense_stock_returned(expense):
                continue
            _paid, _refunds, _net_paid, payable = _expense_totals(expense)
            if payable <= Decimal("0.00"):
                continue

            eff = _expense_effective_state(expense)
            eff_investor_id = eff.get("investor_id")
            if not eff_investor_id:
                skipped_no_investor += 1
                continue

            if eff_investor_id not in investor_obj_cache:
                investor_obj_cache[eff_investor_id] = (
                    expense.investor
                    if expense.investor_id == eff_investor_id
                    else Investor.objects.filter(pk=eff_investor_id).first()
                )
            investor = investor_obj_cache[eff_investor_id]
            if investor is None:
                skipped_no_investor += 1
                continue

            if eff_investor_id not in investor_account_cache:
                investor_account_cache[eff_investor_id] = _investor_default_fund_account(investor)
            account_id, account_label = investor_account_cache[eff_investor_id]
            if not account_id:
                skipped_no_bank += 1
                self.stdout.write(
                    f"SKIP (no investor bank): {expense.vehicle.registration} | {eff.get('description') or 'Expense'} | {payable}"
                )
                continue

            actor = self._resolve_company_actor(expense.tenant_id, actor_cache)
            if actor is None:
                skipped_no_actor += 1
                self.stdout.write(
                    self.style.WARNING(f"SKIP (no active company accountant): tenant={expense.tenant_id} expense={expense.pk}")
                )
                continue

            if not apply_changes:
                settled_count += 1
                settled_total += payable
                self.stdout.write(
                    f"DRY-RUN: {expense.vehicle.registration} | {eff.get('description') or 'Expense'} | "
                    f"{payable} -> {investor.name} ({account_label})"
                )
                continue

            try:
                effective_at = min(eff.get("effective_at") or expense.effective_at, now)
                create_expense_installment(
                    actor=actor,
                    company_id=expense.tenant_id,
                    expense_id=expense.pk,
                    key=f"bulk-settle-expense-{expense.pk}",
                    path="/management/settle-unpaid-vehicle-expenses",
                    account_id=account_id,
                    amount=payable,
                    reference=f"Bulk settlement {str(expense.pk)[:8].upper()}",
                    effective_at=effective_at,
                )
                settled_count += 1
                settled_total += payable
                self.stdout.write(
                    self.style.SUCCESS(
                        f"PAID: {expense.vehicle.registration} | {eff.get('description') or 'Expense'} | "
                        f"{payable} -> {account_label}"
                    )
                )
            except Exception as exc:
                failed_count += 1
                self.stdout.write(
                    self.style.ERROR(f"FAILED: {expense.vehicle.registration} | expense={expense.pk} | {exc}")
                )

        mode_label = "APPLIED" if apply_changes else "DRY-RUN"
        self.stdout.write(
            f"\n[{mode_label}] eligible={settled_count}, total={settled_total:.2f}, "
            f"skipped_no_investor={skipped_no_investor}, skipped_no_bank={skipped_no_bank}, "
            f"skipped_no_actor={skipped_no_actor}, failed={failed_count}"
        )
