
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from institutions.models import Institution

from .models import Book, Issue, Reservation, Student
from .reservation_services import (
    refresh_expired_reservations,
    allocate_waiting_reservations,
)
from .views import institution_admin_required, scoped_queryset


logger = logging.getLogger(__name__)

RESERVATIONS_PER_PAGE = 10


# =========================================================
# SHARED STUDENT HELPER
# =========================================================

def get_logged_in_student(request):
    """Return the Student profile linked to the logged-in account."""
    return (
        Student.objects
        .select_related("institution", "user")
        .filter(user=request.user)
        .first()
    )


# =========================================================
# STUDENT - MY RESERVATIONS
# =========================================================

@login_required
def my_reservations(request):
    student = get_logged_in_student(request)

    if not student:
        messages.error(
            request,
            "Your account is not linked to a student profile.",
        )
        return redirect("user_dashboard")

    if not student.institution:
        messages.error(
            request,
            "Your student profile is not linked to an institution.",
        )
        return redirect("user_dashboard")

    if student.institution.status != Institution.Status.ACTIVE:
        messages.error(
            request,
            "Reservations are unavailable because your institution is not active.",
        )
        return redirect("user_dashboard")

    refresh_expired_reservations(
        institution_id=student.institution_id
    )

    base_reservations = (
        Reservation.objects
        .filter(
            institution_id=student.institution_id,
            student=student,
        )
        .select_related("book")
    )

    # Statistics are calculated from the complete reservation history.
    total_reservations = base_reservations.count()

    active_reservations = base_reservations.filter(
        status__in=[
            Reservation.Status.WAITING,
            Reservation.Status.READY,
        ]
    ).count()

    # Search and status filter.
    search_query = request.GET.get("q", "").strip()[:100]
    selected_status = request.GET.get("status", "").strip()

    reservations = base_reservations

    valid_statuses = {
        value for value, label in Reservation.Status.choices
    }

    if selected_status in valid_statuses:
        reservations = reservations.filter(
            status=selected_status
        )
    else:
        selected_status = ""

    if search_query:
        reservations = reservations.filter(
            Q(book__title__icontains=search_query)
            | Q(book__author__icontains=search_query)
            | Q(book__isbn__icontains=search_query)
        )

    reservations = reservations.order_by(
        "-created_at",
        "-id",
    )

    filtered_count = reservations.count()

    paginator = Paginator(
        reservations,
        RESERVATIONS_PER_PAGE,
    )

    page_obj = paginator.get_page(
        request.GET.get("page")
    )

    return render(
        request,
        "core/my_reservations.html",
        {
            "student": student,
            "reservations": page_obj.object_list,
            "active_reservations": active_reservations,
            "total_reservations": total_reservations,
            "filtered_count": filtered_count,
            "page_obj": page_obj,
            "paginator": paginator,
            "search_query": search_query,
            "selected_status": selected_status,
            "status_choices": Reservation.Status.choices,
        },
    )


# =========================================================
# STUDENT - CREATE RESERVATION
# =========================================================

@login_required
def reserve_book(request, book_id):
    if request.method != "POST":
        return redirect("user_dashboard")

    student = get_logged_in_student(request)

    if not student or not student.institution:
        messages.error(
            request,
            "A valid student profile is required to reserve a book.",
        )
        return redirect("user_dashboard")

    if student.institution.status != Institution.Status.ACTIVE:
        messages.error(
            request,
            "Your institution is not currently accepting reservations.",
        )
        return redirect("user_dashboard")

    refresh_expired_reservations(
        institution_id=student.institution_id
    )

    try:
        with transaction.atomic():
            book = get_object_or_404(
                Book.objects.select_for_update().filter(
                    institution=student.institution
                ),
                pk=book_id,
            )

            existing_reservation = Reservation.objects.filter(
                institution=student.institution,
                student=student,
                book=book,
                status__in=[
                    Reservation.Status.WAITING,
                    Reservation.Status.READY,
                ],
            ).exists()

            if existing_reservation:
                messages.warning(
                    request,
                    "You already have an active reservation for this book.",
                )
                return redirect("my_reservations")

            ready_count = Reservation.objects.filter(
                book=book,
                status=Reservation.Status.READY,
            ).count()

            unreserved_copies = max(
                book.quantity - ready_count,
                0,
            )

            if unreserved_copies > 0:
                messages.info(
                    request,
                    "This book is currently available. Please borrow it from the library instead of reserving it.",
                )
                return redirect("user_dashboard")

            reservation = Reservation(
                institution=student.institution,
                student=student,
                book=book,
                status=Reservation.Status.WAITING,
            )

            reservation.full_clean()
            reservation.save()

            allocate_waiting_reservations(book.id)

            messages.success(
                request,
                "Your reservation request has been added to the queue.",
            )

    except IntegrityError:
        messages.warning(
            request,
            "You already have an active reservation for this book.",
        )

    except Exception:
        logger.exception("Reservation creation failed.")

        messages.error(
            request,
            "The reservation could not be created. Please try again.",
        )

    return redirect("my_reservations")


# =========================================================
# STUDENT - CANCEL RESERVATION
# =========================================================

@login_required
def cancel_reservation(request, reservation_id):
    if request.method != "POST":
        return redirect("my_reservations")

    student = get_logged_in_student(request)

    if not student or not student.institution:
        messages.error(
            request,
            "A valid student profile is required.",
        )
        return redirect("user_dashboard")

    refresh_expired_reservations(
        institution_id=student.institution_id
    )

    try:
        with transaction.atomic():
            reservation = get_object_or_404(
                Reservation.objects.select_for_update().filter(
                    institution=student.institution,
                    student=student,
                ),
                pk=reservation_id,
            )

            if reservation.status not in [
                Reservation.Status.WAITING,
                Reservation.Status.READY,
            ]:
                messages.warning(
                    request,
                    "This reservation can no longer be cancelled.",
                )
                return redirect("my_reservations")

            book_id = reservation.book_id

            was_ready = (
                reservation.status == Reservation.Status.READY
            )

            reservation.status = Reservation.Status.CANCELLED
            reservation.cancelled_at = timezone.now()

            reservation.save(
                update_fields=[
                    "status",
                    "cancelled_at",
                    "updated_at",
                ]
            )

            if was_ready:
                allocate_waiting_reservations(book_id)

        messages.success(
            request,
            "Your reservation has been cancelled successfully.",
        )

    except Http404:
        # A reservation belonging to another student or institution
        # must not be accessible.
        messages.warning(
            request,
            "The requested reservation was not found.",
        )

    except Exception:
        logger.exception("Reservation cancellation failed.")

        messages.error(
            request,
            "The reservation could not be cancelled. Please try again.",
        )

    return redirect("my_reservations")


# =========================================================
# STUDENT - CLAIM READY RESERVATION
# =========================================================

@login_required
def claim_reservation(request, reservation_id):
    if request.method != "POST":
        return redirect("my_reservations")

    student = get_logged_in_student(request)

    if not student or not student.institution:
        messages.error(
            request,
            "A valid student profile is required.",
        )
        return redirect("user_dashboard")

    if student.institution.status != Institution.Status.ACTIVE:
        messages.error(
            request,
            "Your institution is currently not active.",
        )
        return redirect("my_reservations")

    refresh_expired_reservations(
        institution_id=student.institution_id
    )

    try:
        with transaction.atomic():
            reservation = get_object_or_404(
                Reservation.objects.select_for_update().filter(
                    institution=student.institution,
                    student=student,
                ),
                pk=reservation_id,
            )

            book = get_object_or_404(
                Book.objects.select_for_update().filter(
                    institution=student.institution
                ),
                pk=reservation.book_id,
            )

            now = timezone.now()

            if reservation.status != Reservation.Status.READY:
                messages.error(
                    request,
                    "This reservation is not ready to be claimed.",
                )
                return redirect("my_reservations")

            if (
                reservation.expires_at is None
                or reservation.expires_at <= now
            ):
                reservation.status = Reservation.Status.EXPIRED

                reservation.save(
                    update_fields=[
                        "status",
                        "updated_at",
                    ]
                )

                allocate_waiting_reservations(book.id)

                messages.warning(
                    request,
                    "Your reservation has expired. Please check your reservation queue.",
                )
                return redirect("my_reservations")

            if book.quantity <= 0:
                messages.error(
                    request,
                    "This book is temporarily unavailable. Please contact the librarian.",
                )
                return redirect("my_reservations")

            Issue.objects.create(
                institution=student.institution,
                student=student,
                book=book,
            )

            book.quantity -= 1
            book.save(
                update_fields=["quantity"]
            )

            reservation.status = Reservation.Status.FULFILLED
            reservation.fulfilled_at = now

            reservation.save(
                update_fields=[
                    "status",
                    "fulfilled_at",
                    "updated_at",
                ]
            )

        messages.success(
            request,
            "Reservation claimed successfully. The book has been issued to you.",
        )

    except Exception:
        logger.exception("Reservation claim failed.")

        messages.error(
            request,
            "The reservation could not be claimed. Please contact the librarian.",
        )

    return redirect("my_reservations")


# =========================================================
# INSTITUTION ADMIN - RESERVATION MANAGEMENT
# =========================================================

@institution_admin_required
def reservation_admin_list(request):
    institution = request.current_institution

    refresh_expired_reservations(
        institution_id=institution.id
    )

    reservations = (
        scoped_queryset(request, Reservation)
        .select_related("student", "book")
    )

    # Preserve the institution-scoped statistics.
    institution_reservations = scoped_queryset(
        request,
        Reservation,
    )

    status_counts = {
        "waiting": institution_reservations.filter(
            status=Reservation.Status.WAITING
        ).count(),

        "ready": institution_reservations.filter(
            status=Reservation.Status.READY
        ).count(),

        "fulfilled": institution_reservations.filter(
            status=Reservation.Status.FULFILLED
        ).count(),

        "cancelled": institution_reservations.filter(
            status=Reservation.Status.CANCELLED
        ).count(),

        "expired": institution_reservations.filter(
            status=Reservation.Status.EXPIRED
        ).count(),
    }

    # Search and status filter.
    search_query = request.GET.get("q", "").strip()[:100]
    selected_status = request.GET.get("status", "").strip()

    valid_statuses = {
        value for value, label in Reservation.Status.choices
    }

    if selected_status in valid_statuses:
        reservations = reservations.filter(
            status=selected_status
        )
    else:
        selected_status = ""

    if search_query:
        reservations = reservations.filter(
            Q(student__name__icontains=search_query)
            | Q(student__student_id__icontains=search_query)
            | Q(book__title__icontains=search_query)
            | Q(book__author__icontains=search_query)
            | Q(book__isbn__icontains=search_query)
        )

    reservations = reservations.order_by(
        "created_at",
        "id",
    )

    filtered_count = reservations.count()

    paginator = Paginator(
        reservations,
        RESERVATIONS_PER_PAGE,
    )

    page_obj = paginator.get_page(
        request.GET.get("page")
    )

    return render(
        request,
        "core/reservation_admin_list.html",
        {
            "reservations": page_obj.object_list,
            "selected_status": selected_status,
            "status_choices": Reservation.Status.choices,
            "status_counts": status_counts,
            "institution": institution,
            "search_query": search_query,
            "filtered_count": filtered_count,
            "total_reservations": institution_reservations.count(),
            "page_obj": page_obj,
            "paginator": paginator,
        },
    )
