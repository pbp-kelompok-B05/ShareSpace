"""Representasi JSON untuk ulasan, reputasi, dan laporan di ShareSpace Mobile."""
from datetime import UTC

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from items.models import Item
from loans.models import LoanRequest
from review.models import Report, Review


def full_clean_or_400(instance):
    """Jalankan validasi model (termasuk constraint) dan ubah galatnya menjadi respons 400."""
    try:
        instance.full_clean()
    except DjangoValidationError as error:
        if hasattr(error, "message_dict"):
            detail = {
                ("non_field_errors" if field == "__all__" else field): messages
                for field, messages in error.message_dict.items()
            }
        else:
            detail = {"non_field_errors": error.messages}
        raise serializers.ValidationError(detail) from error


class MyReportSerializer(serializers.ModelSerializer):
    target_type = serializers.CharField(read_only=True)
    target_id = serializers.SerializerMethodField()
    target_label = serializers.SerializerMethodField()
    reason_label = serializers.CharField(source="get_reason_display", read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    can_edit = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField(default_timezone=UTC, read_only=True)
    updated_at = serializers.DateTimeField(default_timezone=UTC, read_only=True)

    class Meta:
        model = Report
        fields = (
            "id", "target_type", "target_id", "target_label", "reason", "reason_label",
            "description", "status", "status_label", "admin_note", "can_edit",
            "created_at", "updated_at",
        )
        read_only_fields = fields

    def get_target_id(self, report):
        return str(getattr(report, f"target_{report.target_type}_id"))

    def get_target_label(self, report):
        if report.target_type == "item":
            return report.target_item.name
        if report.target_type == "user":
            return report.target_user.username
        return report.target_loan.item.name

    def get_can_edit(self, report):
        return report.is_editable_by(self.context["request"].user)


class ReportUpdateSerializer(serializers.ModelSerializer):
    """Pelapor hanya boleh mengubah alasan dan deskripsi; target dan status tetap."""

    class Meta:
        model = Report
        fields = ("reason", "description")

    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)
        full_clean_or_400(instance)
        instance.save()
        return instance


class ReportCreateSerializer(ReportUpdateSerializer):
    target_type = serializers.ChoiceField(choices=("item", "user", "loan"), write_only=True)
    target_id = serializers.CharField(write_only=True)

    class Meta(ReportUpdateSerializer.Meta):
        fields = ("target_type", "target_id", "reason", "description")

    @staticmethod
    def find_target(target_type, target_id):
        if target_type == "item":
            return Item.objects.filter(pk=target_id).first() if target_id.isdigit() else None
        if target_type == "user":
            return get_user_model().objects.filter(username=target_id, is_active=True).first()
        try:
            return LoanRequest.objects.select_related("item").filter(pk=target_id).first()
        except DjangoValidationError:  # target_id bukan UUID
            return None

    def validate(self, attrs):
        target_type = attrs.pop("target_type")
        target = self.find_target(target_type, attrs.pop("target_id"))
        if target is None:
            raise serializers.ValidationError({"target_id": "Target laporan tidak ditemukan."})
        attrs[f"target_{target_type}"] = target
        return attrs

    def create(self, validated_data):
        report = Report(reporter=self.context["request"].user, **validated_data)
        full_clean_or_400(report)
        report.save()
        return report


class ReceivedReviewSerializer(serializers.ModelSerializer):
    reviewer = serializers.CharField(source="reviewer.username", read_only=True)
    created_at = serializers.DateTimeField(default_timezone=UTC, read_only=True)

    class Meta:
        model = Review
        fields = ("id", "reviewer", "rating", "comment", "created_at")
        read_only_fields = fields


class MyReviewSerializer(serializers.ModelSerializer):
    """Ulasan yang ditulis atau diterima pengguna; hanya rating dan komentar yang dapat diubah."""

    rating = serializers.IntegerField(min_value=Review.MIN_RATING, max_value=Review.MAX_RATING)
    loan_id = serializers.UUIDField(read_only=True)
    item_name = serializers.CharField(source="loan.item.name", read_only=True)
    reviewer = serializers.CharField(source="reviewer.username", read_only=True)
    reviewee = serializers.CharField(source="reviewee.username", read_only=True)
    can_edit = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField(default_timezone=UTC, read_only=True)
    updated_at = serializers.DateTimeField(default_timezone=UTC, read_only=True)

    class Meta:
        model = Review
        fields = (
            "id", "loan_id", "item_name", "reviewer", "reviewee", "reviewer_role",
            "rating", "comment", "is_hidden", "can_edit", "created_at", "updated_at",
        )
        read_only_fields = ("reviewer_role", "is_hidden")

    def get_can_edit(self, review):
        return review.is_editable_by(self.context["request"].user)

    def create(self, validated_data):
        # Reviewee dan peran ditentukan dari transaksi, bukan dari input klien.
        review = Review.for_loan(self.context["loan"], self.context["request"].user)
        review.rating = validated_data["rating"]
        review.comment = validated_data.get("comment", "")
        full_clean_or_400(review)
        review.save()
        return review

    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)
        full_clean_or_400(instance)
        instance.save()
        return instance


class PendingReviewSerializer(serializers.Serializer):
    """Transaksi selesai yang belum diulas oleh pengguna yang login."""

    loan_id = serializers.UUIDField(source="pk")
    item_name = serializers.CharField(source="item.name")
    counterpart = serializers.SerializerMethodField()
    role = serializers.SerializerMethodField()

    def _is_borrower(self, loan):
        return loan.borrower_id == self.context["request"].user.pk

    def get_counterpart(self, loan):
        return loan.item.owner.username if self._is_borrower(loan) else loan.borrower.username

    def get_role(self, loan):
        return Review.Role.BORROWER if self._is_borrower(loan) else Review.Role.LENDER


class StarCountSerializer(serializers.Serializer):
    stars = serializers.IntegerField()
    count = serializers.IntegerField()
    percent = serializers.IntegerField()


class TrustLevelSerializer(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()


class ReputationSerializer(serializers.Serializer):
    username = serializers.CharField()
    average_rating = serializers.FloatField(allow_null=True)
    review_count = serializers.IntegerField()
    completed_count = serializers.IntegerField()
    score = serializers.IntegerField(allow_null=True)
    level = TrustLevelSerializer()
    distribution = StarCountSerializer(many=True)
