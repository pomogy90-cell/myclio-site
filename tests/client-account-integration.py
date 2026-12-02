from pathlib import Path
import subprocess
base = subprocess.check_output(["git","show","02636e941ec1de9bef398cc9198bb3732c56a9ce:index.html"]).decode()
site = Path("index.html").read_text()
changes = [
 ('<a href="#page-account" aria-label="Личный кабинет клиента">Личный кабинет</a>', ''),
 ('<div class="page" id="page-account"><div id="klio-client-account"><noscript>Для личного кабинета включите JavaScript.</noscript></div></div> ', ''),
 (",'page-account'];",'];'),
 ('<script src="/account/site-account.js?v=20261202"></script>\n','')
]
for new, old in changes:
    assert site.count(new)==1, new
    site=site.replace(new,old,1)
assert site==base,"Unrelated website change"
print("PASS existing site preserved; only account tab, mount, route and script added")
