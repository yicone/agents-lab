"""Explicit approved rollback with whole-tree and per-file comparisons.

A fresh rollback approval binds the successful audit ID. Its own expiry applies;
the age of the audit/backup does not limit recovery authority.
"""
import copy
import os
import re
from pathlib import Path
import uuid

from . import audit
from .approval import Refused, verify
from .apply import (state_check, ensure_unlocked, consume, run_files, target_records,
                    tracked)
from .domains.common import UUID
from .gitio import GitError, GitReader, LocalWriter
from .plan import (_artifact_read, _sha, _tree, _live, _safe_files, validate_plan)
from .safe_io import UnsafeIO, open_directory
from .transaction import locked, relative, backup, mark_locked, mkdirs, check_filesystem
from .validation import parse_json, InvalidDocument


def rollback(audit_id, reader, live, state, *, issue=None, approval_sig=None, approval_payload=None, action,
             base, box, allow_delete=False, now=None, hook=None):
    state, live = Path(state).absolute(), Path(live).absolute()
    if not UUID.fullmatch(audit_id):
        raise Refused('audit_not_found')
    state_check(state, live, reader.repo)
    with locked(state):
        original = audit.find(state, audit_id)
        if original['result'] != 'applied' or original['action'] not in ('apply-workflows-to-box', 'apply-workflows-to-git'):
            raise Refused('audit_not_applied')
        plan = parse_json(_artifact_read(state / 'plans', original['plan_id'] + '.json', 4 * 1024 * 1024))
        validate_plan(plan)
        entry = audit.record(plan, issue, action='rollback', now=now)
        entry['rollback_of'] = audit_id
        code, unlock_ids = 4, []
        try:
            if action != 'rollback' or base != original['base_sha'] or reader.commit() != base or plan['plan_sha256'] != original['plan_sha256']:
                raise Refused('plan_mismatch')
            from .apply import _REPO
            LocalWriter(_REPO).tool_guard()
            LocalWriter(reader.repo).tool_guard()
            LocalWriter(reader.repo).clean(base)
            ensure_unlocked(state, plan)
            if (state / 'consumed' / ('rollback-' + audit_id)).exists():
                raise Refused('rollback_consumed')
            entry['approval'] = verify(reader, state, signature=approval_sig, payload=approval_payload,
                action='rollback', digest=audit_id, base=base, box=box, created_at=original['time'],
                expires_at=None, now=now, rollback=True)
            alias = relative(original['backup_path'])
            if not re.fullmatch(r'backups/' + re.escape(plan['plan_id']) + r'/[0-9]{8}T[0-9]{6}\.[0-9]{6}Z-' + re.escape(audit_id), alias):
                raise Refused('backup_mismatch')
            manifest = parse_json(_artifact_read(state / alias, 'backup-manifest.json', 4 * 1024 * 1024))
            if manifest.get('schema') != 'boxsync-backup/v1':
                raise Refused('backup_mismatch')
            rows = {(r['target_id'], r['path']): r for r in manifest['files']}
            if len(rows) != len(manifest['files']) or set(rows) != {(i['target_id'], f['path']) for i in plan['items'] for f in i['files']}:
                raise Refused('backup_mismatch')
            pairs = []
            box_direction = plan['direction'] == 'git-to-box'
            current_reader = reader if box_direction else GitReader(reader.repo, original['commit_sha'])
            reverse = copy.deepcopy(plan)
            # A new worktree/branch is used for Git rollback too.
            reverse['plan_id'] = str(uuid.uuid4())
            reverse['items'] = []
            for item in plan['items']:
                name = item['target_id'].split(':', 1)[1]
                relative(name)
                current = _live(live / name) if box_direction else tracked(current_reader, name)
                if (None if current is None else _tree(current)) != item['after_sha256']:
                    entry.update(result='conflict', reason='rollback_live_changed')
                    code = 5
                    break
                restored = dict(current or {})
                files = []
                for file in item['files']:
                    row = rows[item['target_id'], file['path']]
                    if row['sha256'] != file['before_sha256']:
                        raise Refused('backup_mismatch')
                    before = (current or {}).get(file['path'])
                    if row['blob'] is None:
                        body = None
                        restored.pop(file['path'], None)
                    else:
                        if not str(row['blob']).isdigit():
                            raise Refused('backup_mismatch')
                        body = _artifact_read(state / alias, row['blob'], 512 * 1024)
                        if _sha(body) != row['sha256'] or len(body) != row['bytes']:
                            raise Refused('backup_mismatch')
                        restored[file['path']] = body
                    if body is None and not allow_delete:
                        raise Refused('delete_not_allowed')
                    files.append({'path': file['path'], 'op': 'create' if before is None else 'delete' if body is None else 'update',
                                  'before_sha256': _sha(before), 'after_sha256': _sha(body),
                                  'after_bytes': None if body is None else len(body)})
                expected = item['expected_live_sha256'] if box_direction else item['expected_git_sha256']
                restored = None if expected is None else restored
                if (None if restored is None else _tree(restored)) != expected:
                    raise Refused('backup_mismatch')
                _safe_files(restored)
                inverse = dict(item, after_sha256=expected, files=files,
                               expected_live_sha256=item['after_sha256'], expected_git_sha256=item['after_sha256'])
                reverse['items'].append(inverse)
                pairs.append((inverse, current, restored))
            else:
                if box_direction:
                    check_filesystem(live, state, paths=[i['target_id'].split(':', 1)[1] + '/' + f['path']
                                     for i, _, _ in pairs for f in i['files']])
                consume(state, plan, entry['approval'], rollback_id=audit_id)
                entry['backup_path'] = backup(state, plan, entry['audit_id'], pairs)
                ids = [i['target_id'] for i, _, _ in pairs]
                mark_locked(state, ids)
                root, work = live, None
                if not box_direction:
                    reverse['base']['git_commit'] = original['commit_sha']
                    work = LocalWriter(reader.repo).new_worktree(state, reverse)
                    mkdirs(work, 'grok-workflows/skills-user', [])
                    root = work / 'grok-workflows/skills-user'
                entry['targets'] = target_records(reverse, 'refused')
                code = run_files(pairs, root, state, entry, hook=hook)
                if code == 0:
                    if work:
                        # Bundle includes both the apply and rollback commits.
                        reverse['base']['git_commit'] = base
                        commit, bundle = LocalWriter(work).finish(state, reverse, issue, rollback_of=audit_id)
                        for item, before, after in pairs:
                            if tracked(GitReader(work, commit), item['target_id'].split(':', 1)[1]) != after:
                                raise GitError('commit_readback_failed')
                        entry.update(commit_sha=commit, bundle_path=bundle)
                    entry.update(result='rolled_back')
                    for target in entry['targets']:
                        target['result'] = 'rolled_back'
                if code in (0, 6):
                    unlock_ids = ids
        except Refused as exc:
            entry['reason'] = exc.reason
            code, unlock_ids = 4, []
        except (GitError, InvalidDocument, ValueError, TypeError, KeyError, OSError, UnsafeIO):
            code = 7 if entry.get('backup_path') else 4
            entry.update(reason='rollback_failed', result='rollback_failed' if code == 7 else 'refused')
        if not entry['targets']:
            entry['targets'] = target_records(plan, entry['result'])
        audit.append(state, entry)
        for name in unlock_ids:
            with open_directory(state / 'locked') as fd:
                os.unlink(name, dir_fd=fd)
                os.fsync(fd)
        return code, entry
