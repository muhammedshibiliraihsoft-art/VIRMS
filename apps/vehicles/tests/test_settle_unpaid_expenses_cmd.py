from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from apps.accounting.services import _account_balance
from apps.vehicles.services import _expense_totals, create_vehicle_expense
from apps.vehicles.tests.test_phase_a_parity import _PhaseAMixin


class SettleUnpaidVehicleExpensesCommandTests(_PhaseAMixin, TestCase):
    def setUp(self):
        self._setup_tenant()

    def test_dry_run_and_apply_settles_investor_expenses_and_skips_company_only(self):
        inv, _credit = self._create_investor("Bulk Inv", "1000.00", "50.0000", days_ago=15)
        veh = self._create_vehicle("KL11BLK001", "500.00", investor=inv, investor_fund="500.00", days_ago=10)

        inv_exp = create_vehicle_expense(
            actor=self.accountant,
            company_id=self.company.pk,
            vehicle_id=veh.pk,
            key="bulk-inv-exp-1",
            path="/api/v1/expenses/",
            amount=Decimal("2000.00"),
            description="Engine overhaul",
            investor_id=inv.pk,
        )
        inv_exp2 = create_vehicle_expense(
            actor=self.accountant,
            company_id=self.company.pk,
            vehicle_id=veh.pk,
            key="bulk-inv-exp-2",
            path="/api/v1/expenses/",
            amount=Decimal("500.00"),
            description="Denting",
            investor_id=inv.pk,
        )
        comp_exp = create_vehicle_expense(
            actor=self.accountant,
            company_id=self.company.pk,
            vehicle_id=veh.pk,
            key="bulk-comp-exp-1",
            path="/api/v1/expenses/",
            amount=Decimal("300.00"),
            description="Company washing",
            company_only=True,
        )

        dry_out = StringIO()
        call_command("settle_unpaid_vehicle_expenses", stdout=dry_out)
        self.assertIn("[DRY-RUN] eligible=2, total=2500.00, skipped_no_investor=1", dry_out.getvalue())

        from apps.vehicles.models import VehicleExpense
        inv_exp_obj = VehicleExpense.objects.get(pk=inv_exp.body["id"])
        inv_exp2_obj = VehicleExpense.objects.get(pk=inv_exp2.body["id"])
        comp_exp_obj = VehicleExpense.objects.get(pk=comp_exp.body["id"])
        self.assertEqual(_expense_totals(inv_exp_obj)[3], Decimal("2000.00"))
        self.assertEqual(_expense_totals(inv_exp2_obj)[3], Decimal("500.00"))

        before_cash = _account_balance(tenant=self.company, account=self.cash)
        apply_out = StringIO()
        call_command("settle_unpaid_vehicle_expenses", "--apply", stdout=apply_out)
        self.assertIn("[APPLIED] eligible=2, total=2500.00, skipped_no_investor=1", apply_out.getvalue())

        inv_exp_obj.refresh_from_db()
        inv_exp2_obj.refresh_from_db()
        comp_exp_obj.refresh_from_db()
        self.assertEqual(_expense_totals(inv_exp_obj)[3], Decimal("0.00"))
        self.assertEqual(_expense_totals(inv_exp2_obj)[3], Decimal("0.00"))
        self.assertEqual(_expense_totals(comp_exp_obj)[3], Decimal("300.00"))

        # Cash/Bank balance allowed to go negative (before_cash - 2500.00)
        after_cash = _account_balance(tenant=self.company, account=self.cash)
        self.assertEqual(after_cash, before_cash - Decimal("2500.00"))
        self.assertLess(after_cash, Decimal("0.00"))

        # Re-running --apply is idempotent
        second_out = StringIO()
        call_command("settle_unpaid_vehicle_expenses", "--apply", stdout=second_out)
        self.assertIn("[APPLIED] eligible=0, total=0.00, skipped_no_investor=1", second_out.getvalue())
