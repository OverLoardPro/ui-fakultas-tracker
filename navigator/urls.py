from django.urls import path

from . import api, views

app_name = "navigator"

urlpatterns = [ #fix duplicate url
    path("", views.home, name="home"),
    path("beranda/", views.home, name="beranda"),
    path("mulai/", views.start, name="start"),
    path("peta/", views.campus, name="campus"),
    path("navigasi/", views.index, name="navigate"),
    path("map/", views.index, name="index"),
    path("pratinjau/", views.navigate_preview, name="navigate_preview"),
    path("building-icon/<str:building_id>/", views.building_icon, name="building_icon"),
    path("api/floors/", api.floors, name="api_floors"),
    path("api/pois/", api.pois, name="api_pois"),
    path("api/route/", api.route, name="api_route"),
]
