from django.urls import path
from . import views
app_name = "correspondence"
urlpatterns = [path("sign-in/", views.sign_in, name="correspondence_sign_in"), path("", views.workspace, name="workspace"), path("api/", views.registry),
    path("api/officers/", views.officers), path("api/credentials/", views.credentials), path("api/<uuid:pk>/", views.detail), path("api/<uuid:pk>/audit/", views.audit)]
