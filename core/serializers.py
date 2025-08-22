# core/serializers.py
"""
Full serializers for the core app:
- user minimal / full / profile serializers
- register serializer (creates user, hashes password, keeps inactive so verification required)
- email verification serializer (representation)
- verify & resend small serializers for API endpoints
- property & image & favorite serializers
- custom JWT token serializer
"""
from datetime import timedelta

from django.utils import timezone
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework import serializers
from django.contrib.auth import get_user_model

from .models import (
    User,
    Property,
    PropertyImage,
    Favorite,
    EmailVerification,
)

UserModel = get_user_model()


class UserMinimalSerializer(serializers.ModelSerializer):
    """
    Small user representation returned inside PropertySerializer.
    Includes avatar URL (absolute when request present).
    """
    avatar = serializers.SerializerMethodField()

    class Meta:
        model = UserModel
        fields = ('id', 'username', 'email', 'phone', 'avatar')

    def get_avatar(self, obj):
        request = self.context.get('request')
        try:
            url = obj.avatar.url
        except Exception:
            return None
        if url and request:
            return request.build_absolute_uri(url)
        return url


class UserSerializer(serializers.ModelSerializer):
    """Full user serializer (if you need it elsewhere)."""
    avatar = serializers.SerializerMethodField()
    banner = serializers.SerializerMethodField()

    class Meta:
        model = UserModel
        fields = ('id', 'username', 'email', 'phone', 'role', 'avatar', 'banner')

    def get_avatar(self, obj):
        request = self.context.get('request')
        try:
            url = obj.avatar.url
        except Exception:
            return None
        return request.build_absolute_uri(url) if (url and request) else url

    def get_banner(self, obj):
        request = self.context.get('request')
        try:
            url = obj.banner.url
        except Exception:
            return None
        return request.build_absolute_uri(url) if (url and request) else url


class RegisterSerializer(serializers.ModelSerializer):
    """
    Create user serializer used for registration endpoints.
    - Accepts password write-only
    - Creates user with is_active=False (so verification required)
    """
    password = serializers.CharField(write_only=True, min_length=6)

    class Meta:
        model = UserModel
        fields = ('id', 'username', 'email', 'phone', 'role', 'password')

    def validate_email(self, value):
        if UserModel.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("A user with that email already exists.")
        return value

    def validate_phone(self, value):
        # phone may be blank/null; if provided ensure unique
        if value:
            qs = UserModel.objects.filter(phone=value)
            if qs.exists():
                raise serializers.ValidationError("A user with that phone already exists.")
        return value

    def create(self, validated_data):
        # pop password safely
        password = validated_data.pop('password', None)
        # create user instance but keep inactive so verification required
        user = UserModel(**validated_data)
        if password:
            user.set_password(password)
        # ensure inactive — the post_save signal will also handle creating EmailVerification
        user.is_active = False
        user.save()
        return user


class ProfileSerializer(serializers.ModelSerializer):
    """
    Serializer for current-user profile endpoint.
    avatar/banner are ImageFields so multipart/form-data uploads are accepted.
    """
    avatar = serializers.ImageField(required=False, allow_null=True)
    banner = serializers.ImageField(required=False, allow_null=True)
    is_premium = serializers.SerializerMethodField()
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = UserModel
        fields = (
            'id',
            'username',
            'full_name',
            'email',
            'phone',
            'avatar',
            'banner',
            'is_premium',
        )
        read_only_fields = ('id', 'email', 'is_premium', 'full_name')

    def update(self, instance, validated_data):
        """
        Assign avatar/banner when present in validated_data.
        Pop them explicitly so the base update handles the rest.
        """
        avatar_present = 'avatar' in validated_data
        banner_present = 'banner' in validated_data

        avatar = validated_data.pop('avatar', serializers.empty)
        banner = validated_data.pop('banner', serializers.empty)

        if avatar_present:
            instance.avatar = None if avatar is None else avatar

        if banner_present:
            instance.banner = None if banner is None else banner

        return super().update(instance, validated_data)

    def to_representation(self, instance):
        rep = super().to_representation(instance)
        request = self.context.get('request')

        # avatar
        try:
            aurl = instance.avatar.url
        except Exception:
            aurl = None
        rep['avatar'] = request.build_absolute_uri(aurl) if (aurl and request) else aurl or None

        # banner
        try:
            burl = instance.banner.url
        except Exception:
            burl = None
        rep['banner'] = request.build_absolute_uri(burl) if (burl and request) else burl or None

        return rep

    def get_is_premium(self, obj):
        val = getattr(obj, 'is_premium', None)
        if val is not None:
            return bool(val)
        val = getattr(obj, 'premium', None)
        if val is not None:
            return bool(val)
        prof = getattr(obj, 'profile', None)
        if prof:
            val = getattr(prof, 'is_premium', None) or getattr(prof, 'premium', None)
            return bool(val)
        return False

    def get_full_name(self, obj):
        full = getattr(obj, 'full_name', None) or getattr(obj, 'fullName', None) or getattr(obj, 'name', None)
        if full:
            return full
        if hasattr(obj, 'get_full_name'):
            try:
                full = obj.get_full_name()
                if full:
                    return full
            except Exception:
                pass
        fn = getattr(obj, 'first_name', '') or ''
        ln = getattr(obj, 'last_name', '') or ''
        return (fn + ' ' + ln).strip() or ''


class PropertyImageSerializer(serializers.ModelSerializer):
    # Accept an uploaded file for writes; return a URL for reads.
    image = serializers.ImageField(use_url=True)
    property = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = PropertyImage
        fields = ('id', 'property', 'image')

    def to_representation(self, instance):
        rep = super().to_representation(instance)
        request = self.context.get('request')
        try:
            url = instance.image.url
        except Exception:
            url = None
        rep['image'] = request.build_absolute_uri(url) if (url and request) else url or None
        return rep


class PropertySerializer(serializers.ModelSerializer):
    landlord = UserMinimalSerializer(read_only=True)
    images = PropertyImageSerializer(many=True, read_only=True)
    map_url = serializers.SerializerMethodField()

    class Meta:
        model = Property
        fields = (
            'id',
            'landlord',
            'property_type',
            'title',
            'description',
            'region',
            'district',
            'address',
            'price',
            'whatsapp',
            'phone',
            'status',
            'created_at',
            'images',
            'map_url',
        )
        read_only_fields = ('status', 'created_at', 'images', 'map_url')

    def get_map_url(self, obj):
        addr = (obj.address or '').replace(' ', '+')
        dist = (obj.district or '').replace(' ', '+')
        reg = (obj.region or '').replace(' ', '+')
        return (
            "https://www.google.com/maps/search/?api=1"
            f"&query={addr},+{dist},+{reg}"
        )


class FavoriteSerializer(serializers.ModelSerializer):
    """
    Favorite serializer:
    - Accepts `property` as a PK when creating/updating.
    - When serializing, returns full nested property data for client convenience.
    """
    renter = UserMinimalSerializer(read_only=True)
    property = serializers.PrimaryKeyRelatedField(queryset=Property.objects.all())

    class Meta:
        model = Favorite
        fields = ('id', 'renter', 'property', 'added_at')
        read_only_fields = ('renter', 'added_at')

    def create(self, validated_data):
        request = self.context.get('request', None)
        if 'renter' not in validated_data:
            if request and hasattr(request, 'user'):
                validated_data['renter'] = request.user
            else:
                raise serializers.ValidationError("Renter (request.user) not available")
        return Favorite.objects.create(**validated_data)

    def to_representation(self, instance):
        rep = super().to_representation(instance)
        try:
            rep['property'] = PropertySerializer(instance.property, context=self.context).data
        except Exception:
            pass
        return rep


# -----------------------
# Email verification related serializers
# -----------------------
class EmailVerificationSerializer(serializers.ModelSerializer):
    user = UserMinimalSerializer(read_only=True)

    class Meta:
        model = EmailVerification
        fields = ('id', 'user', 'code', 'created_at', 'expires_at', 'used')
        read_only_fields = ('id', 'user', 'created_at', 'expires_at', 'used')


class VerifyEmailSerializer(serializers.Serializer):
    email = serializers.EmailField()
    code = serializers.CharField()

    def validate(self, attrs):
        email = attrs.get('email')
        code = attrs.get('code')
        # ensure user exists
        try:
            user = UserModel.objects.get(email__iexact=email)
        except UserModel.DoesNotExist:
            raise serializers.ValidationError({"email": "No user with that email."})
        # find matching non-used code
        qs = EmailVerification.objects.filter(user=user, code=code, used=False).order_by('-created_at')
        if not qs.exists():
            raise serializers.ValidationError({"code": "Invalid or already used code."})
        entry = qs.first()
        if entry.is_expired():
            raise serializers.ValidationError({"code": "Code expired."})
        # attach for view to use
        attrs['user_instance'] = user
        attrs['verification_entry'] = entry
        return attrs


class ResendCodeSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        try:
            user = UserModel.objects.get(email__iexact=value)
        except UserModel.DoesNotExist:
            raise serializers.ValidationError("No user with that email.")
        return value

    def save(self, **kwargs):
        """
        Create new EmailVerification record and return it.
        The actual sending should be handled in view (or call send_email here).
        """
        email = self.validated_data['email']
        user = UserModel.objects.get(email__iexact=email)
        code = EmailVerification.generate_code(digits=6)
        expiry = timezone.now() + timedelta(minutes=30)
        ev = EmailVerification.objects.create(user=user, code=code, expires_at=expiry)
        return ev


# -----------------------
# Custom JWT token serializer
# -----------------------
class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    def validate(self, attrs):
        data = super().validate(attrs)

        # Add custom user data to the token response
        data['role'] = getattr(self.user, 'role', None)
        data['username'] = getattr(self.user, 'username', None)
        data['user_id'] = getattr(self.user, 'id', None)
        data['email_verified'] = getattr(self.user, 'email_verified', False)

        return data






# Reuse EmailVerification & UserModel imported earlier in this file
# If they are not available in this scope, ensure you add:
# from .models import EmailVerification
# from django.contrib.auth import get_user_model
# UserModel = get_user_model()

class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        try:
            user = UserModel.objects.get(email__iexact=value)
        except UserModel.DoesNotExist:
            raise serializers.ValidationError("No user with that email.")
        # Optionally: if you want to disallow resets for unverified emails, check user.email_verified here
        return value

    def save(self, **kwargs):
        """
        Create a new EmailVerification entry for password reset and return it.
        The view will handle sending the email.
        """
        email = self.validated_data['email']
        user = UserModel.objects.get(email__iexact=email)
        code = EmailVerification.generate_code(digits=6)
        expiry = timezone.now() + timedelta(minutes=30)
        ev = EmailVerification.objects.create(user=user, code=code, expires_at=expiry)
        return ev


class PasswordResetConfirmSerializer(serializers.Serializer):
    email = serializers.EmailField()
    code = serializers.CharField()
    new_password = serializers.CharField(min_length=6, write_only=True)

    def validate(self, attrs):
        email = attrs.get('email')
        code = attrs.get('code')
        # ensure user exists
        try:
            user = UserModel.objects.get(email__iexact=email)
        except UserModel.DoesNotExist:
            raise serializers.ValidationError({"email": "No user with that email."})
        # find matching non-used code
        qs = EmailVerification.objects.filter(user=user, code=code, used=False).order_by('-created_at')
        if not qs.exists():
            raise serializers.ValidationError({"code": "Invalid or already used code."})
        entry = qs.first()
        if entry.is_expired():
            raise serializers.ValidationError({"code": "Code expired."})
        # attach for view/save
        attrs['user_instance'] = user
        attrs['verification_entry'] = entry
        return attrs

    def save(self, **kwargs):
        """
        Mark the code used and set the new password.
        """
        user = self.validated_data['user_instance']
        entry = self.validated_data['verification_entry']
        new_password = self.validated_data['new_password']

        # set new password
        user.set_password(new_password)
        user.save(update_fields=['password'])

        # mark entry used
        entry.used = True
        entry.save(update_fields=['used'])

        return user
