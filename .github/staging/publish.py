"""Release code to the isolated Timeweb test site using explicit FTPS."""
import ftplib
import io
import os
from pathlib import Path
import ssl
import subprocess
import urllib.error
import urllib.request

DOMAIN = 'test.ca904736.tw1.ru'
ROOT_MARKER = '.clio-staging-root'
DISABLED = {'dikidi-hook.php', 'dikidi-sync.php', 'gcal-oauth.php', 'gcal-sync.php'}
STATIC = {'.html', '.js', '.css', '.webmanifest', '.png', '.webp', '.jpg', '.ico', '.svg'}
ROOT_FILES = {'index.html', 'booking-catalog.js', 'apple-touch-icon.png', 'favicon-32.png', 'favicon.ico'}


def package(path):
    body = path.read_bytes()
    if path.suffix in {'.html', '.js', '.webmanifest', '.php'}:
        body = body.replace(b'https://www.myclio.ru', ('https://' + DOMAIN).encode())
        body = body.replace(b'https://myclio.ru', ('https://' + DOMAIN).encode())
    if path.name in DISABLED:
        return b'<?php http_response_code(403); exit;\n'
    if path.name == 'fcm-push.php':
        return b'<?php function fcm_ready(){return false;} function fcm_broadcast($event){}\n'
    if path.name == 'gcal-cron.php':
        return b'<?php function gcal_maybe_spawn(){}\n'
    if path.name == 'lead.php':
        old = b'@mail($to, $subj, $body, $headers);'
        if body.count(old) != 1:
            raise ValueError('Review staging mail suppression')
        body = body.replace(old, b'/* Mail disabled on staging. */')
    if path.as_posix() == 'admin/index.php':
        old = b"if (strpos($action, 'gcal_') === 0) {"
        if body.count(old) != 1:
            raise ValueError('Review staging calendar isolation')
        body = body.replace(old, old + b' http_response_code(403); exit;')
    return body


def files():
    for name in sorted(subprocess.check_output(['git', 'ls-files', '-z']).decode().split('\0')):
        path = Path(name)
        if not name or path.is_symlink():
            continue
        directory = path.parts[0]
        if (name in ROOT_FILES or
            (directory in {'app', 'manage', 'img'} and path.suffix in STATIC) or
            (len(path.parts) == 2 and directory in {'api', 'admin'} and path.suffix == '.php')):
            yield name, package(path)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def check_web_gate():
    opener = urllib.request.build_opener(NoRedirect)
    try:
        opener.open('https://' + DOMAIN + '/', timeout=20).close()
    except urllib.error.HTTPError as exc:
        if exc.code == 401 and exc.headers.get('WWW-Authenticate'):
            return
        raise
    raise RuntimeError('Expected an authenticated HTTPS staging site')


def main():
    release = list(files())
    for name, body in release:
        if name.endswith('.php'):
            subprocess.run(['php', '-l'], input=body, check=True, stdout=subprocess.DEVNULL)
        if name.endswith('.js'):
            subprocess.run(['node', '--check'], input=body, check=True)
    with ftplib.FTP_TLS(context=ssl.create_default_context(), timeout=30) as ftp:
        ftp.connect('vh480.timeweb.ru', 21)
        ftp.login('ca904736_staging', os.environ['STAGING_PASSWORD'])
        ftp.prot_p()
        marker = io.BytesIO()
        ftp.retrbinary('RETR ' + ROOT_MARKER, marker.write)
        if marker.getvalue().strip() != DOMAIN.encode():
            raise RuntimeError('Staging directory identity mismatch')
        check_web_gate()
        for name, body in release:
            # Hidden temporary file, same directory for atomic rename.
            dest = Path(name)
            temporary = str(dest.with_name('.staging-upload-' + dest.name))
            ftp.storbinary('STOR ' + temporary, io.BytesIO(body))
            ftp.rename(temporary, name)
        version = os.environ['GITHUB_SHA'].encode() + b'\n'
        ftp.storbinary('STOR .staging-revision.tmp', io.BytesIO(version))
        ftp.rename('.staging-revision.tmp', '.staging-revision')
        observed = io.BytesIO()
        ftp.retrbinary('RETR .staging-revision', observed.write)
        if observed.getvalue() != version:
            raise RuntimeError('Release revision mismatch')
        print('Published', len(release), 'files to', DOMAIN, version.decode().strip())


if __name__ == '__main__':
    main()
