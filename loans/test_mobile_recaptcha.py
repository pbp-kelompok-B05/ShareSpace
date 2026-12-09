from unittest.mock import patch
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

@override_settings(
    RECAPTCHA_SITE_KEY="public-test",
    RECAPTCHA_SECRET_KEY="private-test",
)
class MobileRecaptchaTests(SimpleTestCase):

    # Memastikan hanya site key yang dikirim ke pengguna.
    def test_page_exposes_only_site_key(self):
        response = self.client.get(
            reverse("loans:mobile_recaptcha")
        )

        self.assertContains(
            response,
            'data-sitekey="public-test"',
        )

        self.assertNotContains(response, "private-test")
        self.assertIn("no-store", response["Cache-Control"])

    # Memastikan konfigurasi yang belum lengkap ditangani.
    @override_settings(RECAPTCHA_SECRET_KEY="")
    def test_missing_secret(self):
        response = self.client.get(
            reverse("loans:mobile_recaptcha")
        )

        self.assertEqual(response.status_code, 503)

    # Memastikan alamat penerima token ditentukan oleh server.
    @patch.dict(
        "os.environ",
        {"LOAN_WEB_ORIGIN": "http://localhost:7357"},
    )
    def test_web_origin_comes_from_server(self):
        response = self.client.get(
            reverse("loans:mobile_recaptcha"),
            {
                "platform": "web",
                "origin": "https://example.org",
            },
        )

        self.assertContains(response, "http://localhost:7357")
        self.assertNotContains(response, "https://example.org")

        self.assertEqual(
            response["Cross-Origin-Opener-Policy"],
            "unsafe-none",
        )
