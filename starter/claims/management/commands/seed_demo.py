from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from claims.models import Batch, Claim, LedgerEntry, Organization, Profile
from claims.money import compute_amount

DEMO_CODE = "mendpaw-demo"

BATCHES = [
    ("SPRING-2026", "Spring community drive", 500000, True),
    ("PILOT-2026", "Clinic pilot pool", 50000, True),
    ("AUTUMN-2026", "Autumn community drive", 300000, True),
    ("WINTER-2026", "Winter community drive", 200000, True),
    ("COMMUNITY-2026", "Neighbourhood fund", 100000, True),
    ("T-LAST-SLOT", "Last slot verification pool", 1000, True),
    ("T-RACE", "Parallel submission verification pool", 3000, True),
    ("T-EDGE", "Exact boundary verification pool", 500, True),
]

SEED_CLAIMS = [
    ("willow-creek", "SPRING-2026", "Mochi", 1, "15.000", "draft", "First visit form"),
    ("willow-creek", "SPRING-2026", "Biscuit", 2, "12.350", "draft", "Two household animals"),
    ("willow-creek", "SPRING-2026", "Luna", 1, "20.000", "submitted", "Awaiting review"),
    ("willow-creek", "SPRING-2026", "Legacy sample", 1, "1.005", "submitted", "Cent rounding sample"),
    ("willow-creek", "PILOT-2026", "Bramble", 3, "12.350", "submitted", "Three animal household"),
    ("willow-creek", "SPRING-2026", "Clover", 1, "12.350", "approved", "Approved for payment"),
    ("willow-creek", "PILOT-2026", "Pip", 1, "2.675", "rejected", "Missing document"),
    ("willow-creek", "SPRING-2026", "Sage", 1, "0.010", "paid", "Paid already"),
    ("willow-creek", "PILOT-2026", "Juniper", 3, "6.665", "cancelled", "Withdrawn by clinic"),
    ("juniper-lane", "AUTUMN-2026", "Acorn", 1, "5.000", "draft", "Draft"),
    ("juniper-lane", "AUTUMN-2026", "Pebble", 1, "15.000", "submitted", "Awaiting review"),
    ("juniper-lane", "AUTUMN-2026", "Maple", 2, "20.000", "approved", "Approved for payment"),
    ("juniper-lane", "WINTER-2026", "Fern", 1, "12.350", "rejected", "Outside scope"),
    ("juniper-lane", "WINTER-2026", "Hazel", 1, "33.330", "paid", "Paid already"),
]


class Command(BaseCommand):
    help = "Create or reset the synthetic MendPaw demonstration data."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Remove domain data and demo users, then reseed")

    @transaction.atomic
    def handle(self, *args, **options):
        if options["reset"]:
            LedgerEntry.objects.all().delete()
            Claim.objects.all().delete()
            Batch.objects.all().delete()
            Profile.objects.all().delete()
            User = get_user_model()
            User.objects.filter(username__in=["dana", "rowan", "mara"]).delete()
            Organization.objects.all().delete()
        elif Organization.objects.filter(slug="mendpaw").exists() and Claim.objects.exists():
            self.stdout.write("Demo data already present; nothing to do.")
            return

        foundation, _ = Organization.objects.get_or_create(
            slug="mendpaw", defaults={"name": "MendPaw Foundation", "kind": "foundation"},
        )
        willow, _ = Organization.objects.get_or_create(
            slug="willow-creek", defaults={"name": "Willow Creek Veterinary Clinic", "kind": "clinic"},
        )
        juniper, _ = Organization.objects.get_or_create(
            slug="juniper-lane", defaults={"name": "Juniper Lane Animal Hospital", "kind": "clinic"},
        )

        User = get_user_model()
        for username, role, organization in [
            ("dana", "clinic", willow),
            ("rowan", "clinic", juniper),
            ("mara", "reviewer", foundation),
        ]:
            user, created = User.objects.get_or_create(username=username)
            user.set_password(DEMO_CODE)
            user.save()
            Profile.objects.update_or_create(
                user=user, defaults={"role": role, "organization": organization},
            )

        batches = {}
        for code, name, quota_cents, is_active in BATCHES:
            batch, _ = Batch.objects.get_or_create(
                code=code, defaults={"name": name, "quota_cents": quota_cents, "is_active": is_active},
            )
            batches[code] = batch

        if Claim.objects.exists():
            self.stdout.write("Demo users, organizations and batches are ready.")
            return

        orgs = {"willow-creek": willow, "juniper-lane": juniper}
        for clinic_slug, batch_code, animal_name, quantity, price_text, status, note in SEED_CLAIMS:
            price = Decimal(price_text)
            amount = compute_amount(price, quantity)
            claim = Claim.objects.create(
                clinic=orgs[clinic_slug],
                batch=batches[batch_code],
                animal_name=animal_name,
                note=note,
                quantity=quantity,
                unit_price=price,
                amount=amount,
                status=status,
            )
            if status in ("submitted", "approved", "paid", "rejected", "cancelled"):
                LedgerEntry.objects.create(claim=claim, batch=claim.batch, kind="reserve", amount=-amount)
                if status in ("rejected", "cancelled"):
                    LedgerEntry.objects.create(claim=claim, batch=claim.batch, kind="release", amount=amount)

        self.stdout.write(self.style.SUCCESS("Seeded synthetic MendPaw demo data."))
