import random
import unittest

from support import PROJECT
from boxsync.secrets_scan import scan


class SecretScanTests(unittest.TestCase):
    def test_inline_placeholders_before_chinese_punctuation(self):
        for delimiter in ('`', '``'):
            for suffix in ('，避免泄露', '。', '；请替换', '：示例'):
                for assignment in ('--token=<token>', 'api_key=<YOUR_KEY>',
                                   '--token=<尖括号占位符>'):
                    with self.subTest(delimiter=delimiter, suffix=suffix,
                                      assignment=assignment):
                        self.assertEqual(scan(delimiter + assignment + delimiter + suffix), [])

    def test_real_inline_assignments_before_chinese_punctuation(self):
        for assignment in ('--token=real_secret_value', '--token=ghp_xxx',
                           'api_key="sk-xxx"', 'password=real_secret',
                           '--token=<token>actual'):
            for delimiter in ('`', '``'):
                with self.subTest(assignment=assignment, delimiter=delimiter):
                    findings = scan(delimiter + assignment + delimiter + '，避免泄露')
                    self.assertIn('assignment', {f['rule'] for f in findings})

    def test_low_alphabet_random_paths_have_no_length_cliff(self):
        rng = random.Random(1203)
        for length in (31, 32, 33, 48):
            for trial in range(200):
                token = ''.join(rng.choice('abcdefghijklmnop') for _ in range(length))
                for template in (
                    '~/Workspace/{}/TradingAgents/archive_2026-12-20/',
                    '~/local-project/Workspace/{}/TradingAgents/archive-notes/',
                    'workspace/local_project/Workspace/{}/TradingAgents/backup_2026/',
                ):
                    with self.subTest(length=length, trial=trial, template=template):
                        self.assertTrue(scan(template.format(token)))

    def test_unknown_lowercase_words_do_not_certify_paths(self):
        for token in ('glfilpnjgpiegmhpgfdihpagklllpnjj',
                      'glfilpnjgpiegmhpgfdihpagklllpnjja'):
            with self.subTest(length=len(token)):
                self.assertIn('long_base64', {f['rule'] for f in scan(
                    '~/Workspace/' + token + '/TradingAgents/archive_2026-12-20/')})

    def test_markdown_delimited_placeholders(self):
        for value in (
            '`--token=<token>`', '``--token=<token>``',
            '(--token=<token>)', '[--token=<token>]', '{--token=<token>}',
            '`api_key="<YOUR_KEY>"`', "'--token=<token>'",
            '--token=(<token>)', '--token=[<token>]', '--token={<token>}',
        ):
            with self.subTest(value=value):
                self.assertEqual(scan(value), [])

    def test_lower_camel_slash_identifiers(self):
        for value in (
            'ensureCloudFunctionMode/ensureContainerMode/setContainerCallback',
            'ensureCloudFunctionMode/ensureContainerMode',
            'ApplicationController/ensureContainerMode/WorkflowDispatcher',
        ):
            with self.subTest(value=value):
                self.assertEqual(scan(value), [])

    def test_readable_path_components(self):
        for value in (
            '~/Workspace/TradingAgents/internationalization/archive_2026-12-20/',
            '~/workspace/internationalization/configurationmanagement/',
            '~/Workspace/TradingAgents/ConfigurationManagement/',
            'Workspace/TradingAgents/configuration-management/archive_2026-12-20/',
        ):
            with self.subTest(value=value):
                self.assertEqual(scan(value), [])

    def test_wrapped_real_assignments_are_not_placeholders(self):
        for value in (
            '`--token=ghp_realSecret1234567890`', 'token=real_secret',
            '`--token=<token>actual`', '--token=(<token>actual)',
            '--token=<token>)actual', '--token=<token>=',
        ):
            with self.subTest(value=value):
                self.assertIn('assignment', {f['rule'] for f in scan(value)})

    def test_slash_tokens_remain_detected(self):
        stem = 'ensureCloudFunctionMode/ensureContainerMode/setContainerCallback'
        for value in (
            stem + '1', stem + '+', stem + '=',
            'eNsUrEcLoUdFuNcTiOnMoDe/eNsUrEcOnTaInErMoDe/sEtCaLlBaCk',
        ):
            with self.subTest(value=value):
                self.assertIn('long_base64', {f['rule'] for f in scan(value)})

    def test_random_components_inside_readable_paths_remain_detected(self):
        for value in (
            '~/workspace/sk_live_AbCdEf1234567890XyZ/foo',
            '~/a/Q29uZmlnU2VjcmV0VG9rZW5WYWx1ZTEyMzQ1Njc4/b',
        ):
            with self.subTest(value=value):
                self.assertTrue(scan(value))
        for token in (
            'sk_live_AbCdEf1234567890XyZ',
            'Q29uZmlnU2VjcmV0VG9rZW5WYWx1ZTEyMzQ1Njc4',
            'Q7vNx9ZaK2bLm4PcR8dSf6TgH3jUw5Ye',
            'abcdefghijklmnopqrstuvwxyzabcdef',
        ):
            with self.subTest(token=token):
                rules = {f['rule'] for f in scan('~/Workspace/' + token + '/archive_2026-12-20/')}
                self.assertIn('high_entropy', rules)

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

    def test_outer_path_separators_cannot_exempt_embedded_tokens(self):
        short = "qwertyuiopa/93847165/asdfghjklz/20684937"
        long = short + "/xcvbnmpoqw/57319028"
        for token in (short, long):
            for prefix, suffix in (
                ("~/a-b/", "/"),
                ("~/a_b/", "/"),
                ("~/local-project/", "/archive-notes/"),
                ("workspace/local_project/", "/backup_2026/"),
                ("~/", "/archive-notes/"),
            ):
                with self.subTest(token_length=len(token), prefix=prefix, suffix=suffix):
                    rules = {f["rule"] for f in scan(prefix + token + suffix)}
                    self.assertIn("high_entropy", rules)
                    if token == long:
                        self.assertIn("long_base64", rules)
