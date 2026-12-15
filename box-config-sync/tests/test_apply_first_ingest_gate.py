"""First-ingest acknowledgement: real guard/Git, fake external human approval."""
import contextlib
import copy
import io
import json
import os
import subprocess
from datetime import timedelta
from unittest.mock import patch

from apply_support import ApplyFixture, BODY, COMMENT
from boxsync.__main__ import main
from boxsync.apply import gate_check
from boxsync.approval import Refused
from boxsync.gitio import GitReader
from boxsync.plan import (approval_template, canonical, first_ingest, gate_ack,
                          plan_sha256, _live, _sha)
from boxsync.safe_io import UnsafeIO
from boxsync.snapshot import Context, collect


class FirstIngestTests(ApplyFixture):
    def empty_git(self):
        self.git('rm', '-r', 'grok-workflows')
        self.commit()
        self.base = self.git('rev-parse', 'HEAD').stdout.decode().strip()
        self.git('update-ref', 'refs/remotes/origin/main', self.base)
        self.reader = GitReader(self.repo, self.base)

    def ingest(self):
        self.empty_git()
        return self.plan('box-to-git', allow_create=True)

    def sign(self, plan, ack=None):
        data = self.approval(plan)
        data['comments'][0]['content'] += ' ack_gate=' + (ack or gate_ack(plan, self.state))
        self.data.write_bytes(canonical(data))
        return data

    def assert_refused(self, plan, reason=None):
        live = _live(self.live / 'example')
        with patch.dict(os.environ, self.env()):
            code, entry = self.apply(plan)
        self.assertEqual(code, 4, entry)
        if reason:
            self.assertEqual(entry['reason'], reason)
        self.assertEqual(_live(self.live / 'example'), live)
        self.assertEqual(self.git('rev-parse', 'HEAD').stdout.decode().strip(), self.base)
        self.assertEqual(self.git('status', '--porcelain').stdout, b'')
        for name in ('consumed', 'backups', 'worktrees', 'bundles', 'locked'):
            self.assertFalse((self.state / name).exists(), name)
        self.assertFalse((self.state / 'last-gate.json').exists())

    def test_real_block_ack_writes_local_commit_bundle_and_complete_audit(self):
        plan = self.ingest()
        self.assertTrue(first_ingest(plan))
        self.assertEqual(plan['gate']['state'], 'block')
        self.assertIn('trigger_changes', plan['gate']['signals'])
        self.assertIn('unexpected_files', plan['gate']['signals'])
        self.assertIn('unexpected_instructions', plan['gate']['signals'])
        gate = (self.state / plan['gate']['gate_record']).read_bytes()
        ack = _sha(gate)
        self.sign(plan)
        with patch.dict(os.environ, self.env()):
            code, entry = self.cli_apply(plan)
        self.assertEqual(code, 0, entry)
        self.assertEqual(entry['ack_gate'], ack)
        self.assertEqual(entry['approval']['ack_gate'], ack)
        self.assertTrue(entry['first_ingest'])
        self.assertEqual(entry['signals'], plan['gate']['signals'])
        saved = json.loads((self.state / 'audit.jsonl').read_text().splitlines()[-1])
        self.assertEqual(saved, entry)
        self.assertEqual((self.state / 'last-gate.json').read_bytes(), gate)
        work = self.state / 'worktrees' / plan['plan_id']
        self.assertEqual(_live(work / 'grok-workflows/skills-user/example'), self.before)
        self.assertEqual(self.git('rev-parse', 'HEAD').stdout.decode().strip(), self.base)
        self.git('bundle', 'verify', str(self.state / entry['bundle_path']))

    def test_missing_ack_is_required_and_wrong_ack_is_line_mismatch(self):
        plan = self.ingest()
        self.approval(plan)
        self.assert_refused(plan, 'gate_ack_required')
        self.sign(plan, '0' * 64)
        self.assert_refused(plan, 'line_mismatch')

    def test_malformed_duplicate_and_wrong_binding_ack_refused(self):
        plan = self.ingest()
        for kind in ('uppercase', 'short', 'duplicate', 'binding'):
            data = self.sign(plan)
            line = data['comments'][0]['content']
            if kind == 'uppercase':
                line = line.replace(gate_ack(plan, self.state), gate_ack(plan, self.state).upper())
            elif kind == 'short':
                line = line[:-1]
            elif kind == 'duplicate':
                line += ' ack_gate=' + gate_ack(plan, self.state)
            else:
                line = line.replace('box=fixture', 'box=other')
            data['comments'][0]['content'] = line
            self.data.write_bytes(canonical(data))
            with self.subTest(kind=kind):
                self.assert_refused(plan, 'line_mismatch')

    def test_record_byte_tampering_after_approval_refused(self):
        plan = self.ingest()
        self.sign(plan)
        path = self.state / plan['gate']['gate_record']
        path.write_bytes(path.read_bytes() + b'\n')
        self.assert_refused(plan, 'line_mismatch')

    def test_signals_tampering_in_record_or_plan_refused(self):
        plan = self.ingest()
        self.sign(plan)
        path = self.state / plan['gate']['gate_record']
        raw = path.read_bytes()
        value = json.loads(raw)
        value['signals'].append('scripts')
        path.write_bytes(canonical(value))
        self.assert_refused(plan, 'gate_blocked')
        path.write_bytes(raw)
        changed = copy.deepcopy(plan)
        changed['gate']['signals'].append('scripts')
        changed['plan_sha256'] = plan_sha256(changed)
        self.assert_refused(changed, 'gate_blocked')

    def test_missing_failed_foreign_and_invalid_record_refused(self):
        plan = self.ingest()
        self.sign(plan)
        path = self.state / plan['gate']['gate_record']
        raw = path.read_bytes()
        for key, bad in (('result', 'error'), ('source', 'other'), ('state', 'error'),
                         ('schema', 'other'), ('time', 'invalid')):
            record = json.loads(raw)
            record[key] = bad
            path.write_bytes(canonical(record))
            with self.subTest(key=key):
                self.assert_refused(plan, 'gate_blocked')
        path.unlink()
        self.assert_refused(plan, 'gate_blocked')

    def test_error_plan_cannot_be_acknowledged(self):
        self.empty_git()
        real = subprocess.run
        def timeout(argv, **kwargs):
            if any(str(arg).endswith('skill_guard.py') for arg in argv):
                raise subprocess.TimeoutExpired(argv, 60)
            return real(argv, **kwargs)
        with patch('subprocess.run', side_effect=timeout):
            plan = self.plan('box-to-git', allow_create=True)
        self.assertEqual(plan['gate']['state'], 'error')
        self.sign(plan, '0' * 64)
        self.assert_refused(plan, 'gate_blocked')

    def test_mixed_create_update_remains_blocked(self):
        (self.live / 'new').mkdir()
        (self.live / 'new/SKILL.md').write_bytes(BODY)
        (self.live / 'example/SKILL.md').write_bytes(BODY + b'Changed instructions.\n')
        plan = self.plan('box-to-git', allow_create=True)
        self.assertEqual({i['op'] for i in plan['items']}, {'create', 'update'})
        self.sign(plan, '0' * 64)
        self.assert_refused(plan, 'gate_blocked')

    def test_git_to_box_block_remains_blocked(self):
        (self.live / 'example/SKILL.md').write_bytes(BODY + b'Changed instructions.\n')
        plan = self.plan('git-to-box', allow_create=True)
        self.assertEqual(plan['gate']['state'], 'block')
        self.sign(plan, '0' * 64)
        self.assert_refused(plan, 'gate_blocked')

    def test_create_flag_delete_and_empty_items_never_qualify(self):
        plan = self.ingest()
        self.sign(plan)
        for kind in ('flag', 'delete', 'file_update', 'empty'):
            changed = copy.deepcopy(plan)
            if kind == 'flag':
                changed['flags']['allow_create'] = False
            elif kind == 'delete':
                changed['items'][0].update(op='delete', after_sha256=None)
            elif kind == 'file_update':
                changed['items'][0]['files'][0]['op'] = 'update'
            else:
                changed['items'] = []
            changed['plan_sha256'] = plan_sha256(changed)
            with self.subTest(kind=kind):
                self.assertFalse(first_ingest(changed))
                self.assert_refused(changed, 'gate_blocked')

    def test_secret_hit_refuses_before_producing_plan(self):
        self.empty_git()
        (self.live / 'example/SKILL.md').write_bytes(BODY + b'api_key: ' + b'bait' * 8)
        with self.assertRaises(UnsafeIO):
            self.plan('box-to-git', allow_create=True)
        self.assertEqual(list(self.state.iterdir()), [])

    def test_apply_rechecks_hash_after_approval_before_consumption(self):
        plan = self.ingest()
        self.sign(plan)
        from boxsync.apply import pairs_for
        path = self.state / plan['gate']['gate_record']
        raw = path.read_bytes()
        for payload in (raw + b'\n', b'[]', b'null', b'{invalid'):
            path.write_bytes(raw)
            def tamper(*args):
                pairs = pairs_for(*args)
                path.write_bytes(payload)
                return pairs
            with self.subTest(payload=payload[-8:]), patch('boxsync.apply.pairs_for', side_effect=tamper):
                self.assert_refused(plan)

    def test_gate_check_without_verified_approval_refuses_block(self):
        plan = self.ingest()
        from boxsync.apply import pairs_for
        with self.assertRaises(Refused):
            gate_check(plan, self.state, pairs_for(plan, self.reader, self.live))

    def test_legacy_fallback_and_pass_keep_original_line(self):
        plan = self.plan('box-to-git')
        self.assertEqual(plan['gate']['state'], 'fallback')
        self.approval(plan)
        self.assertNotIn('ack_gate=', approval_template(plan, self.state, 'fixture'))
        # Both accepted plan states continue to bind the original pass record.
        for state in ('pass', 'fallback'):
            changed = copy.deepcopy(plan)
            changed['gate']['state'] = state
            changed['plan_sha256'] = plan_sha256(changed)
            self.approval(changed)
            from boxsync.approval import check_plan, verify
            check_plan(changed, self.state, action=changed['action'], digest=changed['plan_sha256'],
                       base=self.base, now=self.now)
            result = verify(self.reader, self.cli, self.state, issue='ACM-931', comment_id=COMMENT,
                            action=changed['action'], digest=changed['plan_sha256'], base=self.base,
                            box='fixture', created_at=changed['created_at'], expires_at=changed['expires_at'],
                            now=self.now + timedelta(seconds=2), plan=changed)
            self.assertNotIn('ack_gate', result)
        self.approval(plan)
        with patch.dict(os.environ, self.env()):
            code, entry = self.apply(plan)
        self.assertEqual(code, 0, entry)
        self.assertFalse(entry['first_ingest'])
        self.assertIsNone(entry['ack_gate'])

    def test_plan_cli_emits_ack_template_preserving_json_and_block(self):
        self.empty_git()
        doc, _ = collect(Context(roots={'workflows': self.live}, selected=('workflows',),
                                 offline=True, now=self.now),
                         tool={'commit': self.base, 'dirty': False, 'version': '0.2.0'})
        snapshot = self.root / 'snapshot.json'
        snapshot.write_bytes(canonical(doc))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(['plan-writeback', '--snapshot', str(snapshot), '--repo', str(self.repo),
                         '--git-ref', self.base, '--state-dir', str(self.state),
                         '--fixture-home', str(self.root / 'home'), '--offline',
                         '--direction', 'box-to-git', '--allow-create'])
        plan = json.loads(out.getvalue())
        self.assertEqual(code, 4)
        self.assertEqual(plan['gate']['state'], 'block')
        from boxsync.roots import BOX_HOST
        self.assertEqual(err.getvalue().strip(), approval_template(plan, self.state, BOX_HOST))
        self.assertTrue(err.getvalue().strip().endswith('ack_gate=' + gate_ack(plan, self.state)))

    def test_plan_schema_unchanged_and_audit_extension_stays_strict(self):
        from support import REPO
        from boxsync.audit import SCHEMA
        from boxsync.validation import load_schema
        baseline = json.loads(self.git('show',
            'origin/main:box-config-sync/schemas/box-config-writeback-plan.schema.json', repo=REPO).stdout)
        self.assertEqual(baseline, load_schema('writeback-plan'))
        # Only explicit audit metadata is added; all original validation remains.
        extended = copy.deepcopy(SCHEMA)
        for key in ('ack_gate', 'first_ingest', 'signals'):
            extended['$defs']['audit']['properties'].pop(key)
        extended['$defs']['audit']['properties']['approval']['oneOf'][1]['properties'].pop('ack_gate')
        self.assertEqual(baseline, extended)
