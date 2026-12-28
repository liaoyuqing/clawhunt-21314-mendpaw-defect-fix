from django.contrib.auth import views as auth_views
from django.urls import include, path

from claims import views as claim_views

urlpatterns = [
    path("", claim_views.home_redirect, name="home"),
    path("accounts/login/", auth_views.LoginView.as_view(template_name="registration/login.html"), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("", include("claims.urls")),
]
