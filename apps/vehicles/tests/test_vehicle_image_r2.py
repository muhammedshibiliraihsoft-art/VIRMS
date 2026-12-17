from io import BytesIO
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings

from apps.vehicles.models import Vehicle
from apps.vehicles.tests.test_api import VehicleApiTests
from core.storage import PrivateObjectStorage


class PrivateObjectStorageUnitTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    @override_settings(
        CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    )
    def test_private_object_storage_uses_s3v4_auto_region_and_caches_presigned_url(self):
        mock_client = MagicMock()
        mock_client.generate_presigned_url.return_value = "https://r2.example.com/signed-webp"
        env = {
            "OBJECT_STORAGE_BUCKET": "mullas-cars",
            "OBJECT_STORAGE_ENDPOINT": "https://example.r2.cloudflarestorage.com/",
            "OBJECT_STORAGE_ACCESS_KEY": "test-key",
            "OBJECT_STORAGE_SECRET_KEY": "test-secret",
            "OBJECT_STORAGE_REGION": "auto",
        }
        with patch.dict("os.environ", env, clear=False), patch("core.storage.boto3.client", return_value=mock_client) as boto_mock:
            storage = PrivateObjectStorage()

            boto_kwargs = boto_mock.call_args.kwargs
            self.assertEqual(boto_kwargs["endpoint_url"], "https://example.r2.cloudflarestorage.com")
            self.assertEqual(boto_kwargs["region_name"], "auto")
            self.assertEqual(boto_kwargs["config"].signature_version, "s3v4")
            self.assertEqual(boto_kwargs["config"].request_checksum_calculation, "when_required")
            self.assertEqual(boto_kwargs["config"].response_checksum_validation, "when_required")

            content = SimpleUploadedFile("car.webp", b"RIFF\x00\x00\x00\x00WEBPVP8 ", content_type="image/webp")
            saved_name = storage._save("tenants/t1/vehicles/v1/car.webp", content)
            self.assertEqual(saved_name, "tenants/t1/vehicles/v1/car.webp")
            upload_kwargs = mock_client.put_object.call_args.kwargs
            self.assertEqual(upload_kwargs["ContentType"], "image/webp")
            self.assertEqual(upload_kwargs["Bucket"], "mullas-cars")
            self.assertEqual(upload_kwargs["Key"], "tenants/t1/vehicles/v1/car.webp")

            url_first = storage.url(saved_name)
            url_second = storage.url(saved_name)
            self.assertEqual(url_first, "https://r2.example.com/signed-webp")
            self.assertEqual(url_second, "https://r2.example.com/signed-webp")
            mock_client.generate_presigned_url.assert_called_once()


class VehicleImageUploadApiTests(VehicleApiTests):
    def test_register_and_update_vehicle_with_webp_image(self):
        webp_bytes = b"RIFF\x10\x00\x00\x00WEBPVP8 \x04\x00\x00\x00\x00\x00\x00\x00"
        upload = SimpleUploadedFile("swift.webp", webp_bytes, content_type="image/webp")

        self.client.force_authenticate(user=self.company_accountant)
        create_resp = self.client.post(
            self.path("vehicles/"),
            data={
                "branch_id": str(self.branch_a.pk),
                "registration": "KL11WW9090",
                "model": "Swift WebP",
                "image": upload,
            },
            HTTP_IDEMPOTENCY_KEY="veh-webp-create-1",
        )
        self.assertEqual(create_resp.status_code, 201, create_resp.content)
        body = create_resp.json()
        self.assertIsNotNone(body["image_url"])
        self.assertIn(".webp", body["image_url"])

        vehicle = Vehicle.objects.get(pk=body["id"])
        self.assertTrue(bool(vehicle.image))
        self.assertIn(f"tenants/{self.company.pk}/vehicles/{vehicle.pk}/", vehicle.image.name)

        detail_resp = self.client.get(self.path(f"vehicles/{vehicle.pk}/"))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertEqual(detail_resp.json()["image_url"], body["image_url"])

        # Remove image via PATCH
        patch_resp = self.client.patch(
            self.path(f"vehicles/{vehicle.pk}/"),
            data={"remove_image": True},
            format="json",
            HTTP_IDEMPOTENCY_KEY="veh-webp-remove-1",
        )
        self.assertEqual(patch_resp.status_code, 200, patch_resp.content)
        self.assertIsNone(patch_resp.json()["image_url"])

    def test_stock_vehicle_purchase_accepts_webp_image(self):
        from apps.tenants.models import CompanyModuleCode, CompanyModuleState
        from django.utils import timezone

        CompanyModuleState.objects.update_or_create(
            tenant=self.company,
            module_code=CompanyModuleCode.ACCOUNTING,
            defaults={
                "state": CompanyModuleState.State.ENABLED,
                "version": 1,
                "effective_from": timezone.now(),
                "changed_by": self.company_accountant,
            },
        )
        webp_bytes = b"RIFF\x10\x00\x00\x00WEBPVP8 \x04\x00\x00\x00\x00\x00\x00\x00"
        upload = SimpleUploadedFile("stock.webp", webp_bytes, content_type="image/webp")
        self.client.force_authenticate(user=self.company_accountant)
        resp = self.client.post(
            self.path("stock-vehicles/"),
            data={
                "branch_id": str(self.branch_a.pk),
                "registration": "KL11ST8080",
                "model": "Stock WebP",
                "purchase_cost": "100.00",
                "seller_name": "Seller A",
                "seller_phone": "",
                "investor_fund_amount": "0.00",
                "running_capital_amount": "100.00",
                "initial_payment_amount": "0.00",
                "image": upload,
            },
            HTTP_IDEMPOTENCY_KEY="stock-veh-webp-1",
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        body = resp.json()
        self.assertIsNotNone(body["vehicle"]["image_url"])
        self.assertIn(".webp", body["vehicle"]["image_url"])

    def test_rejects_invalid_vehicle_image_extension(self):
        bad_file = SimpleUploadedFile("malware.svg", b"<svg></svg>", content_type="image/svg+xml")
        self.client.force_authenticate(user=self.company_accountant)
        resp = self.client.post(
            self.path("vehicles/"),
            data={
                "branch_id": str(self.branch_a.pk),
                "registration": "KL11XX1111",
                "model": "Invalid Image",
                "image": bad_file,
            },
            HTTP_IDEMPOTENCY_KEY="veh-webp-bad-1",
        )
        self.assertEqual(resp.status_code, 400)
