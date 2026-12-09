from django.urls import path

from review.api_views import (
    MyReportDetail,
    MyReportList,
    MyReviewDetail,
    MyReviewList,
    PendingReviewList,
    ReceivedReviewList,
    ReportChoices,
    ReviewCreate,
    UserReputationDetail,
)

app_name = "review_api"

urlpatterns = [
    # Laporan
    path("reports/", MyReportList.as_view(), name="my_reports"),
    path("reports/choices/", ReportChoices.as_view(), name="report_choices"),
    path("reports/<uuid:pk>/", MyReportDetail.as_view(), name="report_detail"),
    # Ulasan
    path("reviews/mine/", MyReviewList.as_view(), name="my_reviews"),
    path("reviews/pending/", PendingReviewList.as_view(), name="pending_reviews"),
    path("reviews/<uuid:pk>/", MyReviewDetail.as_view(), name="review_detail"),
    path("loans/<uuid:loan_id>/review/", ReviewCreate.as_view(), name="review_create"),
    # Profil reputasi pengguna
    path("users/<str:username>/reviews/", ReceivedReviewList.as_view(), name="user_reviews"),
    path("users/<str:username>/reputation/", UserReputationDetail.as_view(), name="user_reputation"),
]
