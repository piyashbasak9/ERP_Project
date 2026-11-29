import pyotp
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .mfa import decrypt_totp_secret, encrypt_totp_secret
from .models import UserMFADevice


@override_settings(
    MFA_ENFORCEMENT_ENABLED=True,
    MFA_TOTP_VALID_WINDOW=1,
    MFA_ISSUER="Test ERP",
)
class EnforcedMFALoginTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="mfa-user",
            password="MFA-test-password-9021!",
            is_active=True,
        )
        self.login_url = reverse("accounts:Module_Auth_login")
        self.setup_url = reverse("accounts:Module_Auth_mfa_setup")
        self.verify_url = reverse("accounts:Module_Auth_mfa_verify")

    def authenticate_password(self):
        response = self.client.post(
            self.login_url,
            {"username": self.user.username, "password": "MFA-test-password-9021!"},
        )
        self.assertRedirects(response, self.setup_url, fetch_redirect_response=False)
        setup_response = self.client.get(self.setup_url)
        self.assertEqual(
            setup_response.status_code,
            200,
            f'{setup_response.status_code} {setup_response.get("Location")} '
            f'{dict(self.client.session.items())}',
        )
        return self.client.session["mfa_pending_secret"]

    def test_password_login_requires_enrollment_then_valid_totp(self):
        secret = self.authenticate_password()

        setup = self.client.get(self.setup_url)
        self.assertEqual(setup.status_code, 200)
        response = self.client.post(
            self.setup_url,
            {"code": pyotp.TOTP(secret).now()},
        )
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertTrue(self.client.session.get("_auth_user_id"))

        device = UserMFADevice.objects.get(user=self.user)
        self.assertNotEqual(device.encrypted_secret, secret)
        self.assertEqual(decrypt_totp_secret(device.encrypted_secret), secret)

    def test_existing_enrollment_rejects_bad_code_and_requires_valid_totp(self):
        secret = pyotp.random_base32()
        UserMFADevice.objects.create(
            user=self.user,
            encrypted_secret=encrypt_totp_secret(secret),
            verified_at=timezone.now(),
        )
        login_response = self.client.post(
            self.login_url,
            {"username": self.user.username, "password": "MFA-test-password-9021!"},
        )
        self.assertRedirects(
            login_response, self.verify_url, fetch_redirect_response=False
        )
        denied = self.client.post(self.verify_url, {"code": "000000"})
        self.assertEqual(
            denied.status_code,
            400,
            f'{denied.status_code} {denied.get("Location")} '
            f'{dict(self.client.session.items())}',
        )
        self.assertFalse(self.client.session.get("_auth_user_id"))

        valid_code = pyotp.TOTP(secret).now()
        accepted = self.client.post(self.verify_url, {"code": valid_code})
        self.assertRedirects(accepted, "/", fetch_redirect_response=False)
        self.assertTrue(self.client.session.get("_auth_user_id"))
        session = self.client.session
        session["mfa_pending_user_id"] = self.user.pk
        session["mfa_pending_backend"] = (
            "django.contrib.auth.backends.ModelBackend"
        )
        session.save()
        replayed = self.client.post(self.verify_url, {"code": valid_code})
        self.assertEqual(replayed.status_code, 400)

    def test_authenticated_session_without_mfa_proof_is_redirected_to_enrollment(self):
        self.client.force_login(self.user)

        response = self.client.get("/")

        self.assertRedirects(
            response, self.setup_url, fetch_redirect_response=False
        )
        self.assertFalse(self.client.session.get("_auth_user_id"))
        self.assertEqual(
            self.client.session.get("mfa_pending_user_id"), self.user.pk
        )
