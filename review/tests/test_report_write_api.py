from datetime import date, timedelta

from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from loans.models import LoanRequest
from review.models import Report
from review.tests.test_models import VALID_DESCRIPTION, ReportTestMixin


class ReportAPITestCase(ReportTestMixin, TestCase):
    def setUp(self):
        self.api = APIClient()
        self.login(self.reporter)

    def login(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.api.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    def make_loan(self, borrower=None, status=LoanRequest.Status.COMPLETED):
        return LoanRequest.objects.create(
            borrower=borrower or self.reporter,
            item=self.item,
            start_date=date.today() - timedelta(days=7),
            due_date=date.today() - timedelta(days=2),
            status=status,
        )


class ReportCreateAPITest(ReportAPITestCase):
    url = "/api/review/reports/"

    def payload(self, **kwargs):
        data = {
            "target_type": "item",
            "target_id": str(self.item.pk),
            "reason": Report.Reason.ITEM_MISMATCH,
            "description": VALID_DESCRIPTION,
        }
        data.update(kwargs)
        return data

    def test_creates_item_report(self):
        response = self.api.post(self.url, self.payload(), format="json")

        self.assertEqual(response.status_code, 201)
        report = Report.objects.get(pk=response.json()["id"])
        self.assertEqual(report.reporter, self.reporter)
        self.assertEqual(report.target_item, self.item)
        self.assertEqual(report.status, Report.Status.PENDING)
        self.assertEqual(response.json()["target_label"], self.item.name)
        self.assertEqual(response.json()["reason_label"], Report.Reason.ITEM_MISMATCH.label)
        self.assertTrue(response.json()["can_edit"])

    def test_creates_user_and_loan_reports(self):
        loan = self.make_loan()
        cases = (("user", self.other.username, "target_user"), ("loan", str(loan.pk), "target_loan"))
        for target_type, target_id, field in cases:
            with self.subTest(target_type=target_type):
                response = self.api.post(
                    self.url, self.payload(target_type=target_type, target_id=target_id), format="json"
                )
                self.assertEqual(response.status_code, 201)
                report = Report.objects.get(pk=response.json()["id"])
                self.assertIsNotNone(getattr(report, f"{field}_id"))

    def test_short_description_returns_400(self):
        response = self.api.post(self.url, self.payload(description="Terlalu pendek"), format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("description", response.json())
        self.assertFalse(Report.objects.exists())

    def test_invalid_reason_or_target_type_returns_400(self):
        for field, value in (("reason", "spam"), ("target_type", "review")):
            with self.subTest(field=field):
                response = self.api.post(self.url, self.payload(**{field: value}), format="json")
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.json())

    def test_unknown_target_returns_400(self):
        for target_type, target_id in (("item", "999999"), ("user", "tidak-ada"), ("loan", "bukan-uuid")):
            with self.subTest(target_type=target_type):
                response = self.api.post(
                    self.url, self.payload(target_type=target_type, target_id=target_id), format="json"
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn("target_id", response.json())

    def test_cannot_report_self_or_own_item(self):
        self.login(self.owner)
        own_item = self.api.post(self.url, self.payload(), format="json")
        self_user = self.api.post(
            self.url, self.payload(target_type="user", target_id=self.owner.username), format="json"
        )
        self.assertEqual(own_item.status_code, 400)
        self.assertEqual(self_user.status_code, 400)
        self.assertFalse(Report.objects.exists())

    def test_loan_report_requires_party_and_reportable_status(self):
        pending = self.make_loan(status=LoanRequest.Status.PENDING)
        strangers = self.make_loan(borrower=self.other)
        for loan in (pending, strangers):
            with self.subTest(status=loan.status):
                response = self.api.post(
                    self.url, self.payload(target_type="loan", target_id=str(loan.pk)), format="json"
                )
                self.assertEqual(response.status_code, 400)
        self.assertFalse(Report.objects.exists())

    def test_second_active_report_for_same_target_returns_400(self):
        self.make_report()
        response = self.api.post(self.url, self.payload(), format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Report.objects.count(), 1)


class ReportDetailAPITest(ReportAPITestCase):
    def setUp(self):
        super().setUp()
        self.report = self.make_report()
        self.url = f"/api/review/reports/{self.report.pk}/"

    def test_reporter_reads_report(self):
        response = self.api.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], str(self.report.pk))

    def test_reporter_updates_pending_report(self):
        new_description = "Barang yang datang ternyata rusak di bagian kabel."
        response = self.api.patch(
            self.url, {"reason": Report.Reason.ITEM_DAMAGED, "description": new_description}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.report.refresh_from_db()
        self.assertEqual(self.report.reason, Report.Reason.ITEM_DAMAGED)
        self.assertEqual(self.report.description, new_description)

    def test_update_cannot_change_target_or_status(self):
        response = self.api.patch(
            self.url, {"status": Report.Status.RESOLVED, "target_type": "user"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, Report.Status.PENDING)
        self.assertEqual(self.report.target_item, self.item)

    def test_reporter_cancels_pending_report(self):
        self.assertEqual(self.api.delete(self.url).status_code, 204)
        self.assertFalse(Report.objects.filter(pk=self.report.pk).exists())

    def test_reviewed_report_is_read_only(self):
        self.report.transition_to(Report.Status.REVIEWING)
        self.assertEqual(self.api.get(self.url).status_code, 200)
        self.assertEqual(self.api.patch(self.url, {"reason": "other"}, format="json").status_code, 403)
        self.assertEqual(self.api.delete(self.url).status_code, 403)
        self.assertTrue(Report.objects.filter(pk=self.report.pk).exists())

    def test_other_users_get_404(self):
        self.login(self.other)
        self.assertEqual(self.api.get(self.url).status_code, 404)
        self.assertEqual(self.api.delete(self.url).status_code, 404)


class ReportChoicesAPITest(ReportAPITestCase):
    def test_lists_reasons_and_statuses(self):
        response = self.api.get("/api/review/reports/choices/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            {"value": "item_mismatch", "label": "Barang tidak sesuai deskripsi"}, response.json()["reasons"]
        )
        self.assertEqual([row["value"] for row in response.json()["statuses"]], Report.Status.values)
