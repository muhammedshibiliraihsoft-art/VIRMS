from django.urls import path

from apps.inventory.views import (
    InventoryMovementListView,
    InventoryProductDetailView,
    InventoryProductListCreateView,
    InventoryProductStockInView,
)

app_name = "inventory"

urlpatterns = [
    path("products/", InventoryProductListCreateView.as_view(), name="product-list-create"),
    path("products/<uuid:product_id>/", InventoryProductDetailView.as_view(), name="product-detail"),
    path(
        "products/<uuid:product_id>/stock-in/",
        InventoryProductStockInView.as_view(),
        name="product-stock-in",
    ),
    path("movements/", InventoryMovementListView.as_view(), name="movement-list"),
]
