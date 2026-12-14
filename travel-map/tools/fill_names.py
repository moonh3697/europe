"""Fill EMPTY place name/desc/q in travel-map/trip/trip.json without AI:
trip planner (europe-planner page) within 250m, Korean Wikipedia article within 50m.
Runs in GitHub Actions after each upload. Never changes existing values."""
import json, math, os, re, time, urllib.parse, urllib.request
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRIP = os.path.join(ROOT, 'trip', 'trip.json')
UA = {'User-Agent': 'travel-map-family/1.0 (github.com/moonh3697/europe)'}

def get(url, timeout=20):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read().decode('utf-8')

def meters(a, b, c, d):
    r = math.pi / 180
    return math.hypot((d - b) * r * math.cos((a + c) / 2 * r), (c - a) * r) * 6371e3

def key_of(v):
    return v.get('pid') or '%.4f,%.4f' % (float(v['lat']), float(v['lng']))

def dt(s):
    return datetime.fromisoformat(str(s).replace('Z', '+00:00'))

def load_plan():
    try:
        h = get('https://moonh3697.github.io/europe-planner/')
        orig = json.loads(re.search(r'const ORIG=(.*?);\n', h).group(1))
        m = re.search(r'const COORDS=(.*?);\n', h)
        coords = json.loads(m.group(1)) if m else {}
    except Exception as e:
        print('plan load failed', e); return []
    out = []
    for d in orig:
        day = (datetime(2026, 12, 12) + timedelta(days=d['n'] - 1)).strftime('%Y-%m-%d')
        for r in d['s']:
            ll = r[3] if len(r) > 3 and isinstance(r[3], list) else coords.get(r[1])
            if ll: out.append({'d': day, 'name': r[0], 'q': r[1] or r[0], 'll': ll})
    return out

def wiki(lat, lng):
    W = 'https://ko.wikipedia.org/w/api.php?format=json&'
    try:
        g = json.loads(get(W + f'action=query&list=geosearch&gscoord={lat}%7C{lng}&gsradius=50&gslimit=5'))
        hit = next((x for x in g.get('query', {}).get('geosearch', []) if not re.search(r'(역|정류장|선|구|동|거리)$', x['title'])), None)
        if not hit: return None
        e = json.loads(get(W + 'action=query&prop=extracts&exintro=1&explaintext=1&exsentences=3&redirects=1&titles=' + urllib.parse.quote(hit['title'])))
        pg = next(iter(e.get('query', {}).get('pages', {}).values()), {})
        tx = re.sub(r'\s+', ' ', re.sub(r'\s*\([^()]*\)', '', pg.get('extract') or '')).strip()
        return {'title': hit['title'], 'desc': tx[:300]}
    except Exception as e:
        print('wiki failed', e); return None


def osm_near(lat, lng):
    """Nearest named OpenStreetMap place within 40m (free Overpass API): name, kind, fee."""
    q = f'[out:json][timeout:20];(nwr(around:40,{lat},{lng})[name][~"^(amenity|tourism|historic|shop|leisure)$"~"."];);out tags center 15;'
    els = None
    for ep in ('https://overpass-api.de/api/interpreter', 'https://overpass.kumi.systems/api/interpreter', 'https://overpass.private.coffee/api/interpreter'):
        try:
            req = urllib.request.Request(ep, data=urllib.parse.urlencode({'data': q}).encode(), headers=UA)
            els = json.loads(urllib.request.urlopen(req, timeout=40).read().decode('utf-8')).get('elements', []); break
        except Exception as e:
            print('osm failed', ep, e); time.sleep(3)
    if els is None: return None
    skip = {'hotel', 'guest_house', 'hostel', 'apartment', 'motel', 'information', 'artwork'}
    els = [e for e in els if (e.get('tags') or {}).get('tourism') not in skip and (e.get('tags') or {}).get('amenity') not in ('bench', 'parking', 'atm', 'toilets', 'bicycle_rental', 'taxi')]
    best, bd = None, 1e9
    for e in els:
        c = e.get('center') or e
        if 'lat' not in c: continue
        d = meters(lat, lng, c['lat'], c['lon'])
        if d < bd: bd, best = d, e
    return best and best.get('tags')

FOOD = {'cafe': 1, 'ice_cream': 1, 'fast_food': 1, 'bakery': 1, 'pastry': 1, 'confectionery': 1, 'pub': 2, 'bar': 2, 'restaurant': 2}
def price_from_osm(tg):
    if not tg: return None, 0
    kind = tg.get('amenity') or tg.get('shop') or tg.get('tourism') or tg.get('historic') or ''
    if kind in FOOD: return '가격 정보 (추정)', FOOD[kind]
    fee, charge = (tg.get('fee') or '').lower(), tg.get('charge') or ''
    if charge: return '입장료 ' + charge, 0
    if fee == 'no' or kind == 'place_of_worship' or tg.get('amenity') == 'place_of_worship': return '무료 입장', 0
    if fee == 'yes': return '입장료 있음', 0
    if kind in ('fountain', 'viewpoint', 'square', 'monument', 'memorial') or tg.get('place') == 'square': return '무료', 0
    return None, 0

def main():
    pr = os.environ.get('OSM_PROBE', '')
    if pr:
        for c in pr.split(';'):
            la, ln = map(float, c.split(',')); tg = osm_near(la, ln); print('probe', c, (tg or {}).get('name'), price_from_osm(tg)); time.sleep(1)
        return
    trip = json.load(open(TRIP, encoding='utf-8'))
    notes = trip.setdefault('notes', {})
    d1, d2 = (trip.get('range') or ['', ''])[:2]; minT = float(trip.get('minT') or 10)
    targets, seen = [], set()
    for v in trip.get('visits') or []:
        try:
            k = key_of(v); day = str(v['s'])[:10]; dur = (dt(v['e']) - dt(v['s'])).total_seconds() / 60
        except Exception: continue
        if k in seen or (d1 and day < d1) or (d2 and day > d2): continue
        if dur < minT and v.get('type') != 'PHOTO': continue
        n = notes.get(k) or {}
        if n.get('name') and n.get('desc') and n.get('q') and (n.get('price') or n.get('lvl') or v.get('type') == 'STAY'): continue
        seen.add(k); targets.append((k, v))
    if not targets: print('nothing to do'); return
    plan = load_plan(); changed = []
    for k, v in targets[:30]:
        lat, lng = float(v['lat']), float(v['lng']); day = str(v['s'])[:10]
        days = {(datetime.strptime(day, '%Y-%m-%d') + timedelta(days=i)).strftime('%Y-%m-%d'): (0 if i == 0 else 100) for i in (-1, 0, 1)}
        best = min(((meters(lat, lng, x['ll'][0], x['ll'][1]) + days[x['d']], x) for x in plan if x['d'] in days), default=None, key=lambda t: t[0])
        ph = best[1] if best and best[0] < 250 else None
        lodge = bool(ph and re.search(r'숙소|호텔|hotel|hostel', ph['name'], re.I))
        w = None if lodge else wiki(lat, lng); time.sleep(1)
        n = dict(notes.get(k) or {}); add = {}
        if not n.get('name'):
            nm = (ph['name'] + (' (숙소)' if lodge and '숙소' not in ph['name'] else '')) if ph else (w['title'] if w else '')
            if nm: add['name'] = nm
        if not n.get('desc') and w and w['desc'] and (not ph or w['title'] in ph['name'] or ph['name'] in w['title'] or not re.search(r'역$|공항', ph['name'])):
            add['desc'] = w['desc']
        if not n.get('q'):
            q = ph['q'] if ph else (w['title'] if w else '')
            if q: add['q'] = q
        if not lodge and not n.get('price') and not n.get('lvl'):
            pr, lv = price_from_osm(osm_near(lat, lng)); time.sleep(1)
            if pr and not (lv and pr == '가격 정보 (추정)'): add['price'] = pr
            if lv: add['lvl'] = lv
        if add: n.update(add); notes[k] = n; changed.append((k, add.get('name') or n.get('name')))
    if changed:
        json.dump(trip, open(TRIP, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('changed', json.dumps(changed, ensure_ascii=False))

if __name__ == '__main__':
    main()
