"""Private, fsynced, schema-checked metadata audit under the shared flock."""
import getpass
import os
import socket
import uuid
from datetime import datetime, timezone

from .plan import canonical, _artifact_info
from .safe_io import UnsafeIO, open_directory, read_at
from .secrets_scan import contains_secret
from .validation import load_schema, parse_json, validate

# The approved plan document stays immutable. Audit-only optional metadata is
# validated here for both append and readback, including legacy audit records.
SCHEMA = load_schema('writeback-plan')
SCHEMA['$defs']['audit']['properties'].update({
    'ack_gate': {'$ref': '#/$defs/sha256OrNull'},
    'first_ingest': {'type': 'boolean'},
    'signals': {'type': 'array', 'maxItems': 50,
                'items': {'type': 'string', 'maxLength': 64}},
})
SCHEMA['$defs']['audit']['properties']['approval']['oneOf'][1]['properties'].update({
    'ack_gate': {'$ref': '#/$defs/sha256'},
})


def record(plan, issue, *, action=None, now=None):
    def safe(value, fallback):
        return fallback if contains_secret(value) else value
    return {'schema': 'box-config-audit/v1', 'audit_id': str(uuid.uuid4()),
            'time': (now or datetime.now(timezone.utc)).isoformat(), 'approve': issue,
            'approval': None, 'action': action or plan['action'],
            'plan_id': plan['plan_id'], 'plan_sha256': plan['plan_sha256'],
            'base_sha': plan['base']['git_commit'],
            'actor': {'user': safe(getpass.getuser()[:64], 'unknown'),
                      'host': safe(socket.gethostname()[:128], 'unknown')},
            'targets': [], 'result': 'refused', 'reason': None}


def append(state, value):
    validate(value, SCHEMA['$defs']['audit'], SCHEMA)
    data = canonical(value) + b'\n'
    def strings(value):
        if isinstance(value, dict):
            for child in value.values():
                yield from strings(child)
        elif isinstance(value, list):
            for child in value:
                yield from strings(child)
        elif isinstance(value, str):
            yield from value.split('/')
    # Alias separators adjacent to a SHA look like base64 to broad scanners.
    # Scan each fixed-schema string/path component rather than serialized JSON.
    if any(contains_secret(value) for value in strings(value)):
        raise UnsafeIO('audit_secret')
    with open_directory(state) as parent:
        fd = os.open('audit.jsonl', os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK,
                     0o600, dir_fd=parent)
        try:
            _artifact_info(os.fstat(fd))
            if os.write(fd, data) != len(data):
                raise OSError('audit_short_write')
            os.fsync(fd)
            os.fsync(parent)
        finally:
            os.close(fd)


def find(state, audit_id):
    with open_directory(state) as parent:
        data = read_at(parent, 'audit.jsonl', max_bytes=16 * 1024 * 1024)
    if data.state != 'observed':
        raise UnsafeIO('audit_unavailable')
    matches = []
    for line in data.data.splitlines():
        value = parse_json(line)
        validate(value, SCHEMA['$defs']['audit'], SCHEMA)
        if value['audit_id'] == audit_id:
            matches.append(value)
    if len(matches) != 1:
        raise UnsafeIO('audit_not_found')
    return matches[0]
