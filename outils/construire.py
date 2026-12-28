#!/usr/bin/env python3
"""Met à jour le contenu CHIFFRÉ de la version iPhone de « Révise en scrollant ».

Usage :
  REVISE_MDP='ton mot de passe' python3 outils/construire.py dossier_contenu dossier_du_depot [page.html]

- dossier_contenu : cartes.json (cartes/anglais.json de l'app Claude), voix.json et mots.js (dossier anglais/ de l'app Claude)
- dossier_du_depot : le dossier du dépôt GitHub (sel.txt doit y rester : le mot de passe enregistré sur l'iPhone en dépend)
- page.html : facultatif. Sans lui, la page est reprise de app.bin, déchiffrée, et seul son contenu change.

Tout est chiffré en AES-256-GCM avec une clé tirée du mot de passe (PBKDF2-SHA256).
Le mot de passe n'est écrit nulle part. La progression reste dans l'iPhone : elle n'est jamais touchée.
"""
import sys, os, re, json, hashlib, getpass
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

src, out = sys.argv[1], sys.argv[2]
mdp = os.environ.get("REVISE_MDP") or getpass.getpass("Mot de passe : ")
ITER = 600_000
salt = bytes.fromhex(open(os.path.join(out, "sel.txt")).read().strip())
aes = AESGCM(hashlib.pbkdf2_hmac("sha256", mdp.encode("utf-8"), salt, ITER, 32))
ouvre = lambda b: aes.decrypt(b[:12], b[12:], None)
def chiffre(data):
    iv = os.urandom(12)
    return iv + aes.encrypt(iv, data, None)
lire = lambda f: open(os.path.join(src, f), encoding="utf-8").read()

app = os.path.join(out, "app.bin")
ancienne = ouvre(open(app, "rb").read()).decode()  # échoue si le mot de passe est faux
h = open(sys.argv[3], encoding="utf-8").read() if len(sys.argv) > 3 else ancienne

# 1. voix : les fichiers dont toutes les voix sont inchangées sont gardés, les autres vont dans de nouveaux fichiers
voix = json.loads(lire("voix.json"))
adir = os.path.join(out, "audio")
os.makedirs(adir, exist_ok=True)
num = lambda f: int(re.sub(r"\D", "", f) or 0)
gardes, reste, n_max = [], dict(voix), max(map(num, os.listdir(adir)), default=0)
for f in sorted(os.listdir(adir), key=num):
    b = open(os.path.join(adir, f), "rb").read()
    old = json.loads(ouvre(b))
    if all(voix.get(k) == v for k, v in old.items()):
        for k in old: reste.pop(k, None)
        gardes.append((f, b))
    else:
        os.remove(os.path.join(adir, f))
parts, cur, size = [], {}, 0
for k, v in reste.items():
    n = len(json.dumps({k: v}))
    if cur and size + n > 3_300_000:
        parts.append(cur); cur, size = {}, 0
    cur[k] = v; size += n
if cur: parts.append(cur)
for i, p in enumerate(parts, n_max + 1):
    b = chiffre(json.dumps(p, separators=(",", ":")).encode())
    open(os.path.join(adir, "v%d.bin" % i), "wb").write(b)
    gardes.append(("v%d.bin" % i, b))
noms = json.dumps(["audio/%s?v=%s" % (f, hashlib.sha256(b).hexdigest()[:10]) for f, b in gardes])

# 2. cartes, lecteur de cartes et liste des voix
def remplace(motif, texte):
    global h
    h, n = re.subn(motif, lambda m: m[1] + texte.replace("</script", "<\\/script") + m[2], h, flags=re.S)
    assert n == 1, motif
remplace(r'(<script type="application/json" id="catalogData">).*?(</script>)', json.dumps(json.loads(lire("cartes.json")), ensure_ascii=False))
remplace(r'(<script id="motsJs">).*?(</script>)', lire("mots.js"))
remplace(r'(/\*VOIX\*/).*?(/\*FIN\*/)', noms)
open(app, "wb").write(chiffre(h.encode("utf-8")))

# 3. la page publique : seulement le formulaire du mot de passe
p = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "porte.html"), encoding="utf-8").read()
open(os.path.join(out, "index.html"), "w", encoding="utf-8").write(p.replace("__SALT__", salt.hex()).replace("__ITER__", str(ITER)))
print("OK : app.bin %.2f Mo, %d fichier(s) de voix, %d nouveau(x)" % (os.path.getsize(app) / 1e6, len(gardes), len(parts)))
