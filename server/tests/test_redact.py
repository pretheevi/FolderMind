import unittest

from document.redact import redact


class Redact(unittest.TestCase):
    def test_labelled_secrets_are_hidden(self):
        for label in ("password: ", "Password - ", "PASSWORD-", "password \u2013 ", "client_secret=",
                      "| Password | "):
            self.assertEqual(redact(f"{label}madeup123 next"), f"{label}[hidden] next")

    def test_every_kind_of_secret_is_hidden(self):
        for text in ("API-KEY: madeup123", "api_key=madeup123", "Access_Token: madeup123",
                     "refresh-token|madeup123", "passwd: madeup123", "Client Secret: madeup123",
                     "Bearer madeup1234567890abc", "Basic bWFkZXVwOm1hZGV1cA==",
                     "x eyJmYWtlIjoxfQ.eyJmYWtlIjoxfQ.madeup"):
            self.assertIn("[hidden]", redact(text), text)

    def test_ordinary_text_stays(self):
        for text in ("Reset password - Verify the user can log in", "Password - required",
                     "Enter user name and password", "password: {{user_password}}"):
            self.assertEqual(redact(text), text)
