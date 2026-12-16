"""Approved workflow writeback. All target writes follow approval and CAS checks."""
import json
import os
from pathlib import Path
import re
import uuid

from . import audit
from .approval import Refused, check_plan, verify
from .domains.common import SLUG
from .gitio import GitError, GitReader, LocalWriter
from .plan import (_REPO, _sha, _tree, _live, _safe_files, _private_dir, _write,
                   _artifact_read, _verify_gate_artifacts, first_ingest)
from .roots import BOX_ROOTS, BOX_STATE_DIR, BOX_HOST, fixture_roots
from .safe_io import UnsafeIO, read_file, open_directory
from .transaction import (Concurrent, locked, relative, mkdirs, write_file, recover,
                          prune, backup, mark_locked, private_write, private_directory, preserve, check_filesystem)
from .validation import InvalidDocument, parse_json, timestamp


def tracked(reader, name):
    result = reader.workflows()
    if result['state'] not in ('ok', 'absent'):
        raise Refused('git_unavailable')
    row = next((r for r in result['items'] if r['dir_name'] == name), None)
    if row is None:
        return None
    if row['tree_state'] != 'observed':
        raise Refused('git_unavailable')
    bodies = {}
    for file in row['files']:
        body = reader.file('grok-workflows/skills-user/' + name + '/' + file['path'])
        if body is None or _sha(body) != file['sha256']:
            raise Refused('git_unavailable')
        bodies[file['path']] = body
    return bodies


def pairs_for(plan, reader, live):
    pairs, ids = [], set()
    box = plan['direction'] == 'git-to-box'
    for item in plan['items']:
        target = item['target_id']
        if not target.startswith('grok-workflow:'):
            raise Refused('target_not_workflow')
        name = target.split(':', 1)[1]
        if not SLUG.fullmatch(name) or target in ids:
            raise Refused('target_not_workflow')
        relative(name)
        ids.add(target)
        current, git = _live(live / name), tracked(reader, name)
        before, after = (current, git) if box else (git, current)
        _safe_files(before)
        _safe_files(after)
        expected = item['expected_live_sha256'] if box else item['expected_git_sha256']
        if (None if before is None else _tree(before)) != expected:
            raise Concurrent()
        if (None if after is None else _tree(after)) != item['after_sha256']:
            raise Concurrent()
        op = 'create' if before is None else 'delete' if after is None else 'update'
        if item['op'] != op:
            raise Refused('plan_mismatch')
        files = []
        for path in sorted(set(before or {}) | set(after or {})):
            relative(path)
            old, new = (before or {}).get(path), (after or {}).get(path)
            if old == new:
                continue
            files.append({'path': path, 'op': 'create' if old is None else 'delete' if new is None else 'update',
                          'before_sha256': _sha(old), 'after_sha256': _sha(new),
                          'after_bytes': None if new is None else len(new)})
        if files != item['files']:
            raise Refused('plan_mismatch')
        pairs.append((item, before, after))
    return pairs


def gate_check(plan, state, pairs, approval=None):
    before, after = {}, {}
    for item, old, new in pairs:
        name = item['target_id'].split(':', 1)[1]
        before.update({name + '/' + p: b for p, b in (old or {}).items()})
        after.update({name + '/' + p: b for p, b in (new or {}).items()})
    work = state / 'plans' / plan['plan_id']
    record = _verify_gate_artifacts(work, before, after)
    if not isinstance(record, dict):
        raise Refused('gate_mismatch')
    timestamp(record.get('time'))
    data = _artifact_read(work, 'last-gate.json', 1024 * 1024)
    # Bind the validated record and the exact bytes returned to one observation.
    if parse_json(data) != record:
        raise Refused('gate_mismatch')
    acknowledged = first_ingest(plan)
    if acknowledged and (approval or {}).get('ack_gate') != _sha(data):
        raise Refused('gate_mismatch')
    if (record.get('schema') != 'skill-governance-last-gate/v1'
            or record.get('state') not in ('recorded', 'fallback')
            or plan['gate'].get('gate_record') != 'plans/' + plan['plan_id'] + '/last-gate.json'
            or record.get('source') != 'skill_guard' or record.get('result') != ('block' if acknowledged else 'pass')
            or record.get('signals', []) != plan['gate'].get('signals', [])):
        raise Refused('gate_mismatch')
    return data


def state_check(state, live, repo):
    for source in (Path(live).resolve(), Path(repo).resolve()):
        target = state.resolve()
        if target == source or source in target.parents or target in source.parents:
            raise Refused('overlapping_state_directory')
    with open_directory(live):
        pass
    with open_directory(state):
        pass


def consume(state, plan, approval, *, rollback_id=None):
    private_directory(state / 'consumed')
    # Reserve before any mutation. A failed attempt needs a fresh plan/signature;
    # crashes cannot leave a replayable approval after partial target writes.
    names = [('rollback-' + rollback_id) if rollback_id else plan['plan_sha256']]
    if approval:
        names.append('approval-' + approval['signature_sha256'])
    for name in names:
        private_write(state / 'consumed' / name, b'reserved\n')


def ensure_unlocked(state, plan):
    for item in plan['items']:
        name = relative(item['target_id'])
        # lexists, including dangling symlinks, always blocks.
        if os.path.lexists(state / 'locked' / name):
            raise Refused('target_locked')


def save_gate(state, data):
    with open_directory(state) as parent:
        temp = '.last-gate-' + str(uuid.uuid4())
        _write(state / temp, data)
        os.replace(temp, 'last-gate.json', src_dir_fd=parent, dst_dir_fd=parent)
        os.fsync(parent)


def target_records(plan, result, pairs=None):
    return [{'id': item['target_id'],
             'before_sha256': item['expected_live_sha256'] if plan['direction'] == 'git-to-box' else item['expected_git_sha256'],
             'after_sha256': item['after_sha256'], 'result': result} for item in plan['items']]


def run_files(pairs, root, state, entry, *, hook=None):
    changed, created = [], []
    try:
        operations = []
        for item, before, after in pairs:
            name = item['target_id'].split(':', 1)[1]
            for file in item['files']:
                path = name + '/' + file['path']
                operations.append((file['op'] == 'delete', file['path'] == 'SKILL.md', path,
                                   (before or {}).get(file['path']), (after or {}).get(file['path'])))
        for deleting, main, path, old, new in sorted(operations):
            if new is not None:
                mkdirs(root, str(Path(path).parent), created)
            write_file(root, path, old, new, state, entry['audit_id'], changed, hook=hook)
        # Remove only now-empty directories from deleted files/skills.
        for item, before, after in pairs:
            name = item['target_id'].split(':', 1)[1]
            if after is None:
                dirs = {root / name}
                for file in before:
                    path = (root / name / file).parent
                    dirs.update(p for p in (path, *path.parents) if p == root / name or root / name in p.parents)
                for directory in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
                    with open_directory(directory.parent) as fd:
                        try:
                            os.rmdir(directory.name, dir_fd=fd)
                        except FileNotFoundError:
                            pass
                        except OSError:
                            raise Concurrent() from None
            readback = _live(root / name)
            if (None if readback is None else _tree(readback)) != item['after_sha256']:
                raise Concurrent()
        for target in entry['targets']:
            target.update(result='applied', readback_sha256=target['after_sha256'])
        return 0
    except (Concurrent, UnsafeIO, OSError) as exc:
        concurrent = isinstance(exc, (Concurrent, UnsafeIO))
        # Recovery may need directories removed during a completed deletion.
        for directory, path, old, new in changed:
            if old is not None:
                mkdirs(directory, str(Path(path).parent), created)
        failed, conflicts = recover(changed, state, entry['audit_id'], hook=hook)
        prune(created)
        for item, before, after in pairs:
            name = item['target_id'].split(':', 1)[1]
            try:
                current = _live(root / name)
                if current != before:
                    for path, body in (current or {}).items():
                        if (before or {}).get(path) != body and (after or {}).get(path) != body:
                            preserve(state, entry['audit_id'], body)
                            conflicts.append(name + '/' + path)
                    # Deletion/unknown differences must also prevent exit 6.
                    if any(path not in (current or {}) and path in (after or {}) for path in (before or {})):
                        conflicts.append(name)
            except (OSError, UnsafeIO):
                failed = True
        if concurrent or conflicts or failed:
            mark_locked(state, [i['target_id'] for i, _, _ in pairs])
        result = 'concurrent_conflict' if concurrent or conflicts else 'rollback_failed' if failed else 'rolled_back'
        entry.update(result=result, reason='concurrent_write' if concurrent or conflicts else 'io_failure')
        for target in entry['targets']:
            target.update(result=result, conflict_files=sorted(set(conflicts)))
        return 8 if concurrent or conflicts else 7 if failed else 6


def apply_writeback(plan, reader, live, state, *, issue=None, approval_sig=None, approval_payload=None, ack_gate=None, action,
                    digest, base, box=BOX_HOST, allow_delete=False, now=None, hook=None):
    state, live = Path(state).absolute(), Path(live).absolute()
    entry = audit.record(plan, issue, now=now)
    code, pairs, unlock_ids = 4, [], []
    state_check(state, live, reader.repo)
    if plan['direction'] == 'git-to-box':
        check_filesystem(live, state)
    with locked(state):
        try:
            check_plan(plan, state, action=action, digest=digest, base=base,
                       allow_delete=allow_delete, now=now)
            if ack_gate is not None and not first_ingest(plan):
                raise Refused('gate_ack_not_applicable')
            if reader.commit() != base:
                raise Refused('plan_mismatch')
            LocalWriter(_REPO).tool_guard()
            LocalWriter(reader.repo).tool_guard()
            LocalWriter(reader.repo).clean(base)
            ensure_unlocked(state, plan)
            if plan['direction'] == 'git-to-box':
                entry['approval'] = verify(reader, state, signature=approval_sig, payload=approval_payload,
                    action=action, digest=digest, base=base, box=box, created_at=plan['created_at'],
                    expires_at=plan['expires_at'], now=now)
            elif first_ingest(plan):
                if ack_gate is None:
                    raise Refused('gate_ack_required')
                from .plan import gate_ack as expected_ack
                if ack_gate != expected_ack(plan, state):
                    raise Refused('gate_ack_mismatch')
            try:
                pairs = pairs_for(plan, reader, live)
            except (Concurrent, UnsafeIO):
                entry.update(result='conflict', reason='optimistic_lock')
                code = 5
            else:
                gate = gate_check(plan, state, pairs, {'ack_gate': ack_gate})
                entry.update(first_ingest=first_ingest(plan),
                             ack_gate=ack_gate,
                             signals=plan['gate'].get('signals', []))
                if plan['direction'] == 'git-to-box':
                    check_filesystem(live, state, paths=[i['target_id'].split(':', 1)[1] + '/' + f['path']
                                     for i, _, _ in pairs for f in i['files']])
                entry['targets'] = target_records(plan, 'refused')
                save_gate(state, gate)
                consume(state, plan, entry['approval'])
                entry['backup_path'] = backup(state, plan, entry['audit_id'], pairs)
                # A crash or unfinished Git delivery must leave a durable lock.
                ids = [i['target_id'] for i, _, _ in pairs]
                mark_locked(state, ids)
                root = live
                work = None
                if plan['direction'] == 'box-to-git':
                    work = LocalWriter(reader.repo).new_worktree(state, plan)
                    mkdirs(work, 'grok-workflows/skills-user', [])
                    root = work / 'grok-workflows/skills-user'
                code = run_files(pairs, root, state, entry, hook=hook)
                if code == 0:
                    if work is not None:
                        commit, bundle = LocalWriter(work).finish(state, plan, issue)
                        check = GitReader(work, commit)
                        for item, before, after in pairs:
                            actual = tracked(check, item['target_id'].split(':', 1)[1])
                            if actual != after:
                                raise GitError('commit_readback_failed')
                        entry.update(commit_sha=commit, bundle_path=bundle)
                    entry.update(result='applied', reason=None)
                    for target in entry['targets']:
                        target['fingerprint_state'] = fingerprint(live, pairs) if work is None else 'not_applicable'
                if code in (0, 6):
                    unlock_ids = ids
        except Refused as exc:
            entry.update(reason=exc.reason)
            code = 4
        except (GitError, InvalidDocument, ValueError, TypeError, OSError, UnsafeIO) as exc:
            # If backups/reservation exist but delivery did not finish, locks stay.
            entry.update(reason=exc.state if isinstance(exc, GitError) else 'writeback_failed')
            code = 7 if entry.get('backup_path') else 4
            if code == 7:
                entry['result'] = 'rollback_failed'
        if not entry['targets']:
            entry['targets'] = target_records(plan, entry['result'])
        audit.append(state, entry)
        for name in unlock_ids:
            with open_directory(state / 'locked') as fd:
                os.unlink(name, dir_fd=fd)
                os.fsync(fd)
    return code, entry


def fingerprint(live, pairs):
    result = read_file(live, '.library-fingerprint', max_bytes=1024 * 1024)
    if result.state == 'absent':
        return 'absent'
    if result.state != 'observed':
        return 'unknown'
    from .roots import LIBRARY_FINGERPRINT_HASH_SCOPE
    if LIBRARY_FINGERPRINT_HASH_SCOPE not in ('SKILL.md', 'tree'):
        return 'format_unconfirmed'
    try:
        value = parse_json(result.data)
        names = [(i['target_id'].split(':', 1)[1], old, new) for i, old, new in pairs]
        def matches(which):
            return all(value.get(name) == (None if bodies is None else
                       _tree(bodies) if LIBRARY_FINGERPRINT_HASH_SCOPE == 'tree' else _sha(bodies.get('SKILL.md')))
                       for name, old, new in names for bodies in [new if which else old])
        return 'matches_new' if matches(True) else 'matches_old' if matches(False) else 'unknown'
    except (ValueError, AttributeError):
        return 'format_unconfirmed'


def add_parser(subcommands):
    for verb in ('apply-writeback', 'rollback'):
        parser = subcommands.add_parser(verb)
        if verb == 'apply-writeback':
            parser.add_argument('--plan', type=Path, required=True)
            parser.add_argument('--plan-sha256', required=True)
        else:
            parser.add_argument('--audit-id', required=True)
        parser.add_argument('--approve')
        parser.add_argument('--approval-sig', type=Path, help='Detached SSH signature, namespace boxsync-approve')
        parser.add_argument('--approval-payload', help='Exact signed BOXSYNC-APPROVE line, without a trailing newline')
        parser.add_argument('--ack-gate')
        parser.add_argument('--action', required=True)
        parser.add_argument('--base-sha', required=True)
        parser.add_argument('--allow-delete', action='store_true')
        parser.add_argument('--box-id', default=BOX_HOST)
        parser.add_argument('--repo', type=Path, default=_REPO)
        parser.add_argument('--state-dir', type=Path, default=BOX_STATE_DIR)
        parser.add_argument('--fixture-home', type=Path)


def command(args, parser):
    try:
        if args.approve is not None and not re.fullmatch(r'ACM-[1-9][0-9]*', args.approve):
            raise Refused('invalid_issue')
        if not re.fullmatch(r'[0-9a-f]{40}', args.base_sha):
            raise Refused('invalid_base')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', args.box_id):
            raise Refused('invalid_box')
        reader = GitReader(args.repo, args.base_sha)
        roots = fixture_roots(args.fixture_home) if args.fixture_home else BOX_ROOTS
        if args.fixture_home is None:
            import socket
            if args.box_id != BOX_HOST or socket.gethostname() != BOX_HOST:
                raise Refused('box_identity_mismatch')
        if args.command == 'rollback':
            from .rollback import rollback
            code, entry = rollback(args.audit_id, reader, roots['workflows'], args.state_dir,
                issue=args.approve, approval_sig=args.approval_sig, approval_payload=args.approval_payload, action=args.action,
                base=args.base_sha, box=args.box_id, allow_delete=args.allow_delete)
        else:
            raw = read_file(args.plan.parent, args.plan.name, max_bytes=4 * 1024 * 1024)
            if raw.state != 'observed':
                raise Refused('plan_unavailable')
            plan = parse_json(raw.data)
            code, entry = apply_writeback(plan, reader, roots['workflows'], args.state_dir,
                issue=args.approve, approval_sig=args.approval_sig, approval_payload=args.approval_payload, action=args.action,
                ack_gate=args.ack_gate, digest=args.plan_sha256, base=args.base_sha, box=args.box_id, allow_delete=args.allow_delete)
        entry['reason_code'] = entry.get('reason')
        print(json.dumps(entry, sort_keys=True))
        return code
    except (Refused, UnsafeIO, GitError, InvalidDocument, OSError, ValueError, TypeError, KeyError) as exc:
        reason = exc.reason if isinstance(exc, Refused) else str(exc) if isinstance(exc, (UnsafeIO, GitError)) else 'writeback_refused'
        if not re.fullmatch(r'[a-z][a-z0-9_]{0,100}', reason):
            reason = 'writeback_refused'
        print(json.dumps({'state': 'refused', 'reason_code': reason}))
        return 4
