from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.views import LoginView
from django.contrib.auth.decorators import login_required
from django.db import transaction, IntegrityError
from django.db.models import Q, Sum, Count, F
from django.core.paginator import Paginator
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone

from .models import Book, Student, Issue, Reservation
from .reservation_services import  (
    refresh_expired_reservations,
    allocate_waiting_reservations,
)
from .forms import StudentForm, StudentRegistrationForm
from institutions.models import Institution, Membership


# =====================================================
# ROLE AND TENANT ACCESS CONTROL
# =====================================================

PLATFORM_ADMIN_GROUP = "Platform Super Admin"

ADMIN_ROLES = {
    Membership.Role.OWNER,
    Membership.Role.INSTITUTION_ADMIN,
    Membership.Role.CHIEF_LIBRARIAN,
    Membership.Role.LIBRARIAN,
}

REGISTRATION_INSTITUTION_STATUSES = {
    Institution.Status.ACTIVE,
    Institution.Status.PENDING,
}


def is_platform_admin(user):
    if not user.is_authenticated:
        return False

    return (
        user.is_superuser
        and user.is_staff
        and user.groups.filter(
            name=PLATFORM_ADMIN_GROUP
        ).exists()
    )


def is_admin(user):
    if not user.is_authenticated:
        return False

    if is_platform_admin(user):
        return True

    return Membership.objects.filter(
        user=user,
        is_active=True,
        role__in=ADMIN_ROLES,
        institution__status__in=[
            Institution.Status.ACTIVE,
            Institution.Status.PENDING,
        ],
    ).exists()


def institution_admin_required(view_func):

    @login_required
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):

        # Platform Super Admin
        if is_platform_admin(request.user):

            institution_id = request.session.get(
                "platform_selected_institution_id"
            )

            if not institution_id:
                messages.info(
                    request,
                    "Please select an institution first."
                )
                return redirect("platform_dashboard")

            institution = get_object_or_404(
                Institution,
                id=institution_id
            )

            if institution.status == Institution.Status.SUSPENDED:
                request.session.pop(
                    "platform_selected_institution_id",
                    None
                )

                messages.error(
                    request,
                    "This institution is suspended."
                )

                return redirect("platform_dashboard")

            request.current_institution = institution

            return view_func(request, *args, **kwargs)

        # Institution Admin / Librarian
        membership = Membership.objects.filter(
            user=request.user,
            is_active=True,
            role__in=ADMIN_ROLES,
            institution__status__in=[
                Institution.Status.ACTIVE,
                Institution.Status.PENDING,
            ],
        ).select_related(
            "institution"
        ).order_by(
            "-joined_at"
        ).first()

        if not membership:
            messages.error(
                request,
                "You do not have an active Institution Admin membership."
            )
            return redirect("user_dashboard")

        request.current_institution = membership.institution

        return view_func(request, *args, **kwargs)

    return wrapper


def scoped_queryset(request, model):

    institution = getattr(
        request,
        "current_institution",
        None
    )

    if institution is None:
        return model.objects.none()

    return model.objects.filter(
        institution=institution
    )


def get_creation_institution(request):

    return getattr(
        request,
        "current_institution",
        None
    )



# =====================================================
# PUBLIC HOME PAGE
# =====================================================



def public_home(request):
    query = request.GET.get("search", "").strip()
    institution_code = request.GET.get("institution", "").strip()

    now = timezone.now()

    # Only active institutions.
    active_institutions = Institution.objects.filter(
        status=Institution.Status.ACTIVE
    ).order_by("name")

    institution = None

    if institution_code:
        institution = active_institutions.filter(
            institution_code=institution_code
        ).first()

    # Select books according to institution.
    if institution_code and institution is None:
        all_books = Book.objects.none()

    elif institution:
        all_books = Book.objects.filter(
            institution=institution
        )

    else:
        all_books = Book.objects.filter(
            institution__in=active_institutions
        )

    # Count only valid READY reservations.
    all_books = all_books.annotate(
        ready_reservation_count=Count(
            "reservations",
            filter=(
                Q(reservations__status=Reservation.Status.READY)
                & (
                    Q(reservations__expires_at__isnull=True)
                    | Q(reservations__expires_at__gt=now)
                )
            ),
            distinct=True,
        )
    ).order_by("title")

    # Calculate accurate availability.
    all_book_list = list(all_books)

    total_available_titles = 0
    total_available_copies = 0

    for book in all_book_list:
        book.available_to_borrow = max(
            book.quantity - book.ready_reservation_count,
            0
        )

        if book.available_to_borrow > 0:
            total_available_titles += 1
            total_available_copies += book.available_to_borrow

    # Search books.
    if query:
        books = [
            book for book in all_book_list
            if (
                query.casefold() in book.title.casefold()
                or query.casefold() in book.author.casefold()
            )
        ]
    else:
        books = all_book_list

    context = {
        "books": books[:12],
        "query": query,
        "institution": institution,
        "active_institutions": active_institutions,
        "total_books": len(all_book_list),
        "available_books": total_available_titles,
        "available_copies": total_available_copies,
    }

    return render(
        request,
        "public_home.html",
        context
    )


# =====================================================
# ADMIN DASHBOARD
# =====================================================

@institution_admin_required

@institution_admin_required
def home(request):

    # Current institution
    institution = request.current_institution

    # Institution-wise data
    books = scoped_queryset(request, Book)
    students = scoped_queryset(request, Student)
    issues = scoped_queryset(request, Issue)

    # Book statistics
    total_books = books.count()

    available_titles = books.filter(
        quantity__gt=0
    ).count()

    available_copies = sum(
        books.values_list("quantity", flat=True)
    )

    # Student statistics
    total_students = students.count()

    # Issue statistics
    issued_records = issues.filter(
        return_date__isnull=True
    )

    returned_records = issues.filter(
        return_date__isnull=False
    )

    issued_books = issued_records.count()
    returned_books = returned_records.count()


    today = timezone.localdate()

    total_fine = 0
    paid_fine = 0
    pending_fine = 0

    # Fine and overdue calculations
    today = timezone.localdate()

    total_fine = 0
    paid_fine = 0
    pending_fine = 0
    overdue_books = 0

    all_issues = issues.select_related(
        "student", "book"
    )

    for issue in all_issues:
        fine = issue.calculate_fine()

        # Total accrued fine
        total_fine += fine

        # Paid fine
        if issue.fine_paid:
            paid_fine += fine

        # Pending fine: only after book return
        elif issue.return_date is not None:
            pending_fine += fine

        # Count each overdue book only once
        due_date = issue.issue_date + timedelta(days=14)

        if (
            issue.return_date is None
            and today > due_date
        ):
            overdue_books += 1

    # Recent activities

    recent_issues = issues.select_related(
        "student", "book"
    ).order_by("-issue_date")[:8]

    context = {
        "institution": institution,

        "total_books": total_books,
        "available_titles": available_titles,
        "available_copies": available_copies,

        "total_students": total_students,

        "issued_books": issued_books,
        "returned_books": returned_books,

        "total_fine": total_fine,
        "paid_fine": paid_fine,
        "pending_fine": pending_fine,

        "overdue_books": overdue_books,

        "recent_issues": recent_issues,
    }

    return render(request, "home.html", context)

# =====================================================
# BOOK LIST AND SEARCH
# =====================================================

@institution_admin_required
def book_list(request):

    query = request.GET.get(
        "search",
        ""
    ).strip()

    books = scoped_queryset(request, Book)

    if query:
        books = books.filter(
            Q(title__icontains=query) |
            Q(author__icontains=query)
        )

    context = {
        "books": books.order_by("title"),
        "query": query,
    }

    return render(
        request,
        "book_list.html",
        context
    )


# =====================================================
# ADD BOOK
# =====================================================

@institution_admin_required
def add_book(request):

    if request.method == "POST":

        institution = get_creation_institution(request)

        if not institution:
            messages.error(
                request,
                "Please select an institution."
            )
            return redirect("add_book")

        try:
            Book.objects.create(
                institution=institution,
                title=request.POST.get(
                    "title", ""
                ).strip(),
                author=request.POST.get(
                    "author", ""
                ).strip(),
                isbn=request.POST.get(
                    "isbn", ""
                ).strip(),
                quantity=request.POST.get(
                    "quantity", 1
                ),
            )

            messages.success(
                request,
                "Book added successfully!"
            )

            return redirect("book_list")

        except (IntegrityError, ValueError):
            messages.error(
                request,
                "Could not add book. Check the ISBN and quantity."
            )

    return render(
        request,
        "add_book.html"
    )


# =====================================================
# EDIT BOOK
# =====================================================

@institution_admin_required
def edit_book(request, book_id):

    book = get_object_or_404(
        scoped_queryset(request, Book),
        id=book_id
    )

    if request.method == "POST":

        book.title = request.POST.get(
            "title", ""
        ).strip()

        book.author = request.POST.get(
            "author", ""
        ).strip()

        book.isbn = request.POST.get(
            "isbn", ""
        ).strip()

        try:
            book.quantity = request.POST.get(
                "quantity"
            )

            book.save()

            messages.success(
                request,
                "Book updated successfully!"
            )

            return redirect("book_list")

        except (IntegrityError, ValueError):
            messages.error(
                request,
                "Could not update book. Check the ISBN and quantity."
            )

    return render(
        request,
        "edit_book.html",
        {"book": book}
    )


# =====================================================
# DELETE BOOK
# =====================================================

@institution_admin_required
def delete_book(request, book_id):

    book = get_object_or_404(
        scoped_queryset(request, Book),
        id=book_id
    )

    if request.method == "POST":

        book.delete()

        messages.success(
            request,
            "Book deleted successfully!"
        )

        return redirect("book_list")

    return render(
        request,
        "delete_book.html",
        {"book": book}
    )

# =====================================================
# STUDENT LIST, SEARCH, FILTER AND PAGINATION
# =====================================================

@institution_admin_required
def student_list(request):

    query = request.GET.get("search", "").strip()
    department = request.GET.get("department", "").strip()

    students = scoped_queryset(
        request,
        Student
    ).select_related(
        "institution",
        "user"
    ).annotate(
        issue_count=Count("issue", distinct=True)
    )

    if query:
        students = students.filter(
            Q(name__icontains=query) |
            Q(student_id__icontains=query) |
            Q(department__icontains=query) |
            Q(phone__icontains=query)
        )

    if department:
        students = students.filter(
            department__iexact=department
        )

    department_options = scoped_queryset(
        request,
        Student
    ).exclude(
        department__exact=""
    ).values_list(
        "department",
        flat=True
    ).distinct().order_by("department")

    paginator = Paginator(
        students.order_by("name", "student_id"),
        10
    )

    page_obj = paginator.get_page(
        request.GET.get("page")
    )

    context = {
        "students": page_obj.object_list,
        "page_obj": page_obj,
        "query": query,
        "selected_department": department,
        "departments": department_options,
        "total_students": paginator.count,
    }

    return render(
        request,
        "student_list.html",
        context
    )


# =====================================================
# ADD STUDENT
# =====================================================

@institution_admin_required
def add_student(request):

    institution = get_creation_institution(request)

    if institution is None:
        messages.error(
            request,
            "Please select an institution first."
        )
        return redirect("student_list")

    form = StudentForm(
        request.POST or None,
        institution=institution
    )

    if request.method == "POST" and form.is_valid():

        try:
            with transaction.atomic():

                student = form.save(commit=False)
                student.institution = institution
                student.save()

            messages.success(
                request,
                "Student added successfully!"
            )

            return redirect("student_list")

        except IntegrityError:
            form.add_error(
                "student_id",
                "This Student ID already exists in this institution."
            )

    return render(
        request,
        "add_student.html",
        {
            "form": form,
            "institution": institution,
        }
    )


# =====================================================
# STUDENT PROFILE AND ISSUE HISTORY
# =====================================================

@institution_admin_required
def student_detail(request, student_id):

    student = get_object_or_404(
        scoped_queryset(request, Student).select_related(
            "institution",
            "user"
        ),
        pk=student_id
    )

    issue_history = scoped_queryset(
        request,
        Issue
    ).filter(
        student=student
    ).select_related(
        "book"
    ).order_by(
        "-issue_date"
    )

    today = timezone.localdate()

    total_issues = issue_history.count()

    active_issues = issue_history.filter(
        return_date__isnull=True
    ).count()

    returned_issues = issue_history.filter(
        return_date__isnull=False
    ).count()

    total_fine = sum(
        issue.calculate_fine()
        for issue in issue_history
    )

    for issue in issue_history:
        issue.due_date = issue.issue_date + timedelta(days=14)
        issue.fine_amount = issue.calculate_fine()

        issue.is_overdue = (
            issue.return_date is None
            and today > issue.due_date
        )

    context = {
        "student": student,
        "issue_history": issue_history,
        "total_issues": total_issues,
        "active_issues": active_issues,
        "returned_issues": returned_issues,
        "total_fine": total_fine,
    }

    return render(
        request,
        "student_detail.html",
        context
    )


# =====================================================
# EDIT STUDENT
# =====================================================

@institution_admin_required
def edit_student(request, student_id):

    student = get_object_or_404(
        scoped_queryset(request, Student).select_related("institution"),
        pk=student_id
    )

    form = StudentForm(
        instance=student,
        institution=request.current_institution
    )

    if request.method == "POST":

        try:
            with transaction.atomic():

                # Lock the Student record before updating it.
                student = get_object_or_404(
                    scoped_queryset(
                        request,
                        Student
                    ).select_for_update(),
                    pk=student_id
                )

                form = StudentForm(
                    request.POST,
                    instance=student,
                    institution=request.current_institution
                )

                if form.is_valid():
                    form.save()

                    messages.success(
                        request,
                        "Student updated successfully!"
                    )

                    return redirect(
                        "student_detail",
                        student_id=student.pk
                    )

        except IntegrityError:
            form.add_error(
                "student_id",
                "This Student ID already exists in this institution."
            )

    return render(
        request,
        "edit_student.html",
        {
            "student": student,
            "form": form,
        }
    )


# =====================================================
# DELETE STUDENT - PROTECTED
# =====================================================

@institution_admin_required
def delete_student(request, student_id):

    student = get_object_or_404(
        scoped_queryset(request, Student).select_related("user"),
        pk=student_id
    )

    if request.method == "POST":

        with transaction.atomic():

            # Lock the Student record before checking related records.
            student = get_object_or_404(
                scoped_queryset(
                    request,
                    Student
                ).select_for_update(),
                pk=student_id
            )

            has_issue_history = Issue.objects.filter(
                institution=request.current_institution,
                student=student
            ).exists()

            if has_issue_history:

                messages.error(
                    request,
                    "This student cannot be deleted because issue history exists. "
                    "Preserving library transaction history is required."
                )

                return redirect(
                    "student_detail",
                    student_id=student.pk
                )

            if student.user_id is not None:

                messages.error(
                    request,
                    "This student has a linked login account. "
                    "Unlink the account before deleting the student profile."
                )

                return redirect(
                    "student_detail",
                    student_id=student.pk
                )

            student.delete()

        messages.success(
            request,
            "Student deleted successfully!"
        )

        return redirect("student_list")

    return render(
        request,
        "delete_student.html",
        {
            "student": student,
        }
    )

# =====================================================
# ISSUE BOOK
# =====================================================


@institution_admin_required
def issue_book(request):

    # Expire old holds and allocate available copies.
    refresh_expired_reservations(
        institution_id=request.current_institution.id
    )

    students = scoped_queryset(request, Student)

    books = scoped_queryset(
    request,
    Book
).annotate(
    ready_reservation_count=Count(
        "reservations",
        filter=Q(
            reservations__status=Reservation.Status.READY
        )
    )
).filter(
    quantity__gt=F("ready_reservation_count")
)
    if request.method == "POST":

        student_id = request.POST.get("student")
        book_id = request.POST.get("book")

        with transaction.atomic():

            student = get_object_or_404(
                students,
                id=student_id
            )

            book = get_object_or_404(
                scoped_queryset(
                    request,
                    Book
                ).select_for_update(),
                id=book_id
            )

            # Count copies currently held for READY reservations.
            ready_reservation_count = Reservation.objects.filter(
                institution=request.current_institution,
                book=book,
                status=Reservation.Status.READY,
            ).count()

            unreserved_copies = max(
                book.quantity - ready_reservation_count,
                0
            )

            if student.institution_id != book.institution_id:

                messages.error(
                    request,
                    "Student and Book must belong to the same institution."
                )

            elif unreserved_copies <= 0:

                messages.error(
                    request,
                    "No unreserved copies are available. Available copies are reserved for students."
                )

            else:

                Issue.objects.create(
                    institution=student.institution,
                    student=student,
                    book=book
                )

                book.quantity -= 1

                book.save(
                    update_fields=["quantity"]
                )

                messages.success(
                    request,
                    "Book issued successfully!"
                )

                return redirect("issue_list")

    context = {
        "students": students,
        "books": books,
    }

    return render(
        request,
        "issue_book.html",
        context
    )

# =====================================================
# ISSUE LIST
# =====================================================

@institution_admin_required
def issue_list(request):

    issues = scoped_queryset(
        request,
        Issue
    ).select_related(
        "student",
        "book"
    ).order_by(
        "-issue_date"
    )

    return render(
        request,
        "issue_list.html",
        {"issues": issues}
    )


# =====================================================
# RETURN BOOK
# =====================================================


@institution_admin_required
def return_book(request, issue_id):

    issues = scoped_queryset(
        request,
        Issue
    )

    issue = get_object_or_404(
        issues.select_related(
            "book",
            "student"
        ),
        id=issue_id,
        return_date__isnull=True
    )

    if request.method == "POST":

        with transaction.atomic():

            # Lock the book first to maintain consistent lock ordering.
            locked_book = get_object_or_404(
                scoped_queryset(
                    request,
                    Book
                ).select_for_update(),
                id=issue.book_id
            )

            locked_issue = get_object_or_404(
                scoped_queryset(
                    request,
                    Issue
                ).select_for_update(),
                id=issue_id,
                return_date__isnull=True
            )

            # Mark the book as returned.
            locked_issue.return_date = timezone.now().date()

            locked_issue.save(
                update_fields=["return_date"]
            )

            # Increase available stock.
            locked_book.quantity += 1

            locked_book.save(
                update_fields=["quantity"]
            )

            # Allocate the returned copy to the next waiting student.
            allocated_count = allocate_waiting_reservations(
                locked_book.id
            )

        if allocated_count > 0:

            messages.success(
                request,
                "Book returned successfully! The next waiting reservation has been marked ready for collection."
            )

        else:

            messages.success(
                request,
                "Book returned successfully! The book is now available."
            )

        return redirect("issue_list")

    return render(
        request,
        "return_book.html",
        {"issue": issue}
    )
# =====================================================
# STUDENT REGISTRATION
# =====================================================


def register(request, institution_code=None):

    if request.user.is_authenticated:
        return redirect("user_dashboard")

    locked_institution = None

    # Institution-specific public registration.
    if institution_code:
        locked_institution = get_object_or_404(
            Institution,
            institution_code__iexact=institution_code,
            status=Institution.Status.ACTIVE,
        )

    form = StudentRegistrationForm(
        request.POST or None,
        institution=locked_institution,
    )

    if request.method == "POST" and form.is_valid():

        try:
            with transaction.atomic():

                selected_institution = (
                    locked_institution or form.institution
                )

                institution = Institution.objects.select_for_update().get(
                    pk=selected_institution.pk
                )

                if locked_institution is not None:
                    allowed = (
                        institution.status == Institution.Status.ACTIVE
                    )
                else:
                    allowed = (
                        institution.status
                        in REGISTRATION_INSTITUTION_STATUSES
                    )

                if not allowed:
                    form.add_error(
                        "institution_code",
                        "Registration is unavailable for this institution."
                    )

                else:
                    # Lock and recheck the exact Student profile.
                    student = (
                        Student.objects.select_for_update()
                        .select_related("institution")
                        .get(
                            pk=form.student_profile.pk,
                            institution=institution,
                            user__isnull=True,
                        )
                    )

                    user = form.save()

                    student.user = user
                    student.save(update_fields=["user"])

                    membership, created = Membership.objects.get_or_create(
                        user=user,
                        institution=institution,
                        defaults={
                            "role": Membership.Role.MEMBER,
                            "is_active": True,
                        },
                    )

                    if not created:
                        if membership.institution_id != student.institution_id:
                            raise IntegrityError(
                                "Student membership institution mismatch."
                            )

                        if not membership.is_active:
                            membership.is_active = True
                            membership.save(update_fields=["is_active"])

            if not form.errors:
                messages.success(
                    request,
                    "Your account has been created successfully. You can now log in."
                )
                return redirect("login")

        except (Student.DoesNotExist, Institution.DoesNotExist):
            form.add_error(
                "student_id",
                "This Student ID is invalid, already linked, or does not belong "
                "to the selected institution."
            )

        except IntegrityError:
            form.add_error(
                None,
                "Could not create your account. Please try again."
            )

    return render(
        request,
        "registration/register.html",
        {
            "form": form,
            "institution": locked_institution,
            "institution_code": institution_code,
        },
    )

# =====================================================
# STUDENT DASHBOARD
# =====================================================

@login_required

def user_dashboard(request):

    student = Student.objects.filter(
        user=request.user
    ).select_related(
        "institution"
    ).first()

    query = request.GET.get("search", "").strip()

    total_book_titles = 0
    available_titles = 0
    unavailable_titles = 0
    available_copies = 0

    total_issue_records = 0
    currently_issued = 0
    returned_books = 0

    total_fine = 0
    total_paid_fine = 0
    paid_fine_records = 0
    fine_due_records = 0

    books = Book.objects.none()
    issues = Issue.objects.none()
    reservations = Reservation.objects.none()
    active_reservations = 0

    if student and student.institution_id:

        # Expire old READY reservations and allocate the queue.
        refresh_expired_reservations(
            institution_id=student.institution_id
        )

        all_books = Book.objects.filter(
            institution=student.institution
        ).annotate(
            ready_reservation_count=Count(
                "reservations",
                filter=Q(
                    reservations__status=Reservation.Status.READY
                ),
            )
        )

        all_book_list = list(all_books)

        total_book_titles = len(all_book_list)

        # A READY reservation holds one available copy.
        for book in all_book_list:
            book.available_to_borrow = max(
                book.quantity - book.ready_reservation_count,
                0,
            )

        available_titles = sum(
            1 for book in all_book_list
            if book.available_to_borrow > 0
        )

        unavailable_titles = (
            total_book_titles - available_titles
        )

        available_copies = sum(
            book.available_to_borrow
            for book in all_book_list
        )

        # Student's active reservation book IDs.
        active_reserved_book_ids = set(
            Reservation.objects.filter(
                institution=student.institution,
                student=student,
                status__in=[
                    Reservation.Status.WAITING,
                    Reservation.Status.READY,
                ],
            ).values_list("book_id", flat=True)
        )

        for book in all_book_list:
            book.has_active_reservation = (
                book.id in active_reserved_book_ids
            )

        # Preserve the existing book search.
        books = Book.objects.filter(
            institution=student.institution
        ).annotate(
            ready_reservation_count=Count(
                "reservations",
                filter=Q(
                    reservations__status=Reservation.Status.READY
                ),
            )
        ).order_by("title")

        if query:
            books = books.filter(
                Q(title__icontains=query)
                | Q(author__icontains=query)
            )

        # Add the calculated availability to displayed books.
        for book in books:
            book.available_to_borrow = max(
                book.quantity - book.ready_reservation_count,
                0,
            )
            book.has_active_reservation = (
                book.id in active_reserved_book_ids
            )

        reservations = Reservation.objects.filter(
            institution=student.institution,
            student=student,
        ).select_related(
            "book"
        ).order_by("-created_at", "-id")

        active_reservations = reservations.filter(
            status__in=[
                Reservation.Status.WAITING,
                Reservation.Status.READY,
            ]
        ).count()

        # Existing issue and fine calculations.
        issues = Issue.objects.filter(
            institution=student.institution,
            student=student,
        ).select_related(
            "book"
        ).order_by("-issue_date")

        today = timezone.localdate()

        for issue in issues:

            issue.due_date = (
                issue.issue_date + timedelta(days=14)
            )

            issue.fine_amount = issue.calculate_fine()

            issue.outstanding_fine = (
                0 if issue.fine_paid else issue.fine_amount
            )

            if issue.fine_paid:
                issue.fine_status = "Paid"

            elif issue.fine_amount > 0:
                issue.fine_status = "Due"

            else:
                issue.fine_status = "No Fine"

            # Fine payment is allowed only after book return.
            issue.can_pay_fine = (
                issue.return_date is not None
                and issue.fine_amount > 0
                and not issue.fine_paid
            )

            if issue.return_date is None:

                issue.days_remaining = max(
                    (issue.due_date - today).days,
                    0
                )

                issue.is_overdue = (
                    today > issue.due_date
                )

            else:
                issue.days_remaining = 0
                issue.is_overdue = False

        total_issue_records = issues.count()

        currently_issued = issues.filter(
            return_date__isnull=True
        ).count()

        returned_books = issues.filter(
            return_date__isnull=False
        ).count()

        total_fine = sum(
            issue.outstanding_fine
            for issue in issues
            if issue.return_date is not None
        )

        total_paid_fine = sum(
            issue.fine_amount
            for issue in issues
            if issue.fine_paid
        )

        paid_fine_records = issues.filter(
            fine_paid=True
        ).count()

        fine_due_records = sum(
            1 for issue in issues
            if issue.can_pay_fine
        )

    context = {
        "books": books,
        "student": student,
        "issues": issues,
        "reservations": reservations,
        "active_reservations": active_reservations,
        "query": query,

        "total_fine": total_fine,
        "total_paid_fine": total_paid_fine,

        "total_book_titles": total_book_titles,
        "available_titles": available_titles,
        "unavailable_titles": unavailable_titles,
        "available_copies": available_copies,

        "total_issue_records": total_issue_records,
        "currently_issued": currently_issued,
        "returned_books": returned_books,

        "paid_fine_records": paid_fine_records,
        "fine_due_records": fine_due_records,
    }

    return render(
        request,
        "user_dashboard.html",
        context
    )

# =====================================================
# CUSTOM LOGIN
# =====================================================

class CustomLoginView(LoginView):

    def get_success_url(self):

        # Respect Django's safe "next" redirect.
        redirect_to = self.get_redirect_url()

        if redirect_to:
            return redirect_to

        user = self.request.user

        # Platform Super Admin.
        if is_platform_admin(user):
            return "/platform-admin/"

        # Institution Admin / Librarian.
        membership = Membership.objects.filter(
            user=user,
            is_active=True,
            role__in=ADMIN_ROLES,
            institution__status__in=[
                Institution.Status.ACTIVE,
                Institution.Status.PENDING,
            ],
        ).select_related(
            "institution"
        ).order_by(
            "-joined_at"
        ).first()

        if membership:
            return "/admin-dashboard/"

        # Normal Student / Member.
        return "/user-dashboard/"


# =====================================================
# FINE REPORT
# =====================================================

@institution_admin_required
def fine_report(request):

    today = timezone.localdate()

    issues = scoped_queryset(
        request,
        Issue
    ).select_related(
        "student",
        "book"
    ).order_by(
        "-issue_date",
        "-id"
    )

    fine_issues = []

    total_accrued = 0
    total_paid = 0
    collectible_pending = 0
    active_loan_fine = 0

    for issue in issues:

        issue.due_date = (
            issue.issue_date + timedelta(days=14)
        )

        issue.fine_amount = issue.calculate_fine()

        issue.late_days = max(
            ((
                issue.return_date
                or today
            ) - issue.due_date).days,
            0
        )

        if issue.fine_amount <= 0:
            continue

        total_accrued += issue.fine_amount

        if issue.fine_paid:

            issue.fine_status = "Paid"

            total_paid += issue.fine_amount

        elif issue.return_date is None:

            issue.fine_status = "Awaiting Return"

            issue.can_pay_fine = False

            active_loan_fine += issue.fine_amount

        else:

            issue.fine_status = "Pending Payment"

            issue.can_pay_fine = True

            collectible_pending += issue.fine_amount

        fine_issues.append(issue)

    context = {
        "issues": fine_issues,

        "total_fine": total_accrued,
        "total_accrued": total_accrued,

        "total_paid": total_paid,

        "total_due": collectible_pending,
        "collectible_pending": collectible_pending,

        "active_loan_fine": active_loan_fine,
    }

    return render(
        request,
        "fine_report.html",
        context
    )


# =====================================================
# FINE PAYMENT
# =====================================================

@institution_admin_required
def fine_payment(request):

    if request.method == "POST":

        issue_id = request.POST.get("issue_id")

        try:
            issue_id = int(issue_id)

        except (TypeError, ValueError):

            messages.error(
                request,
                "Invalid fine payment request."
            )

            return redirect("fine_payment")

        with transaction.atomic():

            issue = get_object_or_404(
                scoped_queryset(
                    request,
                    Issue
                ).select_for_update(),
                id=issue_id
            )

            # Payment is allowed only after book return.
            if issue.return_date is None:

                messages.error(
                    request,
                    "Fine payment is allowed only after the book is returned."
                )

            elif issue.fine_paid:

                messages.warning(
                    request,
                    "Fine has already been paid."
                )

            else:

                fine_amount = issue.calculate_fine()

                if fine_amount <= 0:

                    messages.error(
                        request,
                        "No fine is due for this book."
                    )

                else:

                    issue.fine_paid = True

                    issue.fine_paid_date = timezone.localdate()

                    issue.save(
                        update_fields=[
                            "fine_paid",
                            "fine_paid_date"
                        ]
                    )

                    messages.success(
                        request,
                        f"Fine payment successful! Amount: {fine_amount} Taka."
                    )

        return redirect("fine_payment")

    today = timezone.localdate()

    issues = scoped_queryset(
        request,
        Issue
    ).select_related(
        "student",
        "book"
    ).order_by(
        "-issue_date",
        "-id"
    )

    fine_issues = []

    total_accrued = 0
    total_paid = 0
    collectible_pending = 0
    active_loan_fine = 0

    for issue in issues:

        issue.fine_amount = issue.calculate_fine()

        issue.due_date = (
            issue.issue_date + timedelta(days=14)
        )

        issue.late_days = max(
            ((
                issue.return_date
                or today
            ) - issue.due_date).days,
            0
        )

        if issue.fine_amount <= 0:
            continue

        total_accrued += issue.fine_amount

        issue.can_pay_fine = False

        if issue.fine_paid:

            issue.fine_status = "Paid"

            total_paid += issue.fine_amount

        elif issue.return_date is None:

            issue.fine_status = "Awaiting Return"

            active_loan_fine += issue.fine_amount

        else:

            issue.fine_status = "Pending Payment"

            issue.can_pay_fine = True

            collectible_pending += issue.fine_amount

        fine_issues.append(issue)

    context = {
        "issues": fine_issues,

        "total_fine": total_accrued,
        "total_accrued": total_accrued,

        "total_paid": total_paid,

        "total_due": collectible_pending,
        "collectible_pending": collectible_pending,

        "active_loan_fine": active_loan_fine,
    }

    return render(
        request,
        "fine_payment.html",
        context
    )
