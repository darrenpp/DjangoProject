from datetime import date
import json
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_GET
from apps.dashboard.access import can_access_application_record
from .models import Application, IssuedLicenceDocument
from .services.nc3_certificates import NC3CertificateForm, certificate_initial, certificate_snapshot, prepare_nc3_certificate, render_nc3_certificate, require_nc3_issuer


def _authorised_application(request, pk):
    application=get_object_or_404(Application,pk=pk,form_code="NC3")
    try: require_nc3_issuer(request.user,application)
    except ValueError as exc: raise Http404(str(exc))
    return application


@login_required
@require_http_methods(["GET","POST"])
def nc3_certificate_prepare(request,pk):
    application=_authorised_application(request,pk)
    if application.issued_documents.filter(document_type="authority_to_practice").exists():
        return redirect("application_detail",pk=pk)
    form=NC3CertificateForm(request.POST if request.method=="POST" else None,initial=certificate_initial(application))
    if request.method=="POST" and form.is_valid():
        try: prepare_nc3_certificate(application,actor=request.user,data=request.POST,request=request)
        except ValueError as exc: form.add_error(None,str(exc))
        else: return redirect("nc3_certificate_preview",pk=pk)
    return render(request,"workforce/nc3_certificate_prepare.html",{"application":application,"form":form})


@login_required
@require_GET
def nc3_certificate_preview(request,pk):
    application=_authorised_application(request,pk)
    try: snapshot=certificate_snapshot(application)
    except ValueError: return redirect("nc3_certificate_prepare",pk=pk)
    response=render(request,"workforce/nc3_certificate_preview.html",{"application":application,"certificate":snapshot})
    response["Cache-Control"]="private, no-store"
    return response


@login_required
@require_GET
def nc3_certificate_preview_pdf(request,pk):
    application=_authorised_application(request,pk)
    try: content=render_nc3_certificate(certificate_snapshot(application),"DRAFT",preview=True)
    except ValueError as exc: return HttpResponse(str(exc),status=409,content_type="text/plain")
    response=HttpResponse(content,content_type="application/pdf")
    response["Content-Disposition"]='inline; filename="ATP_DRAFT.pdf"'
    response["Cache-Control"]="private, no-store"
    response["X-Frame-Options"]="SAMEORIGIN"
    return response


@login_required
@require_GET
def nc3_certificate_file(request,pk):
    issued=get_object_or_404(IssuedLicenceDocument.objects.select_related("application"),pk=pk,application__form_code="NC3",document_type="authority_to_practice")
    if not can_access_application_record(request.user,issued.application): raise Http404("Certificate not found")
    if issued.file.name.startswith("nc3_atp_certificates/"):
        from .collection_storage import CollectionEvidenceStorage
        file = CollectionEvidenceStorage().open(issued.file.name,"rb")
    else:
        file = issued.file.open("rb")
    response=FileResponse(file,content_type="application/pdf",as_attachment=False,filename=f"{issued.document_number}.pdf")
    response["Cache-Control"]="private, no-store"
    return response


@require_GET
def nc3_atp_verify(request,token):
    application=get_object_or_404(Application,verification_token=token,form_code="NC3")
    issued=application.issued_documents.filter(document_type="authority_to_practice").order_by("issued_at","pk").first()
    if not issued: raise Http404("No ATP certificate has been issued for this reference")
    try: snapshot=json.loads(issued.notes).get("certificate_snapshot",{})
    except (ValueError,TypeError,AttributeError): snapshot={}
    try: start=date.fromisoformat(snapshot["valid_from"]); end=date.fromisoformat(snapshot["valid_until"])
    except (KeyError,ValueError): raise Http404("No verified certificate available")
    from django.utils import timezone
    today=timezone.localdate()
    active=application.status=="approved" and bool(getattr(application.professional,"is_active",False))
    status="Current" if active and start<=today<=end else "Not yet valid" if active and today<start else "Expired" if active and today>end else "Not currently valid - contact the Council"
    response=render(request,"workforce/nc3_atp_verify.html",{"issued":issued,"certificate":snapshot,"certificate_status":status})
    response["Cache-Control"]="no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    return response
