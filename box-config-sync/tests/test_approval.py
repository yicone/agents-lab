"""Real offline SSH signatures: binding, whitelist, expiry and replay."""
import copy
from datetime import timedelta
from apply_support import ApplyFixture
from boxsync.plan import canonical, _live, plan_sha256
from boxsync.gitio import GitReader


class ApprovalTests(ApplyFixture):
    def test_signature_refusals_are_prewrite(self):
        plan = self.plan()
        self.approval(plan)
        good = self.payload
        for case in ('missing', 'tamper', 'binding', 'expired', 'replay', 'foreign', 'payload'):
            self.payload = good
            self.sign_payload()
            marker = None
            if case == 'missing':
                self.signature = None
            elif case == 'tamper':
                self.signature.write_bytes(self.signature.read_bytes().replace(b'SSH', b'BAD'))
            elif case == 'binding':
                self.payload = good.replace('box=fixture', 'box=other')
            elif case == 'expired':
                self.payload = good.split('expires=')[0] + 'expires=' + self.now.isoformat()
                self.sign_payload()
            elif case == 'replay':
                from boxsync.plan import _sha
                marker = self.state / 'consumed' / ('approval-' + _sha(self.signature.read_bytes()))
                marker.parent.mkdir(mode=0o700, exist_ok=True)
                marker.write_text('reserved')
            elif case == 'payload':
                self.payload = good.replace('expires=', 'expires=0')
            elif case == 'foreign':
                import subprocess
                other = self.root / 'other'
                subprocess.run(['/usr/bin/ssh-keygen','-q','-t','ed25519','-N','','-f',str(other)],check=True)
                old = self.key
                self.key = other
                self.sign_payload()
                self.key = old
            with self.subTest(case=case):
                code, entry = self.cli_apply(plan)
                self.assertEqual(code, 4, entry)
                self.assertTrue(entry['reason_code'])
                self.assertEqual(_live(self.live / 'example'), self.before)
                self.assertFalse((self.state / 'backups').exists())
                self.assertFalse((self.state / 'consumed' / plan['plan_sha256']).exists())
            if marker:
                marker.unlink()
        self.payload = good
        self.sign_payload()
        code, entry = self.cli_apply(plan)
        self.assertEqual(code, 0, entry)
        self.assertEqual(entry['approval']['method'], 'ssh_signature')
        self.assertTrue(entry['approval']['signature_fingerprint'].startswith('SHA256:'))

    def test_empty_pinned_whitelist_fails_closed(self):
        policy = self.repo / 'box-config-sync/approvers.json'
        policy.write_bytes(canonical({'schema':'boxsync-approvers/v1','ssh_allowed_signers':[]}))
        self.commit()
        self.base = self.git('rev-parse','HEAD').stdout.decode().strip()
        self.git('update-ref','refs/remotes/origin/main',self.base)
        self.reader = GitReader(self.repo, self.base)
        plan = self.plan()
        self.approval(plan)
        code, entry = self.apply(plan)
        self.assertEqual((code, entry['reason']), (4,'approvers_invalid'))

    def test_plan_integrity_ttl_and_reuse(self):
        plan = self.plan()
        self.approval(plan)
        changed = copy.deepcopy(plan)
        changed['items'][0]['files'][0]['after_bytes'] += 1
        self.assertEqual(self.apply(changed)[0], 4)
        changed = copy.deepcopy(plan)
        changed['expires_at'] = (self.now - timedelta(seconds=1)).isoformat()
        changed['plan_sha256'] = plan_sha256(changed)
        self.assertEqual(self.apply(changed)[0], 4)
        self.assertEqual(self.apply(plan)[0], 0)
        self.assertEqual(self.apply(plan)[0], 4)
