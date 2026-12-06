"""Run only from your own trusted terminal. Never send codes or passwords to a bot."""
import asyncio
import getpass
import json
import os
import re
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import load_dotenv
from telethon.errors import SessionPasswordNeededError

from accounts import Accounts

ROOT = Path(__file__).resolve().parent


async def enroll():
    load_dotenv(ROOT / '.env')
    service = Accounts(os.environ.get('DATA_DIR', str(ROOT / 'data')))
    service.require()
    if len(service.ids()) >= 10:
        raise RuntimeError('Maximum 10 enrolled accounts')
    phone = input('Your own phone number (+country code): ').strip()
    if not re.fullmatch(r'\+[1-9][0-9]{6,14}', phone):
        raise ValueError('Invalid phone number')
    client = service.client()
    saved = False
    try:
        await client.connect()
        sent = await client.send_code_request(phone)
        try:
            await client.sign_in(phone=phone, code=getpass.getpass('Telegram login code: '),
                                 phone_code_hash=sent.phone_code_hash)
        except SessionPasswordNeededError:
            await client.sign_in(password=getpass.getpass('Telegram 2FA password: '))
        me = await client.get_me()
        if me is None or me.bot:
            raise RuntimeError('Existing personal account required')
        uid = str(me.id)
        record = {'id':uid,'name':' '.join(x for x in (me.first_name,me.last_name) if x),
                  'username':me.username or '', 'session':client.session.save()}
        service.directory.mkdir(mode=0o700,parents=True,exist_ok=True)
        if os.name == 'posix':
            os.chmod(service.directory,0o700)
        path = service.path(uid)
        encrypted = service.cipher.encrypt(json.dumps(record,ensure_ascii=False).encode())
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(fd,'wb') as out:
                out.write(encrypted)
                out.flush()
                os.fsync(out.fileno())
            saved = True
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        print('Account enrolled. Open the private Mini App.')
    finally:
        if not saved:
            try:
                if await client.is_user_authorized():
                    await client.log_out()
            except Exception:
                pass
        await client.disconnect()


if __name__ == '__main__':
    import sys
    if not sys.stdin.isatty():
        raise SystemExit('Interactive trusted terminal required')
    if sys.argv[1:] == ['--generate-key']:
        print(Fernet.generate_key().decode())
    elif not sys.argv[1:]:
        try:
            asyncio.run(enroll())
        except Exception as exc:
            raise SystemExit('Enrollment failed ('+type(exc).__name__+'). Check settings and Telegram.') from None
    else:
        raise SystemExit('Usage: python enroll_account.py [--generate-key]')
