
from django.db import migrations


def assign_existing_data(apps, schema_editor):
    Institution = apps.get_model("institutions", "Institution")
    Book = apps.get_model("core", "Book")
    Student = apps.get_model("core", "Student")
    Issue = apps.get_model("core", "Issue")

    db_alias = schema_editor.connection.alias

    # Find the existing default institution.
    # A fresh test database may not contain this institution.
    institution = (
        Institution.objects.using(db_alias)
        .filter(institution_code="MYLIB001")
        .first()
    )

    # If the institution does not exist, safely skip
    # assigning existing records.
    if institution is None:
        return

    # Assign only records that do not already have an institution.
    Book.objects.using(db_alias).filter(
        institution__isnull=True
    ).update(institution_id=institution.pk)

    Student.objects.using(db_alias).filter(
        institution__isnull=True
    ).update(institution_id=institution.pk)

    Issue.objects.using(db_alias).filter(
        institution__isnull=True
    ).update(institution_id=institution.pk)


def reverse_assignment(apps, schema_editor):
    # Intentionally do nothing.
    # Reversing this migration must not detach records
    # that may have been assigned to an institution later.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0006_book_institution_issue_institution_and_more"),
        ("institutions", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(
            assign_existing_data,
            reverse_assignment,
        ),
    ]
