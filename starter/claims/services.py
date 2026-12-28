from django.db import transaction

from .models import Batch, Claim, LedgerEntry
from .money import cents, compute_amount, parse_unit_price

ACTIVE_STATUSES = ("submitted", "approved", "paid")


class ClaimFailure(Exception):
    def __init__(self, error, status=409, current=None, detail=None):
        self.error = error
        self.status = status
        self.current = current
        self.detail = detail
        super().__init__(error)


def used_cents(batch):
    total = 0
    amounts = Claim.objects.filter(batch=batch, status__in=ACTIVE_STATUSES).values_list("amount", flat=True)
    for amount in amounts:
        total += cents(amount)
    return total


def create_claim(profile, data):
    if profile.role != "clinic":
        raise ClaimFailure("forbidden", 403)

    batch_id = data.get("batch_id")
    if isinstance(batch_id, bool) or not isinstance(batch_id, int):
        raise ClaimFailure("invalid_request", 400, detail="batch_id must be an integer")
    batch = Batch.objects.filter(pk=batch_id, is_active=True).first()
    if batch is None:
        raise ClaimFailure("invalid_request", 400, detail="batch is not available")

    animal_name = data.get("animal_name")
    if not isinstance(animal_name, str) or not (1 <= len(animal_name.strip()) <= 80):
        raise ClaimFailure("invalid_request", 400, detail="animal_name must contain 1 to 80 characters")
    animal_name = animal_name.strip()

    note = data.get("note", "")
    if note is None:
        note = ""
    if not isinstance(note, str) or len(note) > 2000:
        raise ClaimFailure("invalid_request", 400, detail="note must be a string of at most 2000 characters")

    quantity = data.get("quantity")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or not (1 <= quantity <= 10):
        raise ClaimFailure("invalid_request", 400, detail="quantity must be an integer between 1 and 10")

    try:
        price = parse_unit_price(data.get("unit_price"))
    except ValueError as exc:
        raise ClaimFailure("invalid_request", 400, detail=str(exc))

    amount = compute_amount(price, quantity)
    claim = Claim.objects.create(
        clinic=profile.organization,
        batch=batch,
        animal_name=animal_name,
        note=note,
        quantity=quantity,
        unit_price=price,
        amount=amount,
    )
    return claim


def submit_claim(claim):
    with transaction.atomic():
        batch = Batch.objects.get(pk=claim.batch_id)
        amount_cents = cents(claim.amount)
        if used_cents(batch) + amount_cents > batch.quota_cents:
            raise ClaimFailure("quota_exceeded", 409)
        claim.status = "submitted"
        claim.save()
        LedgerEntry.objects.create(
            claim=claim,
            batch=batch,
            kind="reserve",
            amount=-claim.amount,
        )
    return claim


def cancel_claim(claim):
    with transaction.atomic():
        if claim.status != "draft":
            LedgerEntry.objects.create(
                claim=claim,
                batch=claim.batch,
                kind="release",
                amount=claim.amount,
            )
        claim.status = "cancelled"
        claim.save()
    return claim


def review_claim(claim, decision, note, expected_version=None):
    if decision not in ("approved", "rejected"):
        raise ClaimFailure("invalid_transition", 409, current=claim)
    claim.status = decision
    claim.review_note = note or ""
    claim.save()
    return claim


def pay_claim(claim, expected_version=None):
    claim.status = "paid"
    claim.save()
    return claim
