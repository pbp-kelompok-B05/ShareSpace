from django.urls import path
from rest_framework.authtoken import views as authtoken_views

from authentication import api_views

app_name = "authentication_api"

urlpatterns = [
    path("token/", authtoken_views.obtain_auth_token, name="api-token-auth"),
    path("register/", api_views.api_register, name="api-register"),
    path("google/", api_views.api_google_login, name="api-google-login"),
    path("logout/", api_views.api_logout, name="api-logout"),
    path("deactivate/", api_views.api_deactivate_account, name="api-deactivate"),
    path("profiles/", api_views.profile_list, name="profile-list"),
    path("profiles/me/", api_views.profile_me, name="profile-me"),
    path("profiles/<str:username>/", api_views.profile_detail, name="profile-detail"),
    path("help-requests/", api_views.login_help_list_create, name="help-request-create"),
]
