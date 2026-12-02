from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from .models import Application

@login_required(login_url='graduand_portal_login')
@never_cache
@require_GET
def graduand_licensing_portal(request):
    if request.user.role != 'graduand':
        return HttpResponseForbidden('This portal is for graduands applying for provisional or full licences only.')
    applications=Application.objects.filter(submitted_by=request.user,form_code__in=['NC1','NC2']).order_by('-pk')[:50]
    return render(request,'workforce/graduand_licensing_portal.html',{'applications':applications})
