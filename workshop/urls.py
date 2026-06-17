from django.urls import path, include
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView, SpectacularRedocView

from .views import (
    FanViewSet, WorkOrderViewSet, WorkOrderLogViewSet,
    high_risk_materials, pending_reinspect_list, station_turnover,
    auto_alerts, register,
)

router = DefaultRouter()
router.register('fans', FanViewSet)
router.register('work-orders', WorkOrderViewSet)
router.register('work-order-logs', WorkOrderLogViewSet)

urlpatterns = [
    path('api/auth/login/', TokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('api/auth/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('api/auth/register/', register, name='register'),
    path('api/', include(router.urls)),
    path('api/reports/high-risk-materials/', high_risk_materials, name='high_risk_materials'),
    path('api/reports/pending-reinspect/', pending_reinspect_list, name='pending_reinspect'),
    path('api/reports/station-turnover/', station_turnover, name='station_turnover'),
    path('api/alerts/', auto_alerts, name='auto_alerts'),
    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
    path('api/redoc/', SpectacularRedocView.as_view(url_name='schema'), name='redoc'),
]
