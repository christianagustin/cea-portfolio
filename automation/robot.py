"""Site robot for christianagustin.github.io/cea-portfolio

Runs on a schedule in GitHub Actions. Each run it:
  1. reads recent remote job posts from public job feeds
  2. counts what those posts ask for, using the same rules as Job Match on the site
  3. redraws the typed half of the portrait out of those words
  4. checks every link on the site, and opens an issue if one is broken
  5. publishes the results to the `live` branch, where the page picks them up

Plain rules, no AI model: counting words does not need one.
"""
import collections, concurrent.futures as cf, datetime as dt, hashlib, html, json, os, pathlib, re, sys, time, urllib.parse, urllib.request
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'out'); OUT.mkdir(parents=True, exist_ok=True)
UA = {'User-Agent': 'cea-portfolio-robot/1.0 (+https://christianagustin.github.io/cea-portfolio/)', 'Accept': 'application/json'}
SITE = 'https://christianagustin.github.io/cea-portfolio/'
LANES = {
    'ai': re.compile(r'\b(automation|automations|ai|agentic|workflow|n8n|zapier|integrations?|revops|revenue operations|business systems)\b', re.I),
    'growth': re.compile(r'\b(growth|marketing|marketer|paid|media buyer|demand gen\w*|acquisition|advertising|lifecycle|performance)\b', re.I),
    'ceo': re.compile(r'\b(executive assistant|chief of staff|executive support|operations manager|business operations|administrative)\b', re.I),
}
NOT_MINE = re.compile(r'\b(qa|sdet|test automation|testing|mechanical|electrical|plc|scada|nurse|research scientist|ai trainer|annotat\w+)\b', re.I)
steps, t0 = [], time.time()


def step(name, fn, *a):
    t = time.time(); r = fn(*a); s = round(time.time() - t, 2); steps.append({'name': name, 'sec': s}); print(f'[{s:6.2f}s] {name}'); return r


def get(url, tries=2):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r: return json.load(r)
        except Exception as e:
            err = e; time.sleep(2)
    raise err


def text(h): return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', h or ''))).strip()


def jobicy():
    return [(j.get('jobTitle'), j.get('companyName'), j.get('jobDescription') or j.get('jobExcerpt')) for j in get('https://jobicy.com/api/jobs?count=200')['jobs']]


def himalayas():
    rows = []
    for q in ('ai automation', 'workflow automation', 'n8n', 'ai operations', 'growth marketing', 'paid media', 'performance marketing', 'executive assistant', 'chief of staff'):
        d = get('https://himalayas.app/jobs/api/search?' + urllib.parse.urlencode({'q': q, 'sort': 'recent'}))
        rows += [(j.get('title'), j.get('companyName'), j.get('description') or j.get('excerpt')) for j in d.get('jobs', [])]; time.sleep(1)
    return rows


def remotive(): return [(j.get('title'), j.get('company_name'), j.get('description')) for j in get('https://remotive.com/api/remote-jobs')['jobs']]


def remoteok(): return [(j.get('position'), j.get('company'), j.get('description')) for j in get('https://remoteok.com/api') if j.get('position')]


SOURCES = [('Jobicy', 'https://jobicy.com', jobicy), ('Himalayas', 'https://himalayas.app', himalayas), ('Remotive', 'https://remotive.com', remotive), ('Remote OK', 'https://remoteok.com', remoteok)]


def read_posts():
    posts, src = {}, []
    for name, url, fn in SOURCES:
        try: rows = fn()
        except Exception as e:                       # one feed down never stops the run
            print(f'  {name}: skipped ({type(e).__name__}: {e})'); src.append({'name': name, 'url': url, 'posts': 0, 'ok': False}); continue
        n = 0
        for t, c, d in rows:
            t, d = text(t), text(d)
            if len(d) < 200: continue
            k = hashlib.sha1(f'{t}|{c}'.lower().encode()).hexdigest()[:10]
            if k not in posts: posts[k] = (t, d); n += 1
        print(f'  {name}: {n} posts'); src.append({'name': name, 'url': url, 'posts': n, 'ok': True})
    if len(posts) < 20: raise SystemExit('Too few posts to say anything useful. Keeping the last good result.')
    return posts, src


def count(posts):
    skills = [(s[0], re.compile(r'(?<![\w-])(?:' + s[1] + r')(?![\w])', re.I)) for s in json.loads((ROOT / 'automation/skills.json').read_text('utf-8'))]
    lanes = {}
    for lane, rx in LANES.items():
        mine = [(t, d) for t, d in posts.values() if rx.search(t) and not NOT_MINE.search(t)]
        c = collections.Counter(n for t, d in mine for n, r in skills if r.search(t + ' ' + d))
        lanes[lane] = {'posts': len(mine), 'asks': c.most_common(16), 'titles': [t for t, _ in mine]}
    return lanes


def words(lanes):
    """The text the portrait is typed from: job titles and the things they asked for."""
    def clean(t):                                    # "Growth Lead (m/w/d) - Job 12345" becomes "growth lead"
        t = re.split(r'\s[-|\u2013\u2014:]\s|[(\[,|]', t)[0]; return ' '.join(w for w in t.split() if not re.search(r'\d{2,}|/[a-z]/', w, re.I))[:48]
    out = []
    for i in range(400):
        for l in lanes.values():
            if i < len(l['titles']): out.append(clean(l['titles'][i]))
            if i < len(l['asks']): out.append(l['asks'][i][0])
    s = re.sub(r'[^a-z0-9+&/ ]', ' ', ' '.join(out).lower()); return re.sub(r'\s+', ' ', s).strip() + ' '


def draw(T):
    S = 2400; im = Image.open(ROOT / 'versions/assets/img/portrait-cut.webp').convert('RGBA'); im = im.resize((S, round(S * im.height / im.width)), Image.LANCZOS); W, H = im.size
    a = np.asarray(im).astype(np.float32); lum = (a[..., :3] @ np.array([.3, .59, .11], np.float32))
    al = np.asarray(im.getchannel('A').filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(1))).astype(np.float32) / 255
    g = np.asarray(ImageOps.autocontrast(Image.fromarray(lum.astype('uint8')).filter(ImageFilter.UnsharpMask(55, 42, 0)).filter(ImageFilter.UnsharpMask(6, 45, 0)), cutoff=1.5, mask=Image.fromarray(((al > .8) * 255).astype('uint8')))).astype(np.float32) / 255
    G = g ** 1.05; col = np.stack([lo + (hi - lo) * G for lo, hi in ((5, 84), (12, 196), (36, 244))], 2).astype('uint8')
    base = Image.fromarray(col, 'RGB'); d = ImageDraw.Draw(base, 'RGBA'); f = ImageFont.truetype(str(ROOT / 'automation/mono.ttf'), 14); cw, ch, k = 8.4, 12.4, 0
    for r in range(int(H / ch)):
        for q in range(int(W / cw)):
            u, v = int(q * cw + cw / 2), int(r * ch + ch / 2)
            if u < W and v < H and al[v, u] > .5:
                b = float(g[max(0, v - 5):v + 6, max(0, u - 4):u + 5].mean()); t = T[k % len(T)]; k += 1
                if t != ' ': d.text((q * cw, r * ch - 2), t, font=f, fill=(int(70 + 185 * b), int(170 + 85 * b), 255, int(255 * (.13 + .87 * b ** 1.3))))
    res = base.convert('RGBA'); res.putalpha(Image.fromarray((al * 255).astype('uint8')))
    res.resize((1650, round(1650 * H / W)), Image.LANCZOS).save(OUT / 'portrait.webp', quality=74, method=6)
    bg = Image.new('RGBA', res.size, (10, 14, 39, 255)); bg.alpha_composite(res); y, x = int(H * .29), int(W * .36); bg.convert('RGB').crop((x, y, x + 760, y + 500)).save(OUT / 'closeup.webp', quality=78, method=6)
    return k


def check_links():
    n, bad, ext = 0, [], set()
    for p in ROOT.rglob('*.html'):
        s = re.sub(r'<script.*?</script>', '', p.read_text('utf-8', 'ignore'), flags=re.S); s = re.sub(r'<link[^>]+rel="(?:preconnect|dns-prefetch)"[^>]*>', '', s)
        for u in re.findall(r'(?:href|src)="([^"]+)"', s):
            if u.startswith(('mailto:', 'tel:', 'data:', 'javascript:', '#')): continue
            n += 1
            if u.startswith('http'): ext.add(html.unescape(u)); continue
            q = (p.parent / urllib.parse.unquote(u.split('#')[0].split('?')[0])).resolve(); q = q / 'index.html' if q.is_dir() else q
            if not q.exists(): bad.append(f'{p.relative_to(ROOT)}: {u}')

    def ping(u):
        try: urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0 ' + UA['User-Agent']}), timeout=15); return None
        except urllib.error.HTTPError as e: return f'{u} ({e.code})' if e.code in (404, 410) else None   # 403 and 429 only mean "no robots"
        except Exception: return None
    with cf.ThreadPoolExecutor(12) as ex: bad += [b for b in ex.map(ping, sorted(ext)) if b]
    return n, len(list(ROOT.rglob('*.html'))), bad


posts, src = step('Read job posts', read_posts)
lanes = step('Count what they ask for', count, posts)
typed = step('Redraw the portrait', draw, words(lanes))
links, pages, bad = step('Check every link', check_links)

old = json.loads((OUT / 'seen.json').read_text()) if (OUT / 'seen.json').exists() else []
runs = json.loads((OUT / 'runs.json').read_text()) if (OUT / 'runs.json').exists() else []
new = len([k for k in posts if k not in set(old)])
now = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
E = os.environ.get
data = {'ran_at': now, 'run': int(E('GITHUB_RUN_NUMBER', 0)), 'run_url': f"https://github.com/{E('GITHUB_REPOSITORY', 'christianagustin/cea-portfolio')}/actions/runs/{E('GITHUB_RUN_ID', '')}", 'trigger': E('GITHUB_EVENT_NAME', 'local'),
        'posts': len(posts), 'new_posts': new, 'sources': src, 'lanes': {k: {'posts': v['posts'], 'asks': v['asks']} for k, v in lanes.items()},
        'typed': typed, 'links': links, 'pages': pages, 'broken': len(bad), 'steps': steps, 'sec': round(time.time() - t0, 1)}
(OUT / 'data.json').write_text(json.dumps(data, ensure_ascii=False, indent=1), 'utf-8')
(OUT / 'seen.json').write_text(json.dumps((list(posts) + [k for k in old if k not in posts])[:6000]))
(OUT / 'runs.json').write_text(json.dumps((runs + [{'at': now, 'posts': len(posts), 'new': new, 'links': links, 'broken': len(bad), 'sec': data['sec']}])[-120:]))
(OUT / 'README.md').write_text('Written by the site robot. See `automation/robot.py` on the main branch.\n')
if bad: pathlib.Path('broken.md').write_text('The site robot found broken links:\n\n' + '\n'.join('- ' + b for b in bad))
summary = f"### Site robot, run {data['run']}\n\n| Result | Count |\n|---|---|\n| Job posts read | {len(posts)} ({new} new) |\n| Characters typed into the portrait | {typed:,} |\n| Links checked | {links:,} on {pages} pages |\n| Broken links | {len(bad)} |\n\n| Step | Seconds |\n|---|---|\n" + '\n'.join(f"| {s['name']} | {s['sec']} |" for s in steps)
if E('GITHUB_STEP_SUMMARY'): open(E('GITHUB_STEP_SUMMARY'), 'a').write(summary)
print(summary)
