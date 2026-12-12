"""Hermetic real-Git/fake-Multica fixture; never contacts a server or Box."""
import contextlib
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from support import PROJECT, REPO
from boxsync.__main__ import main
from boxsync.apply import apply_writeback
from boxsync.gitio import GitReader
from boxsync.multica_cli import ApprovalCliRunner
from boxsync.plan import canonical, plan_writeback, _live, _tree
from boxsync.snapshot import Context, collect

OWNER = '96bd45ba-db48-4540-938b-aa2ad684481c'
BOT = 'd590075f-bec5-4983-b27f-94e2b095c5e3'
ISSUE = '00000000-0000-4000-8000-000000000931'
COMMENT = '00000000-0000-4000-8000-000000000001'
OTHER = '00000000-0000-4000-8000-000000000002'
BODY = b'---\nname: Example\n---\nLocal test prose.\n'


class ApplyFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        from unittest.mock import patch
        tool = patch('boxsync.apply._REPO', self.repo)
        tool.start()
        self.addCleanup(tool.stop)
        self.git('init', '-q')
        self.tracked = self.repo / 'grok-workflows/skills-user/example'
        self.tracked.mkdir(parents=True)
        (self.tracked / 'SKILL.md').write_bytes(BODY)
        (self.tracked / 'a.txt').write_bytes(b'Git first note.\n')
        (self.tracked / 'b.txt').write_bytes(b'Git second note.\n')
        policy = self.repo / 'box-config-sync'
        policy.mkdir()
        (policy / 'approvers.json').write_bytes((PROJECT / 'approvers.json').read_bytes())
        self.commit()
        self.base = self.git('rev-parse', 'HEAD').stdout.decode().strip()
        self.git('update-ref', 'refs/remotes/origin/main', self.base)
        self.live = self.root / 'home/sand-data/workflows'
        (self.live / 'example').mkdir(parents=True)
        (self.live / 'example/SKILL.md').write_bytes(BODY)
        (self.live / 'example/a.txt').write_bytes(b'Box first note.\n')
        (self.live / 'example/b.txt').write_bytes(b'Box second note.\n')
        self.before = _live(self.live / 'example')
        self.state = self.root / 'state'
        self.state.mkdir(mode=0o700)
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.reader = GitReader(self.repo, self.base)
        self.data = self.root / 'cli.json'
        self.log = self.root / 'cli.log'
        self.binary = self.root / 'fake-multica'
        self.binary.write_text('''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
with open(os.environ['FAKE_LOG'], 'a') as f:
    f.write(json.dumps(args) + '\\n')
data = json.loads(Path(os.environ['FAKE_DATA']).read_text())
args = args[2:] # --profile <name>
args = args[:-2] # --output json
if args[:2] == ['issue', 'get']:
    value = data['issue']
elif args[:3] == ['issue', 'comment', 'list']:
    value = data['comments']
elif args == ['auth', 'status']:
    value = data['identity']
else:
    sys.exit(99)
print(json.dumps(value))
''')
        self.binary.chmod(0o700)
        self.cli = ApprovalCliRunner(binary=str(self.binary), interval=0, env_provider=self.env)

    def env(self):
        value = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'MULTICA_'))}
        value.update(FAKE_LOG=str(self.log), FAKE_DATA=str(self.data),
                     GIT_AUTHOR_NAME='Fixture', GIT_AUTHOR_EMAIL='fixture@example.invalid',
                     GIT_COMMITTER_NAME='Fixture', GIT_COMMITTER_EMAIL='fixture@example.invalid')
        return value

    def git(self, *args, repo=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env.update(GIT_AUTHOR_NAME='Fixture', GIT_AUTHOR_EMAIL='fixture@example.invalid',
                   GIT_COMMITTER_NAME='Fixture', GIT_COMMITTER_EMAIL='fixture@example.invalid')
        return subprocess.run(['git', '-C', str(repo or self.repo), *args], env=env,
                              capture_output=True, check=True)

    def commit(self):
        self.git('add', '.')
        self.git('commit', '-qm', 'Create isolated approval fixture.')

    def plan(self, direction='git-to-box', **kwargs):
        doc, _ = collect(Context(roots={'workflows': self.live}, selected=('workflows',),
                                 offline=True, now=self.now),
                         tool={'commit': self.base, 'dirty': False, 'version': '0.2.0'})
        return plan_writeback(doc, self.reader, self.live, self.state,
                              direction=direction, now=self.now, **kwargs)

    def approval(self, plan, *, comment_id=COMMENT, rollback_id=None, **changes):
        action = 'rollback' if rollback_id else plan['action']
        binding = 'audit=' + rollback_id if rollback_id else 'plan=' + plan['plan_sha256']
        comment = {'id': comment_id, 'issue_id': ISSUE, 'author_type': 'member',
                   'author_id': OWNER, 'revision': 1, 'created_at': (self.now + timedelta(seconds=2 if rollback_id else 1)).isoformat(),
                   'content': f'BOXSYNC-APPROVE v1 action={action} {binding} base={self.base} box=fixture expires=' +
                              (self.now + timedelta(hours=1)).isoformat()}
        comment.update(changes)
        data = {'issue': {'id': ISSUE, 'identifier': 'ACM-931'}, 'comments': [comment],
                'identity': {'user_id': BOT}}
        self.data.write_bytes(canonical(data))
        return data

    def apply(self, plan, **kwargs):
        return apply_writeback(plan, self.reader, self.live, self.state, self.cli,
            issue='ACM-931', comment_id=kwargs.pop('comment_id', COMMENT), action=plan['action'],
            digest=plan['plan_sha256'], base=self.base, box='fixture',
            now=self.now + timedelta(seconds=2), **kwargs)

    def cli_apply(self, plan):
        from unittest.mock import patch
        out = io.StringIO()
        with patch.dict(os.environ, self.env()), contextlib.redirect_stdout(out):
            code = main(['apply-writeback', '--plan', str(self.state / 'plans' / (plan['plan_id'] + '.json')),
                         '--plan-sha256', plan['plan_sha256'], '--approve', 'ACM-931',
                         '--approval-comment', COMMENT, '--action', plan['action'], '--base-sha', self.base,
                         '--box-id', 'fixture', '--repo', str(self.repo), '--state-dir', str(self.state),
                         '--fixture-home', str(self.root / 'home'), '--cli-binary', str(self.binary)])
        return code, json.loads(out.getvalue())
