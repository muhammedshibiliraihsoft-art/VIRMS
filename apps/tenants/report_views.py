"""Tenant-scoped live Report API view."""
from uuid import UUID

from django.http import HttpResponse
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.policy import require_action
from apps.common.business_scope import business_scope
from apps.common.excel_export import build_excel_workbook
from apps.investment.models import Investor
from apps.tenants.models import Branch, Tenant
from apps.tenants.reports import build_report, cap_export_sections


class TenantReportView(APIView):
    permission_classes = [IsAuthenticated]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store, max-age=0"
        response["Pragma"] = "no-cache"
        response["Vary"] = "Cookie"
        return response

    def get(self, request, company_id, report_key):
        company = Tenant.objects.filter(pk=company_id, is_active=True).first()
        if company is None:
            raise NotFound("Company not found.")

        branch = None
        branch_id_raw = (request.query_params.get("branch_id") or "").strip()
        if branch_id_raw and branch_id_raw.lower() != "all":
            try:
                branch_uuid = UUID(branch_id_raw)
            except (ValueError, TypeError) as exc:
                raise ValidationError({"branch_id": "Invalid branch_id UUID."}) from exc
            branch = Branch.objects.filter(pk=branch_uuid, tenant=company).first()
            if branch is None:
                raise NotFound("Branch not found in this company.")

        require_action(
            request.user,
            "accounting.report.read",
            company=company,
            branch=branch,
        )
        scope = business_scope(actor=request.user, company=company)

        try:
            page = int(request.query_params.get("page", 1))
        except (TypeError, ValueError) as exc:
            raise ValidationError({"page": "Invalid page number."}) from exc
        try:
            page_size = min(200, max(1, int(request.query_params.get("page_size", 50))))
        except (TypeError, ValueError) as exc:
            raise ValidationError({"page_size": "Invalid page_size."}) from exc

        export = (request.query_params.get("export") or "").lower() in ("true", "1", "yes")
        entry_type = (request.query_params.get("entry_type") or "all").strip().lower()
        if entry_type not in {"all", "income", "expense"}:
            raise ValidationError({"entry_type": "Must be one of: all, income, expense."})

        investor_id_raw = (request.query_params.get("investor_id") or "").strip()
        investor_id = None
        if investor_id_raw and investor_id_raw.lower() != "all":
            if investor_id_raw.lower() == "company":
                investor_id = "company"
            else:
                try:
                    investor_uuid = UUID(investor_id_raw)
                except (ValueError, TypeError) as exc:
                    raise ValidationError({"investor_id": "Invalid investor_id UUID."}) from exc
                if not Investor.objects.filter(pk=investor_uuid, tenant=company).exists():
                    raise NotFound("Investor not found in this company.")
                investor_id = str(investor_uuid)

        raw_detail_mode = (request.query_params.get("detail_mode") or "").strip().lower()
        if not raw_detail_mode:
            detail_mode = (
                "detailed"
                if report_key.strip().lower() in {"investor fund utilization", "investor-fund-utilization", "fund utilization"}
                else "summary"
            )
        elif raw_detail_mode not in {"summary", "detailed"}:
            raise ValidationError({"detail_mode": "Must be one of: summary, detailed."})
        else:
            detail_mode = raw_detail_mode

        export_format = (request.query_params.get("export_format") or "json").strip().lower()
        if export_format not in {"json", "xlsx"}:
            raise ValidationError({"export_format": "Must be one of: json, xlsx."})
        include_reversed = (request.query_params.get("include_reversed") or "").lower() in ("true", "1", "yes")

        payload = build_report(
            company=company,
            scope=scope,
            report_key=report_key,
            branch=branch,
            from_date=request.query_params.get("from_date"),
            to_date=request.query_params.get("to_date"),
            search=request.query_params.get("search") or "",
            entry_type=entry_type,
            investor_id=investor_id,
            detail_mode=detail_mode,
            include_reversed=include_reversed,
            page=page,
            page_size=page_size,
            export=export or export_format == "xlsx",
        )
        if export_format == "xlsx":
            sections = cap_export_sections(
                payload.get("sections")
                or [
                    {
                        "title": payload.get("name") or report_key,
                        "subtitle": payload.get("description") or "",
                        "columns": payload.get("columns") or [],
                        "rows": payload.get("rows") or [],
                        "totals": payload.get("totals"),
                    }
                ]
            )
            filters = payload.get("filters") or {}
            metadata = [
                {"label": "Branch Scope", "value": filters.get("branch_name", "All Branches")},
                {
                    "label": "Date Range",
                    "value": (
                        f"{filters.get('from_date') or 'Start'} to {filters.get('to_date') or 'Today'}"
                        if (filters.get("from_date") or filters.get("to_date"))
                        else "All Dates"
                    ),
                },
                {"label": "Records", "value": str((payload.get("pagination") or {}).get("total_count", len(payload.get("rows") or [])))},
            ]
            xlsx_bytes = build_excel_workbook(
                title=payload.get("name") or report_key,
                subtitle=payload.get("description") or "",
                company_name=company.name,
                metadata=metadata,
                kpis=payload.get("summary") or [],
                sections=sections,
            )
            safe_slug = "".join(ch if ch.isalnum() or ch in ("-", "_") else "-" for ch in (payload.get("report_key") or report_key)).strip("-") or "report"
            response = HttpResponse(
                xlsx_bytes,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            response["Content-Disposition"] = f'attachment; filename="{safe_slug}.xlsx"'
            return response
        return Response(payload, status=200)
