"""Publication gate for this repository. GitHub Actions runs it before every deploy; nothing is deployed if it fails.

    python tools/check_site.py                # check only (exit 1 = STOP)
    python tools/check_site.py --write-index  # rebuild site/index.json from ledger.json and the ZIPs, then check
    python tools/check_site.py --history      # also check that ledger.json was append-only in every past commit (needs git)

Rules (any failure = STOP, nothing is published):
  1. site/ holds exactly: index.json, the static files named in publish.json, and the ZIPs of ledger entries that are
     "listed". No other file, no hidden file, no link.
  2. Every ZIP: package id is in allowed_package_ids, its SHA-256 equals the ledger, its package.json name and version
     equal the file name, only plain .json / .meta / .md entries, no absolute or ".." paths, under 1 MiB.
     The only modified WebUnit Clients that may be in a ZIP are the permitted ones (PERMITTED_CLIENTS: exact package,
     version line and first version, entry name and bytes; bundled with the YamachanWebUnit rights holder's permission
     as the owner declared: v5.4 on 2026-10-30, v5.5 on 2026-11-04, v5.6 under the same 2026-11-04 declaration, v5.7 confirmed by the owner on 2026-11-30, v5.6 again for 1.1.4 on 2026-11-30). Any other modified Client entry, name or bytes is
     a STOP.
  3. site/index.json equals what this tool builds from the ledger and the ZIPs (so the listing cannot point elsewhere):
     every version URL is inside base_url and every zipSHA256 equals the ledger.
  4. ledger.json is append-only: an id@version once recorded keeps its SHA-256 forever (it may only be unlisted).
  5. No forbidden text in any repository file or ZIP entry (credentials, private names, local paths, product names).
"""
import hashlib, io, json, os, re, subprocess, sys, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, 'site')
problems = []


def load(rel):
    return json.loads(open(os.path.join(ROOT, rel), 'rb').read().decode('utf-8'))


# Written split so that this file does not match itself.
FORBIDDEN = [re.compile(p, re.I) for p in (
    'gh' + 'p_', 'gh' + 'o_', 'gh' + 's_', 'gh' + 'u_', 'github' + '_pat_', 'auth' + 'orization', 'bear' + 'er ',
    'private' + ' key', 'pass' + 'word', r'secrets\.', r'x-access-' + 'token', r'AKIA[0-9A-Z]{16}', r'xox[bp]-',
    'wrld' + '_', 'usr' + '_',
    'dm-vpm' + '-private', 'vpm' + '.private', 'kit' + 'ai', 'mim' + 'ura', '@gm' + 'ail', r'c:\\' + 'users', 'drop' + 'box',
    'public' + ' room')]
# Bytes of the DM Modified WebUnit Clients (v5.4 / v5.2 / v5.5 and its 1.1.1-beta.1 form / v5.6 / v5.7). Never published, except a
# permitted entry below.
FORBIDDEN_SHA256 = {'d13b2ce1976d63c035937151cb0ecec71fc3ed9fab9ce820b81abf8828fd910a',
                    '8dd8b6ded358e88095409e0a0e45eb5538301da18c1ea9b698b5c9a1660785df',
                    'ab104625c6c40424e844ae4b28b3e9b8633b784f3d2bbc8f31d242a58fcd4f84',
                    'a04258caf5b097fac2e821d4c4845237dbe57f1a419f226383d688a0c926e3da',
                    '7cd1ed1426485c9f4bae4f1dc5125bfb3a36066750abcf4db83bae518b228d51',
                    '39a280f328e5cde042093b1015b80496c8972d9c23eca6b87ee541749a33a4cb'}
# The DM Modified WebUnit Clients bundled with the permission of the YamachanWebUnit rights holder. Each rule holds for
# one version line ('from'[:3]) from its first version on. v5.2 and the beta.1 form of v5.5 stay forbidden.
#   v5.4: 1.1.0-beta.3 and later 1.1.0 versions (owner's declaration, 2026-10-30).
#   v5.5: 1.1.1 and later 1.1.1 versions (owner's declaration, 2026-11-04, that the permission covers v5.5 and later
#         modified versions, with the instruction to ship v5.5 in place of v5.4).
#   v5.6: 1.1.2 and later 1.1.2 versions (covered by the same 2026-11-04 declaration; the owner approved shipping
#         1.1.2 with v5.6 on 2026-11-17).
#   v5.7: 1.1.3 and later 1.1.3 versions (the owner confirmed on 2026-11-30, after checking the earlier written
#         permission, that it covers modifying, bundling and redistributing v5.7 in this public VPM, also in paid /
#         commercial worlds, with no credit requirement).
#   v5.6 (1.1.4): 1.1.4 and later 1.1.4 versions ship the same v5.6 bytes again in place of v5.7 (owner's decision on
#         2026-11-30 after v5.7 froze the screen in an uploaded world; covered by the 2026-11-04 declaration).
PERMITTED_CLIENTS = [
    {'label': 'v5.4', 'package': 'com.dismoni.yamaplayer.localplaylist', 'from': (1, 1, 0, 'beta', 3),
     'entry': 'WebUnit/Client.dm-v5.4.cs.txt', 'meta': 'WebUnit/Client.dm-v5.4.cs.txt.meta',
     'sha256': 'd13b2ce1976d63c035937151cb0ecec71fc3ed9fab9ce820b81abf8828fd910a'},
    {'label': 'v5.5', 'package': 'com.dismoni.yamaplayer.localplaylist', 'from': (1, 1, 1, '~', 0),
     'entry': 'WebUnit/Client.dm-v5.5.cs.txt', 'meta': 'WebUnit/Client.dm-v5.5.cs.txt.meta',
     'sha256': 'ab104625c6c40424e844ae4b28b3e9b8633b784f3d2bbc8f31d242a58fcd4f84'},
    {'label': 'v5.6', 'package': 'com.dismoni.yamaplayer.localplaylist', 'from': (1, 1, 2, '~', 0),
     'entry': 'WebUnit/Client.dm-v5.6.cs.txt', 'meta': 'WebUnit/Client.dm-v5.6.cs.txt.meta',
     'sha256': '7cd1ed1426485c9f4bae4f1dc5125bfb3a36066750abcf4db83bae518b228d51'},
    {'label': 'v5.7', 'package': 'com.dismoni.yamaplayer.localplaylist', 'from': (1, 1, 3, '~', 0),
     'entry': 'WebUnit/Client.dm-v5.7.cs.txt', 'meta': 'WebUnit/Client.dm-v5.7.cs.txt.meta',
     'sha256': '39a280f328e5cde042093b1015b80496c8972d9c23eca6b87ee541749a33a4cb'},
    {'label': 'v5.6 (1.1.4)', 'package': 'com.dismoni.yamaplayer.localplaylist', 'from': (1, 1, 4, '~', 0),
     'entry': 'WebUnit/Client.dm-v5.6.cs.txt', 'meta': 'WebUnit/Client.dm-v5.6.cs.txt.meta',
     'sha256': '7cd1ed1426485c9f4bae4f1dc5125bfb3a36066750abcf4db83bae518b228d51'},
]


def version_key(version):
    m = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)(?:-([a-z]+)\.(\d+))?', version)
    if not m: return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4) or '~', int(m.group(5) or 0))


def permitted_rule(pkg, version, name):
    """The PERMITTED_CLIENTS rule that allows entry `name` in pkg@version, or None."""
    k = version_key(version)
    if k is None: return None
    for r in PERMITTED_CLIENTS:
        if pkg == r['package'] and k[:3] == r['from'][:3] and k >= r['from'] and name in (r['entry'], r['meta']): return r
    return None


def permitted(pkg, version, name, digest=None):
    r = permitted_rule(pkg, version, name)
    if r is None: return False
    if name == r['meta']: return digest is None
    return digest is None or digest == r['sha256']
SCAN_SKIP = {'tools/check_site.py'}           # holds the patterns themselves (split, so it does not match anyway)


def scan(name, text):
    for p in FORBIDDEN:
        m = p.search(text)
        if m: problems.append('forbidden text %r in %s' % (m.group(0), name))


def zip_problems(rel, data, pkg, version, types=('.json', '.meta', '.md')):
    out = []
    try: z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile: return ['%s is not a ZIP' % rel]
    names = z.namelist()
    for info in z.infolist():
        n = info.filename
        if n.startswith('/') or '\\' in n or '..' in n.split('/') or ':' in n: out.append('%s: bad entry path %r' % (rel, n))
        if (info.external_attr >> 16) & 0o170000 == 0o120000: out.append('%s: link entry %r' % (rel, n))
        digest = None if n.endswith('/') else hashlib.sha256(z.read(n)).hexdigest()
        rule = permitted_rule(pkg, version, n)
        allowed = rule is not None
        is_entry = allowed and n == rule['entry']
        if not n.endswith('/') and os.path.splitext(n)[1] not in types and not is_entry: out.append('%s: entry type not allowed %r' % (rel, n))
        if n.startswith('WebUnit/Client.dm') and not allowed: out.append('%s: modified WebUnit Client entry %r' % (rel, n))
        if is_entry and digest != rule['sha256']: out.append('%s: %r is not the permitted %s Client (sha256 %s)' % (rel, n, rule['label'], digest))
        if digest in FORBIDDEN_SHA256 and not is_entry: out.append('%s: entry %r has the bytes of a modified WebUnit Client' % (rel, n))
        if not n.endswith('/'):
            scan('%s!%s' % (rel, n), z.read(n).decode('utf-8', 'replace'))
    if 'package.json' not in names: return out + ['%s: no package.json' % rel]
    man = json.loads(z.read('package.json').decode('utf-8'))
    if man.get('name') != pkg or man.get('version') != version: out.append('%s: package.json says %s@%s' % (rel, man.get('name'), man.get('version')))
    return out


def build(cfg, ledger):
    packages = {}
    for key, entry in ledger.items():
        if not entry.get('listed'): continue
        pkg, version = key.split('@', 1)
        rel = 'packages/%s/%s-%s.zip' % (pkg, pkg, version)
        data = open(os.path.join(SITE, rel), 'rb').read()
        man = json.loads(zipfile.ZipFile(io.BytesIO(data)).read('package.json').decode('utf-8'))
        man['url'] = cfg['base_url'] + rel
        man['zipSHA256'] = entry['sha256']
        packages.setdefault(pkg, {'versions': {}})['versions'][version] = man
    doc = dict(cfg['listing'])
    doc['packages'] = packages
    return json.dumps(doc, indent=2, ensure_ascii=False) + '\n'


def history_check(ledger):
    try:
        commits = subprocess.run(['git', 'log', '--format=%H', '--', 'ledger.json'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    except (OSError, subprocess.CalledProcessError) as e:
        problems.append('ledger history could not be read: %s' % e); return 0
    for c in commits:
        try: old = json.loads(subprocess.run(['git', 'show', '%s:ledger.json' % c], cwd=ROOT, capture_output=True, text=True, check=True).stdout)
        except (subprocess.CalledProcessError, ValueError): continue    # ledger.json deleted in that commit: the current file is checked anyway
        for key, entry in old.items():
            if key not in ledger: problems.append('ledger: %s was removed (recorded in %s); entries are never removed, only unlisted' % (key, c[:7]))
            elif ledger[key]['sha256'] != entry['sha256']: problems.append('ledger: %s changed its SHA-256 since %s; a published id@version is never replaced' % (key, c[:7]))
    return len(commits)


cfg, ledger = load('publish.json'), load('ledger.json')
allowed_ids = set(cfg['allowed_package_ids'])
if not cfg['base_url'].startswith('https://') or not cfg['listing']['url'].startswith(cfg['base_url']): problems.append('publish.json: base_url / listing url not https or not consistent')

# 2 + 4 (current file): ledger entries and their ZIPs
expected = {'index.json'} | set(cfg['static_files'])
for key, entry in ledger.items():
    pkg, _, version = key.partition('@')
    if pkg not in allowed_ids: problems.append('ledger: package id %s is not in allowed_package_ids' % pkg); continue
    if not re.fullmatch(r'[0-9a-f]{64}', entry.get('sha256', '')): problems.append('ledger: %s has no valid sha256' % key); continue
    rel = 'packages/%s/%s-%s.zip' % (pkg, pkg, version)
    path = os.path.join(SITE, rel)
    if not entry.get('listed'):
        if os.path.exists(path): problems.append('%s is unlisted but its ZIP is still in site/' % key)
        continue
    expected.add(rel)
    if not os.path.isfile(path): problems.append('missing ZIP for %s: %s' % (key, rel)); continue
    data = open(path, 'rb').read()
    if len(data) > 1 << 20: problems.append('%s is larger than 1 MiB' % rel)
    if hashlib.sha256(data).hexdigest() != entry['sha256']: problems.append('%s: SHA-256 differs from the ledger' % rel)
    problems.extend(zip_problems(rel, data, pkg, version, tuple(cfg.get('entry_types', {}).get(pkg, ('.json', '.meta', '.md')))))

# 1: exact file set of site/
present = set()
for dirpath, dirnames, filenames in os.walk(SITE):
    for d in dirnames:
        if os.path.islink(os.path.join(dirpath, d)): problems.append('link in site/: %s' % d)
    for f in filenames:
        full = os.path.join(dirpath, f)
        rel = os.path.relpath(full, SITE).replace(os.sep, '/')
        if os.path.islink(full): problems.append('link in site/: %s' % rel)
        present.add(rel)
for rel in sorted(present - expected): problems.append('unexpected file in site/: %s' % rel)
for rel in sorted(expected - present - {'index.json'}):
    if not rel.startswith('packages/'): problems.append('missing static file: %s' % rel)

# 3: index.json is exactly the built listing
if problems:
    problems.append('site/index.json not checked (fix the problems above first)')
else:
    built = build(cfg, ledger)
    index_path = os.path.join(SITE, 'index.json')
    if '--write-index' in sys.argv:
        open(index_path, 'w', encoding='utf-8', newline='\n').write(built)
    if not os.path.isfile(index_path) or open(index_path, encoding='utf-8').read() != built:
        problems.append('site/index.json is not the listing built from ledger.json and the ZIPs (run --write-index)')

# 4 (history)
history = history_check(ledger) if '--history' in sys.argv else None

# 5: forbidden text in every tracked-looking text file of the repository
for dirpath, dirnames, filenames in os.walk(ROOT):
    dirnames[:] = [d for d in dirnames if d != '.git']
    for f in filenames:
        rel = os.path.relpath(os.path.join(dirpath, f), ROOT).replace(os.sep, '/')
        if rel in SCAN_SKIP or rel.endswith('.zip'): continue
        scan(rel, open(os.path.join(dirpath, f), 'rb').read().decode('utf-8', 'replace'))

print('listing %s -> %s' % (cfg['listing']['id'], cfg['listing']['url']))
print('ledger entries: %d (listed: %d); site files: %d' % (len(ledger), sum(1 for e in ledger.values() if e.get('listed')), len(present | {'index.json'})))
for rel in sorted(expected):
    p = os.path.join(SITE, rel)
    if os.path.isfile(p): print('  %-62s %7d  %s' % (rel, os.path.getsize(p), hashlib.sha256(open(p, 'rb').read()).hexdigest()))
if history is not None: print('ledger history: %d commits checked' % history)
if problems:
    print('STOP:'); [print('  ' + p) for p in problems]; sys.exit(1)
print('CHECK: PASS')
