from django.urls import path

from ads.views import (
    AdCreateView,
    AdDetailView,
    AdImageFileView,
    CategoryListView,
    CityListView,
)

urlpatterns = [
    path('cities/', CityListView.as_view(), name='city-list'),
    path('categories/', CategoryListView.as_view(), name='category-list'),
    path('ads/', AdCreateView.as_view(), name='ad-create'),
    path('ads/<int:ad_id>/', AdDetailView.as_view(), name='ad-detail'),
    path(
        'ads/<int:ad_id>/images/<int:image_id>/',
        AdImageFileView.as_view(),
        name='ad-image-file',
    ),
]
