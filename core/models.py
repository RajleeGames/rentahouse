# core/models.py
import random
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.core.validators import RegexValidator
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone
from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    ROLE_CHOICES = (
        ('landlord', 'Landlord'),
        ('renter', 'Renter'),
    )
    role = models.CharField(max_length=8, choices=ROLE_CHOICES)

    # ── New field: phone number in E.164 (Tanzania +255) ──
    phone = models.CharField(
        max_length=13,
        unique=True,
        blank=True,
        null=True,
        help_text="E.164 format, e.g. +255712345678",
        validators=[
            RegexValidator(
                regex=r'^\+255[0-9]{9}$',
                message="Phone must be a Tanzanian +255 number, e.g. +255712345678"
            )
        ]
    )

    # ── Avatar and banner image fields (for storing uploaded user images) ──
    avatar = models.ImageField(upload_to='avatars/', null=True, blank=True)
    banner = models.ImageField(upload_to='banners/', null=True, blank=True)

    # ── Optional premium flag stored on user (serializer checks for this) ──
    is_premium = models.BooleanField(default=False)

    # ── Track whether email has been verified (separate from is_active) ──
    email_verified = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.username} ({self.role})"


class EmailVerification(models.Model):
    """
    Stores short numeric verification codes for email confirmation.
    Backend policy:
      - When a user registers, create an EmailVerification with code (6 digits) and expiry.
      - When the user submits code, check `used` and `expires_at`.
    """
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="email_codes")
    code = models.CharField(max_length=10)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used = models.BooleanField(default=False)
    attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Email Verification Code"
        verbose_name_plural = "Email Verification Codes"

    def __str__(self):
        return f"Code {self.code} for {self.user.email}"

    def is_expired(self):
        return timezone.now() > self.expires_at

    @staticmethod
    def generate_code(digits=6):
        """Return a zero-padded numeric code as string."""
        fmt = "{:0" + str(digits) + "d}"
        return fmt.format(random.randint(0, 10**digits - 1))


class Property(models.Model):
    PROPERTY_TYPES = (
        ('house', 'House'),
        ('land', 'Land'),
    )
    STATUS_CHOICES = (
        ('available', 'Available'),
        ('rented', 'Rented'),
        ('sold', 'Sold'),
    )

    landlord = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='properties'
    )
    property_type = models.CharField(max_length=5, choices=PROPERTY_TYPES)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    region = models.CharField(max_length=100)
    district = models.CharField(max_length=100)
    address = models.CharField(
        max_length=255,
        help_text="Street address, area name, etc."
    )
    price = models.DecimalField(max_digits=12, decimal_places=2)
    whatsapp = models.CharField(
        max_length=20,
        help_text="E.164 format, e.g. +255712345678",
        blank=True,
        null=True
    )
    phone = models.CharField(
        max_length=20,
        help_text="E.164 format, e.g. +255612345678",
        blank=True,
        null=True
    )
    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default='available'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.title} ({self.property_type}) in {self.district}, {self.region}"


class PropertyImage(models.Model):
    """
    PropertyImage now records created_at so uploads retain a stable order.
    Order is oldest→newest so the first uploaded image is index 0.
    """
    property = models.ForeignKey(
        Property,
        related_name='images',
        on_delete=models.CASCADE
    )
    image = models.ImageField(upload_to='property_images/')
    created_at = models.DateTimeField(auto_now_add=True, editable=False)

    class Meta:
        # oldest first → index 0 is first uploaded
        ordering = ['created_at', 'id']
        verbose_name = "Property Image"
        verbose_name_plural = "Property Images"

    def __str__(self):
        # guard in case property was removed unexpectedly
        title = getattr(self.property, 'title', None) or str(self.property_id)
        return f"Image for {title}"


class Favorite(models.Model):
    renter = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='favorites'
    )
    property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name='favorited_by'
    )
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('renter', 'property')
        ordering = ['-added_at']

    def __str__(self):
        return f"{self.renter.username} favorited {self.property.title}"


class PropertyView(models.Model):
    property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name='views'
    )
    viewed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-viewed_at']

    def __str__(self):
        return f"View on {self.viewed_at.date()} for {self.property.title}"


# -------------------------
# Signals: create verification on user creation
# -------------------------
@receiver(post_save, sender=User)
def create_email_verification_for_new_user(sender, instance: User, created: bool, **kwargs):
    """
    When a new user is created via the normal registration flow:
      - mark the user inactive (so they cannot login until verified)
      - create a EmailVerification code and send it via email.
    If you create users from admin or management commands and don't want this behavior,
    either create them with is_active=True or add logic to skip sending.
    """
    if not created:
        return

    # Avoid sending for superusers (admin-created) — adjust logic as needed
    if instance.is_superuser:
        return

    # Set inactive so verification is required
    if instance.is_active:
        instance.is_active = False
        instance.save(update_fields=['is_active'])

    # create code
    code = EmailVerification.generate_code(digits=6)
    expiry = timezone.now() + timedelta(minutes=30)  # code valid for 30 minutes
    EmailVerification.objects.create(user=instance, code=code, expires_at=expiry)

    # send email (development: set EMAIL_BACKEND to console backend)
    subject = "Verify your email"
    message = f"Hello {instance.username},\n\nYour verification code is: {code}\n\nThis code expires in 30 minutes.\n\nIf you didn't create an account, ignore this email."
    from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', None) or f"no-reply@{settings.ALLOWED_HOSTS[0] if settings.ALLOWED_HOSTS else 'example.com'}"
    recipient_list = [instance.email] if instance.email else []

    if recipient_list:
        try:
            send_mail(subject, message, from_email, recipient_list, fail_silently=False)
        except Exception:
            # In production you should log this exception.
            # In development it's helpful to let console backend show codes instead.
            pass
