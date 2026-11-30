"""Build the isolated staging distribution for HTTPS delivery."""
import os
from pathlib import Path
import subprocess

DOMAIN = 'test.ca904736.tw1.ru'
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


def main():
    output = Path(os.environ['RUNNER_TEMP']) / 'clio-staging-build'
    output.mkdir(exist_ok=False)
    count = 0
    for name, body in files():
        if name.endswith('.php'):
            subprocess.run(['php', '-l'], input=body, check=True, stdout=subprocess.DEVNULL)
        if name.endswith('.js'):
            subprocess.run(['node', '--check'], input=body, check=True)
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
        count += 1
    (output / 'source-revision.txt').write_text(os.environ['GITHUB_SHA'] + '\n')
    print('Validated', count, 'staging files')


if __name__ == '__main__':
    main()
