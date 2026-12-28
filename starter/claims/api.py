import json
from functools import wraps

from django.http import JsonResponse
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods

from .models import Batch, Claim, LedgerEntry
from .money import cents, format_price
from .services import ClaimFailure, cancel_claim, create_claim, pay_claim, review_claim, submit_claim, used_cents


def _json(data, status=200):
    return JsonResponse(data, status=status)


def _failure(exc):
    payload = {"error": exc.error}
    if exc.detail:
        payload["detail"] = exc.detail
    if exc.current is not None:
        payload["current"] = claim_json(exc.current)
    return _json(payload, status=exc.status)


def api_login_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return _json({"error": "authentication_required"}, status=401)
        if getattr(request.user, "profile", None) is None:
            return _json({"error": "forbidden"}, status=403)
        return view(request, *args, **kwargs)
    return wrapped


def _read_json(request):
    try:
        data = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ClaimFailure("invalid_request", 400, detail="request body must be a JSON object")
    if not isinstance(data, dict):
        raise ClaimFailure("invalid_request", 400, detail="request body must be a JSON object")
    return data


def claim_json(claim):
    return {
        "id": claim.id,
        "clinic": claim.clinic.slug,
        "batch_id": claim.batch_id,
        "batch_code": claim.batch.code,
        "animal_name": claim.animal_name,
        "note": claim.note,
        "quantity": claim.quantity,
        "unit_price": format_price(claim.unit_price),
        "amount_cents": cents(claim.amount),
        "status": claim.status,
        "version": getattr(claim, "version", 1),
        "review_note": claim.review_note,
        "created_at": claim.created_at.isoformat(),
        "updated_at": claim.updated_at.isoformat(),
    }


@require_http_methods(["GET"])
@ensure_csrf_cookie
@api_login_required
def api_me(request):
    profile = request.user.profile
    return _json({
        "username": request.user.username,
        "role": profile.role,
        "organization": profile.organization.slug,
        "csrf_token": request.META.get("CSRF_COOKIE", ""),
    })


@require_http_methods(["GET", "POST"])
@api_login_required
def api_claims(request):
    profile = request.user.profile
    if request.method == "GET":
        if profile.role == "reviewer":
            queryset = Claim.objects.all()
        else:
            queryset = Claim.objects.filter(clinic=profile.organization)
        claims = list(queryset.order_by("id"))
        results = [claim_json(claim) for claim in claims]
        return _json({
            "count": len(results),
            "page": 1,
            "page_size": 20,
            "results": results,
        })

    if profile.role != "clinic":
        return _json({"error": "forbidden"}, status=403)
    try:
        claim = create_claim(profile, _read_json(request))
    except ClaimFailure as exc:
        return _failure(exc)
    claim = Claim.objects.select_related("clinic", "batch").get(pk=claim.pk)
    return _json(claim_json(claim), status=201)


@require_http_methods(["GET"])
@api_login_required
def api_claim_detail(request, claim_id):
    try:
        claim = Claim.objects.get(pk=claim_id)
    except Claim.DoesNotExist:
        return _json({"error": "not_found"}, status=404)
    return _json(claim_json(claim))


@require_http_methods(["POST"])
@api_login_required
def api_claim_submit(request, claim_id):
    profile = request.user.profile
    if profile.role != "clinic":
        return _json({"error": "forbidden"}, status=403)
    try:
        claim = Claim.objects.get(pk=claim_id)
    except Claim.DoesNotExist:
        return _json({"error": "not_found"}, status=404)
    if claim.status != "draft":
        return _json({"error": "invalid_transition", "current": claim_json(claim)}, status=409)
    try:
        claim = submit_claim(claim)
    except ClaimFailure as exc:
        return _failure(exc)
    claim = Claim.objects.select_related("clinic", "batch").get(pk=claim.pk)
    return _json(claim_json(claim))


@require_http_methods(["POST"])
@api_login_required
def api_claim_cancel(request, claim_id):
    profile = request.user.profile
    if profile.role not in ("clinic", "reviewer"):
        return _json({"error": "forbidden"}, status=403)
    try:
        claim = Claim.objects.get(pk=claim_id)
    except Claim.DoesNotExist:
        return _json({"error": "not_found"}, status=404)
    try:
        claim = cancel_claim(claim)
    except ClaimFailure as exc:
        return _failure(exc)
    claim = Claim.objects.select_related("clinic", "batch").get(pk=claim.pk)
    return _json(claim_json(claim))


@require_http_methods(["POST"])
@api_login_required
def api_claim_review(request, claim_id):
    profile = request.user.profile
    if profile.role != "reviewer":
        return _json({"error": "forbidden"}, status=403)
    try:
        claim = Claim.objects.get(pk=claim_id)
    except Claim.DoesNotExist:
        return _json({"error": "not_found"}, status=404)
    try:
        data = _read_json(request)
        claim = review_claim(
            claim,
            data.get("decision"),
            data.get("note", ""),
            expected_version=data.get("version"),
        )
    except ClaimFailure as exc:
        return _failure(exc)
    claim = Claim.objects.select_related("clinic", "batch").get(pk=claim.pk)
    return _json(claim_json(claim))


@require_http_methods(["POST"])
@api_login_required
def api_claim_pay(request, claim_id):
    profile = request.user.profile
    if profile.role != "reviewer":
        return _json({"error": "forbidden"}, status=403)
    try:
        claim = Claim.objects.get(pk=claim_id)
    except Claim.DoesNotExist:
        return _json({"error": "not_found"}, status=404)
    try:
        data = _read_json(request)
        claim = pay_claim(claim, expected_version=data.get("version"))
    except ClaimFailure as exc:
        return _failure(exc)
    claim = Claim.objects.select_related("clinic", "batch").get(pk=claim.pk)
    return _json(claim_json(claim))


@require_http_methods(["GET"])
@api_login_required
def api_batches(request):
    results = []
    for batch in Batch.objects.all().order_by("id"):
        used = used_cents(batch)
        results.append({
            "id": batch.id,
            "code": batch.code,
            "name": batch.name,
            "quota_cents": batch.quota_cents,
            "used_cents": used,
            "remaining_cents": max(batch.quota_cents - used, 0),
            "is_active": batch.is_active,
        })
    return _json({"results": results})


@require_http_methods(["GET"])
@api_login_required
def api_ledger(request):
    profile = request.user.profile
    if profile.role != "reviewer":
        return _json({"error": "forbidden"}, status=403)
    entries = LedgerEntry.objects.all().order_by("id")
    batch_id = request.GET.get("batch_id")
    if batch_id not in (None, ""):
        try:
            entries = entries.filter(batch_id=int(batch_id))
        except (TypeError, ValueError):
            return _json({"error": "invalid_request"}, status=400)
    results = [
        {
            "id": entry.id,
            "claim_id": entry.claim_id,
            "batch_id": entry.batch_id,
            "kind": entry.kind,
            "amount_cents": cents(entry.amount),
            "created_at": entry.created_at.isoformat(),
        }
        for entry in entries
    ]
    return _json({"results": results})
