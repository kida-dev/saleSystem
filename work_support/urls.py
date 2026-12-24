from django.urls import path

from . import views

app_name = "work_support"

urlpatterns = [
    path("", views.index, name="index"),
    path("image/", views.convert_image, name="convert_image"),
    path("pdf/merge/", views.merge_pdf, name="merge_pdf"),
    path("pdf/split/", views.split_pdf, name="split_pdf"),
]
