"""Offline SSH approval, pinned to origin/main."""
import re
import subprocess
import tempfile
from pathlib import Path
from datetime import datetime, timezone

from .gitio import GitReader
from .safe_io import read_file
from .plan import _sha
from .plan import expired, validate_plan, gate_ack
from .safe_io import UnsafeIO
from .validation import parse_json, timestamp


class Refused(Exception):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def check_plan(plan, state, *, action, digest, base, allow_delete=False, now=None):
    validate_plan(plan)
    if (plan['plan_sha256'] != digest or plan['base']['git_commit'] != base
            or plan['action'] != action or action not in
            ('apply-workflows-to-box', 'apply-workflows-to-git') or plan['domain'] != 'workflows'):
        raise Refused('plan_mismatch')
    if plan['direction'] != ('git-to-box' if action == 'apply-workflows-to-box' else 'box-to-git'):
        raise Refused('plan_mismatch')
    if expired(plan, now) or timestamp(plan['created_at']) > (now or datetime.now(timezone.utc)):
        raise Refused('plan_expired')
    if (state / 'consumed' / digest).exists():
        raise Refused('plan_consumed')
    if plan['gate']['state'] not in ('pass', 'fallback'):
        try:
            gate_ack(plan, state)
        except (UnsafeIO, OSError, ValueError, TypeError, AttributeError):
            raise Refused('gate_blocked') from None
    for item in plan['items']:
        box = action == 'apply-workflows-to-box'
        if (item['writer'] != ('boxsync_fs' if box else 'git_local_commit')
                or item['target_kind'] != ('box_workflow' if box else 'git_workflow')
                or item.get('hash_algorithm') != 'boxsync-tree/v1'):
            raise Refused('plan_mismatch')
        if (item['op'] == 'delete' or any(f['op'] == 'delete' for f in item['files'])) and not allow_delete:
            raise Refused('delete_not_allowed')


def verify(reader, state, *, signature, payload, action, digest, base, box,
           created_at, expires_at, now=None, rollback=False):
    now = now or datetime.now(timezone.utc)
    if signature is None or payload is None:
        raise Refused('signature_required')
    try:
        policy = parse_json(GitReader(reader.repo, 'origin/main').file('box-config-sync/approvers.json'))
        signers = policy['ssh_allowed_signers']
        if (policy['schema'] != 'boxsync-approvers/v1' or not isinstance(signers, list)
                or not signers or not all(isinstance(s, str) and len(s.split()) >= 3 and '\n' not in s and '\r' not in s for s in signers)):
            raise Refused('approvers_invalid')
        pattern = (r'BOXSYNC-APPROVE v1 action=([^ ]+) ' + ('audit' if rollback else 'plan')
                   + r'=([^ ]+) base=([^ ]+) box=([^ ]+) expires=([^ \r\n]+)')
        match = re.fullmatch(pattern, payload)
        if not match or match.groups()[:4] != (action, digest, base, box):
            raise Refused('approval_payload_mismatch')
        expiry = timestamp(match[5])
        if (expiry <= now or expiry <= timestamp(created_at)
                or not rollback and expiry > timestamp(expires_at)):
            raise Refused('approval_expired')
        signature = Path(signature)
        raw = read_file(signature.parent, signature.name, max_bytes=65536)
        if raw.state != 'observed':
            raise Refused('sig_invalid')
        sig_digest = _sha(raw.data)
        if (state / 'consumed' / ('approval-' + sig_digest)).exists():
            raise Refused('approval_consumed')
        # Copy exact verified bytes into private scratch; never reopen caller paths.
        with tempfile.TemporaryDirectory(prefix='boxsync-verify-') as tmp:
            tmp = Path(tmp)
            (tmp / 'allowed').write_text('\n'.join(signers) + '\n')
            (tmp / 'signature').write_bytes(raw.data)
            for signer in signers:
                identity = signer.split()[0]
                result = subprocess.run(['/usr/bin/ssh-keygen', '-Y', 'verify', '-f', str(tmp / 'allowed'),
                    '-I', identity, '-n', 'boxsync-approve', '-s', str(tmp / 'signature')],
                    input=payload.encode(), capture_output=True, timeout=15)
                if result.returncode == 0:
                    fingerprint = re.search(rb'SHA256:[A-Za-z0-9+/]{43}', result.stdout + result.stderr)
                    if fingerprint is None:
                        raise Refused('sig_invalid')
                    return {'method': 'ssh_signature', 'signature_fingerprint': fingerprint[0].decode(),
                            'signature_sha256': sig_digest}
        raise Refused('sig_invalid')
    except Refused:
        raise
    except (ValueError, TypeError, KeyError, AttributeError, UnsafeIO, OSError, subprocess.SubprocessError):
        raise Refused('approval_unavailable') from None
