from django.core.paginator import Paginator
from django.db.models import Q, Sum, Count
from django.shortcuts import render, get_object_or_404

from institutions.models import Institution
from .models import Book, Category, Issue


def get_public_institution(institution_code):
    """
    Only active institutions can display a public website.
    """
    return get_object_or_404(
        Institution,
        institution_code__iexact=institution_code,
        status=Institution.Status.ACTIVE,
    )


def public_institution_home(request, institution_code):
    institution = get_public_institution(institution_code)

    books = Book.objects.filter(
        institution=institution
    ).select_related("category")

    total_books = books.count()

    available_titles = books.filter(quantity__gt=0).count()

    total_copies = books.aggregate(
        total=Sum("quantity")
    )["total"] or 0

    available_copies = total_copies

    search_query = request.GET.get("search", "").strip()

    if search_query:
        books = books.filter(
            Q(title__icontains=search_query)
            | Q(author__icontains=search_query)
            | Q(isbn__icontains=search_query)
        )

    featured_books = books.order_by("title")[:8]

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

    return render(
        request,
        "public_site/home.html",
        context,
    )


def public_book_list(request, institution_code):
    institution = get_public_institution(institution_code)

    books = Book.objects.filter(
        institution=institution
    ).select_related("category")

    search_query = request.GET.get("search", "").strip()
    selected_category = request.GET.get("category", "").strip()
    availability = request.GET.get("availability", "").strip()

    if search_query:
        books = books.filter(
            Q(title__icontains=search_query)
            | Q(author__icontains=search_query)
            | Q(isbn__icontains=search_query)
        )

    if selected_category.isdigit():
        books = books.filter(category_id=int(selected_category))

    if availability == "available":
        books = books.filter(quantity__gt=0)
    elif availability == "unavailable":
        books = books.filter(quantity=0)

    books = books.order_by("title")

    paginator = Paginator(books, 12)
    page_obj = paginator.get_page(request.GET.get("page"))

    categories = Category.objects.filter(
        institution=institution
    ).order_by("name")

    context = {
        "institution": institution,
        "page_obj": page_obj,
        "books": page_obj.object_list,
        "categories": categories,
        "query": search_query,
        "selected_category": selected_category,
        "availability": availability,
    }

    return render(
        request,
        "public_site/book_list.html",
        context,
    )


def public_book_detail(request, institution_code, book_id):
    institution = get_public_institution(institution_code)

    book = get_object_or_404(
        Book.objects.select_related("category"),
        pk=book_id,
        institution=institution,
    )

    context = {
        "institution": institution,
        "book": book,
    }

    return render(
        request,
        "public_site/book_detail.html",
        context,
    )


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