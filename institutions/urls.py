
from django.urls import path
from . import views


urlpatterns = [
    path(
        "",
        views.platform_dashboard,
        name="platform_dashboard"
    ),

    path(
        "approve/<int:institution_id>/",
        views.approve_institution,
        name="approve_institution"
    ),

    path(
        "select/<int:institution_id>/",
        views.select_institution,
        name="select_institution"
    ),
]
