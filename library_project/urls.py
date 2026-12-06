from django.contrib import admin
from django.urls import path, include

from core.views import CustomLoginView


urlpatterns = [
    path("admin/", admin.site.urls),

    # Custom Login
    path(
        "accounts/login/",
        CustomLoginView.as_view(),
        name="login",
    ),

    # Django Authentication URLs
    path("accounts/", include("django.contrib.auth.urls")),

    # Platform Admin
    path(
        "platform-admin/",
        include("institutions.urls"),
    ),

    # Institution-wise Public Websites
    path(
        "library/",
        include("core.public_urls"),
    ),

    # Existing Core URLs — preserved
    path("", include("core.urls")),
]