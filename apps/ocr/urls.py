from django.urls import path

from .views import OCRDetailView, OCRImportView, OCRStageProfileUpdateView

urlpatterns = [
    path("import/", OCRImportView.as_view(), name="ocr_import"),
    path("documents/<int:pk>/", OCRDetailView.as_view(), name="ocr_detail"),
    path("documents/<int:pk>/stage-profile-update/", OCRStageProfileUpdateView.as_view(), name="ocr_stage_profile_update"),
]
