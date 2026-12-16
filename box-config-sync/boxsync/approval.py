"""L1 external approval anchor. Never accepts a local policy or a Bot relay.

L2 is a reserved fail-closed switch: enabling it refuses until signature
verification is implemented and separately approved.
"""
import re
from datetime import datetime, timezone

from .domains.common import UUID
from .multica_cli import CliError
from .plan import expired, validate_plan, first_ingest, gate_ack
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


def verify(reader, cli, state, *, issue, comment_id, action, digest, base, box,
           created_at, expires_at, now=None, rollback=False, plan=None):
    now = now or datetime.now(timezone.utc)
    if not re.fullmatch(r'ACM-[1-9][0-9]*', issue) or not UUID.fullmatch(comment_id):
        raise Refused('comment_not_found')
    try:
        policy = parse_json(reader.file('box-config-sync/approvers.json'))
        members, denied = policy['members'], policy['denied_members']
        if (policy['schema'] != 'boxsync-approvers/v1' or not members
                or not all(isinstance(v, str) and UUID.fullmatch(v) for v in members + denied)
                or set(members) & set(denied) or type(policy['require_signature']) is not bool):
            raise Refused('approvers_invalid')
        if policy['require_signature']:
            raise Refused('signature_required')
        record = cli.run(('issue', 'get', issue))
        issue_id = record['id']
        if not UUID.fullmatch(issue_id) or record.get('identifier') != issue:
            raise Refused('comment_not_found')
        comments = cli.run(('issue', 'comment', 'list', issue_id, '--thread', comment_id))
        if not isinstance(comments, list):
            raise Refused('comment_not_found')
        matches = [c for c in comments if c.get('id') == comment_id]
        if len(matches) != 1:
            raise Refused('comment_not_found')
        comment = matches[0]
        if comment.get('issue_id', issue_id) != issue_id:
            raise Refused('comment_not_found')
        if comment.get('author_id') in denied:
            raise Refused('author_denied')
        if comment.get('author_type') != 'member' or comment.get('author_id') not in members:
            raise Refused('author_not_approver')
        identity = cli.run(('auth', 'status'))
        # Only stable server user IDs count. Missing/ambiguous identity refuses.
        ids = [identity.get('user_id'), identity.get('user', {}).get('id')]
        ids = [v for v in ids if v is not None]
        if not ids or len(set(ids)) != 1 or not UUID.fullmatch(ids[0]):
            raise Refused('identity_unknown')
        if ids[0] in members:
            raise Refused('approver_credential_on_box')
        lines = [line for line in comment['content'].splitlines() if 'BOXSYNC-APPROVE' in line]
        pattern = (r'BOXSYNC-APPROVE v1 action=([^ ]+) ' + ('audit' if rollback else 'plan')
                   + r'=([^ ]+) base=([^ ]+) box=([^ ]+) expires=([^ ]+)')
        ack = gate_ack(plan, state) if plan is not None and first_ingest(plan) else None
        if ack is not None:
            if len(lines) == 1 and ' ack_gate=' not in lines[0]:
                raise Refused('gate_ack_required')
            pattern += r' ack_gate=([0-9a-f]{64})'
        match = re.fullmatch(pattern, lines[0]) if len(lines) == 1 else None
        if not match or match.groups()[:4] != (action, digest, base, box):
            raise Refused('line_mismatch')
        if ack is not None and match[6] != ack:
            raise Refused('line_mismatch')
        expiry = timestamp(match[5])
        if now >= expiry or not rollback and expiry > timestamp(expires_at):
            raise Refused('comment_out_of_window')
        upper = min(expiry, now) if rollback else min(timestamp(expires_at), expiry, now)
        if not timestamp(created_at) <= timestamp(comment['created_at']) <= upper:
            raise Refused('comment_out_of_window')
        if type(comment.get('revision')) is not int or comment['revision'] != 1:
            raise Refused('comment_edited')
        if (state / 'consumed' / ('approval-' + comment_id)).exists():
            raise Refused('approval_consumed')
        result = {'method': 'multica_comment', 'issue': issue, 'comment_id': comment_id,
                'author_id': comment['author_id'], 'comment_created_at': comment['created_at'],
                'signature_fingerprint': None}
        if ack is not None:
            result['ack_gate'] = ack
        return result
    except Refused:
        raise
    except (ValueError, TypeError, KeyError, AttributeError, CliError, UnsafeIO, OSError):
        raise Refused('approval_unavailable') from None
