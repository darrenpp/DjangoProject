from . import medical_case_views
# apps/workforce/urls.py
from django.urls import path, include
from .graduand_portal import graduand_licensing_portal
from .nc3_certificate_views import nc3_certificate_prepare, nc3_certificate_preview, nc3_certificate_preview_pdf, nc3_certificate_file, nc3_atp_verify

from .profile_update_views import (
    professional_profile_update_queue,
    professional_profile_update_request,
    professional_profile_update_evidence,
    review_professional_profile_update_request,
)

from .views import (
    ImportDataView,
    PublicRegistrationView,
    ProfessionalDetailView,
    ApplicationDetailView,
    ApplicationSubmissionUpdateView,
    ApplicationUpdateView,
    admin_dashboard,
    approve_application,
    application_verification,
    application_verification_qr,
    approve_deceased_notification_view,
    complete_supervisor_assignment_view,
    create_supervisor_assignment_view,
    generate_application_checklist_view,
    issue_application_document,
    nursing_workflow_tools,
    professional_dashboard,
    public_medical_board_register_search,
    public_nursing_register_search,
    registrar_dashboard,
    reject_application,
    review_application_checklist_item,
    upload_professional_media,
    verify_application_payment_view,
)

urlpatterns = [
    path('medical-board/cases/', medical_case_views.queue, name='medical_case_queue'),
    path('medical-board/cases/<int:pk>/', medical_case_views.detail, name='medical_case_detail'),
    path('medical-board/application/<int:pk>/case/', medical_case_views.open_case, name='medical_case_open'),
    path('graduand/licensing/', graduand_licensing_portal, name='graduand_licensing_portal'),
    path('applications/<int:pk>/atp/prepare/', nc3_certificate_prepare, name='nc3_certificate_prepare'),
    path('applications/<int:pk>/atp/preview/', nc3_certificate_preview, name='nc3_certificate_preview'),
    path('applications/<int:pk>/atp/preview.pdf', nc3_certificate_preview_pdf, name='nc3_certificate_preview_pdf'),
    path('issued-atp/<int:pk>/', nc3_certificate_file, name='nc3_certificate_file'),
    path('public/atp/<uuid:token>/', nc3_atp_verify, name='nc3_atp_verify'),
    # API endpoints
    path('api/', include(('apps.workforce.api_urls', 'workforce_legacy_api'), namespace='workforce_legacy_api')),

    # Import data
    path('import/', ImportDataView.as_view(), name='import_data'),

    # Public registration
    path('register/', PublicRegistrationView.as_view(), name='public_register'),
    path('register/forms/<str:form_code>/', PublicRegistrationView.as_view(), name='public_form_code_register'),
    path('register/medical-board/', PublicRegistrationView.as_view(), name='medical_board_register'),
    path('register/medical-board/<str:form_code>/', PublicRegistrationView.as_view(), name='medical_board_form_register'),
    path('register/nursing/provisional/', PublicRegistrationView.as_view(), name='public_nurse_provisional_register'),
    path('register/nursing/full-license/', PublicRegistrationView.as_view(), name='public_nurse_full_license'),
    path('register/nursing/renewal/', PublicRegistrationView.as_view(), name='public_nurse_renewal'),
    path('register/nursing/', PublicRegistrationView.as_view(), name='public_nurse_register'),
    path('register/chw/', PublicRegistrationView.as_view(), name='public_chw_register'),
    path('register/doctor/', PublicRegistrationView.as_view(), name='public_doctor_register'),
    path('register/graduand/', PublicRegistrationView.as_view(), name='public_graduand_register'),
    path('register/student/', PublicRegistrationView.as_view(), name='public_student_register'),
    path('register/nurse-aide/', PublicRegistrationView.as_view(), name='public_nurse_aide_register'),
    path('verify/nc2/<uuid:token>/', application_verification, name='application_verification'),
    path('verify/nc2/<uuid:token>/qr.png', application_verification_qr, name='application_verification_qr'),

    # Professional details
    path('professional/<int:pk>/', ProfessionalDetailView.as_view(), name='professional_detail'),
    path('professional/<int:pk>/media/', upload_professional_media, name='professional_media_upload'),
    path('application/<int:pk>/', ApplicationDetailView.as_view(), name='application_detail'),
    path('application/<int:pk>/edit/', ApplicationUpdateView.as_view(), name='application_update'),
    path('application/<int:pk>/submitted-form/edit/', ApplicationSubmissionUpdateView.as_view(), name='application_submission_update'),
    path('application/<int:pk>/checklist/generate/', generate_application_checklist_view, name='application_generate_checklist'),
    path('application/<int:pk>/checklist/<int:item_id>/review/', review_application_checklist_item, name='application_review_checklist_item'),
    path('application/<int:pk>/payment/verify/', verify_application_payment_view, name='application_verify_payment'),
    path('application/<int:pk>/supervisor/assign/', create_supervisor_assignment_view, name='application_supervisor_assign'),
    path('application/<int:pk>/issue-document/', issue_application_document, name='application_issue_document'),
    path('supervisor-assignment/<int:assignment_id>/complete/', complete_supervisor_assignment_view, name='supervisor_assignment_complete'),

    # Dashboards
    path('professional-dashboard/', professional_dashboard, name='professional_dashboard'),
    path('professional/profile-updates/', professional_profile_update_request, name='professional_profile_update_request'),
    path('professional/profile-updates/queue/', professional_profile_update_queue, name='professional_profile_update_queue'),
    path('professional/profile-updates/<int:pk>/evidence/', professional_profile_update_evidence, name='professional_profile_update_evidence'),
    path('professional/profile-updates/<int:pk>/review/', review_professional_profile_update_request, name='review_professional_profile_update_request'),
    path('admin-dashboard/', admin_dashboard, name='legacy_admin_dashboard'),
    path('registrar-dashboard/', registrar_dashboard, name='legacy_registrar_dashboard'),

    # Approval
    path('approve/<int:pk>/', approve_application, name='approve_application'),
    path('reject/<int:pk>/', reject_application, name='reject_application'),
    path('nursing/workflow-tools/', nursing_workflow_tools, name='nursing_workflow_tools'),
    path('nursing/deceased/<int:pk>/approve/', approve_deceased_notification_view, name='approve_deceased_notification'),
    path('public/medical-board/register/search/', public_medical_board_register_search, name='public_medical_board_register_search'),
    path('public/nursing-council/register/search/', public_nursing_register_search, name='public_nursing_register_search'),
]
