"""Bagian web yang mengikuti MidTermDesign: ulasan di detail barang dan metrik dashboard admin."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from items.models import Item
from loans.models import LoanRequest
from review.models import Report, Review
from review.tests.test_review_models import ReviewTestMixin

User = get_user_model()


class ItemDetailReviewsTest(ReviewTestMixin, TestCase):
    def detail(self):
        return self.client.get(reverse("items:detail", args=[self.item.pk]))

    def test_shows_borrower_reviews_with_average(self):
        self.make_review(rating=4, comment="Barang bersih dan pemilik tepat waktu.")
        response = self.detail()
        self.assertContains(response, "Ulasan Peminjam Sebelumnya")
        self.assertContains(response, "Barang bersih dan pemilik tepat waktu.")
        self.assertContains(response, "4.0 / 5.0")
        self.assertContains(response, self.borrower.username)

    def test_excludes_hidden_and_lender_reviews(self):
        self.make_review(comment="Ulasan yang disembunyikan admin.", is_hidden=True)
        self.make_review(
            loan=self.make_loan(), reviewer=self.lender, comment="Peminjam sangat sopan."
        )
        response = self.detail()
        self.assertNotContains(response, "Ulasan yang disembunyikan admin.")
        self.assertNotContains(response, "Peminjam sangat sopan.")
        self.assertContains(response, "Belum ada ulasan untuk barang ini.")

    def test_reviews_of_other_items_not_shown(self):
        other = Item.objects.create(
            owner=self.lender, name="Tenda Dome", description="Tenda dome empat orang lengkap.",
            category=Item.Category.OUTDOOR, condition=Item.Condition.GOOD,
        )
        self.make_review(loan=self.make_loan(item=other), comment="Ulasan untuk tenda.")
        self.assertNotContains(self.detail(), "Ulasan untuk tenda.")


class AdminDashboardMetricsTest(ReviewTestMixin, TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            username="dashboard_staff", password="PasswordTest123.", is_staff=True
        )
        self.client.force_login(self.staff)

    def test_shows_platform_metrics_and_recent_loans(self):
        self.make_loan(status=LoanRequest.Status.BORROWED)
        Report.objects.create(
            reporter=self.borrower, target_user=self.lender, reason=Report.Reason.OTHER,
            description="Deskripsi laporan yang cukup panjang untuk valid.",
        )
        response = self.client.get(reverse("review:report_list"))
        self.assertContains(response, "Moderasi &amp; Metrik Platform")
        metrics = response.context["platform_metrics"]
        self.assertEqual(metrics["users"], User.objects.filter(is_active=True).count())
        self.assertEqual(metrics["items"], Item.objects.count())
        self.assertEqual(
            metrics["active_loans"],
            LoanRequest.objects.filter(status=LoanRequest.Status.BORROWED).count(),
        )
        self.assertEqual(
            metrics["pending_reports"], Report.objects.filter(status=Report.Status.PENDING).count()
        )
        self.assertContains(response, "Transaksi Terbaru")
        self.assertContains(response, self.item.name)

    def test_htmx_filter_returns_list_only(self):
        response = self.client.get(reverse("review:report_list"), HTTP_HX_REQUEST="true")
        self.assertNotContains(response, "Transaksi Terbaru")
