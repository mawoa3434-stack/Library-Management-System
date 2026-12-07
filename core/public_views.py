
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from institutions.models import Institution
from .models import Book, Category, Reservation


def get_public_institution(institution_code):
    """Return an active institution using its public institution code."""
    return get_object_or_404(
        Institution,
        institution_code__iexact=institution_code,
        status=Institution.Status.ACTIVE,
    )


def get_public_books(institution):
    """
    Return books with the number of currently valid READY reservations.

    Book.quantity represents copies currently available in the library,
    excluding copies already issued. A valid READY reservation holds
    one of those copies until its collection deadline.
    """
    now = timezone.now()

    valid_ready_reservation = (
        Q(reservations__status=Reservation.Status.READY)
        & (
            Q(reservations__expires_at__isnull=True)
            | Q(reservations__expires_at__gt=now)
        )
    )

    return (
        Book.objects
        .filter(institution=institution)
        .select_related("category", "institution")
        .annotate(
            ready_reservation_count=Count(
                "reservations",
                filter=valid_ready_reservation,
                distinct=True,
            )
        )
        .order_by("title")
    )


def add_public_availability(books):
    """Attach the actual borrowable-copy count to each book."""
    for book in books:
        book.available_to_borrow = max(
            book.quantity - book.ready_reservation_count,
            0,
        )

    return books


def public_institution_home(request, institution_code):
    institution = get_public_institution(institution_code)

    all_books = get_public_books(institution)

    total_books = all_books.count()

    total_copies = 0
    available_copies = 0
    available_titles = 0

    # Calculate institution-wide statistics without multiplying
    # book quantities through reservation joins.
    for quantity, ready_count in all_books.values_list(
        "quantity",
        "ready_reservation_count",
    ):
        borrowable = max(quantity - ready_count, 0)

        total_copies += quantity
        available_copies += borrowable

        if borrowable > 0:
            available_titles += 1

    search_query = request.GET.get("search", "").strip()

    books = all_books

    if search_query:
        books = books.filter(
            Q(title__icontains=search_query)
            | Q(author__icontains=search_query)
            | Q(isbn__icontains=search_query)
        )

    featured_books = add_public_availability(books[:8])

    categories = Category.objects.filter(
        institution=institution
    ).order_by("name")

    context = {
        "institution": institution,
        "books": featured_books,
        "categories": categories,
        "query": search_query,
        "total_books": total_books,
        "available_books": available_titles,
        "total_copies": total_copies,
        "available_copies": available_copies,
    }

    return render(request, "public_site/home.html", context)


def public_book_list(request, institution_code):
    institution = get_public_institution(institution_code)

    books = get_public_books(institution)

    search_query = request.GET.get("search", "").strip()
    category_id = request.GET.get("category", "").strip()
    availability = request.GET.get("availability", "").strip()

    if search_query:
        books = books.filter(
            Q(title__icontains=search_query)
            | Q(author__icontains=search_query)
            | Q(isbn__icontains=search_query)
        )

    if category_id:
        books = books.filter(category_id=category_id)

    if availability == "available":
        books = books.filter(
            quantity__gt=0
        ).exclude(
            quantity__lte=0
        )

        # READY reservations are included in the annotation.
        # Filter in Python below to avoid database-specific expressions.
        books = [
            book for book in books
            if book.quantity > book.ready_reservation_count
        ]

    elif availability == "unavailable":
        books = [
            book for book in books
            if book.quantity <= book.ready_reservation_count
        ]

    if not isinstance(books, list):
        books = add_public_availability(books)

    categories = Category.objects.filter(
        institution=institution
    ).order_by("name")

    paginator = Paginator(books, 12)
    page_obj = paginator.get_page(request.GET.get("page"))

    context = {
        "institution": institution,
        "page_obj": page_obj,
        "books": page_obj.object_list,
        "categories": categories,
        "query": search_query,
        "selected_category": category_id,
        "availability": availability,
    }

    return render(request, "public_site/book_list.html", context)


def public_book_detail(request, institution_code, book_id):
    institution = get_public_institution(institution_code)

    book = get_public_books(institution).filter(
        pk=book_id
    ).first()

    if book is None:
        book = get_object_or_404(
            Book,
            pk=book_id,
            institution=institution,
        )

        book.ready_reservation_count = 0

    add_public_availability([book])

    context = {
        "institution": institution,
        "book": book,
    }

    return render(request, "public_site/book_detail.html", context)


def public_about(request, institution_code):
    institution = get_public_institution(institution_code)

    return render(
        request,
        "public_site/about.html",
        {"institution": institution},
    )


def public_contact(request, institution_code):
    institution = get_public_institution(institution_code)

    return render(
        request,
        "public_site/contact.html",
        {"institution": institution},
    )


def public_faq(request, institution_code):
    institution = get_public_institution(institution_code)

    return render(
        request,
        "public_site/faq.html",
        {"institution": institution},
    )
