import logging
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.http import FileResponse, HttpResponseForbidden
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from . import services

logger = logging.getLogger(__name__)


def staff_required(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        from publicity.models import Teacher

        user = request.user
        if not user.is_active or (
            not user.is_superuser
            and not Teacher.objects.filter(user=user, is_active=True).exists()
        ):
            return HttpResponseForbidden("業務支援は教職員専用です。")
        return view(request, *args, **kwargs)
    return wrapped


def _render(request, error=None, section=None, status=200):
    return render(
        request, "work_support/index.html",
        {"error": error, "section": section},
        status=status,
    )


def _process(request, section, operation):
    # 処理開始前にリクエスト全体も確認する（multipartの余裕1MB）。
    try:
        length = int(request.META.get("CONTENT_LENGTH") or 0)
    except (TypeError, ValueError):
        return _render(request, "リクエストサイズが不正です。", section, 400)
    if length > services.MAX_UPLOAD_BYTES + 1024 * 1024:
        return _render(request, "ファイルの合計サイズは20MBまでです。", section, 413)
    try:
        data, filename, mime = operation()
        response = FileResponse(data, as_attachment=True, filename=filename, content_type=mime)
        response["X-Content-Type-Options"] = "nosniff"
        return response
    except services.ProcessingError as exc:
        return _render(request, str(exc), section, 400)
    except Exception:
        # 元ファイル名や内容をログに含めない。
        logger.error("業務支援の処理に失敗しました: category=%s", section)
        return _render(request, "処理に失敗しました。ファイルを確認し、再実行してください。改善しない場合はICT担当へご連絡ください。", section, 500)


@never_cache
@staff_required
@require_GET
def index(request):
    return _render(request)


@never_cache
@staff_required
@require_POST
def convert_image(request):
    return _process(request, "image", lambda: services.convert_images(
        request.FILES.getlist("images"), request.POST.get("direction", "")
    ))


@never_cache
@staff_required
@require_POST
def merge_pdf(request):
    return _process(request, "merge", lambda: services.merge_pdfs(request.FILES.getlist("pdfs")))


@never_cache
@staff_required
@require_POST
def split_pdf(request):
    def split():
        files = request.FILES.getlist("pdf")
        services.validate_files(files)
        return services.split_pdf(files[0])
    return _process(request, "split", split)
