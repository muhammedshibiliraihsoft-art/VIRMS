"""Safe, transactional bulk importer for Mullas Garage verified Excel workbooks."""

import uuid
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.accounts.models import CompanyRoleGrant, RoleAssignment
from apps.accounting.models import AccountingAccount, AccountingCategory, normalize_label
from apps.accounting.services import create_category
from apps.common.domain_mutations import DomainConflict
from apps.investment.models import Investor
from apps.investment.services import (
    confirm_vehicle_result,
    create_fund_credit,
    create_investor,
    create_profit_share_agreement,
    create_vehicle_capital_recovery,
    fund_summary,
)
from apps.tenants.models import Branch, Tenant
from apps.tenants.selectors import current_interval
from apps.vehicles.models import Vehicle
from apps.vehicles.services import (
    create_expense_installment,
    create_sale,
    create_stock_vehicle_with_purchase,
    create_vehicle_expense,
    get_vehicle_financial_position,
)

IST = ZoneInfo("Asia/Kolkata")

EXPENSE_CATEGORIES = [
    "Vehicle Purchase",
    "Repair",
    "Painting",
    "Spare Parts",
    "Labour",
    "Transport",
    "Insurance / Registration",
    "Other Vehicle Cost",
    "Denting",
    "Fog lights",
    "Tire purchase",
    "body work",
    "FEND PIPE",
    "investor share",
    "light",
    "polish",
    "mecanic",
    "untercoting",
    "ad/purch",
    "back seat",
]


def _dt_ist(date_str: str, hour: int = 12, minute: int = 0) -> datetime:
    return datetime.fromisoformat(date_str).replace(hour=hour, minute=minute, tzinfo=IST)


def _deterministic_key(company_id, tag: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"virms-excel-import:{company_id}:{tag}"))


def build_ledger_plan():
    """Exact chronological execution plan reconciled 100% against both Excel workbooks."""
    return {
        "MANSOORKA": {
            "share": Decimal("50.0000"),
            "agreement_at": "2026-10-01",
            "expected": {
                "credit_total": Decimal("1397000.00"),
                "used_total": Decimal("1375800.00"),
                "available_amount": Decimal("21200.00"),
                "investor_share_total": Decimal("0.00"),
            },
            "expected_vehicles": {
                "KL02B9318": {"investor_fund_cost": "200000.00", "running_capital_cost": "0.00", "unfunded_purchase_cost": "0.00"},
                "BLACK OPEN": {"investor_fund_cost": "350000.00", "running_capital_cost": "0.00", "unfunded_purchase_cost": "0.00", "actual_net_collection": "50000.00"},
                "KL10B0649": {"investor_fund_cost": "320800.00", "running_capital_cost": "0.00", "unfunded_purchase_cost": "0.00"},
                "KL11P5494": {"investor_fund_cost": "280000.00", "running_capital_cost": "0.00", "unfunded_purchase_cost": "0.00"},
                "KL11E9090": {"investor_fund_cost": "275000.00", "running_capital_cost": "0.00", "unfunded_purchase_cost": "0.00"},
            },
            "steps": [
                ("credit", "2026-11-10", "1397000.00", "SHEET-MANSOORKA-FUND-01"),
                ("purchase", "KL02B9318", "2026-11-03", "200000.00", "200000.00", "0.00", "200000.00"),
                ("purchase", "BLACK OPEN", "2026-11-04", "275000.00", "275000.00", "0.00", "275000.00"),
                ("purchase", "KL10B0649", "2026-11-05", "217000.00", "217000.00", "0.00", "217000.00"),
                ("purchase", "KL11P5494", "2026-11-05", "280000.00", "280000.00", "0.00", "280000.00"),
                ("purchase", "KL11E9090", "2026-11-05", "275000.00", "275000.00", "0.00", "275000.00"),
                ("expense", "BLACK OPEN", "2026-11-07", "75000.00", "Tire purchase", True),
                ("expense", "KL10B0649", "2026-11-07", "75000.00", "Tire purchase", True),
                ("sale_recover", "BLACK OPEN", "2026-11-07", "350000.00", "50000.00", None),
                ("expense", "KL10B0649", "2026-11-08", "6000.00", "Painting", True),
                ("expense", "KL10B0649", "2026-11-08", "8500.00", "Repair", True),
                ("expense", "KL10B0649", "2026-11-08", "6800.00", "Other Vehicle Cost", True),
                ("expense", "KL10B0649", "2026-11-08", "7500.00", "Other Vehicle Cost", True),
            ],
        },
        "MUHSIN MANU": {
            "share": Decimal("33.0000"),
            "agreement_at": "2026-10-01",
            "expected": {
                "credit_total": Decimal("500000.00"),
                "used_total": Decimal("338300.00"),
                "available_amount": Decimal("161700.00"),
                "investor_share_total": Decimal("6930.00"),
            },
            "expected_vehicles": {
                "KL02K8779": {"investor_fund_cost": "280000.00", "running_capital_cost": "0.00", "unfunded_purchase_cost": "0.00"},
                "KL11F3708": {"investor_fund_cost": "83300.00", "running_capital_cost": "0.00", "unfunded_purchase_cost": "160000.00", "actual_net_collection": "25000.00"},
                "KL9C2624": {"investor_fund_cost": "160000.00", "running_capital_cost": "269000.00", "unfunded_purchase_cost": "0.00", "actual_net_collection": "450000.00"},
            },
            "steps": [
                ("credit", "2026-10-13", "200000.00", "SHEET-MUHSIN-FUND-01"),
                ("credit", "2026-10-17", "100000.00", "SHEET-MUHSIN-FUND-02"),
                ("credit", "2026-10-19", "100000.00", "SHEET-MUHSIN-FUND-03"),
                ("credit", "2026-11-13", "100000.00", "SHEET-MUHSIN-FUND-04"),
                ("purchase", "KL02K8779", "2026-11-06", "275000.00", "275000.00", "0.00", "275000.00"),
                ("expense", "KL02K8779", "2026-11-10", "5000.00", "FEND PIPE", True),
                # Option 1 deferred seller payable: Agreed 2,10,000 | Paid 50,000 Inv | Due 1,60,000 Unfunded
                ("purchase", "KL11F3708", "2026-11-06", "210000.00", "50000.00", "0.00", "50000.00"),
                ("expense", "KL11F3708", "2026-11-06", "3300.00", "Denting", True),
                ("expense", "KL11F3708", "2026-11-08", "9000.00", "body  work", True),
                ("expense", "KL11F3708", "2026-11-16", "7500.00", "investor share", True),
                ("expense", "KL11F3708", "2026-11-21", "13500.00", "Painting", True),
                # KL9C2624 purchase + initial investor expenses before KL11F3708 recovery
                ("purchase", "KL9C2624", "2026-11-14", "298000.00", "50000.00", "248000.00", "298000.00"),
                ("expense", "KL9C2624", "2026-11-16", "30000.00", "Painting", True),
                ("expense", "KL9C2624", "2026-11-19", "2500.00", "polish", True),
                ("expense", "KL9C2624", "2026-11-19", "2500.00", "untercoting", True),
                # Recover KL11F3708 Rs 25,000 before KL9C2624 75,000 tire purchase
                ("sale_recover", "KL11F3708", "2026-11-13", "375000.00", "25000.00", None),
                ("expense", "KL9C2624", "2026-11-17", "75000.00", "tire purchase", True),
                # Option 2 explicit company_only=True expenses (100% Company Running Capital)
                ("expense", "KL9C2624", "2026-11-18", "15000.00", "light", False),
                ("expense", "KL9C2624", "2026-11-19", "6000.00", "mecanic", False),
                ("sale_recover", "KL9C2624", "2026-12-02", "450000.00", "450000.00", ("6930.00", "14070.00")),
            ],
        },
        "MARWAN": {
            "share": Decimal("33.0000"),
            "agreement_at": "2026-10-01",
            "expected": {
                "credit_total": Decimal("1000000.00"),
                "used_total": Decimal("724200.00"),
                "available_amount": Decimal("275800.00"),
                "investor_share_total": Decimal("8085.00"),
            },
            "expected_vehicles": {
                "KL11C5626": {"investor_fund_cost": "223500.00", "running_capital_cost": "0.00", "unfunded_purchase_cost": "0.00", "actual_net_collection": "235000.00"},
                "KL11E9676": {"investor_fund_cost": "304200.00", "running_capital_cost": "0.00", "unfunded_purchase_cost": "0.00", "actual_net_collection": "10000.00"},
                "KL126597": {"investor_fund_cost": "190000.00", "running_capital_cost": "0.00", "unfunded_purchase_cost": "0.00"},
                "KL13C2705": {"investor_fund_cost": "339000.00", "running_capital_cost": "0.00", "unfunded_purchase_cost": "0.00", "actual_net_collection": "352000.00"},
                "KL09A8305": {"investor_fund_cost": "240000.00", "running_capital_cost": "0.00", "unfunded_purchase_cost": "0.00"},
            },
            "steps": [
                ("credit", "2026-10-25", "400000.00", "SHEET-MARWAN-FUND-01"),
                ("credit", "2026-10-28", "400000.00", "SHEET-MARWAN-FUND-02"),
                ("credit", "2026-10-30", "200000.00", "SHEET-MARWAN-FUND-03"),
                ("purchase", "KL11C5626", "2026-11-02", "222500.00", "222500.00", "0.00", "222500.00"),
                ("expense", "KL11C5626", "2026-11-03", "1000.00", "Transport", True),
                ("purchase", "KL11E9676", "2026-11-06", "215000.00", "215000.00", "0.00", "215000.00"),
                ("expense", "KL11E9676", "2026-11-09", "4200.00", "Fog lights", True),
                ("expense", "KL11E9676", "2026-11-09", "75000.00", "tire purchase", True),
                ("expense", "KL11E9676", "2026-11-18", "5000.00", "Transport", True),
                ("expense", "KL11E9676", "2026-11-18", "5000.00", "Repair", True),
                ("purchase", "KL126597", "2026-11-08", "190000.00", "190000.00", "0.00", "190000.00"),
                ("sale_recover", "KL11C5626", "2026-11-14", "235000.00", "235000.00", ("3795.00", "7705.00")),
                ("purchase", "KL13C2705", "2026-11-14", "329000.00", "329000.00", "0.00", "329000.00"),
                ("expense", "KL13C2705", "2026-11-16", "10000.00", "investor share", True),
                ("sale_recover", "KL13C2705", "2026-11-18", "352000.00", "352000.00", ("4290.00", "8710.00")),
                ("sale_recover", "KL11E9676", "2026-11-18", "330000.00", "10000.00", None),
                ("purchase", "KL09A8305", "2026-11-22", "240000.00", "240000.00", "0.00", "240000.00"),
            ],
        },
    }


def _resolve_target_entities(*, company_name: str, branch_name: str, account_label: str):
    company = Tenant.objects.filter(name=company_name, is_active=True).first()
    if company is None:
        raise CommandError(f"Active Company '{company_name}' not found.")

    branches = Branch.objects.filter(tenant=company, is_active=True)
    if branch_name:
        branch = branches.filter(name=branch_name).first()
        if branch is None:
            raise CommandError(f"Active Branch '{branch_name}' not found under '{company.name}'.")
    else:
        if branches.count() != 1:
            raise CommandError(f"Company '{company.name}' has {branches.count()} active branches; specify --branch-name.")
        branch = branches.first()

    accounts = AccountingAccount.objects.filter(tenant=company, is_active=True)
    if account_label:
        account = accounts.filter(label=account_label).first()
        if account is None:
            raise CommandError(f"Active Account '{account_label}' not found under '{company.name}'.")
    else:
        if accounts.count() != 1:
            raise CommandError(f"Company '{company.name}' has {accounts.count()} active accounts; specify --account-label.")
        account = accounts.first()

    accountant_grant = (
        CompanyRoleGrant.objects.filter(
            current_interval(),
            membership__tenant=company,
            membership__user__is_active=True,
            role=CompanyRoleGrant.Role.ACCOUNTANT,
        )
        .select_related("membership__user")
        .order_by("created_at", "id")
        .first()
    )
    if accountant_grant is None:
        raise CommandError(f"No active Company Accountant grant found for '{company.name}'.")

    back_office_role = (
        RoleAssignment.objects.filter(current_interval(), role=RoleAssignment.Role.BACK_OFFICE, user__is_active=True)
        .select_related("user")
        .order_by("created_at", "id")
        .first()
    )
    if back_office_role is None:
        raise CommandError("No active Platform Back Office role assignment found.")

    return company, branch, account, accountant_grant.membership.user, back_office_role.user


class Command(BaseCommand):
    help = "Dry-run or safely apply the verified MUHSIN MANU, MARWAN & MANSOORKA Excel ledgers."

    def add_arguments(self, parser):
        parser.add_argument("--company-name", default="Mullas Garage")
        parser.add_argument("--branch-name", default="")
        parser.add_argument("--account-label", default="")
        parser.add_argument("--apply", action="store_true", help="Commit changes (defaults to rolled-back dry-run).")
        parser.add_argument("--confirm-company", default="", help="Required exact company name when passing --apply.")

    def handle(self, *args, **options):
        company_name = options["company_name"]
        apply_changes = options["apply"]
        if apply_changes and options["confirm_company"] != company_name:
            raise CommandError(f"--confirm-company='{company_name}' is required when passing --apply.")

        company, branch, account, accountant, back_office = _resolve_target_entities(
            company_name=company_name,
            branch_name=options["branch_name"],
            account_label=options["account_label"],
        )
        plan = build_ledger_plan()

        # Fail closed if any target investor or vehicle already exists (prevents duplicate imports).
        existing_investors = list(
            Investor.objects.filter(tenant=company, name__in=list(plan.keys())).values_list("name", flat=True)
        )
        if existing_investors:
            raise CommandError(f"Target investors already exist on '{company.name}': {existing_investors}")

        all_regs = [reg for cfg in plan.values() for reg in cfg["expected_vehicles"].keys()]
        existing_vehicles = list(
            Vehicle.objects.filter(tenant=company, registration__in=all_regs).values_list("registration", flat=True)
        )
        if existing_vehicles:
            raise CommandError(f"Target vehicles already exist on '{company.name}': {existing_vehicles}")

        self.stdout.write(
            f"Target Company={company.name} Branch={branch.name} Account={account.label} "
            f"Accountant={accountant.login_id} BackOffice={back_office.login_id} Mode={'APPLY' if apply_changes else 'DRY-RUN'}"
        )

        with transaction.atomic():
            cat_map = {
                c.normalized_label: c.pk
                for c in AccountingCategory.objects.filter(
                    tenant=company, kind=AccountingCategory.Kind.VEHICLE_EXPENSE, is_active=True,
                )
            }
            for label in EXPENSE_CATEGORIES:
                norm = normalize_label(label)
                if norm not in cat_map:
                    res = create_category(
                        actor=accountant,
                        company_id=company.pk,
                        key=_deterministic_key(company.pk, f"cat:{norm}"),
                        path="/api/v1/accounting/categories/",
                        kind=AccountingCategory.Kind.VEHICLE_EXPENSE,
                        label=label,
                    )
                    cat_map[norm] = res.body["id"]

            for inv_name, cfg in plan.items():
                inv_id = create_investor(
                    actor=accountant,
                    company_id=company.pk,
                    key=_deterministic_key(company.pk, f"inv:{inv_name}"),
                    path="/api/v1/investment/investors/",
                    name=inv_name,
                ).body["id"]
                create_profit_share_agreement(
                    actor=back_office,
                    company_id=company.pk,
                    investor_id=inv_id,
                    share_percentage=cfg["share"],
                    effective_at=_dt_ist(cfg["agreement_at"], 9, 0),
                    key=_deterministic_key(company.pk, f"agr:{inv_name}"),
                    path=f"/api/v1/investment/investors/{inv_id}/agreements/",
                )

                veh_ids = {}
                for idx, step in enumerate(cfg["steps"], start=1):
                    kind = step[0]
                    if kind == "credit":
                        _, dstr, amt, ref = step
                        create_fund_credit(
                            actor=accountant,
                            company_id=company.pk,
                            key=_deterministic_key(company.pk, f"cred:{inv_name}:{idx}"),
                            path="/api/v1/investment/fund-credits/",
                            investor_id=inv_id,
                            branch_id=branch.pk,
                            account_id=account.pk,
                            amount=Decimal(amt),
                            reference=ref,
                            effective_at=_dt_ist(dstr, 10, idx),
                        )
                    elif kind == "purchase":
                        _, reg, dstr, cost, inv_amt, run_amt, paid_amt = step
                        v_res = create_stock_vehicle_with_purchase(
                            actor=accountant,
                            company_id=company.pk,
                            key=_deterministic_key(company.pk, f"veh:{reg}"),
                            path="/api/v1/vehicles/stock-vehicles/",
                            branch_id=branch.pk,
                            registration=reg,
                            model=f"Sheet Import ({reg})",
                            purchase_cost=cost,
                            seller_name="Sheet Import Seller",
                            seller_phone="9999999999",
                            investor_id=inv_id if Decimal(inv_amt) > 0 else None,
                            investor_fund_amount=inv_amt,
                            running_capital_amount=run_amt,
                            purchased_at=_dt_ist(dstr, 10, idx),
                            initial_payment_amount=paid_amt,
                            initial_payment_account_id=account.pk,
                            initial_payment_effective_at=_dt_ist(dstr, 10, idx),
                        )
                        veh_ids[reg] = v_res.body["vehicle"]["id"]
                    elif kind == "expense":
                        _, reg, dstr, amt, cat_label, use_investor = step
                        exp = create_vehicle_expense(
                            actor=accountant,
                            company_id=company.pk,
                            vehicle_id=veh_ids[reg],
                            key=_deterministic_key(company.pk, f"exp:{reg}:{idx}"),
                            path=f"/api/v1/vehicles/{veh_ids[reg]}/expenses/",
                            amount=amt,
                            description=cat_label,
                            category_id=cat_map[normalize_label(cat_label)],
                            investor_id=inv_id if use_investor else None,
                            company_only=(not use_investor),
                            effective_at=_dt_ist(dstr, 11, idx),
                        )
                        create_expense_installment(
                            actor=accountant,
                            company_id=company.pk,
                            expense_id=exp.body["id"],
                            key=_deterministic_key(company.pk, f"exppay:{reg}:{idx}"),
                            path=f"/api/v1/vehicles/expenses/{exp.body['id']}/payments/",
                            account_id=account.pk,
                            amount=amt,
                            reference=f"SHEET-{inv_name[:3]}-EXP-{idx}",
                            effective_at=_dt_ist(dstr, 11, idx + 5),
                        )
                    elif kind == "sale_recover":
                        _, reg, dstr, sale_price, rec_amt, expected_shares = step
                        sale = create_sale(
                            actor=accountant,
                            company_id=company.pk,
                            key=_deterministic_key(company.pk, f"sale:{reg}"),
                            path="/api/v1/vehicles/sales/",
                            vehicle_id=veh_ids[reg],
                            branch_id=branch.pk,
                            sale_price=sale_price,
                            buyer_name="Sheet Import Buyer",
                            buyer_phone="8888888888",
                            sold_at=_dt_ist(dstr, 14, idx),
                            initial_receipt_amount=rec_amt,
                            initial_receipt_account_id=account.pk,
                            initial_receipt_reference=f"SHEET-{inv_name[:3]}-REC-{reg}",
                        )
                        pos = get_vehicle_financial_position(
                            actor=accountant, company_id=company.pk, vehicle_id=veh_ids[reg],
                        )
                        try:
                            create_vehicle_capital_recovery(
                                actor=accountant,
                                company_id=company.pk,
                                sale_id=sale.body["id"],
                                expected_source_version=pos["source_version"],
                                reason=f"Capital recovery for {reg}",
                                key=_deterministic_key(company.pk, f"rec:{reg}"),
                                path=f"/api/v1/investment/sales/{sale.body['id']}/recoveries/",
                            )
                        except DomainConflict as exc:
                            if getattr(exc, "code", None) != "RECOVERY_NOT_AVAILABLE":
                                raise
                        if expected_shares is not None:
                            pos2 = get_vehicle_financial_position(
                                actor=accountant, company_id=company.pk, vehicle_id=veh_ids[reg],
                            )
                            conf = confirm_vehicle_result(
                                actor=accountant,
                                company_id=company.pk,
                                vehicle_id=veh_ids[reg],
                                expected_source_version=pos2["source_version"],
                                reason=f"Confirmed sheet result for {reg}",
                                key=_deterministic_key(company.pk, f"conf:{reg}"),
                                path=f"/api/v1/investment/vehicles/{veh_ids[reg]}/confirm-result/",
                            ).body
                            exp_inv_share, exp_co_share = expected_shares
                            if conf["investor_share_amount"] != exp_inv_share or conf["company_share_amount"] != exp_co_share:
                                raise CommandError(
                                    f"Share mismatch on {reg}: got ({conf['investor_share_amount']}, {conf['company_share_amount']}), "
                                    f"expected {expected_shares}"
                                )

                # Reconcile every vehicle for this investor
                for reg, expected_pos in cfg["expected_vehicles"].items():
                    vpos = get_vehicle_financial_position(
                        actor=accountant, company_id=company.pk, vehicle_id=veh_ids[reg],
                    )
                    for field, exp_val in expected_pos.items():
                        if str(vpos[field]) != str(exp_val):
                            raise CommandError(
                                f"Vehicle {reg} mismatch on {field}: got {vpos[field]}, expected {exp_val}"
                            )

                # Reconcile investor pool summary
                summary = fund_summary(actor=accountant, company_id=company.pk, investor_id=inv_id)
                for k, exp_val in cfg["expected"].items():
                    actual_val = Decimal(summary[k])
                    if actual_val != exp_val:
                        raise CommandError(
                            f"Investor {inv_name} mismatch on {k}: got {actual_val}, expected {exp_val}"
                        )
                self.stdout.write(
                    f"[VERIFIED] {inv_name}: credit={summary['credit_total']} used={summary['used_total']} "
                    f"avail={summary['available_amount']} profit={summary['investor_share_total']}"
                )

            # Force all PostgreSQL DEFERRABLE triggers before exiting/rolling back
            if connection.vendor == "postgresql":
                with connection.cursor() as cur:
                    cur.execute("SET CONSTRAINTS ALL IMMEDIATE;")
                    cur.execute("SET CONSTRAINTS ALL DEFERRED;")

            if not apply_changes:
                transaction.set_rollback(True)
                self.stdout.write(self.style.SUCCESS("DRY-RUN PASSED: All 3 investors & 13 vehicles verified; rolled back cleanly."))
            else:
                self.stdout.write(self.style.SUCCESS(f"APPLIED CLEANLY to {company.name}: All 3 investors & 13 vehicles committed."))
