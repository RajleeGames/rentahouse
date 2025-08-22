# core/admin.py

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from .models import User, Property, PropertyImage, Favorite, PropertyView

# ── Custom UserAdmin ──
@admin.register(User)
class UserAdmin(BaseUserAdmin):
    model = User
    list_display = ('username', 'email', 'role', 'phone', 'is_staff', 'is_active')
    list_filter = ('role', 'is_staff', 'is_active')
    search_fields = ('username', 'email', 'phone')
    ordering = ('username',)
    
    # Fields shown in the user detail view in admin
    fieldsets = (
        (None, {'fields': ('username', 'email', 'password', 'role', 'phone')}),
        ('Permissions', {'fields': ('is_staff', 'is_active', 'is_superuser', 'groups', 'user_permissions')}),
        ('Important dates', {'fields': ('last_login', 'date_joined')}),
    )
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('username', 'email', 'role', 'phone', 'password1', 'password2', 'is_staff', 'is_active')}
        ),
    )

# ── Property ──
@admin.register(Property)
class PropertyAdmin(admin.ModelAdmin):
    list_display = ('title', 'property_type', 'landlord', 'district', 'region', 'price', 'status', 'created_at')
    list_filter = ('property_type', 'status', 'region', 'district')
    search_fields = ('title', 'description', 'landlord__username', 'district', 'region')
    ordering = ('-created_at',)

# ── Property Images ──
@admin.register(PropertyImage)
class PropertyImageAdmin(admin.ModelAdmin):
    list_display = ('property', 'image')
    search_fields = ('property__title',)

# ── Favorites ──
@admin.register(Favorite)
class FavoriteAdmin(admin.ModelAdmin):
    list_display = ('renter', 'property', 'added_at')
    search_fields = ('renter__username', 'property__title')
    ordering = ('-added_at',)

# ── Property Views ──
@admin.register(PropertyView)
class PropertyViewAdmin(admin.ModelAdmin):
    list_display = ('property', 'viewed_at')
    search_fields = ('property__title',)
    ordering = ('-viewed_at',)
