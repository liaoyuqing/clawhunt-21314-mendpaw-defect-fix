from django.conf import settings
from django.db import models


class Organization(models.Model):
    KIND_CHOICES = [("clinic", "Clinic"), ("foundation", "Foundation")]

    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=60, unique=True)
    kind = models.CharField(max_length=16, choices=KIND_CHOICES, default="clinic")

    def __str__(self):
        return self.name


class Profile(models.Model):
    ROLE_CHOICES = [("clinic", "Clinic"), ("reviewer", "Reviewer")]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField(max_length=16, choices=ROLE_CHOICES, default="clinic")
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="profiles")

    def __str__(self):
        return f"{self.user.username} ({self.role})"


class Batch(models.Model):
    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=120)
    quota_cents = models.BigIntegerField()
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.code


class Claim(models.Model):
    STATUS_CHOICES = [
        ("draft", "Draft"),
        ("submitted", "Submitted"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
        ("paid", "Paid"),
        ("cancelled", "Cancelled"),
    ]

    clinic = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="claims")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="claims")
    animal_name = models.CharField(max_length=80)
    note = models.TextField(blank=True, default="")
    quantity = models.PositiveSmallIntegerField(default=1)
    unit_price = models.FloatField()
    amount = models.FloatField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="draft")
    review_note = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.animal_name} ({self.status})"


class LedgerEntry(models.Model):
    KIND_CHOICES = [("reserve", "Reserve"), ("release", "Release")]

    claim = models.ForeignKey(Claim, on_delete=models.CASCADE, related_name="entries")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="ledger_entries")
    kind = models.CharField(max_length=16, choices=KIND_CHOICES)
    amount = models.FloatField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.kind} {self.amount} for claim {self.claim_id}"
