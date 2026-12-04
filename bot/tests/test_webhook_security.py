"""Tests unitaires de sécurité pour le webhook WhatsApp."""
import hashlib
import hmac
import unittest

from handlers import verify_signature


class VerifySignatureTests(unittest.TestCase):
    def setUp(self):
        self.secret = "test-app-secret"
        self.body = b'{"object":"whatsapp_business_account"}'
        digest = hmac.new(self.secret.encode(), self.body, hashlib.sha256).hexdigest()
        self.valid_header = "sha256=" + digest

    def test_accepts_valid_signature(self):
        self.assertTrue(verify_signature(self.body, self.valid_header, self.secret))

    def test_rejects_invalid_signature(self):
        self.assertFalse(verify_signature(self.body, "sha256=" + "0" * 64, self.secret))

    def test_rejects_missing_signature_header(self):
        self.assertFalse(verify_signature(self.body, None, self.secret))

    def test_rejects_missing_app_secret(self):
        self.assertFalse(verify_signature(self.body, self.valid_header, None))

    def test_rejects_empty_app_secret(self):
        self.assertFalse(verify_signature(self.body, self.valid_header, ""))


if __name__ == "__main__":
    unittest.main()
