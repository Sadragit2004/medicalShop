from django.urls import path

from .views import torob_products_view

app_name = "torob"

urlpatterns = [
    path("products", torob_products_view, name="products"),
    path("products/", torob_products_view),


    
]
