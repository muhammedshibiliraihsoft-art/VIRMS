from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.tenants import commands
from apps.tenants.models import Branch, Tenant
from apps.tenants.selectors import visible_branches, visible_companies
from apps.tenants.serializers import (
    BranchCreateSerializer,
    BranchSummarySerializer,
    TenantSummarySerializer,
)


class TenantScopeMixin:
    serializer_class = TenantSummarySerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return visible_companies(self.request.user)


class TenantList(TenantScopeMixin, ListAPIView):
    pass


class TenantDetail(TenantScopeMixin, RetrieveAPIView):
    pass


class CompanyBranchScopeMixin:
    serializer_class = BranchSummarySerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return visible_branches(self.request.user, self.kwargs["company_id"]).only(
            "id", "tenant_id", "name"
        )


class CompanyBranchList(CompanyBranchScopeMixin, ListAPIView):
    def post(self, request, company_id):
        company = Tenant.objects.filter(pk=company_id, is_active=True).first()
        if company is None:
            raise NotFound("Company not found.")
        serializer = BranchCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            branch = commands.create_branch(
                actor=request.user,
                company=company,
                name=serializer.validated_data["name"],
            )
        except DjangoValidationError as exc:
            detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
            raise ValidationError(detail) from exc
        except IntegrityError as exc:
            raise ValidationError(
                {"name": "A Branch with this name already exists in this Company."}
            ) from exc
        return Response(
            BranchSummarySerializer(branch).data,
            status=status.HTTP_201_CREATED,
        )


class CompanyBranchDetail(CompanyBranchScopeMixin, RetrieveAPIView):
    queryset = Branch.objects.none()

    def delete(self, request, company_id, pk):
        company = Tenant.objects.filter(pk=company_id, is_active=True).first()
        if company is None:
            raise NotFound("Company not found.")
        try:
            commands.delete_branch(
                actor=request.user,
                company=company,
                branch_id=pk,
            )
        except LookupError as exc:
            raise NotFound("Branch not found.") from exc
        except DjangoValidationError as exc:
            detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
            raise ValidationError(detail) from exc
        return Response(status=status.HTTP_204_NO_CONTENT)
