from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, SimpleTestCase
from django.urls import reverse
from PIL import Image
from pypdf import PdfReader, PdfWriter

from . import services, views


def pdf_file(name, widths, encrypted=False):
    buf = BytesIO()
    writer = PdfWriter()
    for width in widths:
        writer.add_blank_page(width=width, height=100)
    if encrypted:
        writer.encrypt("test")
    writer.write(buf)
    return SimpleUploadedFile(name, buf.getvalue(), content_type="application/pdf")


class FileProcessingTests(SimpleTestCase):
    def test_image_round_trip(self):
        buf = BytesIO()
        Image.new("RGB", (80, 60), "teal").save(buf, "JPEG")
        source = SimpleUploadedFile("写真.jpg", buf.getvalue(), content_type="image/jpeg")
        heic, filename, mime = services.convert_images([source], "jpeg_to_heic")
        self.assertEqual((filename, mime), ("写真.heic", "image/heic"))
        self.assertEqual(heic.getvalue()[8:12], b"heic")
        jpeg, filename, mime = services.convert_images(
            [SimpleUploadedFile(filename, heic.getvalue(), content_type=mime)],
            "heic_to_jpeg",
        )
        self.assertEqual((filename, mime), ("写真.jpg", "image/jpeg"))
        with Image.open(jpeg) as image:
            self.assertEqual(image.size, (80, 60))
            self.assertEqual(image.format, "JPEG")

    def test_merge_preserves_file_and_internal_page_order(self):
        merged, filename, mime = services.merge_pdfs(
            [pdf_file("B.pdf", [300, 200]), pdf_file("A.pdf", [100])]
        )
        self.assertEqual([int(p.mediabox.width) for p in PdfReader(merged).pages], [300, 200, 100])
        self.assertEqual((filename, mime), ("merged.pdf", "application/pdf"))

    def test_split_each_page_and_zip_names(self):
        result, filename, mime = services.split_pdf(pdf_file("原稿.pdf", [100, 200]))
        self.assertEqual((filename, mime), ("原稿_pages.zip", "application/zip"))
        with ZipFile(result) as archive:
            self.assertEqual(archive.namelist(), ["原稿_page_001.pdf", "原稿_page_002.pdf"])
            for n, expected in zip(archive.namelist(), [100, 200]):
                pages = PdfReader(BytesIO(archive.read(n))).pages
                self.assertEqual(len(pages), 1)
                self.assertEqual(int(pages[0].mediabox.width), expected)

    def test_encrypted_rejected(self):
        with self.assertRaises(services.ProcessingError):
            services.split_pdf(pdf_file("locked.pdf", [100], encrypted=True))

    def test_bad_format_rejected(self):
        with self.assertRaises(services.ProcessingError):
            services.split_pdf(SimpleUploadedFile("broken.pdf", b"not PDF"))
        with self.assertRaises(services.ProcessingError):
            services.convert_images([SimpleUploadedFile("broken.jpg", b"not JPEG")], "jpeg_to_heic")

    def test_limits(self):
        with self.assertRaises(services.ProcessingError):
            services.merge_pdfs([pdf_file("one.pdf", [100])])
        with self.assertRaises(services.ProcessingError):
            services.validate_files([SimpleNamespace(size=services.MAX_UPLOAD_BYTES + 1)])
        with self.assertRaises(services.ProcessingError):
            services.split_pdf(pdf_file("many.pdf", [100] * (services.MAX_PAGES + 1)))


class StaffAccessTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_anonymous_redirect(self):
        request = self.factory.get(reverse("work_support:index"))
        request.user = SimpleNamespace(is_authenticated=False)
        self.assertEqual(views.index(request).status_code, 302)

    def test_superuser_can_access(self):
        request = self.factory.get(reverse("work_support:index"))
        request.user = SimpleNamespace(is_authenticated=True, is_active=True, is_superuser=True)
        self.assertEqual(views.index(request).status_code, 200)

    @patch("publicity.models.Teacher.objects.filter")
    def test_non_staff_rejected(self, teacher_filter):
        teacher_filter.return_value.exists.return_value = False
        request = self.factory.get(reverse("work_support:index"))
        request.user = SimpleNamespace(is_authenticated=True, is_active=True, is_superuser=False)
        self.assertEqual(views.index(request).status_code, 403)

    @patch("publicity.models.Teacher.objects.filter")
    def test_staff_can_access(self, teacher_filter):
        teacher_filter.return_value.exists.return_value = True
        request = self.factory.get(reverse("work_support:index"))
        request.user = SimpleNamespace(is_authenticated=True, is_active=True, is_superuser=False)
        self.assertEqual(views.index(request).status_code, 200)

    def test_get_cannot_process_pdf(self):
        request = self.factory.get(reverse("work_support:merge_pdf"))
        request.user = SimpleNamespace(is_authenticated=True, is_active=True, is_superuser=True)
        self.assertEqual(views.merge_pdf(request).status_code, 405)

    def test_download_headers(self):
        request = self.factory.post(reverse("work_support:merge_pdf"), {
            "pdfs": [pdf_file("B.pdf", [200]), pdf_file("A.pdf", [100])]
        })
        request.user = SimpleNamespace(is_authenticated=True, is_active=True, is_superuser=True)
        response = views.merge_pdf(request)
        try:
            self.assertEqual(response.status_code, 200)
            self.assertIn("attachment", response["Content-Disposition"])
            self.assertIn("no-store", response["Cache-Control"])
            self.assertEqual([int(p.mediabox.width) for p in PdfReader(BytesIO(b"".join(response.streaming_content))).pages], [200, 100])
        finally:
            response.close()
