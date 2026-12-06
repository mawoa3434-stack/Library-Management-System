
from datetime import timedelta

from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from .models import Book, Reservation


RESERVATION_HOLD_DAYS = 3


@transaction.atomic
def allocate_waiting_reservations(book_id, now=None):
    """
    Expire overdue READY reservations and allocate available copies
    to waiting students in FIFO order.

    Book.quantity means physical copies currently available in the
    library (not already issued). READY reservations hold copies
    from this available stock.
    """
    now = now or timezone.now()

    book = (
        Book.objects
        .select_for_update()
        .get(pk=book_id)
    )

    # Expire reservations whose collection deadline has passed.
    Reservation.objects.filter(
        book=book,
        status=Reservation.Status.READY,
        expires_at__isnull=False,
        expires_at__lte=now,
    ).update(
        status=Reservation.Status.EXPIRED,
        updated_at=now,
    )

    # Count copies already held for students.
    ready_count = Reservation.objects.filter(
        book=book,
        status=Reservation.Status.READY,
    ).count()

    # Do not allocate more reservations than available copies.
    free_copies = max(book.quantity - ready_count, 0)

    if free_copies == 0:
        return 0

    waiting_reservations = list(
        Reservation.objects.filter(
            book=book,
            status=Reservation.Status.WAITING,
        )
        .order_by("created_at", "id")
        .select_for_update()[:free_copies]
    )

    hold_until = now + timedelta(days=RESERVATION_HOLD_DAYS)

    for reservation in waiting_reservations:
        reservation.status = Reservation.Status.READY
        reservation.ready_at = now
        reservation.expires_at = hold_until
        reservation.save(
            update_fields=[
                "status",
                "ready_at",
                "expires_at",
                "updated_at",
            ]
        )

    return len(waiting_reservations)


@transaction.atomic
def refresh_expired_reservations(institution_id=None):
    """
    Refresh reservation queues for books that have expired READY
    reservations. Optionally limit the operation to one institution.
    """
    expired_reservations = Reservation.objects.filter(
        status=Reservation.Status.READY,
        expires_at__isnull=False,
        expires_at__lte=timezone.now(),
    )

    if institution_id is not None:
        expired_reservations = expired_reservations.filter(
            institution_id=institution_id
        )

    book_ids = list(
        expired_reservations
        .values_list("book_id", flat=True)
        .distinct()
    )

    allocated_total = 0

    for book_id in book_ids:
        allocated_total += allocate_waiting_reservations(book_id)

    return allocated_total


def get_unreserved_quantity(book):
    """
    Return available copies that are not held for READY reservations.
    """
    ready_count = Reservation.objects.filter(
        book=book,
        status=Reservation.Status.READY,
    ).count()

    return max(book.quantity - ready_count, 0)
