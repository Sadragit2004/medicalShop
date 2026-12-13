from django.urls import path
from . import views
from . import core_view
from . import order_panel

app_name = 'order'

urlpatterns = [
    # سبد خرید
    path('cart/summary/', views.cart_summary, name='cart_summary'),
    path('cart/add/', views.add_to_cart, name='add_to_cart'),
    path('cart/remove/', views.remove_from_cart, name='remove_from_cart'),
    path('cart/update/', views.update_cart_quantity, name='update_cart_quantity'),
    path('cart/clear/', views.clear_cart, name='clear_cart'),
    path('cart/count/', views.get_cart_count, name='get_cart_count'),
    path('createOrder/', views.CreateOrderView.as_view(), name='createOrder'),
    path('cart/', views.cart_page, name='cart_page'),
    path('save-location/', core_view.save_user_location, name='save_location'),
    path('get-location/', core_view.get_user_location, name='get_location'),
    path('checkout/<int:order_id>/', views.checkout, name='checkout'),
    path('invoice/<int:order_id>/', views.order_invoice, name='order_invoice'),

    # API آدرس‌ها
    path('api/cities/<int:state_id>/', views.get_cities_by_state, name='get_cities_by_state'),
    path('api/addresses/create/', views.create_user_address, name='create_user_address'),
    path('api/save-checkout-info/', views.ajax_save_checkout_info, name='ajax_save_checkout_info'),
    path('api/save-all-info/', views.ajax_save_all_info, name='ajax_save_all_info'),
    path('api/check-order-address/<int:order_id>/', views.api_check_order_address, name='api_check_order_address'),

    # پنل مدیریت سفارشات
    path('orderPanel/', order_panel.OrderListView.as_view(), name='order_list2'),
    path('orderPanel/api/products/', order_panel.ProductSearchView.as_view(), name='order_product_search'),
    path('orderPanel/api/manual-create/', order_panel.ManualOrderCreateView.as_view(), name='manual_order_create'),
    path('orderPanel/api/customer-lookup/', order_panel.CustomerLookupView.as_view(), name='customer_lookup'),
    path('orderPanel/<uuid:order_code>/', order_panel.OrderDetailView.as_view(), name='order_detail2'),
]
