from django.urls import path

from apps.inventory.views import (
    InventoryMovementListView,
    InventoryMovementReverseView,
    InventoryProductDetailView,
    InventoryProductListCreateView,
    InventoryProductStockInView,
    SupplierDetailUpdateView,
    SupplierLedgerEntryListCreateView,
    SupplierLedgerEntryReverseView,
    SupplierListCreateView,
    SupplierProductReturnView,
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
    path(
        "movements/<uuid:movement_id>/reverse/",
        InventoryMovementReverseView.as_view(),
        name="movement-reverse",
    ),
    path("suppliers/", SupplierListCreateView.as_view(), name="supplier-list-create"),
    path("suppliers/<uuid:supplier_id>/", SupplierDetailUpdateView.as_view(), name="supplier-detail"),
    path(
        "suppliers/<uuid:supplier_id>/entries/",
        SupplierLedgerEntryListCreateView.as_view(),
        name="supplier-entry-list-create",
    ),
    path(
        "suppliers/<uuid:supplier_id>/entries/<uuid:entry_id>/reverse/",
        SupplierLedgerEntryReverseView.as_view(),
        name="supplier-entry-reverse",
    ),
    path(
        "suppliers/<uuid:supplier_id>/product-return/",
        SupplierProductReturnView.as_view(),
        name="supplier-product-return",
    ),
]
