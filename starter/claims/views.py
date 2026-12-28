import csv

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Batch, Claim
from .money import cents, format_price
from .services import ClaimFailure, cancel_claim, create_claim, review_claim, submit_claim


def _profile_or_redirect(request):
    return request.user.profile


@login_required
def home_redirect(request):
    if request.user.profile.role == "reviewer":
        return redirect("review-home")
    return redirect("clinic-home")


@login_required
def clinic_home(request):
    profile = request.user.profile
    if profile.role != "clinic":
        return redirect("review-home")
    error = ""
    if request.method == "POST":
        return redirect("clinic-home")
    claims = Claim.objects.filter(clinic=profile.organization).select_related("batch").order_by("-id")
    rows = [
        {
            "claim": claim,
            "amount_cents": cents(claim.amount),
            "unit_price_text": format_price(claim.unit_price),
        }
        for claim in claims
    ]
    return render(request, "claims/clinic_home.html", {
        "rows": rows,
        "batches": Batch.objects.filter(is_active=True).order_by("id"),
        "error": error,
    })


@login_required
@require_POST
def clinic_create(request):
    profile = request.user.profile
    if profile.role != "clinic":
        return redirect("review-home")
    try:
        payload = {
            "batch_id": int(request.POST.get("batch_id", "")),
            "animal_name": request.POST.get("animal_name", ""),
            "note": request.POST.get("note", ""),
            "quantity": int(request.POST.get("quantity", "1")),
            "unit_price": request.POST.get("unit_price", ""),
        }
    except (TypeError, ValueError):
        return render(request, "claims/clinic_home.html", {
            "rows": [],
            "batches": Batch.objects.filter(is_active=True).order_by("id"),
            "error": "Please fill the claim form with valid numbers.",
        }, status=400)
    try:
        create_claim(profile, payload)
    except ClaimFailure as exc:
        claims = Claim.objects.filter(clinic=profile.organization).select_related("batch").order_by("-id")
        rows = [
            {"claim": claim, "amount_cents": cents(claim.amount), "unit_price_text": format_price(claim.unit_price)}
            for claim in claims
        ]
        return render(request, "claims/clinic_home.html", {
            "rows": rows,
            "batches": Batch.objects.filter(is_active=True).order_by("id"),
            "error": exc.detail or exc.error,
        }, status=exc.status)
    return redirect("clinic-home")


@login_required
@require_POST
def clinic_submit(request, claim_id):
    profile = request.user.profile
    if profile.role != "clinic":
        return redirect("review-home")
    claim = get_object_or_404(Claim, pk=claim_id, clinic=profile.organization)
    try:
        submit_claim(claim)
    except ClaimFailure:
        pass
    return redirect("clinic-home")


@login_required
@require_POST
def clinic_cancel(request, claim_id):
    profile = request.user.profile
    try:
        claim = Claim.objects.get(pk=claim_id)
    except Claim.DoesNotExist:
        raise Http404("claim not found")
    if profile.role == "clinic" and claim.clinic_id != profile.organization_id:
        raise Http404("claim not found")
    try:
        cancel_claim(claim)
    except ClaimFailure:
        pass
    return redirect("review-home" if profile.role == "reviewer" else "clinic-home")


@login_required
def review_home(request):
    profile = request.user.profile
    if profile.role != "reviewer":
        return redirect("clinic-home")
    claims = Claim.objects.filter(status__in=["submitted", "approved"]).select_related("clinic", "batch").order_by("id")
    return render(request, "claims/review_home.html", {"claims": claims})


@login_required
@require_POST
def review_submit(request, claim_id):
    profile = request.user.profile
    if profile.role != "reviewer":
        return HttpResponse(status=403)
    claim = get_object_or_404(Claim, pk=claim_id)
    try:
        review_claim(
            claim,
            request.POST.get("decision"),
            request.POST.get("note", ""),
            expected_version=request.POST.get("version"),
        )
    except ClaimFailure as exc:
        if exc.status == 409:
            return render(request, "claims/review_home.html", {"claims": [claim], "error": exc.error}, status=409)
        raise
    return redirect("review-home")


@login_required
def export_claims_csv(request):
    profile = request.user.profile
    if profile.role == "reviewer":
        queryset = Claim.objects.all()
    else:
        queryset = Claim.objects.filter(clinic=profile.organization)
    queryset = queryset.select_related("clinic", "batch").order_by("id")
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="claims.csv"'
    writer = csv.writer(response)
    writer.writerow([
        "id", "clinic_slug", "batch_code", "animal_name", "quantity",
        "unit_price", "amount_cents", "status",
    ])
    for claim in queryset:
        writer.writerow([
            claim.id,
            claim.clinic.slug,
            claim.batch.code,
            claim.animal_name,
            claim.quantity,
            format_price(claim.unit_price),
            cents(claim.amount),
            claim.status,
        ])
    return response
