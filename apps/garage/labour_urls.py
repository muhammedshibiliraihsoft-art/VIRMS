from django.urls import path
from apps.garage.views import (
    LabourAttendanceCheckInView,
    LabourBulkAttendanceView,
    LabourDailyAttendanceView,
    LabourPaymentCorrectionView,
    LabourPaymentView,
    LabourPersonAttendanceView,
    LabourPersonDetailView,
    LabourPersonListCreateView,
    LabourSalarySummaryView,
    LabourStatusView,
)

urlpatterns = [
    path("people/", LabourPersonListCreateView.as_view(), name="person-list-create"),
    path("people/<uuid:person_id>/", LabourPersonDetailView.as_view(), name="person-detail"),
    path("people/<uuid:person_id>/status/", LabourStatusView.as_view(), name="person-status"),
    path("people/<uuid:person_id>/attendance/", LabourPersonAttendanceView.as_view(), name="person-attendance"),
    path("people/<uuid:person_id>/payments/", LabourPaymentView.as_view(), name="person-payments"),
    path("people/<uuid:person_id>/payments/<uuid:payment_id>/corrections/", LabourPaymentCorrectionView.as_view(), name="payment-corrections"),
    path("attendance/", LabourDailyAttendanceView.as_view(), name="attendance-daily"),
    path("attendance/bulk-mark/", LabourBulkAttendanceView.as_view(), name="attendance-bulk-mark"),
    path("attendance/check-in/", LabourAttendanceCheckInView.as_view(), name="attendance-check-in"),
    path("salary-summary/", LabourSalarySummaryView.as_view(), name="salary-summary"),
]
