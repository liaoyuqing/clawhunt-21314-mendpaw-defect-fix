from django.urls import include, path

from . import views

urlpatterns = [
    path("claims/", views.clinic_home, name="clinic-home"),
    path("claims/create/", views.clinic_create, name="clinic-create"),
    path("claims/<int:claim_id>/submit/", views.clinic_submit, name="clinic-submit"),
    path("claims/<int:claim_id>/cancel/", views.clinic_cancel, name="clinic-cancel"),
    path("review/", views.review_home, name="review-home"),
    path("review/<int:claim_id>/", views.review_submit, name="review-submit"),
    path("export/claims.csv", views.export_claims_csv, name="export-claims"),
    path("api/", include("claims.api_urls")),
]
