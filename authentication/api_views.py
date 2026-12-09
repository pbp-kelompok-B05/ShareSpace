from functools import wraps
import math

from django.contrib.auth import authenticate
from django.contrib.auth.models import User, update_last_login
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.authentication import SessionAuthentication, TokenAuthentication
from rest_framework.authtoken.models import Token
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from authentication.models import UserProfile
from authentication.permissions import IsProfileOwnerOrReadOnly, IsUnauthenticatedOnly
from authentication.serializers import (
    LoginHelpRequestSerializer,
    PublicUserProfileSerializer,
    RegisterSerializer,
    UserProfileSerializer,
)
from authentication.views import reputation_service
from items.decorators import rate_limit


def _drf_rate_limit(scope, limit, period):
    """Menyamakan rate limit API DRF dengan @rate_limit web, dengan respons JSON 429."""

    def decorator(view_func):
        limited_view = rate_limit(scope=scope, limit=limit, period=period)(view_func)

        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            response = limited_view(request, *args, **kwargs)
            if response.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
                retry_after = int(response.get("Retry-After", "60"))
                minutes = math.ceil(retry_after / 60)
                return Response(
                    {
                        "detail": (
                            f"Terlalu banyak permintaan. Coba lagi dalam {minutes} menit."
                        )
                    },
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                    headers={"Retry-After": str(retry_after)},
                )
            return response

        return wrapper

    return decorator


def _build_reputation_summary(user):
    """Menyusun ringkasan reputasi dari reputation_service untuk respons API."""
    reputation_ctx = reputation_service.get_reputation_context(user)
    average_rating = reputation_ctx["average_rating"]
    return {
        "trust_score": reputation_ctx["trust_score"],
        "trust_level": reputation_ctx["trust_level"],
        "trust_description": reputation_ctx["trust_description"],
        "average_rating": round(average_rating, 1) if average_rating is not None else None,
        "reviews_count": reputation_ctx["reviews_count"],
        "completed_loans_count": reputation_ctx["completed_loans_count"],
        "borrowed_loans_count": reputation_ctx["borrowed_loans_count"],
        "owned_items_count": reputation_ctx["owned_items_count"],
    }


@api_view(["POST"])
@permission_classes([AllowAny])
@_drf_rate_limit(scope="api_register", limit=10, period=60)
def api_register(request):
    serializer = RegisterSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    user = serializer.save()
    update_last_login(None, user)
    token, _ = Token.objects.get_or_create(user=user)
    return Response(
        {
            "token": token.key,
            "username": user.username,
            "email": user.email,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["POST"])
@permission_classes([AllowAny])
@_drf_rate_limit(scope="api_google_login", limit=15, period=60)
def api_google_login(request):
    credential = str(request.data.get("credential") or "").strip()
    if not credential:
        return Response(
            {"detail": "Kredensial Google tidak ditemukan."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    user = authenticate(request, google_credential=credential)
    if user is None:
        return Response(
            {"detail": "Autentikasi Google gagal atau token tidak valid."},
            status=status.HTTP_401_UNAUTHORIZED,
        )
    update_last_login(None, user)
    token, _ = Token.objects.get_or_create(user=user)
    return Response(
        {
            "token": token.key,
            "username": user.username,
            "email": user.email,
        },
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
@authentication_classes([TokenAuthentication, SessionAuthentication])
@permission_classes([IsAuthenticated])
def api_logout(request):
    if request.auth is not None:
        request.auth.delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["POST"])
@authentication_classes([TokenAuthentication, SessionAuthentication])
@permission_classes([IsAuthenticated])
def api_deactivate_account(request):
    user = request.user
    user.is_active = False
    user.save(update_fields=["is_active"])
    Token.objects.filter(user=user).delete()
    return Response(
        {"detail": "Akun Anda telah berhasil dinonaktifkan."},
        status=status.HTTP_200_OK,
    )


@api_view(["GET", "HEAD"])
@authentication_classes([TokenAuthentication, SessionAuthentication])
@permission_classes([IsAuthenticated])
def profile_list(request):
    keyword = request.query_params.get("q", "").strip()
    if not keyword:
        return Response([])
    profiles = (
        UserProfile.objects.filter(
            user__is_active=True,
            user__is_staff=False,
            user__is_superuser=False,
        )
        .filter(
            Q(user__username__icontains=keyword) | Q(full_name__icontains=keyword)
        )
        .select_related("user")
        .order_by("user__username", "id")[:20]
    )
    serializer = PublicUserProfileSerializer(
        profiles, many=True, context={"request": request}
    )
    return Response(serializer.data)


@api_view(["GET", "HEAD", "PUT", "PATCH"])
@authentication_classes([TokenAuthentication, SessionAuthentication])
@permission_classes([IsAuthenticated])
def profile_me(request):
    profile, _ = UserProfile.objects.select_related("user").get_or_create(
        user=request.user
    )

    if request.method in ("GET", "HEAD"):
        serializer = UserProfileSerializer(profile, context={"request": request})
        data = dict(serializer.data)
        data["reputation"] = _build_reputation_summary(request.user)
        return Response(data)

    serializer = UserProfileSerializer(
        profile,
        data=request.data,
        partial=request.method == "PATCH",
        context={"request": request},
    )
    serializer.is_valid(raise_exception=True)
    serializer.save()
    data = dict(serializer.data)
    data["reputation"] = _build_reputation_summary(request.user)
    return Response(data)


@api_view(["GET", "HEAD"])
@authentication_classes([TokenAuthentication, SessionAuthentication])
@permission_classes([IsAuthenticated])
def profile_detail(request, username):
    if request.user.is_staff:
        target_user = get_object_or_404(User, username=username)
    else:
        target_user = get_object_or_404(
            User,
            username=username,
            is_active=True,
            is_staff=False,
            is_superuser=False,
        )
    profile = UserProfile.objects.select_related("user").filter(user=target_user).first()
    if profile is None:
        profile = UserProfile(user=target_user)
    serializer = PublicUserProfileSerializer(profile, context={"request": request})
    data = dict(serializer.data)
    data["reputation"] = _build_reputation_summary(target_user)
    return Response(data)


@api_view(["POST"])
@authentication_classes([TokenAuthentication, SessionAuthentication])
@permission_classes([IsUnauthenticatedOnly])
@_drf_rate_limit(scope="login_help", limit=5, period=60)
def login_help_list_create(request):
    serializer = LoginHelpRequestSerializer(
        data=request.data, context={"request": request}
    )
    serializer.is_valid(raise_exception=True)
    serializer.save()
    return Response(
        {
            "detail": (
                "Permohonan bantuan Anda telah diterima. "
                "Jika akun terdaftar, admin akan menghubungi email kontakmu."
            ),
            "data": serializer.data,
        },
        status=status.HTTP_201_CREATED,
    )
