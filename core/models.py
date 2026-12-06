
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class Category(models.Model):
    institution = models.ForeignKey(
        "institutions.Institution",
        on_delete=models.PROTECT,
        related_name="book_categories",
    )
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["institution", "name"],
                name="unique_category_name_per_institution",
            )
        ]
        verbose_name_plural = "categories"

    def __str__(self):
        return f"{self.name} ({self.institution})"


class Book(models.Model):
    institution = models.ForeignKey(
        "institutions.Institution",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="books",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="books",
    )
    title = models.CharField(max_length=200)
    author = models.CharField(max_length=100)
    isbn = models.CharField(max_length=20)
    quantity = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["institution", "isbn"],
                name="unique_book_isbn_per_institution",
            )
        ]

    def __str__(self):
        return self.title


class Student(models.Model):
    institution = models.ForeignKey(
        "institutions.Institution",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="students",
    )
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="student_profile",
    )
    name = models.CharField(max_length=100)
    student_id = models.CharField(max_length=20)
    department = models.CharField(max_length=100)
    phone = models.CharField(max_length=15)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["institution", "student_id"],
                name="unique_student_id_per_institution",
            )
        ]
        indexes = [
            models.Index(
                fields=["institution", "name"],
                name="student_inst_name_idx",
            ),
            models.Index(
                fields=["institution", "department"],
                name="student_inst_dept_idx",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.student_id})"



class Issue(models.Model):
    institution = models.ForeignKey(
        "institutions.Institution",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="issues",
    )
    student = models.ForeignKey(
        Student,
        on_delete=models.CASCADE,
    )
    book = models.ForeignKey(
        Book,
        on_delete=models.CASCADE,
    )
    issue_date = models.DateField(auto_now_add=True)
    return_date = models.DateField(null=True, blank=True)
    fine_paid = models.BooleanField(default=False)
    fine_paid_date = models.DateField(null=True, blank=True)

    def calculate_fine(self):
        """
        Calculate library fine.

        Loan period: 14 days.
        Fine rate: 5 Taka per late day.

        Active issues calculate fine up to today's local date.
        Returned issues calculate fine up to their return date.
        """
        from datetime import timedelta
        from django.utils import timezone

        if not self.issue_date:
            return 0

        end_date = self.return_date or timezone.localdate()
        due_date = self.issue_date + timedelta(days=14)

        late_days = max((end_date - due_date).days, 0)

        return late_days * 5

    def __str__(self):
        return f"{self.student.name} - {self.book.title}"

def calculate_fine(self):
    """
    Calculate library fine.

    Loan period: 14 days.
    Fine rate: 5 Taka per late day.

    Active issues calculate fine up to today's local date.
    Returned issues calculate fine up to their return date.
    """

    from datetime import timedelta
    from django.utils import timezone

    if not self.issue_date:
        return 0

    end_date = self.return_date or timezone.localdate()

    due_date = self.issue_date + timedelta(days=14)

    late_days = max(
        (end_date - due_date).days,
        0
    )

    fine_amount = late_days * 5

    return fine_amount

    def __str__(self):
        return f"{self.student.name} - {self.book.title}"


class Reservation(models.Model):
    class Status(models.TextChoices):
        WAITING = "WAITING", "Waiting"
        READY = "READY", "Ready for Collection"
        FULFILLED = "FULFILLED", "Fulfilled"
        CANCELLED = "CANCELLED", "Cancelled"
        EXPIRED = "EXPIRED", "Expired"

    institution = models.ForeignKey(
        "institutions.Institution",
        on_delete=models.PROTECT,
        related_name="reservations",
    )
    student = models.ForeignKey(
        Student,
        on_delete=models.PROTECT,
        related_name="reservations",
    )
    book = models.ForeignKey(
        Book,
        on_delete=models.PROTECT,
        related_name="reservations",
    )
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.WAITING,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    ready_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    fulfilled_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["institution", "student", "book"],
                condition=Q(status__in=["WAITING", "READY"]),
                name="uniq_active_res_student_book",
            )
        ]
        indexes = [
            models.Index(
                fields=["institution", "status", "created_at"],
                name="reservation_queue_idx",
            ),
            models.Index(
                fields=["book", "status", "created_at"],
                name="reservation_book_queue_idx",
            ),
            models.Index(
                fields=["student", "status"],
                name="reservation_student_status_idx",
            ),
            models.Index(
                fields=["status", "expires_at"],
                name="reservation_expiry_idx",
            ),
        ]

    def clean(self):
        errors = {}

        if self.student_id and self.book_id:
            if (
                self.student.institution_id
                != self.book.institution_id
            ):
                errors["book"] = (
                    "Student and book must belong to the same institution."
                )

        if self.institution_id:
            if (
                self.student_id
                and self.student.institution_id != self.institution_id
            ):
                errors["student"] = (
                    "Student does not belong to this institution."
                )

            if (
                self.book_id
                and self.book.institution_id != self.institution_id
            ):
                errors["book"] = (
                    "Book does not belong to this institution."
                )

        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return (
            f"{self.student.name} - {self.book.title} "
            f"({self.get_status_display()})"
        )
