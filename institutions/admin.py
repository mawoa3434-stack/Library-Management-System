
from django.contrib import admin
from .models import Institution, Branch, Membership, AuditLog


class BranchInline(admin.TabularInline):
    model = Branch
    extra = 0


@admin.register(Institution)
class InstitutionAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "institution_code",
        "institution_type",
        "status",
        "created_at",
    )
    list_filter = ("institution_type", "status")
    search_fields = ("name", "institution_code", "email")
    readonly_fields = ("created_at", "updated_at")
    inlines = [BranchInline]


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "institution",
        "branch_code",
        "is_main",
        "is_active",
    )
    list_filter = ("is_main", "is_active")
    search_fields = (
        "name",
        "branch_code",
        "institution__name",
    )


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "institution",
        "branch",
        "role",
        "is_active",
        "joined_at",
    )
    list_filter = ("role", "is_active", "institution")
    search_fields = (
        "user__username",
        "user__email",
        "institution__name",
    )
    readonly_fields = ("joined_at",)


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = (
        "action",
        "actor",
        "institution",
        "object_type",
        "created_at",
    )
    list_filter = ("action", "created_at")
    search_fields = (
        "action",
        "description",
        "object_type",
        "object_id",
    )
    readonly_fields = (
        "institution",
        "branch",
        "actor",
        "action",
        "object_type",
        "object_id",
        "description",
        "ip_address",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
