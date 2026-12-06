
from django.urls import path

from . import public_views
from . import views


urlpatterns = [
    path(
        "<str:institution_code>/",
        public_views.public_institution_home,
        name="institution_public_home",
    ),
    path(
        "<str:institution_code>/register/",
        views.register,
        name="institution_public_register",
    ),
    path(
        "<str:institution_code>/books/",
        public_views.public_book_list,
        name="institution_public_books",
    ),
    path(
        "<str:institution_code>/book/<int:book_id>/",
        public_views.public_book_detail,
        name="institution_public_book_detail",
    ),
    path(
        "<str:institution_code>/about/",
        public_views.public_about,
        name="institution_public_about",
    ),
    path(
        "<str:institution_code>/contact/",
        public_views.public_contact,
        name="institution_public_contact",
    ),
    path(
        "<str:institution_code>/faq/",
        public_views.public_faq,
        name="institution_public_faq",
    ),
]
