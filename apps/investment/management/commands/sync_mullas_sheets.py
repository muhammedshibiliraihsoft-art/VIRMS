"""Verified selective reset and Google Sheets sync for Mullas Cars (mullas + 50-50)."""

import json
import os
import uuid
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.accounts.models import CompanyRoleGrant, RoleAssignment
from apps.accounting.models import AccountingAccount, AccountingCategory, normalize_label
from apps.accounting.services import create_category
from apps.common.domain_mutations import DomainConflict
from apps.investment.models import Investor, InvestorProfitShareAgreement
from apps.investment.services import (
    confirm_vehicle_result,
    create_fund_credit,
    create_interim_configuration,
    create_interim_payment,
    create_investor,
    create_profit_share_agreement,
    create_vehicle_capital_recovery,
    fund_summary,
    update_investor,
)
from apps.tenants.models import Branch, Tenant
from apps.tenants.selectors import current_interval
from apps.vehicles.models import Vehicle
from apps.vehicles.services import (
    create_expense_installment,
    create_sale,
    create_stock_vehicle_with_purchase,
    create_vehicle,
    create_vehicle_expense,
    get_vehicle_financial_position,
)

IST = ZoneInfo("Asia/Kolkata")
INVESTOR_NAME_ALIASES = {
    "MARWAN": "MARVAN",
}
INTERIM_EXPENSE_CATEGORIES = {"investor share"}
DEFAULT_SHEETS_DIR = Path(
    r"C:\Users\Admin\.gemini\antigravity\brain\ff3b1935-ae42-4966-b09a-7b7cce156b18\scratch"
)

# Tables to wipe per-company on --reset-transactions in child-before-parent order.
# NEVER includes Tenant, Branch, User, Membership, RoleGrant, InvestorAccountBinding,
# Investor, AccountingAccount, or AccountingCategory.
RESET_TRANSACTION_TABLES = [
    "accounting_fund_credit_reference_key",
    "garage_garagecustomerreceipt",
    "garage_garagecostrefund",
    "garage_garagecostpayment",
    "garage_garagecost",
    "garage_garagelabourpayment",
    "garage_garagelabour",
    "garage_garagejob",
    "inventory_stockmovement",
    "inventory_stockbatch",
    "accounting_accountingapplication",
    "accounting_accountmovement",
    "accounting_accountingsourcelink",
    "accounting_accountingevent",
    "accounting_accountingidempotencyrecord",
    "investment_investorexitoverdraftallocation",
    "investment_investorexitoverdraftsettlement",
    "investment_investorexitoverpaymentrefund",
    "investment_investorexitoverpaymentexcesschoice",
    "investment_investorexitoverpaymentrepaymentcorrection",
    "investment_investorexitoverpaymentrepayment",
    "investment_investorexitoverpaymentdisposition",
    "investment_investorexitsettlementclosure",
    "investment_investorexitprofitpayment",
    "investment_investorexitlossallocation",
    "investment_investorexitlossapplication",
    "investment_investorexitnoticeextension",
    "investment_investorexitrequesthistory",
    "investment_investorexitrequest",
    "investment_investorprofitperiodposition",
    "investment_investorprofitperiodreconciliation",
    "investment_investorprofitrecoveryreceipt",
    "investment_investorprofitfutureadjustment",
    "investment_investorprofitlossoffsetreversal",
    "investment_investorprofitlossoffset",
    "investment_investorvehicleprofitpayment",
    "investment_investorinterimscheduleaction",
    "investment_investorinterimpaymentreversal",
    "investment_investorinterimpayment",
    "investment_investorinterimconfiguration",
    "investment_investorprofitcalendarconfiguration",
    "investment_investorprofitoverdraftrefill",
    "investment_vehiclecompanylossfundallocation",
    "investment_vehicleprincipalrefunddebit",
    "investment_vehiclerefundprincipalclassification",
    "investment_vehicleprincipalrefundreview",
    "investment_vehiclecapitalrecoveryreview",
    "investment_vehiclecapitalrecoveryreversal",
    "investment_vehiclecapitalrecoveryreceiptallocation",
    "investment_vehiclecapitalrecoverycreditallocation",
    "investment_vehiclecapitalrecovery",
    "investment_vehicleresultconfirmation",
    "investment_investorfunduseadjustment",
    "investment_investorfunduseallocation",
    "investment_investorfunduse",
    "investment_investorprincipalreturnallocation",
    "investment_investorprincipalreturn",
    "investment_investorfundcreditreversal",
    "investment_investorfundcreditamendment",
    "investment_investorfundcreditcorrectionreconciliation",
    "investment_investorfundcreditcorrection",
    "investment_investorfundcredit",
    "investment_investmentidempotencyrecord",
    "vehicles_vehicleexpensereversal",
    "vehicles_vehicleexpenserefund",
    "vehicles_vehicleexpensepaymentcorrection",
    "vehicles_vehicleexpensepayment",
    "vehicles_vehicleexpensecorrection",
    "vehicles_vehicleexpense",
    "vehicles_vehiclesalereversal",
    "vehicles_vehiclesalerefund",
    "vehicles_vehiclesalereceipt",
    "vehicles_vehiclesalehandover",
    "vehicles_vehiclesalecorrection",
    "vehicles_vehiclesale",
    "vehicles_vehiclepurchasereversal",
    "vehicles_vehiclepurchaserefund",
    "vehicles_vehiclepurchasepayment",
    "vehicles_vehiclepurchasecorrection",
    "vehicles_vehiclepurchase",
    "vehicles_vehiclepaymentaccountpreference",
    "vehicles_vehicleinvestorresponsibility",
    "vehicles_vehiclebranchmovement",
    "vehicles_vehicle",
    "investment_investorprofitshareagreement",
    "vehicles_vehicleidempotencyrecord",
]


def _load_json_bom(path: Path):
    raw = path.read_bytes()
    for enc in ("utf-16", "utf-8-sig", "utf-8"):
        try:
            return json.loads(raw.decode(enc))
        except Exception:
            continue
    raise CommandError(f"Could not decode JSON file: {path}")


def _parse_inr(val: str) -> Decimal:
    s = str(val or "").strip()
    if not s or s in ("–", "-", "—"):
        return Decimal("0.00")
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1]
    s = s.replace("₹", "").replace(",", "").strip()
    d = Decimal(s)
    return -d if neg else d


def _parse_sheet_date(date_str: str, hour: int = 12, minute: int = 0) -> datetime:
    dt = datetime.strptime(date_str.strip(), "%d-%b-%Y")
    return dt.replace(hour=hour, minute=minute, tzinfo=IST)


def _deterministic_key(company_id, tag: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"virms-sheets-sync:{company_id}:{tag}"))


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
            raise CommandError(
                f"Company '{company.name}' has {branches.count()} active branches; specify --branch-name."
            )
        branch = branches.first()

    accounts = AccountingAccount.objects.filter(tenant=company, is_active=True)
    if account_label:
        account = accounts.filter(label=account_label).first()
        if account is None:
            raise CommandError(f"Active Account '{account_label}' not found under '{company.name}'.")
    else:
        if accounts.count() != 1:
            raise CommandError(
                f"Company '{company.name}' has {accounts.count()} active accounts; specify --account-label."
            )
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
        RoleAssignment.objects.filter(
            current_interval(), role=RoleAssignment.Role.BACK_OFFICE, user__is_active=True
        )
        .select_related("user")
        .order_by("created_at", "id")
        .first()
    )
    if back_office_role is None:
        raise CommandError("No active Platform Back Office role assignment found.")

    return company, branch, account, accountant_grant.membership.user, back_office_role.user


def _assert_reset_allowed(*, allow_destructive_reset=False):
    env_name = str(getattr(settings, "DJANGO_ENV", os.environ.get("DJANGO_ENV", "")) or "").strip().lower()
    db_host = str(connection.settings_dict.get("HOST") or "").strip().lower()
    db_name = str(connection.settings_dict.get("NAME") or "").strip().lower()
    if env_name == "production" or "neon.tech" in db_host or db_name == "neondb":
        raise CommandError("Refusing --reset-transactions against a production database.")
    if env_name not in ("local", "test", "ci") and not db_name.startswith("test_") and not allow_destructive_reset:
        raise CommandError(
            "--reset-transactions is restricted to local/test/ci environments unless --allow-destructive-reset is passed."
        )


def _reset_company_transactions(*, company_id, allow_destructive_reset=False):
    """Selectively delete only transaction/vehicle tables for the target company."""
    _assert_reset_allowed(allow_destructive_reset=allow_destructive_reset)
    with connection.cursor() as cur:
        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cur.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        )
        existing_tables = {row[0] for row in cur.fetchall()}
        cur.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND column_name IN ('tenant_id', 'company_id')"
        )
        scope_col = {}
        for tname, cname in cur.fetchall():
            if tname not in scope_col or cname == "tenant_id":
                scope_col[tname] = cname
        targets = [t for t in RESET_TRANSACTION_TABLES if t in existing_tables]
        disabled = []
        try:
            for tbl in targets:
                cur.execute(f'ALTER TABLE "{tbl}" DISABLE TRIGGER USER')
                disabled.append(tbl)
            cur.execute("SET CONSTRAINTS ALL DEFERRED")
            for tbl in targets:
                col = scope_col.get(tbl)
                if col:
                    cur.execute(f'DELETE FROM "{tbl}" WHERE "{col}" = %s', [str(company_id)])
            cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
        finally:
            if not connection.needs_rollback:
                for tbl in reversed(disabled):
                    cur.execute(f'ALTER TABLE "{tbl}" ENABLE TRIGGER USER')
                cur.execute("SET CONSTRAINTS ALL DEFERRED")


def _parse_sheet_bundle(sheets_dir: Path):
    s1_inv = _load_json_bom(sheets_dir / "s1_1_Investors.json")
    s1_veh = _load_json_bom(sheets_dir / "s1_2_Vehicles.json")
    s1_ent = _load_json_bom(sheets_dir / "s1_3_Entries.json")
    s1_cat = _load_json_bom(sheets_dir / "s1_4_Categories.json")

    s2_inv = _load_json_bom(sheets_dir / "s2_1_Investors.json")
    s2_veh = _load_json_bom(sheets_dir / "s2_2_Vehicles.json")
    s2_ent = _load_json_bom(sheets_dir / "s2_3_Entries.json")
    s2_cat = _load_json_bom(sheets_dir / "s2_4_Categories.json")

    categories = []
    for rows in (s1_cat, s2_cat):
        for r in rows[6:]:
            if len(r) >= 2 and r[0].strip() and r[1].strip().lower() == "expense":
                categories.append(r[0].strip())

    investors_expected = {}
    for share_pct, rows in ((Decimal("33.0000"), s1_inv), (Decimal("50.0000"), s2_inv)):
        for r in rows[6:]:
            if len(r) >= 6 and r[1].strip():
                inv_name = INVESTOR_NAME_ALIASES.get(r[1].strip(), r[1].strip())
                investors_expected[inv_name] = {
                    "share": share_pct,
                    "credit_total": _parse_inr(r[2]),
                    "available_amount": _parse_inr(r[3]),
                    "used_total": _parse_inr(r[4]),
                    "investor_share_total": _parse_inr(r[5]),
                }

    vehicles_meta = {}
    # s1_2_Vehicles: [1]=Reg, [2]=Investor, [3]=InvCap, [4]=CoCap, [5]=SalePrice, [6]=BuyerRcvd, [12]=AgreedPurchase
    for r in s1_veh[6:]:
        if len(r) >= 13 and r[1].strip():
            reg = r[1].strip()
            inv = INVESTOR_NAME_ALIASES.get(r[2].strip(), r[2].strip())
            if reg == "KL10B7747" and not inv:
                continue  # Blank row in mullas; KL10B7747 lives in 50-50 under BONE
            vehicles_meta[reg] = {
                "investor": inv,
                "investor_capital": _parse_inr(r[3]),
                "company_capital": _parse_inr(r[4]),
                "sale_price": _parse_inr(r[5]),
                "buyer_received": _parse_inr(r[6]),
                "agreed_purchase": _parse_inr(r[12]),
                "investor_share_covered": _parse_inr(r[9]),
                "company_share_covered": _parse_inr(r[10]),
            }
    # s2_2_Vehicles: [1]=Reg, [2]=Investor, [3]=InvCap, [4]=CoCap, [5]=SalePrice, [6]=BuyerRcvd, [12]=PurchaseCost
    for r in s2_veh[6:]:
        if len(r) >= 13 and r[1].strip():
            reg = r[1].strip()
            inv = INVESTOR_NAME_ALIASES.get(r[2].strip(), r[2].strip())
            vehicles_meta[reg] = {
                "investor": inv,
                "investor_capital": _parse_inr(r[3]),
                "company_capital": _parse_inr(r[4]),
                "sale_price": _parse_inr(r[5]),
                "buyer_received": _parse_inr(r[6]),
                "agreed_purchase": _parse_inr(r[12]),
                "investor_share_covered": _parse_inr(r[9]),
                "company_share_covered": _parse_inr(r[10]),
            }

    entries = []
    for sheet_tag, rows in (("s1", s1_ent), ("s2", s2_ent)):
        for row_idx, r in enumerate(rows[6:], start=1):
            if len(r) < 6 or not r[0].strip():
                continue
            raw_inv = r[1].strip()
            entries.append({
                "sheet": sheet_tag,
                "row_idx": row_idx,
                "date": r[0].strip(),
                "investor": INVESTOR_NAME_ALIASES.get(raw_inv, raw_inv),
                "vehicle": r[2].strip(),
                "entry_type": r[3].strip(),
                "in_out": r[4].strip(),
                "amount": _parse_inr(r[5]),
                "expense_category": r[6].strip() if len(r) > 6 else "",
                "income_category": r[7].strip() if len(r) > 7 else "",
            })

    return categories, investors_expected, vehicles_meta, entries


class Command(BaseCommand):
    help = "Selectively reset transactions (optional) and sync Mullas Cars Google Sheets (mullas + 50-50)."

    def add_arguments(self, parser):
        parser.add_argument("--company-name", default="Mullas Cars")
        parser.add_argument("--branch-name", default="")
        parser.add_argument("--account-label", default="SBI")
        parser.add_argument("--sheets-dir", default=str(DEFAULT_SHEETS_DIR))
        parser.add_argument(
            "--reset-transactions",
            action="store_true",
            help="Selectively wipe transaction/vehicle tables for the target company before importing.",
        )
        parser.add_argument(
            "--allow-destructive-reset",
            action="store_true",
            help="Explicitly allow --reset-transactions outside local/test/ci environments (still blocked in production).",
        )
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Commit changes (defaults to rolled-back dry-run).",
        )
        parser.add_argument(
            "--confirm-company",
            default="",
            help="Required exact company name when passing --apply.",
        )

    def handle(self, *args, **options):
        company_name = options["company_name"]
        apply_changes = options["apply"]
        reset_tx = options["reset_transactions"]
        sheets_dir = Path(options["sheets_dir"])

        if apply_changes and options["confirm_company"] != company_name:
            raise CommandError(
                f"--confirm-company='{company_name}' is required when passing --apply."
            )
        if reset_tx:
            _assert_reset_allowed(allow_destructive_reset=options["allow_destructive_reset"])
        if not sheets_dir.exists():
            raise CommandError(f"Sheets directory not found: {sheets_dir}")

        company, branch, account, accountant, back_office = _resolve_target_entities(
            company_name=company_name,
            branch_name=options["branch_name"],
            account_label=options["account_label"],
        )
        categories, investors_expected, vehicles_meta, entries = _parse_sheet_bundle(sheets_dir)

        self.stdout.write(
            f"Target Company={company.name} Branch={branch.name} Account={account.label} "
            f"Accountant={accountant.login_id} BackOffice={back_office.login_id} "
            f"Reset={reset_tx} Mode={'APPLY' if apply_changes else 'DRY-RUN'}"
        )

        with transaction.atomic():
            if reset_tx:
                _reset_company_transactions(
                    company_id=company.pk,
                    allow_destructive_reset=options["allow_destructive_reset"],
                )

            # 1. Categories
            cat_map = {
                c.normalized_label: c.pk
                for c in AccountingCategory.objects.filter(
                    tenant=company, kind=AccountingCategory.Kind.VEHICLE_EXPENSE, is_active=True
                )
            }
            for label in categories:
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

            # 2. Reuse existing Investors (preserving exact UUIDs!) or create BONE
            reverse_aliases = {target: src for src, target in INVESTOR_NAME_ALIASES.items()}
            investor_ids = {}
            for inv_name, cfg in investors_expected.items():
                existing = Investor.objects.filter(tenant=company, name=inv_name).first()
                if existing is None and inv_name in reverse_aliases:
                    existing = Investor.objects.filter(
                        tenant=company, name=reverse_aliases[inv_name]
                    ).first()
                    if existing is not None:
                        update_investor(
                            actor=accountant,
                            company_id=company.pk,
                            investor_id=existing.pk,
                            key=_deterministic_key(company.pk, f"inv-rename:{existing.pk}:{inv_name}"),
                            path=f"/api/v1/investment/investors/{existing.pk}/",
                            values={"name": inv_name},
                        )
                if existing is not None:
                    inv_id = existing.pk
                else:
                    inv_id = create_investor(
                        actor=accountant,
                        company_id=company.pk,
                        key=_deterministic_key(company.pk, f"inv:{inv_name}"),
                        path="/api/v1/investment/investors/",
                        name=inv_name,
                    ).body["id"]
                investor_ids[inv_name] = inv_id

                has_agreement = InvestorProfitShareAgreement.objects.filter(
                    tenant=company, investor_id=inv_id
                ).exists()
                if not has_agreement:
                    create_profit_share_agreement(
                        actor=back_office,
                        company_id=company.pk,
                        investor_id=inv_id,
                        share_percentage=cfg["share"],
                        effective_at=datetime(2026, 10, 1, 9, 0, tzinfo=IST),
                        key=_deterministic_key(company.pk, f"agr:{inv_name}"),
                        path=f"/api/v1/investment/investors/{inv_id}/agreements/",
                    )

            # 3. Import all Fund Added credits chronologically
            fund_entries = [e for e in entries if e["entry_type"] == "Fund Added"]
            fund_entries.sort(key=lambda e: (_parse_sheet_date(e["date"]), e["sheet"], e["row_idx"]))
            for idx, e in enumerate(fund_entries, start=1):
                inv_name = e["investor"]
                create_fund_credit(
                    actor=accountant,
                    company_id=company.pk,
                    key=_deterministic_key(company.pk, f"cred:{e['sheet']}:{e['row_idx']}"),
                    path="/api/v1/investment/fund-credits/",
                    investor_id=investor_ids[inv_name],
                    branch_id=branch.pk,
                    account_id=account.pk,
                    amount=e["amount"],
                    reference=f"SHEET-{e['sheet'].upper()}-FUND-{e['row_idx']}",
                    effective_at=_parse_sheet_date(e["date"], 10, idx % 60),
                )

            # 3b. Extract "investor share" rows as Monthly Interim advance payouts (not vehicle expenses)
            interim_rows = [
                e for e in entries
                if e["entry_type"] in ("Investor Used", "Company Used")
                and e["expense_category"].strip().lower() in INTERIM_EXPENSE_CATEGORIES
            ]
            interim_row_keys = {(e["sheet"], e["row_idx"]) for e in interim_rows}
            interim_by_investor = {}
            for ir in interim_rows:
                inv_name = ir["investor"]
                if not inv_name and ir["vehicle"] in vehicles_meta:
                    inv_name = vehicles_meta[ir["vehicle"]]["investor"]
                interim_by_investor.setdefault(inv_name, []).append(ir)
                reg = ir["vehicle"]
                if reg and reg in vehicles_meta:
                    meta = vehicles_meta[reg]
                    amt = ir["amount"]
                    if ir["entry_type"] == "Investor Used":
                        meta["investor_capital"] -= amt
                        if meta["sale_price"] > 0 and meta["buyer_received"] >= meta["sale_price"]:
                            share_pct = investors_expected[inv_name]["share"]
                            inv_delta = (amt * share_pct / Decimal("100")).quantize(Decimal("0.01"))
                            co_delta = amt - inv_delta
                            meta["investor_share_covered"] += inv_delta
                            meta["company_share_covered"] += co_delta
                            investors_expected[inv_name]["investor_share_total"] += inv_delta
                        else:
                            investors_expected[inv_name]["used_total"] -= amt
                            investors_expected[inv_name]["available_amount"] += amt
                    else:
                        meta["company_capital"] -= amt

            for inv_name, inv_interims in interim_by_investor.items():
                inv_interims.sort(key=lambda r: (_parse_sheet_date(r["date"]), r["row_idx"]))
                first_month = _parse_sheet_date(inv_interims[0]["date"]).date().replace(day=1)
                monthly_cap = max(r["amount"] for r in inv_interims)
                create_interim_configuration(
                    actor=accountant,
                    company_id=company.pk,
                    investor_id=investor_ids[inv_name],
                    amount=format(monthly_cap, ".2f"),
                    effective_date=first_month,
                    key=_deterministic_key(company.pk, f"intcfg:{inv_name}:{first_month.isoformat()}"),
                    path=f"/api/v1/investment/investors/{investor_ids[inv_name]}/interim-configurations/",
                )
                for i_idx, ir in enumerate(inv_interims, start=1):
                    create_interim_payment(
                        actor=accountant,
                        company_id=company.pk,
                        investor_id=investor_ids[inv_name],
                        branch_id=branch.pk,
                        account_id=account.pk,
                        amount=format(ir["amount"], ".2f"),
                        effective_at=_parse_sheet_date(ir["date"], 12, i_idx % 60),
                        key=_deterministic_key(company.pk, f"intpay:{ir['sheet']}:{ir['row_idx']}"),
                        path=f"/api/v1/investment/investors/{investor_ids[inv_name]}/interim-payments/",
                    )

            # 4. Group vehicle entries per vehicle (excluding interim "investor share" rows)
            by_vehicle = {reg: [] for reg in vehicles_meta}
            for e in entries:
                if (e["sheet"], e["row_idx"]) in interim_row_keys:
                    continue
                if e["entry_type"] != "Fund Added" and e["vehicle"]:
                    if e["vehicle"] not in by_vehicle:
                        raise CommandError(f"Entry references unknown vehicle '{e['vehicle']}'")
                    by_vehicle[e["vehicle"]].append(e)

            # Sort vehicles by earliest purchase entry date
            def _veh_sort_key(reg):
                rows = by_vehicle[reg]
                if not rows:
                    return (datetime(2099, 1, 1, tzinfo=IST), reg)
                return (min(_parse_sheet_date(r["date"]) for r in rows), reg)

            veh_ids = {}
            for reg in sorted(vehicles_meta.keys(), key=_veh_sort_key):
                meta = vehicles_meta[reg]
                v_entries = by_vehicle[reg]

                # Vehicle-only record (e.g. KLL10X4621)
                if not v_entries:
                    v_res = create_vehicle(
                        actor=accountant,
                        company_id=company.pk,
                        key=_deterministic_key(company.pk, f"veh-only:{reg}"),
                        path="/api/v1/vehicles/",
                        branch_id=branch.pk,
                        registration=reg,
                        model=f"Sheet Import ({reg})",
                    )
                    veh_ids[reg] = v_res.body["id"]
                    continue

                purchase_rows = [
                    r for r in v_entries
                    if r["entry_type"] in ("Investor Used", "Company Used")
                    and r["expense_category"] == "Vehicle Purchase"
                ]
                expense_rows = [
                    r for r in v_entries
                    if r["entry_type"] in ("Investor Used", "Company Used")
                    and r["expense_category"] != "Vehicle Purchase"
                ]
                sale_rows = [r for r in v_entries if r["entry_type"] == "Buyer Received"]

                if not purchase_rows:
                    raise CommandError(f"Vehicle '{reg}' has entries but no Vehicle Purchase row.")

                inv_purchase = sum(
                    (r["amount"] for r in purchase_rows if r["entry_type"] == "Investor Used"),
                    Decimal("0.00"),
                )
                co_purchase = sum(
                    (r["amount"] for r in purchase_rows if r["entry_type"] == "Company Used"),
                    Decimal("0.00"),
                )
                paid_purchase = inv_purchase + co_purchase
                agreed_purchase = meta["agreed_purchase"] if meta["agreed_purchase"] > 0 else paid_purchase
                purchase_dt = min(_parse_sheet_date(r["date"], 10, r["row_idx"] % 60) for r in purchase_rows)

                v_res = create_stock_vehicle_with_purchase(
                    actor=accountant,
                    company_id=company.pk,
                    key=_deterministic_key(company.pk, f"veh:{reg}"),
                    path="/api/v1/vehicles/stock-vehicles/",
                    branch_id=branch.pk,
                    registration=reg,
                    model=f"Sheet Import ({reg})",
                    purchase_cost=format(agreed_purchase, ".2f"),
                    seller_name="Sheet Import Seller",
                    seller_phone="9999999999",
                    investor_id=investor_ids[meta["investor"]] if inv_purchase > 0 else None,
                    investor_fund_amount=format(inv_purchase, ".2f"),
                    running_capital_amount=format(co_purchase, ".2f"),
                    purchased_at=purchase_dt,
                    initial_payment_amount=format(paid_purchase, ".2f"),
                    initial_payment_account_id=account.pk,
                    initial_payment_effective_at=purchase_dt,
                )
                vid = v_res.body["vehicle"]["id"]
                veh_ids[reg] = vid

                # Expenses sorted chronologically (all created before sale/recovery)
                expense_rows.sort(key=lambda r: (_parse_sheet_date(r["date"]), r["row_idx"]))
                for e_idx, er in enumerate(expense_rows, start=1):
                    use_inv = er["entry_type"] == "Investor Used"
                    cat_norm = normalize_label(er["expense_category"])
                    if cat_norm not in cat_map:
                        raise CommandError(f"Missing category '{er['expense_category']}' on '{reg}'")
                    exp_dt = _parse_sheet_date(er["date"], 11, e_idx % 60)
                    exp = create_vehicle_expense(
                        actor=accountant,
                        company_id=company.pk,
                        vehicle_id=vid,
                        key=_deterministic_key(company.pk, f"exp:{reg}:{er['sheet']}:{er['row_idx']}"),
                        path=f"/api/v1/vehicles/{vid}/expenses/",
                        amount=format(er["amount"], ".2f"),
                        description=er["expense_category"],
                        category_id=cat_map[cat_norm],
                        investor_id=investor_ids[meta["investor"]] if use_inv else None,
                        company_only=(not use_inv),
                        effective_at=exp_dt,
                    )
                    create_expense_installment(
                        actor=accountant,
                        company_id=company.pk,
                        expense_id=exp.body["id"],
                        key=_deterministic_key(company.pk, f"exppay:{reg}:{er['sheet']}:{er['row_idx']}"),
                        path=f"/api/v1/vehicles/expenses/{exp.body['id']}/payments/",
                        account_id=account.pk,
                        amount=format(er["amount"], ".2f"),
                        reference=f"SHEET-{er['sheet'].upper()}-EXP-{er['row_idx']}",
                        effective_at=_parse_sheet_date(er["date"], 11, (e_idx + 5) % 60),
                    )

                # Sale + Recovery + Result Confirmation
                if meta["sale_price"] > 0:
                    total_rcvd = sum((r["amount"] for r in sale_rows), Decimal("0.00"))
                    sale_dt = (
                        _parse_sheet_date(sale_rows[0]["date"], 14, 0)
                        if sale_rows
                        else _parse_sheet_date(purchase_rows[0]["date"], 14, 0)
                    )
                    sale = create_sale(
                        actor=accountant,
                        company_id=company.pk,
                        key=_deterministic_key(company.pk, f"sale:{reg}"),
                        path="/api/v1/vehicles/sales/",
                        vehicle_id=vid,
                        branch_id=branch.pk,
                        sale_price=format(meta["sale_price"], ".2f"),
                        buyer_name="Sheet Import Buyer",
                        buyer_phone="8888888888",
                        sold_at=sale_dt,
                        initial_receipt_amount=format(total_rcvd, ".2f"),
                        initial_receipt_account_id=account.pk,
                        initial_receipt_reference=f"SHEET-REC-{reg}",
                    )
                    if total_rcvd > 0:
                        pos = get_vehicle_financial_position(
                            actor=accountant, company_id=company.pk, vehicle_id=vid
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
                        if total_rcvd >= meta["sale_price"] and (
                            meta["investor_share_covered"] > 0 or meta["company_share_covered"] > 0
                        ):
                            pos2 = get_vehicle_financial_position(
                                actor=accountant, company_id=company.pk, vehicle_id=vid
                            )
                            conf = confirm_vehicle_result(
                                actor=accountant,
                                company_id=company.pk,
                                vehicle_id=vid,
                                expected_source_version=pos2["source_version"],
                                reason=f"Confirmed sheet result for {reg}",
                                key=_deterministic_key(company.pk, f"conf:{reg}"),
                                path=f"/api/v1/investment/vehicles/{vid}/confirm-result/",
                            ).body
                            if (
                                Decimal(conf["investor_share_amount"]) != meta["investor_share_covered"]
                                or Decimal(conf["company_share_amount"]) != meta["company_share_covered"]
                            ):
                                raise CommandError(
                                    f"Share mismatch on {reg}: got ({conf['investor_share_amount']}, "
                                    f"{conf['company_share_amount']}), expected "
                                    f"({meta['investor_share_covered']}, {meta['company_share_covered']})"
                                )

            # 5. Reconcile EVERY vehicle against both sheets
            for reg, meta in vehicles_meta.items():
                if not by_vehicle[reg]:
                    continue
                vpos = get_vehicle_financial_position(
                    actor=accountant, company_id=company.pk, vehicle_id=veh_ids[reg]
                )
                if Decimal(vpos["investor_fund_cost"]) != meta["investor_capital"]:
                    raise CommandError(
                        f"Vehicle {reg} investor_fund_cost={vpos['investor_fund_cost']} != {meta['investor_capital']}"
                    )
                if Decimal(vpos["running_capital_cost"]) != meta["company_capital"]:
                    raise CommandError(
                        f"Vehicle {reg} running_capital_cost={vpos['running_capital_cost']} != {meta['company_capital']}"
                    )
                if Decimal(vpos["actual_net_collection"]) != meta["buyer_received"]:
                    raise CommandError(
                        f"Vehicle {reg} actual_net_collection={vpos['actual_net_collection']} != {meta['buyer_received']}"
                    )

            # 6. Reconcile EVERY investor against both sheets
            for inv_name, exp in investors_expected.items():
                summary = fund_summary(
                    actor=accountant, company_id=company.pk, investor_id=investor_ids[inv_name]
                )
                for field in ("credit_total", "used_total", "available_amount", "investor_share_total"):
                    actual = Decimal(summary[field])
                    if actual != exp[field]:
                        raise CommandError(
                            f"Investor {inv_name} {field}={actual} != expected {exp[field]}"
                        )
                self.stdout.write(
                    f"[VERIFIED] {inv_name}: credit={summary['credit_total']} used={summary['used_total']} "
                    f"avail={summary['available_amount']} profit={summary['investor_share_total']}"
                )

            if connection.vendor == "postgresql":
                with connection.cursor() as cur:
                    cur.execute("SET CONSTRAINTS ALL IMMEDIATE;")
                    cur.execute("SET CONSTRAINTS ALL DEFERRED;")

            if not apply_changes:
                transaction.set_rollback(True)
                self.stdout.write(
                    self.style.SUCCESS(
                        f"DRY-RUN PASSED: Reconciled {len(investors_expected)} investors and "
                        f"{len(vehicles_meta)} vehicles; rolled back cleanly."
                    )
                )
            else:
                self.stdout.write(
                    self.style.SUCCESS(
                        f"APPLIED CLEANLY to {company.name}: Reconciled {len(investors_expected)} investors "
                        f"and {len(vehicles_meta)} vehicles."
                    )
                )
