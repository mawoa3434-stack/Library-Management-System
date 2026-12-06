
from django import forms

from .models import Book, Category


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ["name", "description"]
        widgets = {
            "name": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "e.g. Computer Science",
                "maxlength": "100",
            }),
            "description": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 4,
                "placeholder": "Optional category description",
            }),
        }

    def __init__(self, *args, institution=None, **kwargs):
        self.institution = institution
        super().__init__(*args, **kwargs)

    def clean_name(self):
        name = self.cleaned_data["name"].strip()

        if not name:
            raise forms.ValidationError("Category name is required.")

        if self.institution is None:
            raise forms.ValidationError("Institution is required.")

        qs = Category.objects.filter(
            institution=self.institution,
            name__iexact=name,
        )

        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)

        if qs.exists():
            raise forms.ValidationError(
                "This category already exists in your institution."
            )

        return name


class BookForm(forms.ModelForm):
    class Meta:
        model = Book
        fields = [
            "title",
            "author",
            "isbn",
            "quantity",
            "category",
        ]
        widgets = {
            "title": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Enter book title",
                "maxlength": "200",
            }),
            "author": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Enter author name",
                "maxlength": "100",
            }),
            "isbn": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Enter ISBN",
                "maxlength": "20",
            }),
            "quantity": forms.NumberInput(attrs={
                "class": "form-control",
                "min": "0",
                "step": "1",
            }),
            "category": forms.Select(attrs={
                "class": "form-control",
            }),
        }

    def __init__(self, *args, institution=None, **kwargs):
        super().__init__(*args, **kwargs)

        self.institution = institution

        self.fields["category"].required = False
        self.fields["category"].empty_label = (
            "— Select category (optional) —"
        )

        if institution is None:
            self.fields["category"].queryset = Category.objects.none()
        else:
            self.fields["category"].queryset = (
                Category.objects.filter(
                    institution=institution
                ).order_by("name")
            )

        self.fields["quantity"].min_value = 0

    def clean_title(self):
        title = self.cleaned_data["title"].strip()

        if not title:
            raise forms.ValidationError("Book title is required.")

        return title

    def clean_author(self):
        author = self.cleaned_data["author"].strip()

        if not author:
            raise forms.ValidationError("Author name is required.")

        return author

    def clean_isbn(self):
        isbn = self.cleaned_data["isbn"].strip()

        if not isbn:
            raise forms.ValidationError("ISBN is required.")

        if self.institution is None:
            raise forms.ValidationError(
                "A valid institution is required."
            )

        if len(isbn) > 20:
            raise forms.ValidationError(
                "ISBN cannot exceed 20 characters."
            )

        duplicate_books = Book.objects.filter(
            institution=self.institution,
            isbn__iexact=isbn,
        )

        if self.instance.pk:
            duplicate_books = duplicate_books.exclude(
                pk=self.instance.pk
            )

        if duplicate_books.exists():
            raise forms.ValidationError(
                "This ISBN is already registered in your institution."
            )

        return isbn

    def clean_category(self):
        category = self.cleaned_data.get("category")

        if category is None:
            return None

        if self.institution is None:
            raise forms.ValidationError(
                "A valid institution is required."
            )

        if category.institution_id != self.institution.pk:
            raise forms.ValidationError(
                "You cannot select a category from another institution."
            )

        return category

    def clean_quantity(self):
        quantity = self.cleaned_data["quantity"]

        if quantity < 0:
            raise forms.ValidationError(
                "Quantity cannot be negative."
            )

        return quantity
