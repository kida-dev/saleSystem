"""一時的なファイル処理。DB・MEDIA_ROOT・Cloud Storageへの保存は行わない。"""
from io import BytesIO
from pathlib import PurePath
import re
from zipfile import ZipFile, ZIP_DEFLATED

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_OUTPUT_BYTES = 40 * 1024 * 1024
MAX_IMAGES = 10
MAX_PDFS = 20
MAX_PAGES = 100
MAX_PIXELS = 24_000_000


class ProcessingError(Exception):
    """画面にそのまま表示できるエラー。"""


class LimitedBuffer(BytesIO):
    """異常に大きい結果ファイルを作らないための出力上限。"""

    def write(self, data):
        if self.tell() + len(data) > MAX_OUTPUT_BYTES:
            raise ProcessingError("変換後のファイルが40MBを超えます。ファイルを減らして再実行してください。")
        return super().write(data)


def validate_files(files, *, minimum=1, maximum=1):
    if len(files) < minimum:
        raise ProcessingError(f"ファイルを{minimum}件以上選択してください。")
    if len(files) > maximum:
        raise ProcessingError(f"一度に選択できるファイルは{maximum}件までです。")
    if any(upload.size <= 0 for upload in files):
        raise ProcessingError("空のファイルが含まれています。")
    if sum(upload.size for upload in files) > MAX_UPLOAD_BYTES:
        raise ProcessingError("ファイルの合計サイズは20MBまでです。")


def safe_stem(name):
    # ZIP内のパス区切り文字や制御文字、Windowsで使えない文字を除去する。
    stem = PurePath(name.replace("\\", "/")).stem
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", stem).strip(" .")
    return stem[:80] or "file"


def convert_one(upload, direction):
    from PIL import Image, ImageOps, UnidentifiedImageError
    from pillow_heif import register_heif_opener

    register_heif_opener(thumbnails=False, depth_images=False, aux_images=False)
    source_format, target_format, extension, mime = {
        "heic_to_jpeg": ("HEIF", "JPEG", ".jpg", "image/jpeg"),
        "jpeg_to_heic": ("JPEG", "HEIF", ".heic", "image/heic"),
    }[direction]
    upload.seek(0)
    try:
        with Image.open(upload, formats=[source_format]) as original:
            if original.width * original.height > MAX_PIXELS:
                raise ProcessingError("画像は2,400万画素まで対応しています。")
            # HEICの主画像を使用。EXIFの回転を反映、メタデータは引き継がない。
            with ImageOps.exif_transpose(original) as oriented:
                with oriented.convert("RGB") as rgb:
                    rgb.info.clear()
                    result = LimitedBuffer()
                    if target_format == "JPEG":
                        rgb.save(result, format="JPEG", quality=92, optimize=True)
                    else:
                        rgb.save(result, format="HEIF", quality=90)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, RuntimeError):
        raise ProcessingError("選択した変換方向と画像形式が一致しないか、画像を読み込めませんでした。") from None
    result.seek(0)
    return result, safe_stem(upload.name) + extension, mime


def convert_images(files, direction):
    if direction not in ("heic_to_jpeg", "jpeg_to_heic"):
        raise ProcessingError("画像の変換方向を選択してください。")
    validate_files(files, maximum=MAX_IMAGES)
    if len(files) == 1:
        return convert_one(files[0], direction)
    output = LimitedBuffer()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for index, upload in enumerate(files, 1):
            result, name, _ = convert_one(upload, direction)
            with result:
                archive.writestr(f"{index:02d}_{name}", result.getvalue())
    output.seek(0)
    return output, "converted_images.zip", "application/zip"


def read_pdf(upload):
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    upload.seek(0)
    try:
        if upload.read(5) != b"%PDF-":
            raise ProcessingError("PDF形式のファイルを選択してください。")
        upload.seek(0)
        reader = PdfReader(upload, strict=False)
        if reader.is_encrypted:
            raise ProcessingError("パスワード保護されたPDFには対応していません。")
        count = len(reader.pages)
        if count == 0:
            raise ProcessingError("ページのないPDFは処理できません。")
        if count > MAX_PAGES:
            raise ProcessingError(f"PDFは合計{MAX_PAGES}ページまでです。")
        return reader, count
    except (PyPdfError, OSError, ValueError, TypeError, KeyError, IndexError, RecursionError):
        raise ProcessingError("PDFを読み込めませんでした。破損していないか確認してください。") from None


def _write_pdf(pages):
    from pypdf import PdfWriter
    from pypdf.errors import PyPdfError

    try:
        writer = PdfWriter()
        for page in pages:
            writer.add_page(page)
        output = LimitedBuffer()
        writer.write(output)
        output.seek(0)
        return output
    except (PyPdfError, OSError, ValueError, TypeError, KeyError, IndexError, RecursionError):
        raise ProcessingError("PDFを出力できませんでした。別のPDFで再実行してください。") from None


def merge_pdfs(files):
    validate_files(files, minimum=2, maximum=MAX_PDFS)
    readers = []
    count = 0
    for upload in files:
        reader, pages = read_pdf(upload)
        readers.append(reader)
        count += pages
        if count > MAX_PAGES:
            raise ProcessingError(f"PDFは合計{MAX_PAGES}ページまでです。")
    output = _write_pdf(page for reader in readers for page in reader.pages)
    return output, "merged.pdf", "application/pdf"


def split_pdf(upload):
    validate_files([upload])
    reader, _ = read_pdf(upload)
    output = LimitedBuffer()
    stem = safe_stem(upload.name)
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for index, page in enumerate(reader.pages, 1):
            with _write_pdf([page]) as result:
                archive.writestr(f"{stem}_page_{index:03d}.pdf", result.getvalue())
    output.seek(0)
    return output, f"{stem}_pages.zip", "application/zip"
