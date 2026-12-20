from django.urls import path

from . import admin_api, views

urlpatterns = [
    path('reminders/', views.RemindersView.as_view()),
    path('service/parts/', views.ServicePartList.as_view()),
    path('cars/<int:pk>/service/', views.CarServiceView.as_view()),
    path('service/<int:pk>/', views.ServiceLogDetail.as_view()),
    path('documents/', views.DocumentListCreate.as_view()),
    path('documents/<int:pk>/', views.DocumentDetail.as_view()),
    path('auth/login/', views.login),
    path('auth/me/', views.MeView.as_view()),  
    path('auth/logout/', views.LogoutView.as_view()),
    path('summary/', views.Summary.as_view()),
    path('cars/', views.CarListCreate.as_view()),
    path('cars/<int:pk>/activate/', views.CarActivate.as_view()),
    path('cars/<int:pk>/history/', views.CarHistory.as_view()),
    path('records/', views.RecordListCreate.as_view()),
    path('records/<int:pk>/', views.RecordDetail.as_view()),
    path('trips/', views.TripListCreate.as_view()),
    path('trips/<int:pk>/finish/', views.TripFinish.as_view()),
    # admin panel (Vue /admin)
    path('admin/login/', admin_api.admin_login),
    path('admin/me/', admin_api.admin_me),
    path('admin/dashboard/', admin_api.admin_dashboard),
    path('admin/drivers/', admin_api.admin_drivers),
    path('admin/drivers/<int:pk>/', admin_api.admin_driver_detail),
    path('admin/records/', admin_api.admin_records),
    path('admin/records/<int:pk>/', admin_api.admin_record_detail),
    path('admin/cars/', admin_api.admin_cars),
    path('admin/listings/', admin_api.admin_listings),
    path('admin/listings/<int:pk>/', admin_api.admin_listing_detail),
    path('admin/parts/', admin_api.admin_parts),
    path('admin/parts/<int:pk>/', admin_api.admin_part_detail),
    # eski manzillar (oldingi frontend bilan mos qolishi uchun)
    path('login/', views.login),
    path('me/', views.MeView.as_view()),
    path('logout/', views.LogoutView.as_view()),
    path('auth/change-password/', views.ChangePasswordView.as_view()),
    path('marketplace/', views.MarketplaceListCreate.as_view()),
    path('marketplace/<int:pk>/', views.MarketplaceDetail.as_view()),
]
