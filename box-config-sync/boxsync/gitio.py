"""Bounded reads from a pinned Git commit; no checkout, index or worktree writes.

fetch is explicit and never part of workflow reads. Callers can remain offline.
Missing paths are established by a successful tree listing, never by interpreting
stderr from a failed show/cat-file as proof of absence.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile

from .domains.workflows import frontmatter
from .policy import MAX_FILE_BYTES, MAX_TREE_ENTRIES, Policy, is_ignored_metadata
from .instructions import instructions_sha256

ALLOWED_COMMANDS = frozenset(("fetch", "show", "cat-file", "rev-parse", "ls-tree"))
MAX_OUTPUT = 4 * 1024 * 1024
_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./-]{0,255}\Z")


class GitError(Exception):
    def __init__(self, state):
        self.state = state
        super().__init__(state)


def _ref(value):
    if (not isinstance(value, str) or not _REF.fullmatch(value)
            or ".." in value or "//" in value or value.endswith("/")):
        raise ValueError("invalid Git ref")
    return value


class GitReader:
    # Read-only verbs; subclasses may widen (never to write commands).
    ALLOWED_COMMANDS = ALLOWED_COMMANDS

    def __init__(self, repo, ref="origin/main", *, timeout=15):
        self.repo = Path(repo).absolute()
        self.ref = _ref(ref)
        self.timeout = timeout
        self._commit = None

    def _run(self, command, *args, limit=MAX_OUTPUT):
        if command not in self.ALLOWED_COMMANDS:
            raise ValueError("Git command is not read-only")
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1")
        # Disk-backed output keeps malformed/large repositories out of memory.
        with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
            try:
                result = subprocess.run(
                    ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
                     "-c", "protocol.ext.allow=never", "-C", str(self.repo), command, *args],
                    env=env, stdin=subprocess.DEVNULL, stdout=output, stderr=errors,
                    timeout=self.timeout, check=False)
            except subprocess.TimeoutExpired:
                raise GitError("timeout") from None
            except OSError:
                raise GitError("denied") from None
            if result.returncode:
                raise GitError("error")
            if output.tell() > limit:
                raise GitError("too_large")
            output.seek(0)
            return output.read(limit + 1)

    def fetch(self, remote="origin", ref="main"):
        """Explicit opt-in; may update remote refs, never the working tree."""
        self._run("fetch", "--no-tags", "--no-write-fetch-head", "--", _ref(remote), _ref(ref))
        self._commit = None

    def commit(self):
        if self._commit is not None:
            return self._commit
        value = self._run("rev-parse", "--verify", self.ref + "^{commit}", limit=128).strip().decode("ascii")
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value):
            raise GitError("error")
        self._commit = value
        return value

    def _file(self, commit, path):
        """None only after a successful exact tree lookup proves absence."""
        if (not isinstance(path, str) or path.startswith("/")
                or any(part in ("", ".", "..") for part in path.split("/"))
                or Policy().denied_path(path)):
            raise GitError("denied")
        data = self._run("ls-tree", "-z", "-l", commit, "--", ":(literal)" + path)
        if not data:
            return None
        records = data.rstrip(b"\0").split(b"\0")
        if len(records) != 1:
            raise GitError("error")
        meta, name = records[0].split(b"\t", 1)
        mode, kind, oid, size = meta.split()
        if name.decode("utf-8") != path or kind != b"blob" or mode not in (b"100644", b"100755"):
            raise GitError("unsupported_entry")
        return self._blob(oid.decode("ascii"))

    def file(self, path):
        """Blob bytes at path on the pinned commit; None only when the exact
        tree lookup proves absence."""
        return self._file(self.commit(), path)

    def instructions(self):
        """Hash tracked sources/index.json bodies at the same pinned commit."""
        result = {"state": "ok", "agents": [], "bots": []}
        try:
            commit = self.commit()
            data = self._file(commit, "instructions-governance/sources/index.json")
            if data is None:
                return {**result, "state": "absent"}
            index = json.loads(data)
            if not isinstance(index, dict):
                raise GitError("error")
            for kind in ("agents", "bots"):
                items = index.get(kind, [])
                if not isinstance(items, list) or len(items) > MAX_TREE_ENTRIES:
                    raise GitError("error")
                seen = set()
                for item in items:
                    if (not isinstance(item, dict) or not isinstance(item.get("id"), str)
                            or not item["id"] or kind == "agents" and
                            (not isinstance(item.get("workspace_id"), str) or not item["workspace_id"])):
                        raise GitError("error")
                    identity = (item.get("workspace_id") if kind == "agents" else None, item["id"])
                    if identity in seen:
                        raise GitError("error")
                    seen.add(identity)
                    row = {key: item.get(key) for key in ("id", "workspace_id", "path", "withheld")}
                    if row["path"] is not None and not isinstance(row["path"], str):
                        raise GitError("error")
                    row["sha256"] = None
                    if not row["withheld"] and row["path"]:
                        try:
                            path = item.get("path")
                            if not isinstance(path, str) or not path:
                                raise GitError("error")
                            body = self._file(commit, "instructions-governance/sources/" + path)
                            if body is None:
                                raise GitError("absent")
                            row["sha256"] = instructions_sha256(body.decode("utf-8"))
                        except (GitError, UnicodeError):
                            result["state"] = "partial"
                    result[kind].append(row)
            return result
        except (GitError, ValueError, UnicodeError, TypeError) as exc:
            # Preserve successfully identified rows but never treat failure as absence.
            return {**result, "state": exc.state if isinstance(exc, GitError) else "error"}

    def _blob(self, oid):
        size = int(self._run("cat-file", "-s", oid, limit=32).strip())
        if size > MAX_FILE_BYTES:
            raise GitError("too_large")
        return self._run("cat-file", "blob", oid, limit=MAX_FILE_BYTES)

    def workflows(self):
        """Read actual tracked bytes; do not trust hashes from a manifest."""
        try:
            commit = self.commit()
            data = self._run("ls-tree", "-r", "-z", "-l", commit, "--", "grok-workflows/skills-user")
            grouped = {}
            policy = Policy()
            for record in data.split(b"\0"):
                if not record:
                    continue
                meta, raw_path = record.split(b"\t", 1)
                mode, kind, oid, size = meta.split()
                path = raw_path.decode("utf-8")
                parts = PurePosixPath(path).parts
                if any(is_ignored_metadata(part) for part in parts[2:]):
                    continue
                if len(parts) < 4 or parts[:2] != ("grok-workflows", "skills-user"):
                    raise GitError("unsupported_entry")
                directory = parts[2]
                relative = "/".join(parts[3:])
                if policy.denied_path("/".join(parts[:3])):
                    raise GitError("denied")
                grouped.setdefault(directory, [])
                if policy.denied_path(path):
                    continue
                grouped[directory].append((relative, mode, kind, oid, size))
            rows = []
            for directory, entries in sorted(grouped.items()):
                row = {"id": "grok-workflow:" + directory, "dir_name": directory,
                       "name": None, "body_hash_state": "uncollected", "body_sha256": None,
                       "tree_state": "observed", "tree_sha256": None, "files": []}
                try:
                    if len(entries) > MAX_TREE_ENTRIES:
                        raise GitError("too_large")
                    for path, mode, kind, oid, size in entries:
                        if kind != b"blob" or mode not in (b"100644", b"100755"):
                            raise GitError("unsupported_entry")
                        if int(size) > MAX_FILE_BYTES:
                            raise GitError("too_large")
                        body = self._blob(oid.decode("ascii"))
                        digest = hashlib.sha256(body).hexdigest()
                        row["files"].append({"path": path, "sha256": digest, "bytes": len(body), "state": "observed"})
                        if path == "SKILL.md":
                            row["name"], row["flags"] = frontmatter(body)
                            row.update(body_sha256=digest, body_hash_state="observed")
                    payload = "".join(f'{f["path"]}\0{f["sha256"]}\0{f["bytes"]}\n'
                                      for f in sorted(row["files"], key=lambda f: f["path"].encode("utf-8")))
                    row["tree_sha256"] = hashlib.sha256(payload.encode()).hexdigest()
                except GitError as exc:
                    row.update(tree_state=exc.state, tree_sha256=None)
                rows.append(row)
            return {"state": "ok", "items": rows, "commit": commit}
        except (GitError, ValueError, UnicodeError) as exc:
            return {"state": exc.state if isinstance(exc, GitError) else "error", "items": []}


class LocalWriter:
    """Separate allowlist for local delivery. No push, gh, reset or hook bypass."""
    ALLOWED = frozenset(('status', 'rev-parse', 'merge-base', 'worktree', 'add', 'diff', 'commit', 'bundle'))

    def __init__(self, repo):
        self.repo = Path(repo)

    def run(self, command, *args):
        if command not in self.ALLOWED:
            raise GitError('write_command_denied')
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env.update(GIT_TERMINAL_PROMPT='0', GIT_NO_REPLACE_OBJECTS='1')
        try:
            result = subprocess.run(['git', '-C', str(self.repo), command, *map(str, args)],
                                    env=env, stdin=subprocess.DEVNULL, capture_output=True,
                                    timeout=60, check=False)
        except (OSError, subprocess.SubprocessError):
            raise GitError('local_git_failed') from None
        if result.returncode or len(result.stdout) > MAX_OUTPUT:
            raise GitError('local_git_failed')
        return result.stdout

    def clean(self, base):
        if self.run('rev-parse', 'HEAD').decode().strip() != base or self.run('status', '--porcelain', '--untracked-files=all'):
            raise GitError('worktree_not_clean')

    def tool_guard(self):
        if self.run('status', '--porcelain', '--untracked-files=all'):
            raise GitError('tool_dirty')
        head = self.run('rev-parse', 'HEAD').strip()
        ancestor = self.run('merge-base', 'HEAD', 'origin/main').strip()
        if head != ancestor:
            raise GitError('tool_not_on_main')

    def new_worktree(self, state, plan):
        from .plan import _private_dir
        _private_dir(state / 'worktrees')
        work = state / 'worktrees' / plan['plan_id']
        if work.exists() or work.is_symlink():
            raise GitError('worktree_exists')
        self.run('worktree', 'add', '-b', 'box-sync/' + plan['plan_id'], work, plan['base']['git_commit'])
        LocalWriter(work).clean(plan['base']['git_commit'])
        return work

    def finish(self, state, plan, issue, *, rollback_of=None):
        from .plan import _private_dir, _sha, _tree, _live, canonical
        from .transaction import mkdirs, write_file
        from .domains.common import directory_names
        from datetime import datetime, timezone
        # Build a manifest compatible with the existing Board export reader.
        root = self.repo / 'grok-workflows/skills-user'
        names, status = directory_names(root, Policy())
        if status not in ('ok', 'absent'):
            raise GitError('manifest_unavailable')
        skills, files, seen = [], [], set()
        for name in names:
            bodies = _live(root / name)
            if 'SKILL.md' not in bodies:
                raise GitError('manifest_missing_skill')
            title, flags = frontmatter(bodies['SKILL.md'])
            if not title or title in seen:
                raise GitError('manifest_duplicate_name')
            seen.add(title)
            for path, body in sorted(bodies.items()):
                files.append({'path': 'skills-user/' + name + '/' + path, 'skill': name,
                              'sha256': _sha(body), 'bytes': len(body)})
            skills.append({'slug': name, 'name': title, 'sha256': _sha(bodies['SKILL.md']),
                           'bytes': len(bodies['SKILL.md']), 'file_count': len(bodies),
                           'total_bytes': sum(map(len, bodies.values())), 'tree_sha256': _tree(bodies)})
        if len(skills) > 200 or len(files) > 2000:
            raise GitError('manifest_too_large')
        manifest = canonical({'schema': 'grok-workflows-manifest/v1', 'hash_algorithm': 'sha256',
                              'exported_at': datetime.now(timezone.utc).isoformat(),
                              'bot_name': 'Grok Bot shared workflows', 'bot_id': None,
                              'file_count': len(files), 'files': files, 'skills_user': {
                                  'count': len(skills), 'file_count': len(files), 'skills': skills}})
        from .safe_io import read_file
        previous = read_file(self.repo, 'grok-workflows/manifest.json')
        if previous.state not in ('observed', 'absent'):
            raise GitError('manifest_unavailable')
        mkdirs(self.repo, 'grok-workflows', [])
        write_file(self.repo, 'grok-workflows/manifest.json',
                   previous.data if previous.state == 'observed' else None, manifest,
                   state, plan['plan_id'], [])
        self.run('add', '--', 'grok-workflows')
        paths = self.run('diff', '--cached', '--name-only', '-z').split(b'\0')
        allowed = {('grok-workflows/skills-user/' + i['target_id'].split(':', 1)[1] + '/' + f['path']).encode()
                   for i in plan['items'] for f in i['files']}
        allowed.add(b'grok-workflows/manifest.json')
        if any(p and p not in allowed for p in paths):
            raise GitError('unexpected_staged_path')
        verb = 'Restore workflow files' if rollback_of else 'Synchronize approved workflow files'
        self.run('commit', '-m', f'{verb} for {issue} using plan {plan["plan_sha256"]}.')
        commit = self.run('rev-parse', 'HEAD').decode().strip()
        self.clean(commit)
        committed_paths = self.run('diff', '--name-only', '-z', plan['base']['git_commit'], commit).split(b'\0')
        if any(p and p not in allowed for p in committed_paths):
            raise GitError('unexpected_committed_path')
        if GitReader(self.repo, commit).file('grok-workflows/manifest.json') != manifest:
            raise GitError('manifest_readback_failed')
        _private_dir(state / 'bundles')
        alias = 'bundles/' + commit + '.bundle'
        bundle = state / alias
        if bundle.exists():
            raise GitError('bundle_exists')
        self.run('bundle', 'create', bundle, plan['base']['git_commit'] + '..HEAD')
        bundle.chmod(0o600)
        self.run('bundle', 'verify', bundle)
        return commit, alias
