from .services import member

def workspace_access(request):
    return {'has_correspondence_access': bool(request.user.is_authenticated and member(request.user))}
