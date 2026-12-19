from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, connection, transaction
from django.db.models import F
from django.test import TestCase
from django.utils import timezone

from apps.accounting.models import AccountingEvent
from apps.accounts.tests.test_users import make_user
from apps.garage.models import LabourAttendance, LabourOvertime, LabourOvertimeRevision, LabourSalaryCreditApplication, LabourSalaryCreditChoice
from apps.garage.tests.test_labour_attendance_salary import LabourAttendanceAndSalaryTests


class LabourOvertimeTests(TestCase):
    def setUp(self):
        LabourAttendanceAndSalaryTests.setUp(self)
        self.today = timezone.localdate()
        result = self.client.post(
            f"{self.base}people/",
            {"branch_id": str(self.branch.pk), "name": "Worker", "wage_type": "DAILY", "wage_rate": "800.00"},
            format="json", HTTP_IDEMPOTENCY_KEY="ot-worker",
        )
        self.assertEqual(result.status_code, 201, result.data)
        self.person_id = result.data["id"]
        self.rate_url = f"{self.base}people/{self.person_id}/overtime-rate/"
        self.url = f"{self.base}people/{self.person_id}/overtime/"

    def attendance(self, status, key):
        return self.client.post(
            f"{self.base}attendance/bulk-mark/",
            {"attendance_date": str(self.today), "entries": [{"person_id": self.person_id, "status": status}]},
            format="json", HTTP_IDEMPOTENCY_KEY=key,
        )

    def post_overtime(self, key, *, url=None, **values):
        body = {"work_date": str(self.today), "hours": "2.00", "hourly_rate": "150.00", "expected_version": 0}
        body.update(values)
        return self.client.post(url or self.url, body, format="json", HTTP_IDEMPOTENCY_KEY=key)

    def test_attendance_required_multiple_entries_salary_and_correction(self):
        self.assertEqual(self.post_overtime("no-attendance").status_code, 400)
        self.assertEqual(self.attendance("PRESENT", "mark-present").status_code, 200)
        first = self.post_overtime("first")
        second = self.post_overtime("second", hours="1.00", hourly_rate="100.00")
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 201, second.data)
        self.assertEqual(first.data["earned_amount"], "300.00")
        summary = self.client.get(f"{self.base}salary-summary/")
        self.assertEqual(summary.status_code, 200)
        worker = next(row for row in summary.data["workers"] if row["id"] == self.person_id)
        self.assertEqual(worker["earned_total"], "1200.00")
        self.assertEqual(worker["overtime_earned"], "400.00")
        self.assertEqual(self.attendance("ABSENT", "absence-blocked").status_code, 409)
        edit_url = f"{self.url}{first.data['id']}/"
        corrected = self.post_overtime("edit", url=edit_url, hours="1.00", expected_version=1)
        self.assertEqual(corrected.status_code, 200, corrected.data)
        self.assertEqual(corrected.data["earned_amount"], "150.00")
        self.assertEqual(LabourOvertimeRevision.objects.filter(overtime_id=first.data["id"]).count(), 2)
        stale = self.post_overtime("stale", url=edit_url, expected_version=1)
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(
            LabourAttendance.objects.get(person_id=self.person_id, attendance_date=self.today).status, "PRESENT",
        )

    def test_owner_can_set_rate_and_add_overtime_without_other_write_access(self):
        self.assertEqual(self.attendance("HALF_DAY", "mark-half").status_code, 200)
        owner = make_user("overtime-owner", role="owner", tenant=self.company)
        self.client.force_authenticate(owner)
        rate = self.client.post(
            self.rate_url, {"effective_on": str(self.today), "hourly_rate": "175.00", "expected_version": 0},
            format="json", HTTP_IDEMPOTENCY_KEY="owner-rate",
        )
        self.assertEqual(rate.status_code, 200, rate.data)
        self.assertEqual(self.client.get(self.rate_url, {"date": str(self.today)}).data["hourly_rate"], "175.00")
        updated_rate = self.client.post(
            self.rate_url, {"effective_on": str(self.today), "hourly_rate": "180.00", "expected_version": 1},
            format="json", HTTP_IDEMPOTENCY_KEY="owner-rate-edit",
        )
        self.assertEqual(updated_rate.status_code, 200, updated_rate.data)
        self.assertEqual(updated_rate.data["hourly_rate"], "180.00")
        stale_rate = self.client.post(
            self.rate_url, {"effective_on": str(self.today), "hourly_rate": "190.00", "expected_version": 1},
            format="json", HTTP_IDEMPOTENCY_KEY="owner-rate-stale",
        )
        self.assertEqual(stale_rate.status_code, 409)
        entry = self.post_overtime("owner-entry", hourly_rate="175.00")
        self.assertEqual(entry.status_code, 201, entry.data)
        self.assertEqual(entry.data["earned_amount"], "350.00")
        corrected = self.post_overtime(
            "owner-edit", url=f"{self.url}{entry.data['id']}/",
            hours="1.00", hourly_rate="175.00", expected_version=1,
        )
        self.assertEqual(corrected.status_code, 200, corrected.data)
        self.assertEqual(corrected.data["earned_amount"], "175.00")
        payment = self.client.post(
            f"{self.base}people/{self.person_id}/payments/",
            {"account_id": str(self.account.pk), "amount": "10.00", "effective_at": timezone.now().isoformat()},
            format="json", HTTP_IDEMPOTENCY_KEY="owner-payment-denied",
        )
        self.assertEqual(payment.status_code, 403)

    def test_direct_sql_cannot_mark_absence_with_overtime(self):
        self.assertEqual(self.attendance("PRESENT", "present-sql").status_code, 200)
        self.assertEqual(self.post_overtime("ot-sql").status_code, 201)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabourAttendance.objects.filter(person_id=self.person_id, attendance_date=self.today).update(
                status="ABSENT", revision_version=F("revision_version") + 1,
            )
        self.assertEqual(LabourOvertime.objects.get(person_id=self.person_id).earned_amount, Decimal("300.00"))

    def test_reduction_after_payment_requires_salary_credit_review(self):
        self.assertEqual(self.attendance("PRESENT", "present-paid").status_code, 200)
        entry = self.post_overtime("overtime-paid")
        self.assertEqual(entry.status_code, 201, entry.data)
        payment = self.client.post(
            f"{self.base}people/{self.person_id}/payments/",
            {"account_id": str(self.account.pk), "amount": "1100.00", "effective_at": timezone.now().isoformat()},
            format="json", HTTP_IDEMPOTENCY_KEY="paid-in-full",
        )
        self.assertEqual(payment.status_code, 201, payment.data)
        change = self.post_overtime(
            "paid-reduction", url=f"{self.url}{entry.data['id']}/", hours="1.00", expected_version=1,
        )
        self.assertEqual(change.status_code, 409)
        self.assertEqual(LabourOvertime.objects.get(pk=entry.data["id"]).earned_amount, Decimal("300.00"))

    def test_paid_reduction_can_hold_credit_without_offsetting_new_earnings(self):
        self.assertEqual(self.attendance("PRESENT", "present-open-credit").status_code, 200)
        entry = self.post_overtime("open-credit-entry")
        self.assertEqual(entry.status_code, 201, entry.data)
        payment = self.client.post(
            f"{self.base}people/{self.person_id}/payments/",
            {"account_id": str(self.account.pk), "amount": "1100.00", "effective_at": timezone.now().isoformat()},
            format="json", HTTP_IDEMPOTENCY_KEY="open-credit-payment",
        )
        self.assertEqual(payment.status_code, 201, payment.data)
        edit_url = f"{self.url}{entry.data['id']}/"
        payload = {"work_date": str(self.today), "hours": "1.00", "hourly_rate": "150.00", "expected_version": 1}
        preview = self.client.post(f"{edit_url}credit-preview/", payload, format="json")
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertEqual(preview.data["paid_total"], "1100.00")
        self.assertEqual(preview.data["additional_credit"], "150.00")
        owner = make_user("credit-owner", role="owner", tenant=self.company)
        self.client.force_authenticate(owner)
        denied = self.client.post(
            edit_url, {**payload, "credit_choice": "OPEN", "credit_preview_token": preview.data["token"]},
            format="json", HTTP_IDEMPOTENCY_KEY="owner-credit-denied",
        )
        self.assertEqual(denied.status_code, 403)
        self.client.force_authenticate(self.actor)
        result = self.client.post(
            edit_url, {**payload, "credit_choice": "OPEN", "credit_preview_token": preview.data["token"]},
            format="json", HTTP_IDEMPOTENCY_KEY="hold-credit",
        )
        self.assertEqual(result.status_code, 200, result.data)
        replay = self.client.post(
            edit_url, {**payload, "credit_choice": "OPEN", "credit_preview_token": preview.data["token"]},
            format="json", HTTP_IDEMPOTENCY_KEY="hold-credit",
        )
        self.assertEqual(replay.status_code, 200, replay.data)
        self.assertEqual(LabourSalaryCreditChoice.objects.filter(person_id=self.person_id).count(), 1)
        self.assertEqual(LabourSalaryCreditChoice.objects.get(person_id=self.person_id).amount, Decimal("150.00"))
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabourSalaryCreditChoice.objects.filter(person_id=self.person_id).update(amount=Decimal("1.00"))
        summary = self.client.get(f"{self.base}salary-summary/")
        worker = next(row for row in summary.data["workers"] if row["id"] == self.person_id)
        self.assertEqual(worker["balance_due"], "0.00")
        self.assertEqual(worker["open_salary_credit"], "150.00")
        added = self.post_overtime("new-earnings", hours="2.00", hourly_rate="100.00")
        self.assertEqual(added.status_code, 201, added.data)
        worker = next(row for row in self.client.get(f"{self.base}salary-summary/").data["workers"] if row["id"] == self.person_id)
        self.assertEqual(worker["balance_due"], "200.00")
        self.assertEqual(worker["open_salary_credit"], "150.00")
        credits_url = f"{self.base}people/{self.person_id}/salary-credits/"
        credits = self.client.get(credits_url)
        self.assertEqual(credits.status_code, 200)
        credit_id = credits.data["results"][0]["id"]
        apply_url = f"{credits_url}{credit_id}/apply/"
        owner = make_user("credit-application-owner", role="owner", tenant=self.company)
        self.client.force_authenticate(owner)
        self.assertEqual(self.client.get(apply_url).status_code, 403)
        self.client.force_authenticate(self.actor)
        preview = self.client.get(apply_url)
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertEqual(preview.data["after_balance"], "50.00")
        self.assertEqual(self.post_overtime("credit-preview-change", hours="1.00", hourly_rate="10.00").status_code, 201)
        stale = self.client.post(apply_url, {"token": preview.data["token"]}, format="json", HTTP_IDEMPOTENCY_KEY="credit-stale")
        self.assertEqual(stale.status_code, 409)
        fresh = self.client.get(apply_url)
        events_before = AccountingEvent.objects.count()
        applied = self.client.post(apply_url, {"token": fresh.data["token"]}, format="json", HTTP_IDEMPOTENCY_KEY="credit-apply")
        self.assertEqual(applied.status_code, 200, applied.data)
        self.assertEqual(applied.data["balance_due"], "60.00")
        self.assertEqual(applied.data["open_salary_credit"], "0.00")
        replay = self.client.post(apply_url, {"token": fresh.data["token"]}, format="json", HTTP_IDEMPOTENCY_KEY="credit-apply")
        self.assertEqual(replay.status_code, 200, replay.data)
        self.assertEqual(LabourSalaryCreditApplication.objects.count(), 1)
        self.assertEqual(AccountingEvent.objects.count(), events_before)
        self.assertEqual(self.client.get(credits_url).data["count"], 0)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabourSalaryCreditApplication.objects.filter(credit_id=credit_id).delete()

    def test_paid_reduction_can_credit_next_salary_and_rejects_stale_preview(self):
        self.assertEqual(self.attendance("PRESENT", "present-next-credit").status_code, 200)
        entry = self.post_overtime("next-credit-entry")
        self.assertEqual(entry.status_code, 201, entry.data)
        payment = self.client.post(
            f"{self.base}people/{self.person_id}/payments/",
            {"account_id": str(self.account.pk), "amount": "1100.00", "effective_at": timezone.now().isoformat()},
            format="json", HTTP_IDEMPOTENCY_KEY="next-credit-payment",
        )
        self.assertEqual(payment.status_code, 201, payment.data)
        edit_url = f"{self.url}{entry.data['id']}/"
        payload = {"work_date": str(self.today), "hours": "1.00", "hourly_rate": "150.00", "expected_version": 1}
        preview = self.client.post(f"{edit_url}credit-preview/", payload, format="json")
        self.assertEqual(preview.status_code, 200, preview.data)
        added = self.post_overtime("after-preview", hours="1.00", hourly_rate="10.00")
        self.assertEqual(added.status_code, 201, added.data)
        stale = self.client.post(
            edit_url, {**payload, "credit_choice": "NEXT_SALARY", "credit_preview_token": preview.data["token"]},
            format="json", HTTP_IDEMPOTENCY_KEY="stale-credit",
        )
        self.assertEqual(stale.status_code, 409)
        fresh = self.client.post(f"{edit_url}credit-preview/", payload, format="json")
        result = self.client.post(
            edit_url, {**payload, "credit_choice": "NEXT_SALARY", "credit_preview_token": fresh.data["token"]},
            format="json", HTTP_IDEMPOTENCY_KEY="next-credit",
        )
        self.assertEqual(result.status_code, 200, result.data)
        worker = next(row for row in self.client.get(f"{self.base}salary-summary/").data["workers"] if row["id"] == self.person_id)
        self.assertEqual(worker["balance_due"], "-140.00")
        self.assertEqual(worker["open_salary_credit"], "0.00")
        next_credit = LabourSalaryCreditChoice.objects.get(person_id=self.person_id)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabourSalaryCreditApplication.objects.create(
                credit=next_credit, actor=self.actor, module_revision=self.labour_rev,
            )
    def test_direct_overtime_change_requires_matching_history(self):
        self.assertEqual(self.attendance("PRESENT", "present-history").status_code, 200)
        entry = self.post_overtime("overtime-history")
        self.assertEqual(entry.status_code, 201, entry.data)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabourOvertime.objects.filter(pk=entry.data["id"]).update(
                hours=Decimal("1.00"), earned_amount=Decimal("150.00"), version=F("version") + 1,
            )
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS labour_overtime_revision_required IMMEDIATE")
        self.assertEqual(LabourOvertime.objects.get(pk=entry.data["id"]).version, 1)

    def test_paid_absence_does_not_remove_overtime_without_credit_review(self):
        self.assertEqual(self.attendance("PRESENT", "present-absence-paid").status_code, 200)
        entry = self.post_overtime("overtime-absence-paid")
        self.assertEqual(entry.status_code, 201, entry.data)
        payment = self.client.post(
            f"{self.base}people/{self.person_id}/payments/",
            {"account_id": str(self.account.pk), "amount": "1100.00", "effective_at": timezone.now().isoformat()},
            format="json", HTTP_IDEMPOTENCY_KEY="paid-before-absence",
        )
        self.assertEqual(payment.status_code, 201, payment.data)
        preview = self.client.get(f"{self.base}attendance/absence-preview/", {"date": str(self.today), "person_id": self.person_id})
        self.assertEqual(preview.status_code, 200, preview.data)
        result = self.client.post(
            f"{self.base}attendance/bulk-mark/",
            {"attendance_date": str(self.today), "entries": [{"person_id": self.person_id, "status": "ABSENT",
             "remove_linked_work_token": preview.data["results"][0]["token"]}]},
            format="json", HTTP_IDEMPOTENCY_KEY="absence-paid-confirm",
        )
        self.assertEqual(result.status_code, 400)
        self.assertFalse(LabourOvertime.objects.get(pk=entry.data["id"]).is_void)
        self.assertEqual(LabourAttendance.objects.get(person_id=self.person_id, attendance_date=self.today).status, "PRESENT")
        confirmed = self.client.post(
            f"{self.base}attendance/bulk-mark/",
            {"attendance_date": str(self.today), "entries": [{"person_id": self.person_id, "status": "ABSENT",
             "remove_linked_work_token": preview.data["results"][0]["token"], "salary_credit_choice": "OPEN"}]},
            format="json", HTTP_IDEMPOTENCY_KEY="absence-paid-open",
        )
        self.assertEqual(confirmed.status_code, 200, confirmed.data)
        self.assertTrue(LabourOvertime.objects.get(pk=entry.data["id"]).is_void)
        worker = next(row for row in self.client.get(f"{self.base}salary-summary/").data["workers"] if row["id"] == self.person_id)
        self.assertEqual(worker["balance_due"], "0.00")
        self.assertEqual(worker["open_salary_credit"], "1100.00")

    def test_paid_absence_without_linked_work_can_credit_next_salary(self):
        self.assertEqual(self.attendance("PRESENT", "present-paid-no-work").status_code, 200)
        payment = self.client.post(
            f"{self.base}people/{self.person_id}/payments/",
            {"account_id": str(self.account.pk), "amount": "800.00", "effective_at": timezone.now().isoformat()},
            format="json", HTTP_IDEMPOTENCY_KEY="paid-no-work",
        )
        self.assertEqual(payment.status_code, 201, payment.data)
        self.assertEqual(self.attendance("ABSENT", "absence-no-review").status_code, 409)
        preview = self.client.get(f"{self.base}attendance/absence-preview/", {"date": str(self.today), "person_id": self.person_id})
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertEqual(preview.data["results"][0]["salary"]["additional_credit"], "800.00")
        result = self.client.post(
            f"{self.base}attendance/bulk-mark/",
            {"attendance_date": str(self.today), "entries": [{"person_id": self.person_id, "status": "ABSENT",
             "remove_linked_work_token": preview.data["results"][0]["token"], "salary_credit_choice": "NEXT_SALARY"}]},
            format="json", HTTP_IDEMPOTENCY_KEY="absence-next-credit",
        )
        self.assertEqual(result.status_code, 200, result.data)
        worker = next(row for row in self.client.get(f"{self.base}salary-summary/").data["workers"] if row["id"] == self.person_id)
        self.assertEqual(worker["balance_due"], "-800.00")
        self.assertEqual(worker["open_salary_credit"], "0.00")

    def test_paid_half_day_correction_requires_review_and_records_choice(self):
        self.assertEqual(self.attendance("PRESENT", "present-paid-half").status_code, 200)
        payment = self.client.post(
            f"{self.base}people/{self.person_id}/payments/",
            {"account_id": str(self.account.pk), "amount": "800.00", "effective_at": timezone.now().isoformat()},
            format="json", HTTP_IDEMPOTENCY_KEY="half-payment",
        )
        self.assertEqual(payment.status_code, 201, payment.data)
        change = {"attendance_date": str(self.today), "entries": [{
            "person_id": self.person_id, "status": "HALF_DAY", "expected_revision_version": 1,
        }]}
        denied = self.client.post(f"{self.base}attendance/bulk-mark/", change, format="json", HTTP_IDEMPOTENCY_KEY="half-without-review")
        self.assertEqual(denied.status_code, 409)
        preview = self.client.post(f"{self.base}attendance/salary-preview/", change, format="json")
        self.assertEqual(preview.status_code, 200, preview.data)
        row = preview.data["results"][0]
        self.assertTrue(row["requires_review"])
        self.assertEqual(row["salary"]["additional_credit"], "400.00")
        change["entries"][0].update({"salary_review_token": row["token"], "salary_credit_choice": "OPEN"})
        result = self.client.post(f"{self.base}attendance/bulk-mark/", change, format="json", HTTP_IDEMPOTENCY_KEY="half-reviewed")
        self.assertEqual(result.status_code, 200, result.data)
        worker = next(row for row in self.client.get(f"{self.base}salary-summary/").data["workers"] if row["id"] == self.person_id)
        self.assertEqual(worker["earned_total"], "400.00")
        self.assertEqual(worker["balance_due"], "0.00")
        self.assertEqual(worker["open_salary_credit"], "400.00")

    def test_checkin_paid_correction_requires_review_and_saves_credit(self):
        self.assertEqual(self.attendance("PRESENT", "checkin-paid-present").status_code, 200)
        payment = self.client.post(
            f"{self.base}people/{self.person_id}/payments/",
            {"account_id": str(self.account.pk), "amount": "800.00", "effective_at": timezone.now().isoformat()},
            format="json", HTTP_IDEMPOTENCY_KEY="checkin-paid-payment",
        )
        self.assertEqual(payment.status_code, 201, payment.data)
        change = {"person_id": self.person_id, "attendance_date": str(self.today), "action": "MARK",
                  "status": "HALF_DAY", "expected_revision_version": 1}
        denied = self.client.post(f"{self.base}attendance/check-in/", change, format="json", HTTP_IDEMPOTENCY_KEY="checkin-unreviewed")
        self.assertEqual(denied.status_code, 409, denied.content)
        preview = self.client.post(f"{self.base}attendance/check-in/salary-preview/", change, format="json")
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertTrue(preview.data["requires_review"])
        self.assertEqual(preview.data["additional_credit"], "400.00")
        change.update({"salary_review_token": preview.data["token"], "salary_credit_choice": "OPEN"})
        saved = self.client.post(f"{self.base}attendance/check-in/", change, format="json", HTTP_IDEMPOTENCY_KEY="checkin-reviewed")
        self.assertEqual(saved.status_code, 200, saved.data)
        replay = self.client.post(f"{self.base}attendance/check-in/", change, format="json", HTTP_IDEMPOTENCY_KEY="checkin-reviewed")
        self.assertEqual(replay.status_code, 200, replay.data)
        self.assertEqual(LabourSalaryCreditChoice.objects.filter(person_id=self.person_id).count(), 1)
        worker = next(row for row in self.client.get(f"{self.base}salary-summary/").data["workers"] if row["id"] == self.person_id)
        self.assertEqual(worker["open_salary_credit"], "400.00")

    def test_checkin_review_binds_the_checkout_time_and_stale_salary(self):
        self.assertEqual(self.attendance("PRESENT", "checkout-paid-present").status_code, 200)
        payment = self.client.post(
            f"{self.base}people/{self.person_id}/payments/",
            {"account_id": str(self.account.pk), "amount": "800.00", "effective_at": timezone.now().isoformat()},
            format="json", HTTP_IDEMPOTENCY_KEY="checkout-paid-payment",
        )
        self.assertEqual(payment.status_code, 201, payment.data)
        change = {"person_id": self.person_id, "attendance_date": str(self.today), "action": "CHECK_OUT",
                  "status": "HALF_DAY", "expected_revision_version": 1}
        preview = self.client.post(f"{self.base}attendance/check-in/salary-preview/", change, format="json")
        self.assertEqual(preview.status_code, 200, preview.data)
        change.update({"check_out_at": (timezone.now() - timedelta(hours=1)).isoformat(),
                       "salary_review_token": preview.data["token"], "salary_credit_choice": "NEXT_SALARY"})
        altered = self.client.post(f"{self.base}attendance/check-in/", change, format="json", HTTP_IDEMPOTENCY_KEY="checkout-altered")
        self.assertEqual(altered.status_code, 409, altered.content)
        change["check_out_at"] = preview.data["check_out_at"]
        overtime = self.post_overtime("checkout-new-overtime", hours="1.00", hourly_rate="100.00")
        self.assertEqual(overtime.status_code, 201, overtime.data)
        stale = self.client.post(f"{self.base}attendance/check-in/", change, format="json", HTTP_IDEMPOTENCY_KEY="checkout-stale")
        self.assertEqual(stale.status_code, 409, stale.content)
        review_body = {key: value for key, value in change.items() if key not in ("salary_review_token", "salary_credit_choice")}
        updated = self.client.post(f"{self.base}attendance/check-in/salary-preview/", review_body, format="json")
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data["additional_credit"], "300.00")
        change["salary_review_token"] = updated.data["token"]
        saved = self.client.post(f"{self.base}attendance/check-in/", change, format="json", HTTP_IDEMPOTENCY_KEY="checkout-reviewed")
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual(saved.data["earned_amount"], "400.00")

    def test_attendance_salary_preview_cannot_be_reused_for_different_status(self):
        self.assertEqual(self.attendance("PRESENT", "present-status-token").status_code, 200)
        payment = self.client.post(
            f"{self.base}people/{self.person_id}/payments/",
            {"account_id": str(self.account.pk), "amount": "800.00", "effective_at": timezone.now().isoformat()},
            format="json", HTTP_IDEMPOTENCY_KEY="status-token-payment",
        )
        self.assertEqual(payment.status_code, 201, payment.data)
        change = {"attendance_date": str(self.today), "entries": [{
            "person_id": self.person_id, "status": "HALF_DAY", "expected_revision_version": 1,
        }]}
        preview = self.client.post(f"{self.base}attendance/salary-preview/", change, format="json")
        self.assertEqual(preview.status_code, 200, preview.data)
        change["entries"][0].update({
            "status": "PRESENT", "salary_review_token": preview.data["results"][0]["token"],
            "salary_credit_choice": "OPEN",
        })
        result = self.client.post(f"{self.base}attendance/bulk-mark/", change, format="json", HTTP_IDEMPOTENCY_KEY="wrong-status-token")
        self.assertEqual(result.status_code, 409)
        self.assertEqual(LabourAttendance.objects.get(person_id=self.person_id, attendance_date=self.today).status, "PRESENT")

    def test_unpaid_overtime_can_be_removed_with_absence_without_vehicle_module(self):
        self.assertEqual(self.attendance("PRESENT", "present-absence-unpaid").status_code, 200)
        entry = self.post_overtime("overtime-absence-unpaid")
        self.assertEqual(entry.status_code, 201, entry.data)
        preview = self.client.get(f"{self.base}attendance/absence-preview/", {"date": str(self.today), "person_id": self.person_id})
        self.assertEqual(preview.status_code, 200, preview.data)
        result = self.client.post(
            f"{self.base}attendance/bulk-mark/",
            {"attendance_date": str(self.today), "entries": [{"person_id": self.person_id, "status": "ABSENT",
             "remove_linked_work_token": preview.data["results"][0]["token"]}]},
            format="json", HTTP_IDEMPOTENCY_KEY="absence-unpaid-confirm",
        )
        self.assertEqual(result.status_code, 200, result.data)
        self.assertTrue(LabourOvertime.objects.get(pk=entry.data["id"]).is_void)
        self.assertEqual(LabourAttendance.objects.get(person_id=self.person_id, attendance_date=self.today).status, "ABSENT")
