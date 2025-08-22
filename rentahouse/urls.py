# rentahouse/urls.py
from django.contrib import admin
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from django.conf import settings
from django.conf.urls.static import static

# Import your custom views
from core.views import (
    RegisterView,
    LoginView,            # returns access, refresh, role
    VerifyEmailView,
    ResendCodeView,
    PasswordResetRequestView,
    PasswordResetConfirmView,
    PropertyViewSet,
    PropertyImageViewSet,
    FavoriteViewSet,
    ProfileView,
    property_stats,       # landlord dashboard stats
    debug_upload,         # multipart debug endpoint
)

# Import the built-in refresh view (Simple JWT)
from rest_framework_simplejwt.views import TokenRefreshView

# Routers
router = DefaultRouter()
router.register(r'properties', PropertyViewSet, basename='property')
router.register(r'favorites', FavoriteViewSet, basename='favorite')

urlpatterns = [
    path('admin/', admin.site.urls),

    # Authentication
    path('api/auth/register/', RegisterView.as_view(), name='register'),
    path('api/auth/login/', LoginView.as_view(), name='token_obtain_pair'),
    path('api/auth/token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),

    # Email verification endpoints
    path('api/auth/verify-email/', VerifyEmailView.as_view(), name='verify-email'),
    path('api/auth/resend-code/', ResendCodeView.as_view(), name='resend-code'),

    # Password reset endpoints
    path('api/auth/password-reset-request/', PasswordResetRequestView.as_view(), name='password-reset-request'),
    path('api/auth/password-reset-confirm/', PasswordResetConfirmView.as_view(), name='password-reset-confirm'),

    # Dashboard stats (landlord only)
    path('api/properties/stats/', property_stats, name='property-stats'),

    # Debug image upload test
    path('api/debug/upload/', debug_upload, name='debug-upload'),

    # Main API endpoints (properties, favorites, etc.)
    path('api/', include(router.urls)),

    # Profile (current user)
    path('api/profile/', ProfileView.as_view(), name='profile'),

    # Image delete by image id (detail route)
    path('api/properties/images/<int:pk>/', PropertyImageViewSet.as_view({'delete': 'destroy'}), name='property-image-detail'),

    # Nested property images (list & create)
    path(
        'api/properties/<int:property_id>/images/',
        PropertyImageViewSet.as_view({'get': 'list', 'post': 'create'}),
        name='property-images',
    ),

    # Optional: browsable API login
    path('api-auth/', include('rest_framework.urls', namespace='rest_framework')),
]

# Serve media files during development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
