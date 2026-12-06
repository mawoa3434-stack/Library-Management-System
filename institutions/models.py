
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class Institution(models.Model):

    class InstitutionType(models.TextChoices):
        SCHOOL = "school", "School"
        COLLEGE = "college", "College"
        POLYTECHNIC = "polytechnic", "Polytechnic"
        UNIVERSITY = "university", "University"
        PUBLIC_LIBRARY = "public_library", "Public Library"
        PRIVATE_LIBRARY = "private_library", "Private Library"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        PENDING = "pending", "Pending"

    name = models.CharField(max_length=200)
    institution_code = models.CharField(max_length=30, unique=True, db_index=True)
    institution_type = models.CharField(
        max_length=30,
        choices=InstitutionType.choices,
        default=InstitutionType.OTHER
    )
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    address = models.TextField(blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True
    )
    logo_url = models.URLField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Institution"
        verbose_name_plural = "Institutions"

    def __str__(self):
        return f"{self.name} ({self.institution_code})"


class Branch(models.Model):
    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name="branches"
    )
    name = models.CharField(max_length=150)
    branch_code = models.CharField(max_length=30)
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    is_main = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["institution", "branch_code"],
                name="unique_branch_code_per_institution"
            ),
            models.UniqueConstraint(
                fields=["institution"],
                condition=Q(is_main=True),
                name="one_main_branch_per_institution"
            ),
        ]

    def __str__(self):
        return f"{self.institution.name} - {self.name}"


class Membership(models.Model):

    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        INSTITUTION_ADMIN = "institution_admin", "Institution Admin"
        CHIEF_LIBRARIAN = "chief_librarian", "Chief Librarian"
        LIBRARIAN = "librarian", "Librarian"
        ASSISTANT = "assistant", "Assistant"
        MEMBER = "member", "Member"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="institution_memberships"
    )
    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name="memberships"
    )
    branch = models.ForeignKey(
        Branch,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="memberships"
    )
    role = models.CharField(
        max_length=30,
        choices=Role.choices,
        default=Role.MEMBER
    )
    is_active = models.BooleanField(default=True)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-joined_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "institution"],
                name="unique_user_institution_membership"
            )
        ]
        indexes = [
            models.Index(fields=["institution", "role"]),
            models.Index(fields=["user", "is_active"]),
        ]

    def clean(self):
        super().clean()

        if (
            self.branch_id
            and self.institution_id
            and self.branch.institution_id != self.institution_id
        ):
            raise ValidationError({
                "branch": "Branch must belong to the selected institution."
            })

    def __str__(self):
        return f"{self.user} - {self.institution} ({self.role})"


class AuditLog(models.Model):
    institution = models.ForeignKey(
        Institution,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs"
    )
    branch = models.ForeignKey(
        Branch,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="library_audit_logs"
    )
    action = models.CharField(max_length=100)
    object_type = models.CharField(max_length=100, blank=True)
    object_id = models.CharField(max_length=100, blank=True)
    description = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["institution", "created_at"]),
            models.Index(fields=["actor", "created_at"]),
        ]

    def __str__(self):
        return f"{self.action} - {self.created_at}"
