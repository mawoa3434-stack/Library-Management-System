
from datetime import timedelta

from django.test import TestCase
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from institutions.models import Institution, Membership
from .models import Category, Book, Student, Issue, Reservation
from .category_forms import BookForm
from .forms import StudentForm
from .reservation_services import allocate_waiting_reservations


User = get_user_model()


class LibraryTestSetup(TestCase):
    """Shared setup for institution-wise library tests."""

    def setUp(self):
        self.institution_one = Institution.objects.create(
            name="Test Library One",
            institution_code="TESTLIB001",
            institution_type=Institution.InstitutionType.PRIVATE_LIBRARY,
            status=Institution.Status.ACTIVE,
        )

        self.institution_two = Institution.objects.create(
            name="Test Library Two",
            institution_code="TESTLIB002",
            institution_type=Institution.InstitutionType.PRIVATE_LIBRARY,
            status=Institution.Status.ACTIVE,
        )

        self.admin_user = User.objects.create_user(
            username="test_library_admin",
            email="testadmin@example.com",
            password="TestPassword123!",
        )

        Membership.objects.create(
            user=self.admin_user,
            institution=self.institution_one,
            role=Membership.Role.INSTITUTION_ADMIN,
            is_active=True,
        )

        self.client.force_login(self.admin_user)

        self.category_one = Category.objects.create(
            institution=self.institution_one,
            name="Programming",
            description="Programming books",
        )

        self.category_two = Category.objects.create(
            institution=self.institution_two,
            name="Science",
            description="Science books",
        )

        self.book = Book.objects.create(
            institution=self.institution_one,
            category=self.category_one,
            title="Test Python Book",
            author="Test Author",
            isbn="TEST-ISBN-1001",
            quantity=5,
        )


class CategoryManagementSecurityTests(LibraryTestSetup):
    """Category management and institution isolation tests."""

    def test_admin_can_create_category(self):
        response = self.client.post(
            reverse("category_add"),
            {
                "name": "Database",
                "description": "Database management books",
            },
        )

        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            Category.objects.filter(
                institution=self.institution_one,
                name="Database",
            ).exists()
        )

    def test_admin_only_sees_own_institution_categories(self):
        response = self.client.get(reverse("category_list"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Programming")
        self.assertNotContains(response, "Science")

    def test_admin_cannot_edit_another_institution_category(self):
        response = self.client.get(
            reverse("category_edit", args=[self.category_two.pk])
        )

        self.assertEqual(response.status_code, 404)

        self.category_two.refresh_from_db()
        self.assertEqual(self.category_two.name, "Science")

    def test_admin_cannot_delete_another_institution_category(self):
        response = self.client.post(
            reverse("category_delete", args=[self.category_two.pk])
        )

        self.assertEqual(response.status_code, 404)

        self.assertTrue(
            Category.objects.filter(pk=self.category_two.pk).exists()
        )

    def test_deleting_category_preserves_existing_books(self):
        response = self.client.post(
            reverse("category_delete", args=[self.category_one.pk])
        )

        self.assertEqual(response.status_code, 302)

        self.assertFalse(
            Category.objects.filter(pk=self.category_one.pk).exists()
        )

        self.assertTrue(
            Book.objects.filter(pk=self.book.pk).exists()
        )

        self.book.refresh_from_db()
        self.assertIsNone(self.book.category)


class BookDeletionSecurityTests(LibraryTestSetup):
    """Book deletion and issue history protection tests."""

    def test_book_with_issue_history_cannot_be_deleted(self):
        student = Student.objects.create(
            institution=self.institution_one,
            name="Test Student",
            student_id="TEST-STU-001",
            department="Computer Science",
            phone="01700000000",
        )

        Issue.objects.create(
            institution=self.institution_one,
            student=student,
            book=self.book,
        )

        response = self.client.get(
            reverse("delete_book", args=[self.book.pk])
        )

        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            Book.objects.filter(pk=self.book.pk).exists()
        )

        self.assertEqual(
            Issue.objects.filter(book=self.book).count(),
            1,
        )

    def test_book_without_issue_history_can_be_deleted(self):
        response = self.client.post(
            reverse("delete_book", args=[self.book.pk])
        )

        self.assertEqual(response.status_code, 302)

        self.assertFalse(
            Book.objects.filter(pk=self.book.pk).exists()
        )

    def test_get_delete_confirmation_does_not_delete_book(self):
        response = self.client.get(
            reverse("delete_book", args=[self.book.pk])
        )

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            Book.objects.filter(pk=self.book.pk).exists()
        )

    def test_admin_cannot_delete_another_institution_book(self):
        other_book = Book.objects.create(
            institution=self.institution_two,
            category=self.category_two,
            title="Other Institution Book",
            author="Other Author",
            isbn="OTHER-ISBN-1001",
            quantity=3,
        )

        response = self.client.post(
            reverse("delete_book", args=[other_book.pk])
        )

        self.assertEqual(response.status_code, 404)

        self.assertTrue(
            Book.objects.filter(pk=other_book.pk).exists()
        )

    def test_admin_cannot_edit_another_institution_book(self):
        other_book = Book.objects.create(
            institution=self.institution_two,
            category=self.category_two,
            title="Other Institution Book",
            author="Other Author",
            isbn="OTHER-ISBN-1002",
            quantity=3,
        )

        response = self.client.get(
            reverse("edit_book", args=[other_book.pk])
        )

        self.assertEqual(response.status_code, 404)


class BookManagementTests(LibraryTestSetup):
    """Book search, filtering, pagination and form validation."""

    def test_book_search_by_title_author_and_isbn(self):
        search_url = reverse("book_list")

        searches = [
            ("Test Python Book", "Test Python Book"),
            ("Test Author", "Test Python Book"),
            ("TEST-ISBN-1001", "Test Python Book"),
        ]

        for query, expected_title in searches:
            with self.subTest(query=query):
                response = self.client.get(
                    search_url,
                    {"search": query},
                )

                self.assertEqual(response.status_code, 200)
                self.assertContains(response, expected_title)
                self.assertEqual(response.context["total_books"], 1)

    def test_category_filter_shows_only_selected_category_books(self):
        another_category_book = Book.objects.create(
            institution=self.institution_one,
            category=None,
            title="Uncategorized Book",
            author="Another Author",
            isbn="TEST-ISBN-2001",
            quantity=2,
        )

        response = self.client.get(
            reverse("book_list"),
            {"category": self.category_one.pk},
        )

        self.assertEqual(response.status_code, 200)

        visible_books = list(response.context["books"])

        self.assertIn(self.book, visible_books)
        self.assertNotIn(another_category_book, visible_books)

    def test_foreign_institution_category_filter_is_ignored(self):
        other_book = Book.objects.create(
            institution=self.institution_two,
            category=self.category_two,
            title="Other Institution Science Book",
            author="Science Author",
            isbn="OTHER-ISBN-2001",
            quantity=2,
        )

        response = self.client.get(
            reverse("book_list"),
            {"category": self.category_two.pk},
        )

        self.assertEqual(response.status_code, 200)

        visible_books = list(response.context["books"])

        self.assertIn(self.book, visible_books)
        self.assertNotIn(other_book, visible_books)

    def test_book_pagination_shows_ten_books_per_page(self):
        for number in range(2, 13):
            Book.objects.create(
                institution=self.institution_one,
                category=self.category_one,
                title=f"Python Test Book {number:02d}",
                author="Pagination Author",
                isbn=f"PAGINATION-{number:04d}",
                quantity=2,
            )

        first_page = self.client.get(
            reverse("book_list")
        )

        self.assertEqual(first_page.status_code, 200)
        self.assertEqual(len(first_page.context["books"]), 10)
        self.assertEqual(first_page.context["page_obj"].number, 1)
        self.assertTrue(first_page.context["is_paginated"])

        second_page = self.client.get(
            reverse("book_list"),
            {"page": 2},
        )

        self.assertEqual(second_page.status_code, 200)
        self.assertEqual(len(second_page.context["books"]), 2)
        self.assertEqual(second_page.context["page_obj"].number, 2)

    def test_pagination_preserves_search_and_category_filters(self):
        for number in range(2, 13):
            Book.objects.create(
                institution=self.institution_one,
                category=self.category_one,
                title=f"Python Test Book {number:02d}",
                author="Pagination Author",
                isbn=f"FILTER-PAGE-{number:04d}",
                quantity=2,
            )

        response = self.client.get(
            reverse("book_list"),
            {
                "search": "Python",
                "category": self.category_one.pk,
                "page": 2,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].number, 2)

        self.assertContains(response, "search=Python")
        self.assertContains(
            response,
            f"category={self.category_one.pk}",
        )

    def test_duplicate_isbn_is_invalid_within_same_institution(self):
        form = BookForm(
            data={
                "title": "Duplicate ISBN Book",
                "author": "Another Author",
                "isbn": "TEST-ISBN-1001",
                "quantity": 2,
                "category": "",
            },
            institution=self.institution_one,
        )

        self.assertFalse(form.is_valid())
        self.assertIn("isbn", form.errors)

    def test_same_isbn_is_allowed_in_another_institution(self):
        form = BookForm(
            data={
                "title": "Same ISBN Other Library",
                "author": "Other Author",
                "isbn": "TEST-ISBN-1001",
                "quantity": 2,
                "category": "",
            },
            institution=self.institution_two,
        )

        self.assertTrue(form.is_valid(), form.errors)

        book = form.save(commit=False)
        book.institution = self.institution_two
        book.save()

        self.assertEqual(book.isbn, self.book.isbn)
        self.assertNotEqual(
            book.institution_id,
            self.book.institution_id,
        )

    def test_foreign_institution_category_is_rejected_by_book_form(self):
        form = BookForm(
            data={
                "title": "Invalid Category Book",
                "author": "Test Author",
                "isbn": "TEST-ISBN-3001",
                "quantity": 2,
                "category": self.category_two.pk,
            },
            institution=self.institution_one,
        )

        self.assertFalse(form.is_valid())
        self.assertIn("category", form.errors)

    def test_book_form_rejects_negative_quantity(self):
        form = BookForm(
            data={
                "title": "Negative Quantity Book",
                "author": "Test Author",
                "isbn": "TEST-ISBN-3002",
                "quantity": -1,
                "category": "",
            },
            institution=self.institution_one,
        )

        self.assertFalse(form.is_valid())
        self.assertIn("quantity", form.errors)

# =====================================================
# STUDENT MANAGEMENT TESTS
# =====================================================

class StudentManagementTests(LibraryTestSetup):
    """Student CRUD, validation, search and institution isolation."""

    def create_student(
        self,
        student_id="STU-TEST-001",
        name="Test Student",
        department="Computer Science",
        institution=None,
    ):
        return Student.objects.create(
            institution=institution or self.institution_one,
            name=name,
            student_id=student_id,
            department=department,
            phone="01700000000",
        )

    # -------------------------------------------------
    # STUDENT FORM VALIDATION
    # -------------------------------------------------

    def test_duplicate_student_id_is_rejected_in_same_institution(self):
        self.create_student()

        form = StudentForm(
            data={
                "name": "Another Student",
                "student_id": "STU-TEST-001",
                "department": "Computer Science",
                "phone": "01800000000",
            },
            institution=self.institution_one,
        )

        self.assertFalse(form.is_valid())
        self.assertIn("student_id", form.errors)

    def test_same_student_id_is_allowed_in_another_institution(self):
        self.create_student()

        form = StudentForm(
            data={
                "name": "Other Library Student",
                "student_id": "STU-TEST-001",
                "department": "Science",
                "phone": "01800000000",
            },
            institution=self.institution_two,
        )

        self.assertTrue(form.is_valid(), form.errors)

        student = form.save(commit=False)
        student.institution = self.institution_two
        student.save()

        self.assertEqual(student.student_id, "STU-TEST-001")
        self.assertEqual(student.institution, self.institution_two)

    def test_student_form_trims_whitespace(self):
        form = StudentForm(
            data={
                "name": "  Test Student  ",
                "student_id": "  STU-SPACE-001  ",
                "department": "  Computer Science  ",
                "phone": "  01700000000  ",
            },
            institution=self.institution_one,
        )

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["name"], "Test Student")
        self.assertEqual(
            form.cleaned_data["student_id"],
            "STU-SPACE-001",
        )
        self.assertEqual(
            form.cleaned_data["department"],
            "Computer Science",
        )

    # -------------------------------------------------
    # ADD STUDENT
    # -------------------------------------------------

    def test_admin_can_add_student(self):
        response = self.client.post(
            reverse("add_student"),
            {
                "name": "New Test Student",
                "student_id": "NEW-STU-001",
                "department": "Computer Science",
                "phone": "01711111111",
            },
        )

        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            Student.objects.filter(
                institution=self.institution_one,
                student_id="NEW-STU-001",
                name="New Test Student",
            ).exists()
        )

    def test_admin_cannot_add_duplicate_student_id(self):
        self.create_student()

        response = self.client.post(
            reverse("add_student"),
            {
                "name": "Duplicate Student",
                "student_id": "STU-TEST-001",
                "department": "Computer Science",
                "phone": "01800000000",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("student_id", response.context["form"].errors)

        self.assertEqual(
            Student.objects.filter(
                institution=self.institution_one,
                student_id="STU-TEST-001",
            ).count(),
            1,
        )

    # -------------------------------------------------
    # STUDENT LIST, SEARCH AND FILTER
    # -------------------------------------------------

    def test_admin_only_sees_own_institution_students(self):
        own_student = self.create_student(
            student_id="OWN-STU-001",
            name="Own Institution Student",
        )

        foreign_student = self.create_student(
            student_id="FOREIGN-STU-001",
            name="Foreign Institution Student",
            institution=self.institution_two,
        )

        response = self.client.get(reverse("student_list"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, own_student.name)
        self.assertNotContains(response, foreign_student.name)

    def test_student_search_by_name(self):
        self.create_student(
            student_id="SEARCH-STU-001",
            name="Searchable Student",
        )

        self.create_student(
            student_id="OTHER-STU-001",
            name="Different Student",
        )

        response = self.client.get(
            reverse("student_list"),
            {"search": "Searchable"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Searchable Student")
        self.assertNotContains(response, "Different Student")
        self.assertEqual(response.context["total_students"], 1)

    def test_student_search_by_student_id(self):
        self.create_student(
            student_id="SEARCH-ID-001",
            name="Student One",
        )

        response = self.client.get(
            reverse("student_list"),
            {"search": "SEARCH-ID-001"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Student One")
        self.assertEqual(response.context["total_students"], 1)

    def test_student_department_filter(self):
        self.create_student(
            student_id="CS-STU-001",
            name="Computer Student",
            department="Computer Science",
        )

        self.create_student(
            student_id="SCI-STU-001",
            name="Science Student",
            department="Science",
        )

        response = self.client.get(
            reverse("student_list"),
            {"department": "Computer Science"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Computer Student")
        self.assertNotContains(response, "Science Student")
        self.assertEqual(response.context["total_students"], 1)

    def test_student_pagination_shows_ten_students_per_page(self):
        for number in range(1, 12):
            self.create_student(
                student_id=f"PAGE-STU-{number:03d}",
                name=f"Pagination Student {number:02d}",
            )

        first_page = self.client.get(reverse("student_list"))

        self.assertEqual(first_page.status_code, 200)
        self.assertEqual(len(first_page.context["students"]), 10)
        self.assertEqual(first_page.context["page_obj"].number, 1)
        self.assertTrue(first_page.context["page_obj"].has_next())

        second_page = self.client.get(
            reverse("student_list"),
            {"page": 2},
        )

        self.assertEqual(second_page.status_code, 200)
        self.assertEqual(len(second_page.context["students"]), 1)
        self.assertEqual(second_page.context["page_obj"].number, 2)

    # -------------------------------------------------
    # STUDENT DETAIL AND ISSUE HISTORY
    # -------------------------------------------------

    def test_admin_can_view_student_detail(self):
        student = self.create_student()

        response = self.client.get(
            reverse("student_detail", args=[student.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["student"], student)

    def test_student_detail_shows_issue_history(self):
        student = self.create_student()

        Issue.objects.create(
            institution=self.institution_one,
            student=student,
            book=self.book,
        )

        response = self.client.get(
            reverse("student_detail", args=[student.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_issues"], 1)
        self.assertEqual(response.context["active_issues"], 1)
        self.assertEqual(response.context["returned_issues"], 0)
        self.assertEqual(len(response.context["issue_history"]), 1)

    def test_admin_cannot_view_another_institution_student_detail(self):
        foreign_student = self.create_student(
            student_id="FOREIGN-DETAIL-001",
            institution=self.institution_two,
        )

        response = self.client.get(
            reverse("student_detail", args=[foreign_student.pk])
        )

        self.assertEqual(response.status_code, 404)

    # -------------------------------------------------
    # EDIT STUDENT
    # -------------------------------------------------

    def test_admin_can_edit_own_institution_student(self):
        student = self.create_student()

        response = self.client.post(
            reverse("edit_student", args=[student.pk]),
            {
                "name": "Updated Student Name",
                "student_id": "STU-UPDATED-001",
                "department": "Information Technology",
                "phone": "01900000000",
            },
        )

        self.assertEqual(response.status_code, 302)

        student.refresh_from_db()

        self.assertEqual(student.name, "Updated Student Name")
        self.assertEqual(student.student_id, "STU-UPDATED-001")
        self.assertEqual(
            student.department,
            "Information Technology",
        )

    def test_admin_cannot_edit_another_institution_student(self):
        foreign_student = self.create_student(
            student_id="FOREIGN-EDIT-001",
            name="Original Foreign Student",
            institution=self.institution_two,
        )

        response = self.client.post(
            reverse("edit_student", args=[foreign_student.pk]),
            {
                "name": "Changed Name",
                "student_id": "CHANGED-001",
                "department": "Science",
                "phone": "01800000000",
            },
        )

        self.assertEqual(response.status_code, 404)

        foreign_student.refresh_from_db()
        self.assertEqual(foreign_student.name, "Original Foreign Student")

    # -------------------------------------------------
    # DELETE STUDENT SECURITY
    # -------------------------------------------------

    def test_get_delete_confirmation_does_not_delete_student(self):
        student = self.create_student()

        response = self.client.get(
            reverse("delete_student", args=[student.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            Student.objects.filter(pk=student.pk).exists()
        )

    def test_admin_can_delete_student_without_history_or_account(self):
        student = self.create_student()

        response = self.client.post(
            reverse("delete_student", args=[student.pk])
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            Student.objects.filter(pk=student.pk).exists()
        )

    def test_student_with_issue_history_cannot_be_deleted(self):
        student = self.create_student()

        Issue.objects.create(
            institution=self.institution_one,
            student=student,
            book=self.book,
        )

        response = self.client.post(
            reverse("delete_student", args=[student.pk])
        )

        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            Student.objects.filter(pk=student.pk).exists()
        )

        self.assertEqual(
            Issue.objects.filter(student=student).count(),
            1,
        )

    def test_student_with_linked_account_cannot_be_deleted(self):
        student = self.create_student()

        linked_user = User.objects.create_user(
            username="linked_student_test",
            password="StrongPass!2026",
        )

        student.user = linked_user
        student.save(update_fields=["user"])

        response = self.client.post(
            reverse("delete_student", args=[student.pk])
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            Student.objects.filter(pk=student.pk).exists()
        )

    def test_admin_cannot_delete_another_institution_student(self):
        foreign_student = self.create_student(
            student_id="FOREIGN-DELETE-001",
            institution=self.institution_two,
        )

        response = self.client.post(
            reverse("delete_student", args=[foreign_student.pk])
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(
            Student.objects.filter(pk=foreign_student.pk).exists()
        )


# =====================================================
# STUDENT REGISTRATION TESTS
# =====================================================

class StudentRegistrationTests(LibraryTestSetup):
    """Institution code, student ID and account linking tests."""

    def create_registration_student(self, student_id="REG-STU-001"):
        return Student.objects.create(
            institution=self.institution_one,
            name="Registration Test Student",
            student_id=student_id,
            department="Computer Science",
            phone="01700000000",
        )

    def registration_data(
        self,
        username="new_student_account",
        student_id="REG-STU-001",
        institution_code="TESTLIB001",
    ):
        return {
            "institution_code": institution_code,
            "student_id": student_id,
            "username": username,
            "password1": "StrongPass!2026",
            "password2": "StrongPass!2026",
        }

    def test_registration_page_is_available_for_guest(self):
        self.client.logout()

        response = self.client.get(reverse("register"))

        self.assertEqual(response.status_code, 200)

    def test_authenticated_user_is_redirected_from_registration(self):
        response = self.client.get(reverse("register"))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.url,
            reverse("user_dashboard"),
        )

    def test_registration_rejects_invalid_institution_code(self):
        self.client.logout()

        response = self.client.post(
            reverse("register"),
            self.registration_data(
                institution_code="INVALID-CODE",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "institution_code",
            response.context["form"].errors,
        )

        self.assertFalse(
            User.objects.filter(
                username="new_student_account"
            ).exists()
        )

    def test_registration_rejects_unknown_student_id(self):
        self.client.logout()

        response = self.client.post(
            reverse("register"),
            self.registration_data(
                student_id="UNKNOWN-STUDENT",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "student_id",
            response.context["form"].errors,
        )

    def test_registration_successfully_links_student_account(self):
        self.client.logout()

        student = self.create_registration_student()

        response = self.client.post(
            reverse("register"),
            self.registration_data(),
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("login"))

        student.refresh_from_db()

        self.assertIsNotNone(student.user_id)
        self.assertEqual(student.user.username, "new_student_account")

        self.assertTrue(
            Membership.objects.filter(
                user=student.user,
                institution=self.institution_one,
                role=Membership.Role.MEMBER,
                is_active=True,
            ).exists()
        )

    def test_registration_rejects_already_linked_student(self):
        self.client.logout()

        student = self.create_registration_student()

        existing_user = User.objects.create_user(
            username="existing_student_account",
            password="StrongPass!2026",
        )

        student.user = existing_user
        student.save(update_fields=["user"])

        response = self.client.post(
            reverse("register"),
            self.registration_data(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "student_id",
            response.context["form"].errors,
        )

        self.assertFalse(
            User.objects.filter(
                username="new_student_account"
            ).exists()
        )

        student.refresh_from_db()
        self.assertEqual(student.user, existing_user)


    def test_registration_rejects_duplicate_username(self):
        """
        Registration must reject a username that already exists.
        """

        # Log out the currently authenticated admin.
        self.client.logout()

        # Create an unlinked student profile for registration.
        self.create_registration_student()

        # Create a user with the same username.
        User.objects.create_user(
            username="new_student_account",
            password="StrongPass!2026",
        )

        # Attempt registration using the duplicate username.
        response = self.client.post(
            reverse("register"),
            self.registration_data(),
        )

        # Registration should return the form with validation errors.
        self.assertEqual(response.status_code, 200)

        # The username field must contain a validation error.
        self.assertIn(
            "username",
            response.context["form"].errors,
        )

        # No duplicate user should be created.
        self.assertEqual(
            User.objects.filter(
                username="new_student_account"
            ).count(),
            1,
        )

            # =====================================================
# RESERVATION SYSTEM AUTOMATED TESTS
# =====================================================

class ReservationSystemTests(LibraryTestSetup):
    """Reservation workflow, FIFO, stock and tenant security tests."""

    def create_reservation_student(
        self,
        username,
        student_id,
        institution=None,
    ):
        institution = institution or self.institution_one

        user = User.objects.create_user(
            username=username,
            password="StrongPass!2026",
        )

        student = Student.objects.create(
            institution=institution,
            user=user,
            name=username,
            student_id=student_id,
            department="Computer Science",
            phone="01700000000",
        )

        return student, user

    def create_reservation(
        self,
        student,
        book=None,
        institution=None,
        status=Reservation.Status.WAITING,
        expires_at=None,
    ):
        book = book or self.book
        institution = institution or student.institution

        reservation = Reservation.objects.create(
            institution=institution,
            student=student,
            book=book,
            status=status,
            ready_at=(
                timezone.now()
                if status == Reservation.Status.READY
                else None
            ),
            expires_at=expires_at,
        )

        return reservation

    # -------------------------------------------------
    # FIFO QUEUE
    # -------------------------------------------------

    def test_waiting_reservations_are_allocated_in_fifo_order(self):
        self.book.quantity = 1
        self.book.save(update_fields=["quantity"])

        student_one, _ = self.create_reservation_student(
            "fifo_student_one",
            "FIFO-001",
        )

        student_two, _ = self.create_reservation_student(
            "fifo_student_two",
            "FIFO-002",
        )

        first = self.create_reservation(student_one)
        second = self.create_reservation(student_two)

        allocated = allocate_waiting_reservations(
            self.book.pk
        )

        first.refresh_from_db()
        second.refresh_from_db()

        self.assertEqual(allocated, 1)
        self.assertEqual(first.status, Reservation.Status.READY)
        self.assertEqual(second.status, Reservation.Status.WAITING)

    def test_multiple_copies_allocate_multiple_waiting_reservations(self):
        self.book.quantity = 2
        self.book.save(update_fields=["quantity"])

        students = [
            self.create_reservation_student(
                f"multi_fifo_{number}",
                f"MULTI-FIFO-{number:03d}",
            )[0]
            for number in range(1, 4)
        ]

        reservations = [
            self.create_reservation(student)
            for student in students
        ]

        allocated = allocate_waiting_reservations(
            self.book.pk
        )

        for reservation in reservations:
            reservation.refresh_from_db()

        self.assertEqual(allocated, 2)

        self.assertEqual(
            reservations[0].status,
            Reservation.Status.READY,
        )

        self.assertEqual(
            reservations[1].status,
            Reservation.Status.READY,
        )

        self.assertEqual(
            reservations[2].status,
            Reservation.Status.WAITING,
        )

    # -------------------------------------------------
    # RESERVATION EXPIRY
    # -------------------------------------------------

    def test_expired_ready_reservation_allocates_next_waiting_student(self):
        self.book.quantity = 1
        self.book.save(update_fields=["quantity"])

        student_one, _ = self.create_reservation_student(
            "expired_student_one",
            "EXP-001",
        )

        student_two, _ = self.create_reservation_student(
            "expired_student_two",
            "EXP-002",
        )

        expired_reservation = self.create_reservation(
            student_one,
            status=Reservation.Status.READY,
            expires_at=timezone.now() - timedelta(days=1),
        )

        waiting_reservation = self.create_reservation(
            student_two
        )

        allocated = allocate_waiting_reservations(
            self.book.pk
        )

        expired_reservation.refresh_from_db()
        waiting_reservation.refresh_from_db()

        self.assertEqual(
            expired_reservation.status,
            Reservation.Status.EXPIRED,
        )

        self.assertEqual(
            waiting_reservation.status,
            Reservation.Status.READY,
        )

        self.assertEqual(allocated, 1)

    # -------------------------------------------------
    # STOCK PROTECTION
    # -------------------------------------------------

    def test_ready_reservation_protects_book_stock(self):
        self.book.quantity = 1
        self.book.save(update_fields=["quantity"])

        student, _ = self.create_reservation_student(
            "stock_hold_student",
            "STOCK-001",
        )

        self.create_reservation(
            student,
            status=Reservation.Status.READY,
            expires_at=timezone.now() + timedelta(days=2),
        )

        self.assertEqual(self.book.quantity, 1)

        self.assertEqual(
            Reservation.objects.filter(
                book=self.book,
                status=Reservation.Status.READY,
            ).count(),
            1,
        )

    def test_admin_cannot_issue_reserved_copy_to_another_student(self):
        self.book.quantity = 1
        self.book.save(update_fields=["quantity"])

        reserved_student, _ = self.create_reservation_student(
            "reserved_stock_student",
            "RSV-STOCK-001",
        )

        another_student = Student.objects.create(
            institution=self.institution_one,
            name="Another Student",
            student_id="RSV-STOCK-002",
            department="Science",
            phone="01800000000",
        )

        self.create_reservation(
            reserved_student,
            status=Reservation.Status.READY,
            expires_at=timezone.now() + timedelta(days=2),
        )

        response = self.client.post(
            reverse("issue_book"),
            {
                "student": another_student.pk,
                "book": self.book.pk,
            },
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            Issue.objects.filter(book=self.book).count(),
            0,
        )

        self.book.refresh_from_db()
        self.assertEqual(self.book.quantity, 1)

    # -------------------------------------------------
    # STUDENT RESERVATION
    # -------------------------------------------------

    def test_student_can_create_reservation_when_no_copy_is_available(self):
        self.book.quantity = 0
        self.book.save(update_fields=["quantity"])

        student, user = self.create_reservation_student(
            "reserve_student",
            "RESERVE-001",
        )

        self.client.force_login(user)

        response = self.client.post(
            reverse("reserve_book", args=[self.book.pk])
        )

        self.assertEqual(response.status_code, 302)

        self.assertTrue(
            Reservation.objects.filter(
                institution=self.institution_one,
                student=student,
                book=self.book,
                status=Reservation.Status.WAITING,
            ).exists()
        )

    def test_student_cannot_create_duplicate_active_reservation(self):
        self.book.quantity = 0
        self.book.save(update_fields=["quantity"])

        student, user = self.create_reservation_student(
            "duplicate_reserve_student",
            "DUP-RES-001",
        )

        self.client.force_login(user)

        first_response = self.client.post(
            reverse("reserve_book", args=[self.book.pk])
        )

        second_response = self.client.post(
            reverse("reserve_book", args=[self.book.pk])
        )

        self.assertEqual(first_response.status_code, 302)
        self.assertEqual(second_response.status_code, 302)

        self.assertEqual(
            Reservation.objects.filter(
                student=student,
                book=self.book,
                status__in=[
                    Reservation.Status.WAITING,
                    Reservation.Status.READY,
                ],
            ).count(),
            1,
        )

    # -------------------------------------------------
    # CLAIM RESERVATION
    # -------------------------------------------------

    def test_student_can_claim_ready_reservation(self):
        self.book.quantity = 1
        self.book.save(update_fields=["quantity"])

        student, user = self.create_reservation_student(
            "claim_student",
            "CLAIM-001",
        )

        reservation = self.create_reservation(
            student,
            status=Reservation.Status.READY,
            expires_at=timezone.now() + timedelta(days=2),
        )

        self.client.force_login(user)

        response = self.client.post(
            reverse(
                "claim_reservation",
                args=[reservation.pk],
            )
        )

        self.assertEqual(response.status_code, 302)

        reservation.refresh_from_db()
        self.book.refresh_from_db()

        self.assertEqual(
            reservation.status,
            Reservation.Status.FULFILLED,
        )

        self.assertEqual(self.book.quantity, 0)

        self.assertTrue(
            Issue.objects.filter(
                institution=self.institution_one,
                student=student,
                book=self.book,
                return_date__isnull=True,
            ).exists()
        )

    # -------------------------------------------------
    # CANCEL RESERVATION
    # -------------------------------------------------

    def test_cancelling_ready_reservation_allocates_next_student(self):
        self.book.quantity = 1
        self.book.save(update_fields=["quantity"])

        student_one, user_one = self.create_reservation_student(
            "cancel_student_one",
            "CANCEL-001",
        )

        student_two, _ = self.create_reservation_student(
            "cancel_student_two",
            "CANCEL-002",
        )

        first = self.create_reservation(
            student_one,
            status=Reservation.Status.READY,
            expires_at=timezone.now() + timedelta(days=2),
        )

        second = self.create_reservation(student_two)

        self.client.force_login(user_one)

        response = self.client.post(
            reverse(
                "cancel_reservation",
                args=[first.pk],
            )
        )

        self.assertEqual(response.status_code, 302)

        first.refresh_from_db()
        second.refresh_from_db()

        self.assertEqual(
            first.status,
            Reservation.Status.CANCELLED,
        )

        self.assertEqual(
            second.status,
            Reservation.Status.READY,
        )

    # -------------------------------------------------
    # INSTITUTION ISOLATION
    # -------------------------------------------------

    def test_student_cannot_cancel_another_institution_reservation(self):
        foreign_book = Book.objects.create(
            institution=self.institution_two,
            category=self.category_two,
            title="Foreign Reservation Book",
            author="Foreign Author",
            isbn="FOREIGN-RES-001",
            quantity=0,
        )

        foreign_student, _ = self.create_reservation_student(
            "foreign_reservation_student",
            "FOREIGN-RES-STU-001",
            institution=self.institution_two,
        )

        foreign_reservation = self.create_reservation(
            foreign_student,
            book=foreign_book,
            institution=self.institution_two,
        )

        own_student, own_user = self.create_reservation_student(
            "own_reservation_student",
            "OWN-RES-STU-001",
        )

        self.client.force_login(own_user)

        response = self.client.post(
            reverse(
                "cancel_reservation",
                args=[foreign_reservation.pk],
            )
        )

        self.assertEqual(response.status_code, 302)

        foreign_reservation.refresh_from_db()

        self.assertEqual(
            foreign_reservation.status,
            Reservation.Status.WAITING,
        )

    def test_admin_reservation_list_only_shows_own_institution(self):
        """
        Institution admin can only see reservations
        belonging to their selected institution.
        """

        # Create a student in the admin's institution.
        own_student, _ = self.create_reservation_student(
            username="own_admin_res_student",
            student_id="OWN-ADMIN-RES-001",
        )

        # Create a book in another institution.
        foreign_book = Book.objects.create(
            institution=self.institution_two,
            category=self.category_two,
            title="Foreign Admin Reservation Book",
            author="Foreign Author",
            isbn="FOREIGN-ADMIN-RES-001",
            quantity=0,
        )

        # Create a student in the other institution.
        foreign_student, _ = self.create_reservation_student(
            username="foreign_admin_res_student",
            student_id="FOREIGN-ADMIN-RES-001",
            institution=self.institution_two,
        )

        # Create a reservation in the admin's institution.
        self.create_reservation(own_student)

        # Create a reservation in the foreign institution.
        self.create_reservation(
            student=foreign_student,
            book=foreign_book,
            institution=self.institution_two,
        )

        # Request the reservation management page.
        response = self.client.get(
            reverse("reservation_admin_list")
        )

        # The page should load successfully.
        self.assertEqual(response.status_code, 200)

        # The admin should see their own institution's reservation.
        self.assertContains(
            response,
            "own_admin_res_student",
        )

        # The admin must not see another institution's reservation.
        self.assertNotContains(
            response,
            "foreign_admin_res_student",
        )
