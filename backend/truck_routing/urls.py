from pathlib import Path
from django.conf import settings
from django.http import HttpResponse
from django.urls import include, path, re_path


def spa_index(request):
    index_path = Path(settings.FRONTEND_DIST_DIR) / "index.html"
    if not index_path.exists():
        return HttpResponse(
            "Backend is running. Start the Vite dev server or build frontend/dist.",
            content_type="text/plain",
            status=200,
        )
    return HttpResponse(index_path.read_text(encoding="utf-8"), content_type="text/html")


urlpatterns = [
    path("api/", include("routing.urls")),
    re_path(r"^(?!api/).*$", spa_index),
]
