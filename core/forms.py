
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.core.exceptions import ValidationError

from .models import Student
from institutions.models import Institution


User = get_user_model()


class StudentForm(forms.ModelForm):
    """
    Institution-scoped form for creating and updating Student profiles.
    The institution is supplied by the authenticated admin view.
    """

    class Meta:
        model = Student
        fields = [
            "name",
            "student_id",
            "department",
            "phone",
        ]

        widgets = {
            "name": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Enter student full name",
                "autocomplete": "name",
            }),
            "student_id": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Enter student ID",
            }),
            "department": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Enter department",
            }),
            "phone": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Enter phone number",
                "type": "tel",
                "autocomplete": "tel",
            }),
        }

    def __init__(self, *args, institution=None, **kwargs):
        self.institution = institution
        super().__init__(*args, **kwargs)

        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-control")

    def clean_name(self):
        name = self.cleaned_data.get("name", "").strip()

        if not name:
            raise ValidationError("Student name is required.")

        return name

    def clean_student_id(self):
        student_id = self.cleaned_data.get("student_id", "").strip()

        if not student_id:
            raise ValidationError("Student ID is required.")

        if self.institution is None:
            raise ValidationError(
                "An institution must be selected before saving a student."
            )

        duplicate_students = Student.objects.filter(
            institution=self.institution,
            student_id__iexact=student_id,
        )

        if self.instance and self.instance.pk:
            duplicate_students = duplicate_students.exclude(
                pk=self.instance.pk
            )

        if duplicate_students.exists():
            raise ValidationError(
                "This Student ID is already registered in this institution."
            )

        return student_id

    def clean_department(self):
        department = self.cleaned_data.get("department", "").strip()

        if not department:
            raise ValidationError("Department is required.")

        return department

    def clean_phone(self):
        phone = self.cleaned_data.get("phone", "").strip()

        if not phone:
            raise ValidationError("Phone number is required.")

        return phone


class StudentRegistrationForm(UserCreationForm):
    """
    Student self-registration using Institution Code and Student ID.

    When institution is supplied by the institution-specific public website,
    the Institution Code is locked to that institution.
    """

    institution_code = forms.CharField(
        label="Institution Code",
        max_length=30,
        strip=True,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "Enter your institution code",
            "autocomplete": "off",
        }),
    )

    student_id = forms.CharField(
        label="Student ID",
        max_length=20,
        strip=True,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "Enter your student ID",
            "autocomplete": "off",
        }),
    )

    username = forms.CharField(
        label="Username",
        max_length=150,
        strip=True,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "Choose a username",
            "autocomplete": "username",
        }),
    )

    password1 = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(attrs={
            "class": "form-control",
            "placeholder": "Create a password",
            "autocomplete": "new-password",
        }),
    )

    password2 = forms.CharField(
        label="Confirm Password",
        strip=False,
        widget=forms.PasswordInput(attrs={
            "class": "form-control",
            "placeholder": "Enter your password again",
            "autocomplete": "new-password",
        }),
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username",)

    def __init__(self, *args, institution=None, **kwargs):
        self.locked_institution = institution
        self.institution = institution
        self.student_profile = None

        super().__init__(*args, **kwargs)

        if institution is not None:
            self.fields["institution_code"].initial = (
                institution.institution_code
            )
            self.fields["institution_code"].widget = forms.HiddenInput()

    def clean_institution_code(self):
        institution_code = self.cleaned_data.get(
            "institution_code", ""
        ).strip()

        if self.locked_institution is not None:
            institution = self.locked_institution

            if institution.status != Institution.Status.ACTIVE:
                raise ValidationError(
                    "Registration is currently unavailable for this institution."
                )

            if institution_code.casefold() != (
                institution.institution_code.casefold()
            ):
                raise ValidationError(
                    "The Institution Code does not match this website."
                )

            self.institution = institution
            return institution.institution_code

        institution = Institution.objects.filter(
            institution_code__iexact=institution_code
        ).first()

        if institution is None:
            raise ValidationError(
                "No institution was found with this Institution Code."
            )

        allowed_statuses = {
            Institution.Status.ACTIVE,
            Institution.Status.PENDING,
        }

        if institution.status not in allowed_statuses:
            raise ValidationError(
                "Registration is currently unavailable for this institution."
            )

        self.institution = institution
        return institution.institution_code

    def clean_student_id(self):
        return self.cleaned_data.get("student_id", "").strip()

    def clean_username(self):
        username = self.cleaned_data.get("username", "").strip()

        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError(
                "This username is already taken. Please choose another."
            )

        return username

    def clean(self):
        cleaned_data = super().clean()

        institution = getattr(self, "institution", None)
        student_id = cleaned_data.get("student_id")

        if institution is None or not student_id:
            return cleaned_data

        student = Student.objects.filter(
            institution=institution,
            student_id__iexact=student_id,
        ).select_related("institution").first()

        if student is None:
            self.add_error(
                "student_id",
                "No student profile was found with this Student ID "
                "in the selected institution.",
            )
            return cleaned_data

        if student.user_id is not None:
            self.add_error(
                "student_id",
                "An account is already linked to this Student ID.",
            )
            return cleaned_data

        self.student_profile = student
        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)

        if commit:
            user.save()

        return user
