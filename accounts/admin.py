from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from accounts.models import AuthToken, User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = ('username', 'display_name', 'role', 'is_staff', 'date_joined')
    list_filter = ('role', 'is_staff', 'is_superuser')
    fieldsets = UserAdmin.fieldsets + (
        ('Profile', {'fields': ('display_name', 'contact_info', 'role')}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ('Profile', {'fields': ('display_name', 'contact_info', 'role')}),
    )


@admin.register(AuthToken)
class AuthTokenAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'created_at', 'revoked_at')
    search_fields = ('user__username', 'key')
