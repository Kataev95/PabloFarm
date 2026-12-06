import hashlib
import hmac
import json
import re
import time
from urllib.parse import parse_qsl


def verify_init_data(raw: str, token: str, owner_id: int, now: int | None = None) -> dict:
    if not raw or len(raw) > 16000 or not raw.isascii():
        raise ValueError('invalid data')
    pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True, max_num_fields=40, errors='strict')
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError('duplicate keys')
    supplied = fields.pop('hash', '')
    if not re.fullmatch(r'[0-9a-f]{64}', supplied):
        raise ValueError('invalid hash')
    if any(not re.fullmatch(r'[A-Za-z0-9_]+', k) or '\n' in v or '\r' in v for k, v in fields.items()):
        raise ValueError('invalid fields')
    check = '\n'.join(f'{k}={v}' for k, v in sorted(fields.items()))
    secret = hmac.new(b'WebAppData', token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, supplied):
        raise ValueError('invalid signature')
    now = int(time.time()) if now is None else now
    date = int(fields.get('auth_date', '0'))
    if date > now + 30 or now - date > 3600:
        raise ValueError('expired data')
    user = json.loads(fields.get('user', '{}'))
    if not isinstance(user, dict) or type(user.get('id')) is not int:
        raise ValueError('invalid user')
    if user['id'] != owner_id:
        raise PermissionError('owner only')
    return user
