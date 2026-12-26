from django.urls import path

from . import core_view, order_panel, views

app_name = "order"

urlpatterns = [
    path("cart/", views.cart_page, name="cart_page"),
    path("cart/summary/", views.cart_summary, name="cart_summary"),
    path("cart/add/", views.add_to_cart, name="add_to_cart"),
    path("cart/remove/", views.remove_from_cart, name="remove_from_cart"),
    path("cart/update/", views.update_cart_quantity, name="update_cart_quantity"),
    path("cart/clear/", views.clear_cart, name="clear_cart"),
    path("cart/count/", views.get_cart_count, name="get_cart_count"),
    path("cart/shipping-preview/", views.cart_shipping_preview, name="cart_shipping_preview"),
    path("cart/apply-coupon/", views.apply_coupon, name="apply_coupon"),
    path("cart/remove-coupon/", views.remove_coupon, name="remove_coupon"),
    path("checkout/continue/", views.continue_checkout, name="continue_checkout"),

    # Backward-compatible routes. The separate checkout step is not used by the cart flow.
    path("createOrder/", views.CreateOrderView.as_view(), name="createOrder"),
    path("checkout/<int:order_id>/", views.checkout, name="checkout"),
    path("invoice/<int:order_id>/", views.order_invoice, name="order_invoice"),

    path("save-location/", core_view.save_user_location, name="save_location"),
    path("get-location/", core_view.get_user_location, name="get_location"),

    path("api/cities/<int:state_id>/", views.get_cities_by_state, name="get_cities_by_state"),
    path("api/addresses/create/", views.create_user_address, name="create_user_address"),
    path("api/save-checkout-info/", views.ajax_save_checkout_info, name="ajax_save_checkout_info"),
    path("api/save-all-info/", views.ajax_save_all_info, name="ajax_save_all_info"),
    path("api/check-order-address/<int:order_id>/", views.api_check_order_address, name="api_check_order_address"),

    path("orderPanel/", order_panel.OrderListView.as_view(), name="order_list2"),
    path("orderPanel/api/products/", order_panel.ProductSearchView.as_view(), name="order_product_search"),
    path("orderPanel/api/manual-create/", order_panel.ManualOrderCreateView.as_view(), name="manual_order_create"),
    path("orderPanel/api/customer-lookup/", order_panel.CustomerLookupView.as_view(), name="customer_lookup"),
    path("orderPanel/<uuid:order_code>/", order_panel.OrderDetailView.as_view(), name="order_detail2"),
]
