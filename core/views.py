# core/views.py
import logging
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.shortcuts import get_object_or_404
from django.utils import timezone

from rest_framework import viewsets, mixins, generics, status
from rest_framework.generics import GenericAPIView
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework_simplejwt.views import TokenObtainPairView
from rest_framework.exceptions import PermissionDenied, NotFound, ValidationError

from .models import (
    Property,
    PropertyImage,
    Favorite,
    PropertyView,
    EmailVerification,
    User
)
from .serializers import (
    CustomTokenObtainPairSerializer,
    RegisterSerializer,
    VerifyEmailSerializer,
    ResendCodeSerializer,
    PropertySerializer,
    PropertyImageSerializer,
    FavoriteSerializer,
    ProfileSerializer,
)
from .permissions import IsLandlord, IsOwnerOrReadOnly

logger = logging.getLogger(__name__)

# Additional serializers used later
from .serializers import PasswordResetRequestSerializer, PasswordResetConfirmSerializer


# ——— Authentication endpoints ———

class RegisterView(generics.CreateAPIView):
    """
    POST /api/auth/register/  -> create user (keeps user inactive; EmailVerification created by signal)
    """
    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()

        # Defensive: create EmailVerification if none exists
        if not EmailVerification.objects.filter(user=user).exists():
            code = EmailVerification.generate_code(digits=6)
            expiry = timezone.now() + timedelta(minutes=30)
            EmailVerification.objects.create(user=user, code=code, expires_at=expiry)
            try:
                from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', None) or f"no-reply@{request.get_host()}"
                send_mail(
                    subject="Verify your email",
                    message=f"Hello {user.username},\n\nYour verification code is: {code}\n\nThis code expires in 30 minutes.",
                    from_email=from_email,
                    recipient_list=[user.email],
                    fail_silently=True,
                )
            except Exception:
                logger.exception("Failed to send verification email for user id=%s", getattr(user, 'id', None))

        out = RegisterSerializer(user, context={'request': request}).data
        return Response(out, status=status.HTTP_201_CREATED)


class LoginView(TokenObtainPairView):
    """
    POST /api/auth/login/ (credentials) -> JWT pair + custom user fields (via CustomTokenObtainPairSerializer)
    """
    permission_classes = [AllowAny]
    serializer_class = CustomTokenObtainPairSerializer


class VerifyEmailView(generics.GenericAPIView):
    """
    POST /api/auth/verify-email/ -> { email, code } ; activates user if code valid.
    """
    serializer_class = VerifyEmailSerializer
    permission_classes = [AllowAny]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = serializer.validated_data['user_instance']
        entry = serializer.validated_data['verification_entry']

        entry.used = True
        entry.save(update_fields=['used'])

        user.is_active = True
        user.email_verified = True
        user.save(update_fields=['is_active', 'email_verified'])

        return Response({'detail': 'Email verified; account activated.'}, status=status.HTTP_200_OK)


class ResendCodeView(generics.GenericAPIView):
    """
    POST /api/auth/resend-code/ -> { email } ; creates a new code and (attempts) to email it.
    """
    serializer_class = ResendCodeSerializer
    permission_classes = [AllowAny]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        ev = serializer.save()
        try:
            from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', None) or f"no-reply@{request.get_host()}"
            send_mail(
                subject="Your verification code",
                message=f"Hello,\n\nYour verification code is: {ev.code}\n\nThis code expires at {ev.expires_at} (server time).",
                from_email=from_email,
                recipient_list=[ev.user.email],
                fail_silently=False,
            )
        except Exception:
            logger.exception("Failed to send resend verification email for user id=%s", getattr(ev.user, 'id', None))
            return Response({'detail': 'Code generated but sending failed (server).'}, status=status.HTTP_200_OK)

        return Response({'detail': 'Verification code resent.'}, status=status.HTTP_200_OK)


# Password reset views
class PasswordResetRequestView(GenericAPIView):
    """
    POST /api/auth/password-reset-request/
    Body: { "email": "user@example.com" }
    """
    permission_classes = [AllowAny]
    serializer_class = PasswordResetRequestSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        ev = serializer.save()
        try:
            from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', None) or f"no-reply@{request.get_host()}"
            subject = "Password reset code"
            message = (
                f"Hello {ev.user.username},\n\n"
                f"Your password reset code is: {ev.code}\n\n"
                "This code expires in 30 minutes. If you did not request a password reset, ignore this message."
            )
            send_mail(subject=subject, message=message, from_email=from_email,
                      recipient_list=[ev.user.email], fail_silently=False)
        except Exception:
            logger.exception("Failed to send password reset email for user id=%s", getattr(ev.user, 'id', None))
            return Response({'detail': 'Reset code generated but sending failed (server).'}, status=status.HTTP_200_OK)

        return Response({'detail': 'Password reset code sent.'}, status=status.HTTP_200_OK)


class PasswordResetConfirmView(GenericAPIView):
    """
    POST /api/auth/password-reset-confirm/
    Body: { "email": "...", "code": "...", "new_password": "..." }
    """
    permission_classes = [AllowAny]
    serializer_class = PasswordResetConfirmSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = serializer.save()
        return Response({'detail': 'Password updated. Please login with new password.'}, status=status.HTTP_200_OK)


# ——— Property CRUD ———

class PropertyViewSet(viewsets.ModelViewSet):
    """
    CRUD for Property.
    - list: landlords see only *their* properties.
    - create/update/destroy: only authenticated landlords allowed and ownership enforced.
    - retrieve: records a PropertyView then returns the object.
    """
    serializer_class = PropertySerializer

    def get_queryset(self):
        qs = Property.objects.select_related('landlord').prefetch_related('images').all()
        user = getattr(self.request, 'user', None)

        # If an authenticated landlord requests the list endpoint, return only their properties.
        if user and user.is_authenticated and getattr(user, 'role', None) == 'landlord' and self.action == 'list':
            return qs.filter(landlord=user)

        return qs

    def get_permissions(self):
        # create/update/partial_update/destroy only for authenticated landlords
        if self.action in ['create', 'update', 'partial_update', 'destroy']:
            return [IsAuthenticated(), IsLandlord()]
        # list/retrieve require authentication in this project (adjust if you want public listing)
        return [IsAuthenticated()]

    def get_object(self):
        obj = super().get_object()
        user = getattr(self.request, 'user', None)
        # enforce ownership for updates/deletes
        if self.action in ['update', 'partial_update', 'destroy']:
            if user and getattr(user, 'role', None) == 'landlord' and obj.landlord != user:
                logger.warning("User %s attempted to modify property %s not owned by them", getattr(user, 'id', None), getattr(obj, 'id', None))
                raise PermissionDenied("You do not have permission to modify this property.")
        return obj

    def perform_create(self, serializer):
        whatsapp = serializer.validated_data.get('whatsapp') or getattr(self.request.user, 'phone', None)
        serializer.save(landlord=self.request.user, whatsapp=whatsapp)

    def perform_update(self, serializer):
        whatsapp = serializer.validated_data.get('whatsapp') or getattr(self.request.user, 'phone', None)
        # Force landlord to requesting user to prevent ownership changes from client
        serializer.save(landlord=self.request.user, whatsapp=whatsapp)

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        try:
            PropertyView.objects.create(property=instance)
        except Exception:
            logger.exception("Failed to record property view for property id=%s", getattr(instance, 'id', None))
        return super().retrieve(request, *args, **kwargs)


# ——— Nested Property Images ———

class PropertyImageViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet
):
    """
    Nested images:
      - GET  /api/properties/<property_id>/images/   -> list images for a property (scoped to landlord)
      - POST /api/properties/<property_id>/images/   -> upload an image for a property (multipart/form-data, field `image`)
      - DELETE /api/properties/images/<pk>/          -> delete an image by id (detail route)
    Enforces ownership: landlords can only add/list images for their own properties.
    """
    serializer_class = PropertyImageSerializer
    permission_classes = [IsAuthenticated, IsOwnerOrReadOnly]
    parser_classes = (MultiPartParser, FormParser)

    def get_queryset(self):
        qs = PropertyImage.objects.select_related('property').all()
        prop_id = self.kwargs.get('property_id')
        if prop_id is not None:
            try:
                pid = int(prop_id)
                qs = qs.filter(property_id=pid)
            except (TypeError, ValueError):
                return PropertyImage.objects.none()

        user = getattr(self.request, 'user', None)
        # If the requestor is an authenticated landlord, scope images to only their properties
        if user and user.is_authenticated and getattr(user, 'role', None) == 'landlord':
            qs = qs.filter(property__landlord=user)

        return qs

    def create(self, request, *args, **kwargs):
        logger.debug(
            "PropertyImage create called by user id=%s for property_id=%s; data keys=%s; files=%s",
            getattr(request.user, 'id', None),
            self.kwargs.get('property_id'),
            list(request.data.keys()),
            list(getattr(request, 'FILES', {}).keys())
        )

        if not getattr(request, 'FILES', None) or len(request.FILES.keys()) == 0:
            return Response({"detail": "No image file attached. Attach the file in the 'image' field."},
                            status=status.HTTP_400_BAD_REQUEST)

        prop_id = self.kwargs.get('property_id')
        if not prop_id:
            return Response({"detail": "Property id is required in URL to upload images."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            prop = get_object_or_404(Property, id=int(prop_id))
        except (ValueError, TypeError):
            return Response({"detail": "Invalid property id."}, status=status.HTTP_400_BAD_REQUEST)

        user = request.user
        if getattr(user, 'role', None) == 'landlord' and prop.landlord != user:
            raise PermissionDenied("You do not have permission to add images to this property.")

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(property=prop)
        headers = self.get_success_headers(serializer.data)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)

    def destroy(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
        except Exception:
            raise NotFound(detail="Image not found")

        prop = getattr(instance, 'property', None)
        if prop is None:
            logger.warning("PropertyImage without property: id=%s", getattr(instance, 'id', None))
            raise PermissionDenied("Cannot delete this image.")

        # extra ownership check
        if getattr(request.user, 'role', None) == 'landlord' and prop.landlord != request.user:
            if not (getattr(request.user, 'is_staff', False) or getattr(request.user, 'is_superuser', False)):
                raise PermissionDenied("You do not have permission to delete this image.")

        instance.delete()
        logger.debug("Deleted PropertyImage id=%s by user id=%s", getattr(instance, 'id', None), getattr(request.user, 'id', None))
        return Response(status=status.HTTP_204_NO_CONTENT)


# ——— Favorites CRUD ———

class FavoriteViewSet(viewsets.ModelViewSet):
    serializer_class = FavoriteSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Favorite.objects.filter(
            renter=self.request.user
        ).select_related(
            'property', 'property__landlord'
        ).prefetch_related('property__images')

    def perform_create(self, serializer):
        serializer.save(renter=self.request.user)


# ——— Profile endpoint (current user) ———

class ProfileView(generics.RetrieveUpdateAPIView):
    """
    GET /api/profile/   → retrieve current user's profile
    PATCH/PUT /api/profile/ → update profile; accepts multipart/form-data for images
    """
    serializer_class = ProfileSerializer
    permission_classes = [IsAuthenticated]
    parser_classes = (MultiPartParser, FormParser, JSONParser)

    def get_object(self):
        return self.request.user

    def update(self, request, *args, **kwargs):
        try:
            logger.debug("Profile update called by user id=%s", getattr(request.user, 'id', None))
            logger.debug("Incoming request.data keys: %s", list(request.data.keys()))
            logger.debug("Incoming request.FILES keys: %s", list(getattr(request, 'FILES', {}).keys()))
        except Exception:
            logger.exception("Failed to log incoming profile update request details")

        partial = request.method == 'PATCH'
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)

        try:
            self.perform_update(serializer)
        except Exception as e:
            logger.exception("Error while updating profile for user id=%s: %s", getattr(request.user, 'id', None), e)
            return Response({"detail": "Could not update profile on server."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        return Response(serializer.data)


# ——— Dashboard Stats ———

@api_view(['GET'])
@permission_classes([IsAuthenticated, IsLandlord])
def property_stats(request):
    """
    GET /api/properties/stats/ → returns dashboard numbers for the landlord.
    """
    user = request.user

    total_listings = Property.objects.filter(landlord=user).count()
    one_week_ago = timezone.now() - timedelta(days=7)
    views_this_week = PropertyView.objects.filter(
        property__landlord=user,
        viewed_at__gte=one_week_ago
    ).count()
    inquiries_this_month = 0  # placeholder
    favorites_count = Favorite.objects.filter(property__landlord=user).count()

    return Response({
        'total_listings': total_listings,
        'views_this_week': views_this_week,
        'inquiries_this_month': inquiries_this_month,
        'favorites_count': favorites_count,
    })


# ——— Debug multipart upload endpoint ———

@api_view(['POST'])
@parser_classes([MultiPartParser, FormParser])
def debug_upload(request):
    """
    Debug helper: inspect multipart keys sent to the server.
    POST multipart/form-data with files to see what keys are present.
    """
    try:
        logger.debug("DEBUG request.data keys: %s", list(request.data.keys()))
        logger.debug("DEBUG request.FILES keys: %s", list(request.FILES.keys()))
    except Exception:
        logger.exception("Error while debugging upload")

    return Response({
        'data_keys': list(request.data.keys()),
        'files_keys': list(request.FILES.keys()),
    })
