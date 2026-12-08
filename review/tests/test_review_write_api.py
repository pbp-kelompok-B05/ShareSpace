from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from loans.models import LoanRequest
from review.models import Review
from review.tests.test_review_models import ReviewTestMixin


class ReviewAPITestCase(ReviewTestMixin, TestCase):
    """Klien API dengan token DRF, sama seperti aplikasi Flutter."""

    def setUp(self):
        self.api = APIClient()
        self.login(self.borrower)

    def login(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        self.api.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")


class TokenAuthenticationTest(ReviewAPITestCase):
    def test_read_endpoints_accept_token(self):
        for url in (
            "/api/review/reports/",
            f"/api/review/users/{self.lender.username}/reviews/",
            f"/api/review/users/{self.lender.username}/reputation/",
        ):
            with self.subTest(url=url):
                self.assertEqual(self.api.get(url).status_code, 200)

    def test_anonymous_request_returns_401(self):
        self.api.credentials()
        response = self.api.get("/api/review/reviews/mine/")
        self.assertEqual(response.status_code, 401)
        self.assertIn("detail", response.json())


class MyReviewListAPITest(ReviewAPITestCase):
    url = "/api/review/reviews/mine/"

    def test_written_tab_lists_own_reviews_including_hidden(self):
        mine = self.make_review(comment="Pemilik ramah sekali.")
        mine.is_hidden = True
        mine.save(update_fields=["is_hidden"])
        self.make_review(reviewer=self.lender)

        response = self.api.get(self.url)

        self.assertEqual(response.status_code, 200)
        rows = response.json()["results"]
        self.assertEqual([row["id"] for row in rows], [str(mine.pk)])
        self.assertEqual(rows[0]["reviewee"], self.lender.username)
        self.assertEqual(rows[0]["item_name"], self.item.name)
        self.assertEqual(rows[0]["loan_id"], str(mine.loan_id))
        self.assertTrue(rows[0]["is_hidden"])
        self.assertFalse(rows[0]["can_edit"])

    def test_received_tab_hides_reviews_hidden_by_admin(self):
        shown = self.make_review(reviewer=self.lender)
        hidden = self.make_review(reviewer=self.lender)
        hidden.is_hidden = True
        hidden.save(update_fields=["is_hidden"])

        response = self.api.get(self.url, {"tab": "received"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.json()["results"]], [str(shown.pk)])

    def test_invalid_tab_returns_400(self):
        response = self.api.get(self.url, {"tab": "semua"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("tab", response.json())


class PendingReviewAPITest(ReviewAPITestCase):
    url = "/api/review/reviews/pending/"

    def test_lists_completed_loans_not_yet_reviewed(self):
        pending = self.make_loan()
        self.make_review()  # transaksi selesai lain yang sudah diulas
        self.make_loan(status=LoanRequest.Status.BORROWED)

        response = self.api.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [{
            "loan_id": str(pending.pk),
            "item_name": self.item.name,
            "counterpart": self.lender.username,
            "role": Review.Role.BORROWER,
        }])


class ReviewCreateAPITest(ReviewAPITestCase):
    def url(self, loan):
        return f"/api/review/loans/{loan.pk}/review/"

    def test_party_creates_review_for_completed_loan(self):
        loan = self.make_loan()

        response = self.api.post(self.url(loan), {"rating": 4, "comment": "Barang bersih."}, format="json")

        self.assertEqual(response.status_code, 201)
        review = Review.objects.get(loan=loan, reviewer=self.borrower)
        self.assertEqual(review.reviewee, self.lender)
        self.assertEqual(review.rating, 4)
        self.assertEqual(response.json()["id"], str(review.pk))
        self.assertTrue(response.json()["can_edit"])

    def test_rating_outside_range_returns_400(self):
        loan = self.make_loan()
        for rating in (0, 6, "lima"):
            with self.subTest(rating=rating):
                response = self.api.post(self.url(loan), {"rating": rating}, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertIn("rating", response.json())
        self.assertFalse(Review.objects.filter(loan=loan).exists())

    def test_unfinished_loan_returns_400(self):
        loan = self.make_loan(status=LoanRequest.Status.BORROWED)
        response = self.api.post(self.url(loan), {"rating": 5}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Review.objects.filter(loan=loan).exists())

    def test_second_review_for_same_loan_returns_400(self):
        review = self.make_review()
        response = self.api.post(self.url(review.loan), {"rating": 3}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Review.objects.filter(loan=review.loan).count(), 1)

    def test_outsider_gets_404(self):
        loan = self.make_loan()
        self.login(self.outsider)
        response = self.api.post(self.url(loan), {"rating": 5}, format="json")
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Review.objects.filter(loan=loan).exists())


class ReviewDetailAPITest(ReviewAPITestCase):
    def setUp(self):
        super().setUp()
        self.review = self.make_review(rating=3)
        self.url = f"/api/review/reviews/{self.review.pk}/"

    def test_author_updates_rating_and_comment(self):
        response = self.api.patch(self.url, {"rating": 5, "comment": "Ternyata sangat membantu."}, format="json")

        self.assertEqual(response.status_code, 200)
        self.review.refresh_from_db()
        self.assertEqual(self.review.rating, 5)
        self.assertEqual(self.review.comment, "Ternyata sangat membantu.")

    def test_author_deletes_review(self):
        response = self.api.delete(self.url)
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Review.objects.filter(pk=self.review.pk).exists())

    def test_other_users_get_404(self):
        for user in (self.lender, self.outsider):
            with self.subTest(user=user.username):
                self.login(user)
                self.assertEqual(self.api.patch(self.url, {"rating": 1}, format="json").status_code, 404)
                self.assertEqual(self.api.delete(self.url).status_code, 404)
        self.review.refresh_from_db()
        self.assertEqual(self.review.rating, 3)

    def test_hidden_review_cannot_be_changed(self):
        self.review.is_hidden = True
        self.review.save(update_fields=["is_hidden"])

        self.assertEqual(self.api.patch(self.url, {"rating": 5}, format="json").status_code, 403)
        self.assertEqual(self.api.delete(self.url).status_code, 403)
        self.assertTrue(Review.objects.filter(pk=self.review.pk, rating=3).exists())
