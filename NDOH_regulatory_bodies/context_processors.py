from django.conf import settings


def uat_environment(request):
    return {'platform_is_uat': getattr(settings, 'PLATFORM_IS_UAT', False)}
