from django.urls import path

from . import views

app_name = "navigator"

urlpatterns = [
    path("", views.home, name="home"),
    path("mulai/", views.start, name="start"),
    path("peta/", views.campus, name="campus"),
    path("navigasi/", views.navigate, name="navigate"),
]
