import unittest

from document.redact import redact


class Redact(unittest.TestCase):
    def test_labelled_secrets_are_hidden(self):
        for label in ("password: ", "Password - ", "PASSWORD-", "password \u2013 ", "client_secret=",
                      "| Password | "):
            self.assertEqual(redact(f"{label}madeup123 next"), f"{label}[hidden] next")

    def test_ordinary_text_stays(self):
        for text in ("Reset password - Verify the user can log in", "Password - required",
                     "Enter user name and password", "password: {{user_password}}"):
            self.assertEqual(redact(text), text)
