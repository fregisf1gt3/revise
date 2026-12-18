#!/usr/bin/env python3
"""Construit la version iPhone CHIFFRÉE de « Révise en scrollant ».

Usage :
  REVISE_MDP='ton mot de passe' python3 outils/construire.py page_originale.html dossier_m3d dossier_de_sortie

- page_originale.html : la page de l'app Claude, telle quelle
- dossier_m3d         : le dossier contenant scenes.js et viewer.js de l'app Claude
- dossier_de_sortie   : le dossier du dépôt GitHub

Tout le contenu (cours, voix, 3D) est chiffré en AES-256-GCM avec une clé tirée du mot de passe
(PBKDF2-SHA256). Sur GitHub on ne trouve que des fichiers .bin illisibles et une page qui demande
le mot de passe. Le mot de passe n'est écrit nulle part.
"""
import sys, os, re, json, hashlib, getpass
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

src, m3d_dir, out = sys.argv[1], sys.argv[2], sys.argv[3]
mdp = os.environ.get("REVISE_MDP") or getpass.getpass("Mot de passe : ")
ITER = 600_000

# Le sel est gardé d'une version à l'autre (fichier sel.txt), pour que le mot de passe
# enregistré sur l'iPhone reste valable après une mise à jour.
sel_path = os.path.join(out, "sel.txt")
if os.path.exists(sel_path):
    salt = bytes.fromhex(open(sel_path).read().strip())
else:
    salt = os.urandom(16)
    open(sel_path, "w").write(salt.hex())
key = hashlib.pbkdf2_hmac("sha256", mdp.encode("utf-8"), salt, ITER, 32)
aes = AESGCM(key)

def chiffre(data: bytes) -> bytes:
    iv = os.urandom(12)
    return iv + aes.encrypt(iv, data, None)

h = open(src, encoding="utf-8").read()

# 1. voix : découpées en morceaux chiffrés.
# Les fichiers déjà en ligne dont toutes les voix sont inchangées sont gardés tels quels
# (l'iPhone n'a pas à les retélécharger) ; les voix nouvelles ou modifiées vont dans de nouveaux fichiers.
m = re.search(r'<script type="application/json" id="audioData">(.*?)</script>', h, re.S)
assert m, "bloc audioData introuvable"
data = json.loads(m.group(1))
h = h[:m.start()] + h[m.end():]
adir = os.path.join(out, "audio")
os.makedirs(adir, exist_ok=True)
gardes, reste, n_max = [], dict(data), -1
for f in sorted(os.listdir(adir), key=lambda x: int(re.sub(r"\D", "", x) or 0)):
    path = os.path.join(adir, f)
    b = open(path, "rb").read()
    try:
        old = json.loads(aes.decrypt(b[:12], b[12:], None))
        assert all(k in data and data[k] == v for k, v in old.items())
    except Exception:
        os.remove(path); continue
    for k in old: reste.pop(k, None)
    gardes.append((f, b)); n_max = max(n_max, int(re.sub(r"\D", "", f)))
parts, cur, size = [], {}, 0
for k, v in reste.items():
    n = len(json.dumps({k: v}))
    if cur and size + n > 3_300_000:
        parts.append(cur); cur, size = {}, 0
    cur[k] = v; size += n
if cur: parts.append(cur)
for i, p in enumerate(parts):
    f = "v%d.bin" % (n_max + 1 + i)
    b = chiffre(json.dumps(p, separators=(",", ":")).encode())
    open(os.path.join(adir, f), "wb").write(b)
    gardes.append((f, b))
names = ["audio/%s?v=%s" % (f, hashlib.sha256(b).hexdigest()[:10]) for f, b in gardes]
print("voix : %d fichiers gardés, %d nouveaux" % (len(gardes) - len(parts), len(parts)))

old = 'function audMap() { if (!AUD) { try { AUD = JSON.parse(document.getElementById("audioData").textContent); } catch (e) { AUD = {}; } } return AUD; }'
assert h.count(old) == 1, "fonction audMap introuvable"
h = h.replace(old,
    'const audioReady = Promise.all(%s.map(u => fetch(u).then(r => r.arrayBuffer()).then(b => window.__reviseDec(b)).then(t => JSON.parse(t)).catch(() => ({}))))'
    '.then(l => { AUD = Object.assign({}, ...l); });\n'
    'function audMap() { return AUD || {}; }' % json.dumps(names))
old = 'function playClip(k, id) {\n  return new Promise(res => {'
assert h.count(old) == 1, "fonction playClip introuvable"
h = h.replace(old, 'async function playClip(k, id) {\n  if (!AUD) { setVoiceTag("chargement…"); await audioReady; }\n  return new Promise(res => {')

# 2. 3D : scripts intégrés (donc chiffrés avec le reste), lancés après three.js
# (si la page ne charge plus viewer.js, on le remet juste après scenes.js pour garder la 3D)
if '<script defer src="m3d/viewer.js"></script>' not in h:
    h = h.replace('<script defer src="m3d/scenes.js"></script>',
                  '<script defer src="m3d/scenes.js"></script>\n<script defer src="m3d/viewer.js"></script>', 1)
for name in ("scenes.js", "viewer.js"):
    tag = '<script defer src="m3d/%s"></script>' % name
    assert h.count(tag) == 1, tag + " introuvable"
    js = open(os.path.join(m3d_dir, name), encoding="utf-8").read().replace("</script", "<\\/script")
    h = h.replace(tag, '<script>document.addEventListener("DOMContentLoaded", function () {\n%s\n});</script>' % js)

# 3. la page de l'app, chiffrée
open(os.path.join(out, "app.bin"), "wb").write(chiffre(h.encode("utf-8")))

# 4. la page publique : elle ne contient que le formulaire du mot de passe
loader = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "porte.html"), encoding="utf-8").read()
loader = loader.replace("__SALT__", salt.hex()).replace("__ITER__", str(ITER))
open(os.path.join(out, "index.html"), "w", encoding="utf-8").write(loader)
print("OK : app.bin %.1f Mo, %d fichiers de voix" % (os.path.getsize(os.path.join(out, "app.bin")) / 1e6, len(names)))
