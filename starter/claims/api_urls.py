from django.urls import path

from . import api

urlpatterns = [
    path("me/", api.api_me, name="api-me"),
    path("claims/", api.api_claims, name="api-claims"),
    path("claims/<int:claim_id>/", api.api_claim_detail, name="api-claim-detail"),
    path("claims/<int:claim_id>/submit/", api.api_claim_submit, name="api-claim-submit"),
    path("claims/<int:claim_id>/cancel/", api.api_claim_cancel, name="api-claim-cancel"),
    path("claims/<int:claim_id>/review/", api.api_claim_review, name="api-claim-review"),
    path("claims/<int:claim_id>/pay/", api.api_claim_pay, name="api-claim-pay"),
    path("batches/", api.api_batches, name="api-batches"),
    path("ledger/", api.api_ledger, name="api-ledger"),
]
