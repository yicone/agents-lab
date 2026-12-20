import unittest

from support import PROJECT
from boxsync.secrets_scan import scan


class SecretScanTests(unittest.TestCase):
    def test_readable_paths_and_placeholders(self):
        for value in (
            "~/workspace/quick-brown-fox/jumps-over-lazy-dog/archive_2026-12-19/",
            "~/workspace/local-project/archive-notes/2026-12-19/",
            "workspace/local-project/archive-notes/2026-12-19/",
            "--token=<尖括号占位符>", 'api_key: "<YOUR_KEY>"',
            "ApplicationController/ConfigurationManager/WorkflowDispatcher",
        ):
            with self.subTest(value=value):
                self.assertEqual(scan(value), [])

    def test_real_values_stay_detected(self):
        for value, rule in (
            ("token=real_secret_value", "assignment"),
            ("--token=ghp_xxx", "assignment"),
            ('api_key="sk-xxx"', "assignment"),
            ("token=<placeholder>actual", "assignment"),
            ("Q7vNx9ZaK2bLm4PcR8dSf6TgH3jUw5Ye", "high_entropy"),
            ("~/workspace/Q7vNx9ZaK2bLm4PcR8dSf6TgH3jUw5Ye/archive/", "high_entropy"),
            ("abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ", "long_base64"),
            ("ApplicationController/ConfigurationManager/WorkflowDispatcher=", "long_base64"),
            ("ApplicationController/ConfigurationManager/WorkflowDispatcher+", "long_base64"),
        ):
            with self.subTest(value=value):
                self.assertIn(rule, {f["rule"] for f in scan(value)})

    def test_numeric_slash_base64_is_not_a_local_path(self):
        import base64
        value = "qwertyuiopa/93847165/asdfghjklz/20684937/xcvbnmpoqw/57319028"
        self.assertEqual(len(base64.b64decode(value, validate=True)), 45)
        for text in (value, "~/" + value + "/"):
            with self.subTest(text=text):
                self.assertTrue({"long_base64", "high_entropy"} <=
                                {f["rule"] for f in scan(text)})
