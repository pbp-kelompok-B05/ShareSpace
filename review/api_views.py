"""Endpoint DRF untuk ulasan, reputasi, dan laporan pengguna (dipakai ShareSpace Mobile)."""
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers, status
from rest_framework.authentication import SessionAuthentication, TokenAuthentication
from rest_framework.exceptions import PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from loans.models import LoanRequest
from review.models import Report, Review
from review.reputation import get_reputation
from review.review_views import PENDING_LOANS_LIMIT, REVIEWS_PER_PAGE, USER_REVIEWS_PER_PAGE
from review.serializers import (
    MyReportSerializer,
    MyReviewSerializer,
    PendingReviewSerializer,
    ReceivedReviewSerializer,
    ReportCreateSerializer,
    ReportUpdateSerializer,
    ReputationSerializer,
)
from review.views import REPORTS_PER_PAGE


class AuthenticatedReviewAPI:
    # Token untuk aplikasi Flutter, session untuk Browsable API dan web.
    authentication_classes = [TokenAuthentication, SessionAuthentication]
    permission_classes = [IsAuthenticated]
    renderer_classes = [JSONRenderer]


class ReportPagination(PageNumberPagination):
    page_size = REPORTS_PER_PAGE


class MyReportList(AuthenticatedReviewAPI, generics.ListCreateAPIView):
    """GET: laporan milik pengguna (filter ?status=). POST: kirim laporan baru."""

    pagination_class = ReportPagination

    def get_serializer_class(self):
        return ReportCreateSerializer if self.request.method == "POST" else MyReportSerializer

    def get_queryset(self):
        queryset = (
            Report.objects.filter(reporter=self.request.user)
            .select_related(*Report.TARGET_RELATED)
            .order_by("-created_at", "-pk")
        )
        status_filter = self.request.query_params.get("status")
        if status_filter:
            if status_filter not in Report.Status.values:
                raise serializers.ValidationError({"status": "Status laporan tidak valid."})
            queryset = queryset.filter(status=status_filter)
        return queryset

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        report = serializer.save()
        output = MyReportSerializer(report, context=self.get_serializer_context())
        return Response(output.data, status=status.HTTP_201_CREATED)


class MyReportDetail(AuthenticatedReviewAPI, generics.RetrieveUpdateDestroyAPIView):
    """Detail laporan milik pengguna; ubah/batalkan hanya selagi berstatus Menunggu."""

    http_method_names = ["get", "patch", "delete", "options"]

    def get_queryset(self):
        # Laporan orang lain dianggap tidak ada (404) agar keberadaannya tidak bocor.
        return Report.objects.filter(reporter=self.request.user).select_related(*Report.TARGET_RELATED)

    def get_serializer_class(self):
        return ReportUpdateSerializer if self.request.method == "PATCH" else MyReportSerializer

    def get_object(self):
        report = super().get_object()
        if self.request.method != "GET" and not report.is_editable_by(self.request.user):
            raise PermissionDenied("Laporan yang sudah ditinjau admin tidak dapat diubah.")
        return report

    def update(self, request, *args, **kwargs):
        report = self.get_object()
        serializer = self.get_serializer(report, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(MyReportSerializer(report, context=self.get_serializer_context()).data)


class ReportChoices(AuthenticatedReviewAPI, APIView):
    """Pilihan alasan dan status laporan agar label di aplikasi sama dengan web."""

    def get(self, request):
        def as_list(choices):
            return [{"value": value, "label": label} for value, label in choices]

        return Response({
            "reasons": as_list(Report.Reason.choices),
            "statuses": as_list(Report.Status.choices),
        })


class UserReviewAPI(AuthenticatedReviewAPI):
    def get_target_user(self):
        return get_object_or_404(
            get_user_model(), username=self.kwargs["username"], is_active=True
        )


class ReceivedReviewPagination(PageNumberPagination):
    page_size = USER_REVIEWS_PER_PAGE


class ReceivedReviewList(UserReviewAPI, generics.ListAPIView):
    serializer_class = ReceivedReviewSerializer
    pagination_class = ReceivedReviewPagination

    def get_queryset(self):
        return (
            Review.objects.visible()
            .filter(reviewee=self.get_target_user())
            .select_related("reviewer")
            .order_by("-created_at", "-pk")
        )


class UserReputationDetail(UserReviewAPI, generics.GenericAPIView):
    serializer_class = ReputationSerializer

    def get(self, request, *args, **kwargs):
        user = self.get_target_user()
        reputation = get_reputation(user)
        serializer = self.get_serializer({
            "username": user.username,
            "average_rating": reputation.average_rating,
            "review_count": reputation.review_count,
            "completed_count": reputation.completed_count,
            "score": reputation.score,
            "level": reputation.level,
            "distribution": reputation.distribution,
        })
        return Response(serializer.data)


class ReviewPagination(PageNumberPagination):
    page_size = REVIEWS_PER_PAGE


class MyReviewList(AuthenticatedReviewAPI, generics.ListAPIView):
    """Ulasan yang kutulis (?tab=written, default) atau kuterima (?tab=received)."""

    serializer_class = MyReviewSerializer
    pagination_class = ReviewPagination

    def get_queryset(self):
        tab = self.request.query_params.get("tab", "written")
        user = self.request.user
        if tab == "written":
            queryset = Review.objects.filter(reviewer=user)
        elif tab == "received":
            # Ulasan yang disembunyikan admin tidak ditampilkan ke pihak yang dinilai.
            queryset = Review.objects.visible().filter(reviewee=user)
        else:
            raise serializers.ValidationError({"tab": "Pilih tab written atau received."})
        return queryset.select_related("reviewer", "reviewee", "loan__item").order_by("-created_at", "-pk")


class PendingReviewList(AuthenticatedReviewAPI, generics.ListAPIView):
    """Transaksi selesai milik pengguna yang belum ia ulas (pengingat \"Beri ulasan\")."""

    serializer_class = PendingReviewSerializer
    pagination_class = None

    def get_queryset(self):
        user = self.request.user
        return (
            LoanRequest.objects.filter(status=LoanRequest.Status.COMPLETED)
            .filter(Q(borrower=user) | Q(item__owner=user))
            .exclude(reviews__reviewer=user)
            .select_related("item__owner", "borrower")
            .order_by("-updated_at")[:PENDING_LOANS_LIMIT * 4]
        )


class ReviewCreate(AuthenticatedReviewAPI, generics.CreateAPIView):
    """Tulis ulasan untuk transaksi selesai; reviewee ditentukan dari transaksi."""

    serializer_class = MyReviewSerializer

    def get_serializer_context(self):
        context = super().get_serializer_context()
        user = self.request.user
        # Pengguna di luar transaksi mendapat 404, sama seperti transaksi yang tidak ada.
        context["loan"] = get_object_or_404(
            LoanRequest.objects.select_related("item__owner", "borrower")
            .filter(Q(borrower=user) | Q(item__owner=user)),
            pk=self.kwargs["loan_id"],
        )
        return context


class MyReviewDetail(AuthenticatedReviewAPI, generics.RetrieveUpdateDestroyAPIView):
    """Ubah atau hapus ulasan milik sendiri, kecuali yang sudah disembunyikan admin."""

    serializer_class = MyReviewSerializer
    http_method_names = ["get", "patch", "delete", "options"]

    def get_queryset(self):
        return Review.objects.filter(reviewer=self.request.user).select_related(
            "reviewer", "reviewee", "loan__item"
        )

    def get_object(self):
        review = super().get_object()
        if self.request.method != "GET" and not review.is_editable_by(self.request.user):
            raise PermissionDenied("Ulasan ini disembunyikan admin sehingga tidak dapat diubah.")
        return review
