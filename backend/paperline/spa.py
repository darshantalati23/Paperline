"""Serve the built React application's index.html for client-side routes."""

from django.conf import settings
from django.http import HttpResponse
from django.template import TemplateDoesNotExist
from django.template.loader import render_to_string
from django.views.decorators.csrf import ensure_csrf_cookie


@ensure_csrf_cookie
def spa_index(request):
    try:
        html = render_to_string("index.html", request=request)
    except TemplateDoesNotExist:
        return HttpResponse(
            "Frontend build not found. Run `npm run build` in frontend/ or use the Vite dev "
            "server on http://localhost:5173 during development.",
            status=503,
            content_type="text/plain",
        )
    return HttpResponse(html)
