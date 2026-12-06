
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q, Count
from django.shortcuts import render, redirect, get_object_or_404

from .models import Book, Category, Issue
from .category_forms import CategoryForm, BookForm
from .views import (
    institution_admin_required,
    scoped_queryset,
    get_creation_institution,
)


# =========================================================
# CATEGORY MANAGEMENT
# =========================================================

@institution_admin_required
def category_list(request):
    institution = request.current_institution
    query = request.GET.get("search", "").strip()

    categories = Category.objects.filter(
        institution=institution
    ).annotate(
        book_count=Count("books")
    )

    if query:
        categories = categories.filter(
            Q(name__icontains=query)
            | Q(description__icontains=query)
        )

    categories = categories.order_by("name")

    return render(request, "core/category_list.html", {
        "categories": categories,
        "query": query,
        "total_categories": Category.objects.filter(
            institution=institution
        ).count(),
    })


@institution_admin_required
def category_add(request):
    institution = get_creation_institution(request)

    form = CategoryForm(
        request.POST or None,
        institution=institution,
    )

    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                category = form.save(commit=False)
                category.institution = institution
                category.save()

            messages.success(
                request,
                "Category created successfully."
            )
            return redirect("category_list")

        except IntegrityError:
            form.add_error(
                "name",
                "A category with this name already exists in your institution."
            )

    return render(request, "core/category_form.html", {
        "form": form,
        "page_title": "Add Category",
        "button_text": "Save Category",
    })


@institution_admin_required
def category_edit(request, category_id):
    category = get_object_or_404(
        Category,
        pk=category_id,
        institution=request.current_institution,
    )

    form = CategoryForm(
        request.POST or None,
        instance=category,
        institution=request.current_institution,
    )

    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                form.save()

            messages.success(
                request,
                "Category updated successfully."
            )
            return redirect("category_list")

        except IntegrityError:
            form.add_error(
                "name",
                "A category with this name already exists in your institution."
            )

    return render(request, "core/category_form.html", {
        "form": form,
        "page_title": "Edit Category",
        "button_text": "Update Category",
        "category": category,
    })


@institution_admin_required
def category_delete(request, category_id):
    category = get_object_or_404(
        Category,
        pk=category_id,
        institution=request.current_institution,
    )

    book_count = Book.objects.filter(
        institution=request.current_institution,
        category=category,
    ).count()

    if request.method == "POST":
        with transaction.atomic():
            category.delete()

        messages.success(
            request,
            "Category deleted. Existing books were preserved without a category."
        )
        return redirect("category_list")

    return render(request, "core/category_delete.html", {
        "category": category,
        "book_count": book_count,
    })


# =========================================================
# BOOK LIST, SEARCH, FILTER AND PAGINATION
# =========================================================

@institution_admin_required
def book_list(request):
    institution = request.current_institution

    query = request.GET.get("search", "").strip()
    category_id = request.GET.get("category", "").strip()

    books = (
        scoped_queryset(request, Book)
        .select_related("category", "institution")
    )

    categories = Category.objects.filter(
        institution=institution
    ).order_by("name")

    # Search by title, author or ISBN
    if query:
        books = books.filter(
            Q(title__icontains=query)
            | Q(author__icontains=query)
            | Q(isbn__icontains=query)
        )

    # Institution-specific category filter
    selected_category = ""

    if category_id.isdigit():
        valid_category = categories.filter(
            pk=int(category_id)
        ).first()

        if valid_category:
            books = books.filter(category=valid_category)
            selected_category = str(valid_category.pk)

    books = books.order_by("title", "id")

    # Pagination: 10 books per page
    paginator = Paginator(books, 10)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(request, "core/book_list.html", {
        "books": page_obj.object_list,
        "page_obj": page_obj,
        "paginator": paginator,
        "is_paginated": page_obj.has_other_pages(),
        "query": query,
        "categories": categories,
        "selected_category": selected_category,
        "total_books": paginator.count,
    })


# =========================================================
# ADD BOOK
# =========================================================

@institution_admin_required
def add_book(request):
    institution = get_creation_institution(request)

    form = BookForm(
        request.POST or None,
        institution=institution,
    )

    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                book = form.save(commit=False)
                book.institution = institution
                book.save()

            messages.success(
                request,
                "Book added successfully."
            )
            return redirect("book_list")

        except IntegrityError:
            form.add_error(
                "isbn",
                "This ISBN is already registered in your institution."
            )

    return render(request, "core/book_form.html", {
        "form": form,
        "page_title": "Add New Book",
        "button_text": "Save Book",
    })


# =========================================================
# EDIT BOOK
# =========================================================

@institution_admin_required
def edit_book(request, book_id):
    book = get_object_or_404(
        scoped_queryset(request, Book),
        pk=book_id,
    )

    form = BookForm(
        request.POST or None,
        instance=book,
        institution=request.current_institution,
    )

    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                updated_book = form.save(commit=False)

                # Institution ownership cannot be changed by form input.
                updated_book.institution = request.current_institution
                updated_book.save()

            messages.success(
                request,
                "Book updated successfully."
            )
            return redirect("book_list")

        except IntegrityError:
            form.add_error(
                "isbn",
                "This ISBN is already registered in your institution."
            )

    return render(request, "core/book_form.html", {
        "form": form,
        "page_title": "Edit Book",
        "button_text": "Update Book",
        "book": book,
    })


# =========================================================
# DELETE BOOK
# =========================================================

@institution_admin_required
def delete_book(request, book_id):
    with transaction.atomic():
        book = get_object_or_404(
            scoped_queryset(request, Book).select_for_update(),
            pk=book_id,
        )

        has_issue_history = Issue.objects.filter(
            book=book
        ).exists()

        if has_issue_history:
            messages.error(
                request,
                "This book cannot be deleted because it has issue history. "
                "Keep the book record to preserve library transaction history."
            )
            return redirect("book_list")

        if request.method == "POST":
            book.delete()

            messages.success(
                request,
                "Book deleted successfully."
            )
            return redirect("book_list")

    return render(request, "core/book_delete.html", {
        "book": book,
        "has_issue_history": False,
    })
