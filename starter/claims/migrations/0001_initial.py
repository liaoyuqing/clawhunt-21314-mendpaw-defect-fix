from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Organization",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=120)),
                ("slug", models.SlugField(max_length=60, unique=True)),
                ("kind", models.CharField(choices=[("clinic", "Clinic"), ("foundation", "Foundation")], default="clinic", max_length=16)),
            ],
        ),
        migrations.CreateModel(
            name="Batch",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(max_length=32, unique=True)),
                ("name", models.CharField(max_length=120)),
                ("quota_cents", models.BigIntegerField()),
                ("is_active", models.BooleanField(default=True)),
            ],
        ),
        migrations.CreateModel(
            name="Claim",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("animal_name", models.CharField(max_length=80)),
                ("note", models.TextField(blank=True, default="")),
                ("quantity", models.PositiveSmallIntegerField(default=1)),
                ("unit_price", models.FloatField()),
                ("amount", models.FloatField()),
                ("status", models.CharField(choices=[("draft", "Draft"), ("submitted", "Submitted"), ("approved", "Approved"), ("rejected", "Rejected"), ("paid", "Paid"), ("cancelled", "Cancelled")], default="draft", max_length=16)),
                ("review_note", models.CharField(blank=True, default="", max_length=500)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("batch", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="claims", to="claims.batch")),
                ("clinic", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="claims", to="claims.organization")),
            ],
            options={"ordering": ["id"]},
        ),
        migrations.CreateModel(
            name="LedgerEntry",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(choices=[("reserve", "Reserve"), ("release", "Release")], max_length=16)),
                ("amount", models.FloatField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("batch", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="ledger_entries", to="claims.batch")),
                ("claim", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="entries", to="claims.claim")),
            ],
            options={"ordering": ["id"]},
        ),
        migrations.CreateModel(
            name="Profile",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("role", models.CharField(choices=[("clinic", "Clinic"), ("reviewer", "Reviewer")], default="clinic", max_length=16)),
                ("organization", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="profiles", to="claims.organization")),
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="profile", to=settings.AUTH_USER_MODEL)),
            ],
        ),
    ]
