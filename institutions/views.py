
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST

from .models import Institution, Membership, AuditLog
from core.models import Book, Student, Issue


PLATFORM_ADMIN_GROUP = "Platform Super Admin"


# =========================================================
# PLATFORM ADMIN PERMISSION
# =========================================================

def is_platform_admin(user):
    if not user.is_authenticated:
        return False

    return (
        user.is_superuser
        and user.is_staff
        and user.groups.filter(name=PLATFORM_ADMIN_GROUP).exists()
    )


def platform_admin_required(view_func):
    @login_required
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):

        if not is_platform_admin(request.user):
            messages.error(
                request,
                "You do not have permission to access Platform Admin."
            )
            return redirect("user_dashboard")

        return view_func(request, *args, **kwargs)

    return wrapper


# =========================================================
# PLATFORM DASHBOARD
# =========================================================

@platform_admin_required
def platform_dashboard(request):

    institutions = Institution.objects.all().order_by("-created_at")

    context = {
        "institutions": institutions,

        "total_institutions": institutions.count(),

        "active_institutions": institutions.filter(
            status=Institution.Status.ACTIVE
        ).count(),

        "pending_institutions": institutions.filter(
            status=Institution.Status.PENDING
        ).count(),

        "suspended_institutions": institutions.filter(
            status=Institution.Status.SUSPENDED
        ).count(),

        "total_books": Book.objects.count(),

        "total_students": Student.objects.count(),

        "total_issues": Issue.objects.count(),

        "total_members": Membership.objects.filter(
            is_active=True
        ).count(),
    }

    return render(
        request,
        "institutions/platform_dashboard.html",
        context
    )


# =========================================================
# APPROVE INSTITUTION
# =========================================================

@platform_admin_required
@require_POST
def approve_institution(request, institution_id):

    with transaction.atomic():

        institution = get_object_or_404(
            Institution.objects.select_for_update(),
            id=institution_id
        )

        # Prevent approving an already active institution.
        if institution.status == Institution.Status.ACTIVE:
            messages.warning(
                request,
                f"{institution.name} is already active."
            )
            return redirect("platform_dashboard")

        # Suspended institutions cannot be approved directly.
        if institution.status == Institution.Status.SUSPENDED:
            messages.error(
                request,
                "A suspended institution cannot be approved directly."
            )
            return redirect("platform_dashboard")

        # Only pending institutions can be approved.
        if institution.status != Institution.Status.PENDING:
            messages.error(
                request,
                "This institution cannot be approved."
            )
            return redirect("platform_dashboard")

        # Activate institution.
        institution.status = Institution.Status.ACTIVE

        institution.save(
            update_fields=["status", "updated_at"]
        )

        # Create approval audit record.
        AuditLog.objects.create(
            institution=institution,
            actor=request.user,
            action="INSTITUTION_APPROVED",
            object_type="Institution",
            object_id=str(institution.id),
            description=(
                f"Institution '{institution.name}' "
                f"({institution.institution_code}) "
                f"was approved and activated by "
                f"{request.user.username}."
            ),
            ip_address=request.META.get("REMOTE_ADDR")
        )

    messages.success(
        request,
        f"{institution.name} has been approved successfully."
    )

    return redirect("platform_dashboard")


# =========================================================
# SELECT INSTITUTION
# =========================================================

@platform_admin_required
@require_POST
def select_institution(request, institution_id):

    institution = get_object_or_404(
        Institution,
        id=institution_id
    )

    if institution.status == Institution.Status.SUSPENDED:
        messages.error(
            request,
            "This institution is suspended. Access is not allowed."
        )
        return redirect("platform_dashboard")

    request.session["platform_selected_institution_id"] = (
        institution.id
    )

    messages.success(
        request,
        f"{institution.name} selected successfully."
    )

    return redirect("home")
