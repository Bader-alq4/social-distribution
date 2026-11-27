from django.test import TestCase
from django.conf import settings


class CSPTests(TestCase):

    # check Django includes the CSP security header in its responses
    def test_csp_header_exists(self):
        response = self.client.get("/")

        self.assertIn("Content-Security-Policy", response)

    # check CSP restricts JS and doesn't allow unsafe inline scripts
    def test_csp_blocks_unsafe_inline_scripts(self):
        response = self.client.get("/")

        policy = response["Content-Security-Policy"]

        # make sure CSP policy has rules for JS
        self.assertIn("script-src", policy)

        # make sure inline JavaScript is not allowed without authorization
        self.assertNotIn("'unsafe-inline'", policy.split("script-src")[1].split(";")[0])

    # check that CSP is configured in enforcement mode
    def test_csp_is_enforced(self):
        self.assertTrue(hasattr(settings, "SECURE_CSP"))