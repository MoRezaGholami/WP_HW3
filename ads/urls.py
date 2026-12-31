from django.urls import path

from accounts.views import UserBlockView
from ads.community import (
    AdFavoriteView,
    AdReportCreateView,
    FavoriteListView,
    PublicUserProfileView,
    ReportDetailView,
    ReportListView,
)
from ads.views import (
    AdAcceptView,
    AdArchiveView,
    AdDenyView,
    AdDetailView,
    AdImageFileView,
    AdListCreateView,
    AdRenewView,
    AdSpecialView,
    CategoryListView,
    CityListView,
    MyAdsView,
)

urlpatterns = [
    path('cities/', CityListView.as_view(), name='city-list'),
    path('categories/', CategoryListView.as_view(), name='category-list'),
    path('my-ads/', MyAdsView.as_view(), name='my-ads'),
    path('favorites/', FavoriteListView.as_view(), name='favorite-list'),
    path('reports/', ReportListView.as_view(), name='report-list'),
    path('reports/<int:report_id>/', ReportDetailView.as_view(), name='report-detail'),
    path('users/<int:user_id>/', PublicUserProfileView.as_view(), name='public-user-profile'),
    path('users/<int:user_id>/block/', UserBlockView.as_view(), name='user-block'),
    path('ads/', AdListCreateView.as_view(), name='ad-list-create'),
    path('ads/<int:ad_id>/archive/', AdArchiveView.as_view(), name='ad-archive'),
    path('ads/<int:ad_id>/special/', AdSpecialView.as_view(), name='ad-special'),
    path('ads/<int:ad_id>/renew/', AdRenewView.as_view(), name='ad-renew'),
    path('ads/<int:ad_id>/accept/', AdAcceptView.as_view(), name='ad-accept'),
    path('ads/<int:ad_id>/deny/', AdDenyView.as_view(), name='ad-deny'),
    path('ads/<int:ad_id>/reports/', AdReportCreateView.as_view(), name='ad-report-create'),
    path('ads/<int:ad_id>/favorite/', AdFavoriteView.as_view(), name='ad-favorite'),
    path('ads/<int:ad_id>/', AdDetailView.as_view(), name='ad-detail'),
    path(
        'ads/<int:ad_id>/images/<int:image_id>/',
        AdImageFileView.as_view(),
        name='ad-image-file',
    ),
]
