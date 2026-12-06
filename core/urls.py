from django.urls import path

from . import views
from . import category_views
from . import reservation_views


urlpatterns = [
    # Public Home
    path("", views.public_home, name="public_home"),

    # Admin Dashboard
    path("admin-dashboard/", views.home, name="home"),

    # Book Management
    path("books/", category_views.book_list, name="book_list"),
    path("add-book/", category_views.add_book, name="add_book"),
    path(
        "edit-book/<int:book_id>/",
        category_views.edit_book,
        name="edit_book",
    ),
    path(
        "delete-book/<int:book_id>/",
        category_views.delete_book,
        name="delete_book",
    ),

    # Category Management
    path("categories/", category_views.category_list, name="category_list"),
    path("categories/add/", category_views.category_add, name="category_add"),
    path(
        "categories/<int:category_id>/edit/",
        category_views.category_edit,
        name="category_edit",
    ),
    path(
        "categories/<int:category_id>/delete/",
        category_views.category_delete,
        name="category_delete",
    ),

    # Student Management
    path("students/", views.student_list, name="student_list"),
    path("add-student/", views.add_student, name="add_student"),
    path(
        "student-detail/<int:student_id>/",
        views.student_detail,
        name="student_detail",
    ),
    path(
        "edit-student/<int:student_id>/",
        views.edit_student,
        name="edit_student",
    ),
    path(
        "delete-student/<int:student_id>/",
        views.delete_student,
        name="delete_student",
    ),

    # Issue and Return
    path("issue-book/", views.issue_book, name="issue_book"),
    path("issue-list/", views.issue_list, name="issue_list"),
    path(
        "return-book/<int:issue_id>/",
        views.return_book,
        name="return_book",
    ),

    # Student Account
    path("register/", views.register, name="register"),
    path("user-dashboard/", views.user_dashboard, name="user_dashboard"),

    # Student Reservations
    path(
        "my-reservations/",
        reservation_views.my_reservations,
        name="my_reservations",
    ),
    path(
        "reserve-book/<int:book_id>/",
        reservation_views.reserve_book,
        name="reserve_book",
    ),
    path(
        "cancel-reservation/<int:reservation_id>/",
        reservation_views.cancel_reservation,
        name="cancel_reservation",
    ),
    path(
        "claim-reservation/<int:reservation_id>/",
        reservation_views.claim_reservation,
        name="claim_reservation",
    ),

    # Admin Reservation Management
    path(
        "reservation-management/",
        reservation_views.reservation_admin_list,
        name="reservation_admin_list",
    ),

    # Fine Management
    path("fine-report/", views.fine_report, name="fine_report"),
    path("fine-payment/", views.fine_payment, name="fine_payment"),
]