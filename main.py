#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
QUANTUMATOR – Wissenschaftlicher Super-Rechner (100 % offline)

Android-App (APK) bauen:   siehe README  (GitHub Actions, kein PC nötig)
Am PC / in Termux testen:  pip install sympy   und   python main.py
                           → Browser: http://127.0.0.1:8765
"""
import sys
import os

# ───────────── Build-Hilfe:  python main.py --prepare  (nur Standardbibliothek) ─────────────
SPEC = """[app]
title = Quantumator
package.name = quantumator
package.domain = org.quantumator
source.dir = .
source.include_exts = py,png
source.exclude_dirs = .github,bin,.buildozer,__pycache__
version = 1.2.0
requirements = python3,sympy,mpmath
orientation = all
fullscreen = 0
icon.filename = %(source.dir)s/icon.png
android.api = 33
android.minapi = 24
android.archs = arm64-v8a
android.permissions = INTERNET
android.accept_sdk_license = True
android.allow_backup = True
p4a.bootstrap = webview
p4a.port = 5000

[buildozer]
log_level = 2
warn_on_root = 0
"""


def make_icon(path, size=512, opaque=False):
    import zlib
    import struct
    import math

    def clamp(v, a=0.0, b=1.0):
        return a if v < a else b if v > b else v

    def seg_dist(px, py, ax, ay, bx, by):
        dx, dy = bx - ax, by - ay
        t = clamp(((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy))
        return math.hypot(px - (ax + t * dx), py - (ay + t * dy))

    def mix(c1, c2, t):
        return tuple(c1[i] + (c2[i] - c1[i]) * t for i in range(3))

    S = size / 512.0
    gold, blue = (240, 200, 90), (70, 150, 255)
    sigma = [((200, 196), (312, 196)), ((200, 196), (258, 256)), ((258, 256), (200, 316)), ((200, 316), (312, 316))]
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            X, Y = x / S, y / S
            # abgerundetes Quadrat
            qx, qy = abs(X - 256) - (256 - 96), abs(Y - 256) - (256 - 96)
            d = math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - 96
            a = 1.0 if opaque else clamp(0.5 - d * S)
            t = clamp((X + Y) / 1024.0)
            col = mix((6, 10, 24), (14, 28, 62), t)
            # Ring + Schwanz (Q)
            dr = abs(math.hypot(X - 240, Y - 236) - 140) - 20
            dt = seg_dist(X, Y, 330, 326, 410, 406) - 20
            dq = min(dr, dt)
            cq = clamp(0.5 - dq * S)
            if cq > 0:
                col = mix(col, mix(gold, blue, clamp((X + Y - 200) / 560.0)), cq)
            # Sigma
            ds = min(seg_dist(X, Y, *s[0], *s[1]) for s in sigma) - 11
            cs = clamp(0.5 - ds * S)
            if cs > 0:
                col = mix(col, (255, 255, 255), cs)
            row += bytes((int(col[0]), int(col[1]), int(col[2]), int(a * 255)))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)


def prepare():
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "buildozer.spec"), "w", encoding="utf-8") as fh:
        fh.write(SPEC)
    make_icon(os.path.join(here, "icon.png"))
    print("buildozer.spec und icon.png erzeugt.")


if "--prepare" in sys.argv:
    prepare()
    sys.exit(0)

# ═════════════════════════════════════════════════════════════════════════
import re
import json
import threading
import http.server
import socketserver
import webbrowser

import einheiten_database as EDB
try:
    from konstanten import CONSTANTS as _KC, GROUPS as _KG
except Exception:
    _KC, _KG = [], []

ON_ANDROID = "ANDROID_ARGUMENT" in os.environ or "ANDROID_PRIVATE" in os.environ
DATA_DIR = os.environ.get("ANDROID_PRIVATE") or os.path.expanduser("~")
CONFIG_PATH = os.path.join(DATA_DIR, ".quantumator.json")

def B(label, ins=None, kind="fn"):
    return (label, label if ins is None else ins, kind)


KEYPADS = {
    "Basis": [
        [B("C", "<C>", "del"), B("⌫", "<DEL>", "del"), B("(", kind="op"), B(")", kind="op"),
         B(";", kind="op"), B("÷", "÷", "op")],
        [B("7", kind="num"), B("8", kind="num"), B("9", kind="num"), B("×", "×", "op"),
         B("x²", "<SQ>"), B("xʸ", "<SUP>")],
        [B("4", kind="num"), B("5", kind="num"), B("6", kind="num"), B("−", "−", "op"),
         B("√", "<SQRT>"), B("n!", "!")],
        [B("1", kind="num"), B("2", kind="num"), B("3", kind="num"), B("+", kind="op"),
         B("a⁄b", "<FRAC>"), B("|x|", "<ABS>")],
        [B("0", kind="num"), B(",", "<DEC>", "num"), B("π", "π"), B("e"), B("ans"),
         B("=", "<EQ>", "acc")],
        [B("x"), B("y"), B("◀", "<LEFT>", "op"), B("▶", "<RIGHT>", "op"), B("▲", "<UP>", "op"),
         B("▼", "<DOWN>", "op")],
    ],
    "Funktionen": [
        [B("sin", "<FN:sin:sin:1>"), B("cos", "<FN:cos:cos:1>"), B("tan", "<FN:tan:tan:1>"),
         B("sinh", "<FN:sinh:sinh:1>"), B("cosh", "<FN:cosh:cosh:1>"), B("tanh", "<FN:tanh:tanh:1>")],
        [B("sin⁻¹", "<FN:sin^-1:asin:1>"), B("cos⁻¹", "<FN:cos^-1:acos:1>"), B("tan⁻¹", "<FN:tan^-1:atan:1>"),
         B("sinh⁻¹", "<FN:sinh^-1:asinh:1>"), B("cosh⁻¹", "<FN:cosh^-1:acosh:1>"), B("tanh⁻¹", "<FN:tanh^-1:atanh:1>")],
        [B("ln", "<FN:ln:ln:1>"), B("lg", "<FN:lg:lg:1>"), B("logₐ", "<LOGB>"),
         B("eˣ", "<EXPE>"), B("10ˣ", "<TEN>"), B("ⁿ√", "<ROOTN>")],
        [B("√", "<SQRT>"), B("∛", "<CBRT>"), B("|x|", "<ABS>"),
         B("⌊x⌋", "<FLOOR>"), B("⌈x⌉", "<CEIL>"), B("Γ", "<FN:Γ:gamma:1>")],
        [B("→Grad", "<FN:grad:grad:1>"), B("→Bog.", "<FN:bogen:bogen:1>"), B("erf", "<FN:erf:erf:1>"),
         B("atan2", "<FN:atan2:atan2:2>"), B("max", "<FN:max:maxi:1>"), B("min", "<FN:min:mini:1>")],
        [B("x"), B("y"), B("t"), B("n"), B("k"), B("∞", "∞")],
    ],
    "Komplex": [
        [B("i", kind="acc"), B("Re", "<FN:Re:re:1>"), B("Im", "<FN:Im:im:1>"), B("|z|", "<ABS>"),
         B("arg", "<FN:arg:arg:1>"), B("z̄", "<CONJ>")],
        [B("polar", "<POLAR>"), B("kart.", "<KART>"), B("r,φ→z", "<RPHI>"),
         B("zⁿ", "<POW>"), B("ⁿ√z", "<ROOTALL>"), B("1ⁿ√", "<RECIP>")],
        [B("e^(iφ)", "<EIPHI>"), B("a+bi", "<CART>"), B("√", "<SQRT>"),
         B("sin", "<FN:sin:sin:1>"), B("cos", "<FN:cos:cos:1>"), B("ln", "<FN:ln:ln:1>")],
        [B("(", kind="op"), B(")", kind="op"), B("π", "π"), B("e"), B("ans"),
         B("=", "<EQ>", "acc")],
    ],
    "Gleichungen": [
        [B("=", "<TPL:eq>", "acc"), B("<", "<TPL:lt>", "op"), B(">", "<TPL:gt>", "op"), B("≤", "<TPL:le>", "op"),
         B("≥", "<TPL:ge>", "op"), B("löse", "<TPL:solve>")],
        [B("System", "<TPL:sys>"), B("vereinf.", "<TPL:simp>"), B("expand", "<TPL:expd>"),
         B("faktor", "<TPL:fakt>"), B("kürzen", "<TPL:kurz>"), B("Partial", "<TPL:part>")],
        [B("Nullst.", "<TPL:nullst>"), B("einsetz", "<TPL:einz>"), B("nlöse", "<TPL:nlos>"),
         B("Poly÷", "<TPL:pdiv>"), B("Koeff.", "<TPL:koef>"), B("trigvf.", "<TPL:trig>")],
        [B("Extrema", "<TPL:extr>"), B("Wendep", "<TPL:wend>"), B("Tangente", "<TPL:tang>"),
         B("f(x)=", "<TPL:fdef>"), B("g(x)=", "<TPL:gdef>"), B("x")],
    ],
    "Analysis": [
        [B("∫", "<INT>", "acc"), B("∫ₐᵇ", "<INTD>", "acc"), B("d/dx", "<DER>"),
         B("d²/dx²", "<DER2>"), B("∂/∂x", "<PDER>"), B("∞", "∞")],
        [B("Σ", "<SUM>", "acc"), B("Π", "<PROD>", "acc"), B("lim", "<LIM>"),
         B("lim⁺", "<LIMP>"), B("lim⁻", "<LIMM>"), B("→", "<TPL:arr>", "op")],
        [B("Taylor", "<TPL:taylor>"), B("Reihe", "<TPL:reihe>"), B("DGL", "<TPL:dgl>"),
         B("Laplace", "<TPL:lap>"), B("L⁻¹", "<TPL:ilap>"), B("∇", "<TPL:nabla>")],
        [B("∫ num.", "<INTN>"), B("y(x)", "<FN:y:y:1>"), B("y′", "<TPL:yp>"),
         B("x"), B("y"), B("t")],
    ],
    "Matrix": [
        [B("Matrix", "<MAT>"), B("Vektor", "<VEC>"), B("det", "<DETM>"),
         B("A⁻¹", "<TPL:minv>"), B("Aᵀ", "<TPL:mtr>"), B("Rang", "<FN:rg:rang:1>")],
        [B("Spur", "<FN:tr:spur:1>"), B("λ", "<TPL:eigval>"), B("vλ", "<TPL:eigvec>"),
         B("LGS", "<TPL:lgs>"), B("RREF", "<FN:rref:rref:1>"), B("Kern", "<FN:ker:nullraum:1>")],
        [B("a·b", "<TPL:dot>"), B("a×b", "<TPL:cross>"), B("‖v‖", "<TPL:norm>"),
         B("∠", "<TPL:ang>"), B("E", "<TPL:ident>"), B("0", "<TPL:zero>")],
        [B("A"), B("B"), B("A·B", "<TPL:mmul>", "op"), B("A⁻¹", "<TPL:minv>", "op"),
         B("A=", "<TPL:aset>"), B("B=", "<TPL:bset>")],
    ],
    "Zahlen": [
        [B("ggT", "<FN:ggT:ggT:2>"), B("kgV", "<FN:kgV:kgV:2>"), B("mod", "<TPL:mod>"),
         B("Primf.", "<TPL:pf>"), B("prim?", "<TPL:ispr>"), B("nächste", "<TPL:nextp>")],
        [B("Teiler", "<TPL:teil>"), B("φ(n)", "<FN:φ:totient:1>"), B("Fib", "<TPL:fib>"),
         B("nCr", "<TPL:ncr>"), B("nPr", "<TPL:npr>"), B("modinv", "<TPL:minvm>")],
        [B("→Bin", "<TPL:tobin>"), B("→Hex", "<TPL:tohex>"), B("→Oct", "<TPL:tooct>"),
         B("→Basis", "<TPL:tobase>"), B("Basis→", "<TPL:frombase>"), B("Zufall", "<TPL:rnd>")],
        [B("Mittel", "<TPL:mean>"), B("Median", "<TPL:med>"), B("σ", "<FN:σ:stabw:1>"),
         B("σ²", "<FN:σ^2:varianz:1>"), B("Min", "<FN:min:minimum:1>"), B("Max", "<FN:max:maximum:1>")],
        [B("%", "<TPL:pct>"), B("Φ(x)", "<TPL:phiN>"), B("φ(x)", "<FN:φ:normpdf:1>"),
         B("Binom", "<TPL:binom>"), B("Poisson", "<TPL:pois>"), B("Σ Liste", "<TPL:suml>")],
    ],
}

HELP_TEXT = """\
QUANTUMATOR – KURZHILFE
═════════════════════════════════════
EINHEITEN (Reiter „Einheiten“, 16 Kategorien, Lupe = Suche)
 Kategorie antippen → Wert eingeben, Einheiten wählen, ⇅ tauscht, Kopieren übernimmt
 das Ergebnis. Es gelten Nachkommastellen, Dezimaltrenner und Vibration aus den
 Einstellungen (Rechnung intern immer volle double-Genauigkeit). EXP = Zehnerpotenz.

FORMELSCHREIBWEISE (mit den Symbol-Tasten oder direkt tippen)
 Integral      ∫ x² dx · ∫₀³ x² dx · ∫_{0}^{π} sin(x) dx · ∫∫ x*y dx dy
 Summe/Produkt ∑_{k=1}^{10} k² · ∑_{k=1}^{∞} 1/k² · ∏_{k=1}^{5} k
 Grenzwert     lim_{x→0} sin(x)/x · lim_{x→∞} 1/x · lim_{x→0+} 1/x
 Ableitung     d/dx x³ · d²/dx² sin(x) · ∂/∂x (x²·y)
 Wurzeln       √16 · √(x+1) · ∛27 · Betrag |x−2| · Potenzen x² xⁿ x^{n+1}
 Platzhalter □ → Taste ⇥ springt zum nächsten □, ◀ ▶ bewegen den Cursor
 Über dem Ergebnis steht die Eingabe als gesetzte Formel (Vorschau beim Tippen);
 Tippen auf die Formel schaltet zwischen Formel und Text um.

EINGABE
 • Enter = berechnen · ↑/↓ = Verlauf · Esc = Zeile löschen
 • Argumente trennt man mit  ;   z. B. ggT(12;18)
 • Dezimal „Komma“ an:  3,14 = 3.14 (dann ; als Trenner!)
 • Implizite Multiplikation:  2x, 3(x+1), 2pi, 5i
 • Potenz ^ · Fakultät !  · Rest %  · Grad-Zeichen 90°
 • Analysis-Funktionen (ableitung, integral …) und der Graph
   rechnen immer im Bogenmaß.
 • Ergebnisse sind exakt (Brüche, Wurzeln, π …) und
   zusätzlich numerisch (≈) – Stellenzahl oben einstellbar.
 • ans = letztes Ergebnis

BEISPIELE
 Grundrechnen   (1+2)^3/4 · 7! · sqrt(8) · 0,1+0,2
 Winkel         sin(30) (GRAD)  ·  umschalten oben: GRAD/RAD
 Komplex        (3+4i)*(1-2i) · wurzel(-4) · polar(3+4i)
                wurzeln(1;3) · exp(i*pi) · kart(2;60)
 Variablen      a=5 · b=a^2+1 · Name := Wert · vergiss a · vergiss alle
 Funktionen     f(x)=x^2+1 · f(3) · g(x;y)=x*y
 Gleichungen    x^2-4=0 · x^2+1=0 · sin(x)=0,5 · cos(x)=x
 Systeme        x+y=5; x-y=1   (oder 3 Gleichungen …)
 Ungleichung    x^2>4 · (x-1)(x+2)<=0
 Analysis       ableitung(x*sin(x);x) · integral(x^2;x;0;3)
                grenzwert(sin(x)/x;x;0) · summe(1/k^2;k;1;oo)
                taylor(exp(x);x;0;5) · laplace(sin(t);t;s)
 DGL            dgl(ableitung(y(x);x;2)+y(x)=0)
 Matrizen       A=matrix([[1;2];[3;4]]) · det(A) · inv(A)
                A*A · A^-1 · eigenwerte(A) · lgs(A;vektor(1;2))
 Zahlen         primfaktoren(360) · ggT(48;18) · binomial(5;2)
                hex(255) · vonbasis("FF";16) · fib(30)
 Statistik      mittel(1;2;3;4) · stabw(2;4;4;5) · normcdf(1)

GRAPH (Reiter „Graph“, jede Zeile = ein Objekt)
 Funktionen    f(x)=sin(x) · x^2-2 · y=sqrt(x) · g(x)=a*f(x)+1
               (Funktionen dürfen aufeinander aufbauen, f′(x) = Ableitung)
 Schieberegler a=2 legt einen an; jeder unbekannte Buchstabe (a, b, k …)
               wird automatisch ein Regler  ▶ = animieren, min/max änderbar
 Kurven        Kreis x^2+y^2=9 · Ellipse x^2/9+y^2/4=1 · x^3+y^3=6*x*y
               kreis((1;2);3) · x=3 (senkrechte Gerade)
 Parameter     (cos(t);sin(2*t));t=0..2*pi
 Polar         r=1+cos(t) · r=2*sin(3*t);t=0..2*pi
 Ungleichung   y>x^2 · x^2+y^2<=9 (Bereich wird gefärbt)
 Punkte        A=(1;2) · Strecke strecke(A;B) · gerade(A;B)
               polygon(A;B;(0;4))
 Fläche        flaeche(x^2;0;2) → Integral wird berechnet
 Analysis      ableitung(sin(x);x) · tangente(x^2;x;1) · integral(x^2;x)
 3D            z=sin(x)*cos(y) → Knopf „3D“ · 1 Finger = drehen · 2 Finger = zoomen und
               verschieben (unbegrenztes Koordinatensystem wie in 2D)
 Knöpfe        ⌂ einpassen · 1:1 gleiche Achsen · Gitter/Fein/Polar/Aus
               ◎ Nullstellen, Extrema, Schnittpunkte, Achsenabschnitte – für JEDE Art:
                 Funktion, Kreis/Implizit, Parameter, Polar, Strecke, Gerade, Polygon,
                 Ungleichung (Rand) und 3D (höchster/tiefster Punkt)
               ⌖ Spur: Finger entlang der Kurve – hält das nächste Objekt fest, zeigt
                 Koordinaten und Steigung (bei jeder Kurvenart; 3D: (x | y | z))
               ⤢ Vollbild
 Bedienung     Tippen = Koordinaten · Doppeltippen = einpassen
               Zwei Finger waagerecht/senkrecht = nur diese Achse zoomen
 Punkte mit ;  schreiben, z. B. (1;2); mit Dezimalkomma ist (1,2) ebenfalls ein Punkt.

FUNKTIONSLISTE (Auswahl)
 sin cos tan asin acos atan sinh cosh tanh … ln lg ld log(x;b) exp
 wurzel(x;n) betrag vorzeichen boden decke runde gamma erf zeta
 re im arg konj polar kart wurzeln einheitswurzeln
 loese nloese vereinfache expandiere faktorisiere kuerze
 partialbruch subs nullstellen extrema wendepunkte tangente
 ableitung integral limes limes_plus limes_minus summe produkt
 reihe taylor dgl laplace invlaplace gradient nint
 matrix vektor det inv transp rang spur rref nullraum
 eigenwerte eigenvektoren lgs skalar kreuz norm winkel
 ggT kgV rest modinv potmod istprim primfaktoren teiler totient
 fib binomial perm bin oct hex zubasis vonbasis zufall
 mittel median modus varianz stabw minimum maximum
 normpdf normcdf binompmf binomcdf poissonpmf prozent
Umlaut-freie Schreibweise (loese, kuerze …) geht immer.
"""




# ═════════════════════════════════════════════════════════════════════════
#  RECHENKERN wird im Hintergrund geladen (sympy braucht auf dem Handy einige Sekunden)
# ═════════════════════════════════════════════════════════════════════════
ENGINE, E, LOAD_ERR = None, None, None
READY = threading.Event()


def load_engine():
    global ENGINE, E, LOAD_ERR
    try:
        import engine as _e
        E = _e
        ENGINE = _e.Engine()
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
                for d in json.load(fh).get("defs", []):
                    ENGINE.evaluate(d)
        except Exception:
            pass
    except Exception as ex:
        LOAD_ERR = "Rechenkern konnte nicht geladen werden: %s" % ex
    finally:
        READY.set()


def vars_snapshot():
    out = []
    if ENGINE is None:
        return out
    for k, v in sorted(ENGINE.vars.items()):
        out.append({"kind": "v", "name": k, "text": ENGINE.one_line(v).replace("\n", " ")})
    for k, f in sorted(ENGINE.funcs.items()):
        out.append({"kind": "f", "name": k, "text": "%s(%s) = %s" % (
            k, ", ".join(p.name for p in f.params), ENGINE.one_line(f.expr))})
    return out


def save_defs():
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as fh:
            json.dump({"defs": list(ENGINE.defs.values())}, fh, ensure_ascii=False)
    except Exception:
        pass


def not_ready():
    READY.wait(180)
    if LOAD_ERR or ENGINE is None:
        return LOAD_ERR or "Der Rechenkern startet noch – bitte kurz warten."
    return None


def apply_settings(e, data):
    if "ang" in data:
        e.ang = data["ang"] if data["ang"] in ("deg", "rad", "gon") else "deg"
    else:
        e.ang = "deg" if data.get("deg", True) else "rad"
    e.decimal_comma = bool(data.get("dec", True))
    e.digits = max(4, min(120, int(data.get("digits", 15))))
    e.numfmt = data.get("numfmt", "norm") if data.get("numfmt") in ("norm", "fix", "sci", "eng") else "norm"
    e.basisn = bool(data.get("bn", False))


def run_engine(fn, timeout=60):
    box = {}

    def work():
        try:
            box["r"] = fn()
        except Exception as ex:
            box["r"] = {"kind": "err", "msg": str(ex) or type(ex).__name__, "extra": [], "vars": []}
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(timeout)
    return box.get("r") or {"kind": "err", "msg": "Zeitüberschreitung (%d s) – die Berechnung ist zu aufwendig." % timeout, "extra": [], "vars": []}


def eval_response(r):
    res = {"kind": r["kind"], "input": r.get("input", ""), "main": r.get("main", ""),
           "extra": [[a, b] for a, b in r.get("extra", [])], "msg": r.get("msg", ""),
           "tex": r.get("tex"), "itex": r.get("itex"), "alt": r.get("alt") or {}, "vars": vars_snapshot()}
    return res


def api_eval(data):
    err = not_ready()
    if err:
        return {"kind": "err", "msg": err, "extra": [], "vars": []}
    e = ENGINE
    apply_settings(e, data)
    r = run_engine(lambda: e.evaluate(str(data.get("text", ""))))
    res = eval_response(r)
    if r["kind"] == "assign":
        save_defs()
    return res


def api_calcvars(data):
    err = not_ready()
    if err:
        return {"vars": [], "msg": err}
    try:
        apply_settings(ENGINE, data)
        return {"vars": ENGINE.calc_vars(str(data.get("text", "")))}
    except Exception as ex:
        return {"vars": [], "msg": str(ex)}


def api_calc(data):
    err = not_ready()
    if err:
        return {"kind": "err", "msg": err, "extra": [], "vars": []}
    e = ENGINE
    apply_settings(e, data)
    return eval_response(run_engine(lambda: e.evaluate_with(str(data.get("text", "")), data.get("values", {}))))


def api_sheet(data):
    err = not_ready()
    if err:
        return {"error": err}
    e = ENGINE
    apply_settings(e, data)
    r = run_engine(lambda: e.sheet_eval(data.get("cells", {})), 45)
    return {"cells": r} if not (isinstance(r, dict) and r.get("kind") == "err") else {"error": r.get("msg")}


def api_generic(fn_name):
    def api(data):
        err = not_ready()
        if err:
            return {"error": err}
        e = ENGINE
        apply_settings(e, data)
        r = run_engine(lambda: getattr(e, fn_name)(data), 45)
        return r if not (isinstance(r, dict) and r.get("kind") == "err") else {"error": r.get("msg")}
    return api


def api_preview(data):
    if not READY.is_set() or ENGINE is None:
        return {"tex": None}
    ENGINE.decimal_comma = bool(data.get("dec", True))
    box = {}

    def work():
        box["t"] = ENGINE.preview_tex(str(data.get("text", "")))
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(5)
    return {"tex": box.get("t")}


def api_gparse(data):
    entries = [str(t) for t in data.get("entries", [])][:40]
    err = not_ready()
    if err:
        return {"results": [{"kind": "err", "msg": err} for _ in entries]}
    ENGINE.decimal_comma = bool(data.get("dec", True))
    box = {}

    def work():
        try:
            box["r"] = ENGINE.graph_batch(entries)
        except Exception as ex:
            box["r"] = [{"kind": "err", "msg": str(ex)} for _ in entries]
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(25)
    return {"results": box.get("r") or [{"kind": "err", "msg": "Zeitüberschreitung beim Analysieren."} for _ in entries]}


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype):
        b = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        p = self.path.split("?")[0]
        if p in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif p == "/api/ready":
            self._send(200, json.dumps({"ready": READY.is_set(), "error": LOAD_ERR}), "application/json")
        elif p == "/api/state":
            self._send(200, json.dumps({"vars": vars_snapshot()}), "application/json")
        else:
            self._send(404, "Nicht gefunden", "text/plain; charset=utf-8")

    def do_POST(self):
        try:
            ln = int(self.headers.get("Content-Length", "0"))
            data = json.loads(self.rfile.read(ln).decode("utf-8") or "{}")
            if self.path == "/api/eval":
                out = api_eval(data)
            elif self.path == "/api/preview":
                out = api_preview(data)
            elif self.path == "/api/calcvars":
                out = api_calcvars(data)
            elif self.path == "/api/calc":
                out = api_calc(data)
            elif self.path == "/api/stat":
                out = api_generic("stat_analyze")(data)
            elif self.path == "/api/table":
                out = api_generic("table_eval")(data)
            elif self.path == "/api/sheet":
                out = api_sheet(data)
            elif self.path == "/api/gparse":
                out = api_gparse(data)
            else:
                return self._send(404, "{}", "application/json")
            self._send(200, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")
        except Exception as ex:
            self._send(200, json.dumps({"kind": "err", "msg": str(ex), "extra": [], "vars": []}),
                       "application/json; charset=utf-8")


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    srv, port = None, 5000
    ports = [5000] if ON_ANDROID else range(8765, 8785)
    for port in ports:
        try:
            srv = Server(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    if srv is None:
        print("Kein freier Port gefunden.")
        sys.exit(1)
    threading.Thread(target=load_engine, daemon=True).start()
    url = "http://127.0.0.1:%d" % port
    print("\n  QUANTUMATOR läuft (offline, nur auf diesem Gerät): %s\n" % url)
    if not ON_ANDROID:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nBeendet.")


PAGE_TEMPLATE = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover">
<meta name="theme-color" content="#ffffff" id="themecolor">
<title>Quantumator</title>
<style>
:root{--bg:#FFFFFF;--bg2:#FFF9E8;--card:#FFFFFF;--line:#C9A227;--line2:#EBDDAA;--text:#2A2413;--dim:#8C7B43;--pat:#F7EFD6;--dot:#EBD98F;
--inbg:#FFFEFA;--knum:#FFFFFF;--kfn:#FFF8E0;--kop:#FCEEBF;--kacc:#D4AF37;--kacc2:#B8901A;--kaccfg:#FFFFFF;--kdel:#FDE9E5;--kdelfg:#B3261E;
--sel:#F8E7A6;--err:#B3261E;--g1:#E8C547;--g2:#A97F14;--glow:0 6px 22px rgba(201,162,39,.16);--kshadow:0 2px 5px rgba(120,95,20,.10);
--p0:#B8860B;--p1:#1F6FEB;--p2:#C0392B;--p3:#2E7D32;--p4:#8E44AD;--p5:#00897B;--p6:#E67E22;--p7:#6D4C41}
[data-theme=dark]{--bg:#03050A;--bg2:#070C16;--card:#09101C;--line:#2F7BFF;--line2:#1B3A73;--text:#E6EEFF;--dim:#7F95C0;--pat:#0A1424;--dot:#16305C;
--inbg:#050911;--knum:#0B1423;--kfn:#0E1B33;--kop:#12274C;--kacc:#3B87FF;--kacc2:#2262D6;--kaccfg:#FFFFFF;--kdel:#2A0F14;--kdelfg:#FF7B7B;
--sel:#173A78;--err:#FF7B7B;--g1:#7DBBFF;--g2:#2F7BFF;--glow:0 0 0 1px rgba(47,123,255,.10),0 8px 28px rgba(47,123,255,.14);--kshadow:0 2px 6px rgba(0,0,0,.5);
--p0:#4DA3FF;--p1:#FFD166;--p2:#FF7B7B;--p3:#4ADE80;--p4:#C792EA;--p5:#2DD4BF;--p6:#FB923C;--p7:#F472B6}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;height:100%;background:var(--bg);color:var(--text);font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;overscroll-behavior:none;-webkit-user-select:none;user-select:none}
body,header,.frame,.inner,.key,.btn,.tab,#result,#inp,nav,.sheet,.seg button{transition:background-color .4s ease,border-color .4s ease,color .4s ease,box-shadow .4s ease}
.pattern{background-color:var(--bg);background-image:linear-gradient(45deg,var(--pat) 1px,transparent 1px),linear-gradient(-45deg,var(--pat) 1px,transparent 1px),radial-gradient(var(--dot) 1.3px,transparent 1.8px);background-size:16px 16px}
#app{display:flex;flex-direction:column;height:100dvh;padding-top:env(safe-area-inset-top);background:linear-gradient(180deg,var(--bg) 0%,var(--bg2) 100%)}
header{padding:9px 12px;border-bottom:2px solid var(--line);box-shadow:var(--glow)}
.hrow{display:flex;align-items:center;justify-content:space-between;gap:8px}
.brand{display:flex;align-items:center;gap:9px;background:var(--bg);border:1.5px solid var(--line);border-radius:14px;padding:5px 14px 5px 8px;box-shadow:var(--glow)}
.brand svg{display:block}
.brand b{display:block;font-size:17px;letter-spacing:2.4px;color:var(--line);font-weight:800}
.brand small{display:block;font-size:9px;color:var(--dim);letter-spacing:.4px;margin-top:1px}
.tools{display:flex;gap:6px;background:var(--card);border:1.5px solid var(--line);border-radius:14px;padding:4px;box-shadow:var(--glow)}
.tool{min-width:38px;height:34px;border:0;border-radius:10px;background:transparent;color:var(--text);font-weight:800;font-size:12px;display:grid;place-items:center;touch-action:manipulation;transition:transform .12s,background-color .2s}
.tool:active{transform:scale(.9);background:var(--sel)}
.tool.pill{background:var(--kacc);color:var(--kaccfg);padding:0 11px}
.tool svg{width:19px;height:19px;stroke:currentColor;fill:none;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
main{flex:1;overflow:auto;padding:10px 10px 4px;-webkit-overflow-scrolling:touch;scrollbar-width:none}
main::-webkit-scrollbar{display:none}
.view{display:none}
.view.on{display:block;animation:up .32s cubic-bezier(.2,.85,.25,1)}
@keyframes up{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}
.frame{border:1.5px solid var(--line);padding:8px;border-radius:20px;margin-bottom:10px;box-shadow:var(--glow)}
.inner{background:var(--card);border:1px solid var(--line2);padding:10px;border-radius:14px}
.irow{display:flex;align-items:center;gap:7px}
.prompt{color:var(--line);font:800 24px ui-monospace,Menlo,Consolas,monospace}
#inp{flex:1;min-width:0;font:21px ui-monospace,Menlo,Consolas,monospace;background:var(--inbg);color:var(--text);border:1.5px solid var(--line2);border-radius:12px;padding:11px 10px;outline:none;caret-color:var(--line);-webkit-user-select:text;user-select:text}
#inp:focus{border-color:var(--line);box-shadow:0 0 0 3px color-mix(in srgb,var(--line) 18%,transparent)}
.kb{width:42px;height:44px;border:1.5px solid var(--line2);background:var(--card);color:var(--text);border-radius:12px;font-size:19px;touch-action:manipulation;transition:transform .12s}
.kb:active{transform:scale(.9)}
#status{font-size:11px;color:var(--dim);margin:7px 3px 6px}
#result{background:var(--inbg);border:1px solid var(--line2);border-radius:12px;padding:10px;max-height:31vh;min-height:92px;overflow:auto;-webkit-user-select:text;user-select:text}
#result>*{animation:up .3s cubic-bezier(.2,.85,.25,1) both}
#result pre{margin:0;font:13px/1.3 ui-monospace,Menlo,Consolas,monospace;white-space:pre;overflow-x:auto}
#result .main{font-weight:800;margin:3px 0;color:var(--text)}
#result .echo{font-size:11px;color:var(--dim);font-family:ui-monospace,Menlo,monospace;word-break:break-all}
#result .lab{font-size:10.5px;font-weight:800;letter-spacing:.8px;color:var(--line);margin-top:9px;text-transform:uppercase}
#result .err{color:var(--err)}#result .errh{color:var(--err);font-weight:800;font-size:19px}
.ex{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.ex-t{font-size:11px;color:var(--dim);font-weight:700;letter-spacing:.6px}
.xchip{border:1px solid var(--line2);background:var(--kfn);color:var(--text);border-radius:999px;padding:7px 12px;font:12px ui-monospace,Menlo,monospace;touch-action:manipulation;transition:transform .12s}
.xchip:active{transform:scale(.94)}
.actions{display:flex;gap:7px;margin-top:8px}
.btn{flex:1;border:1px solid var(--line2);background:var(--kfn);color:var(--text);font-weight:700;font-size:12px;padding:11px 6px;border-radius:12px;touch-action:manipulation;transition:transform .12s,background-color .3s}
.btn:active{transform:scale(.95)}
.btn.del{background:var(--kdel);color:var(--kdelfg)}
.btn.acc{background:linear-gradient(135deg,var(--kacc),var(--kacc2));color:var(--kaccfg);border-color:var(--kacc)}
.tabs{display:flex;gap:5px;overflow-x:auto;padding:1px 1px 8px;scrollbar-width:none;scroll-behavior:smooth}
.tabs::-webkit-scrollbar{display:none}
.tab{flex:0 0 auto;border:1px solid var(--line2);background:var(--bg);color:var(--dim);font-weight:700;font-size:12px;padding:9px 14px;border-radius:999px;touch-action:manipulation}
.tab.on{background:linear-gradient(135deg,var(--kacc),var(--kacc2));color:var(--kaccfg);border-color:var(--kacc);box-shadow:var(--kshadow)}
.pad{display:none;grid-template-columns:repeat(6,1fr);gap:6px}
.pad.on{display:grid;animation:padin .26s cubic-bezier(.2,.85,.25,1) both}
@keyframes padin{from{opacity:0;transform:translateX(calc(var(--dir,1)*22px))}to{opacity:1;transform:none}}
.key{min-height:50px;border:1px solid var(--line2);border-radius:14px;font-weight:700;font-size:18px;color:var(--text);padding:2px;touch-action:manipulation;line-height:1.1;box-shadow:var(--kshadow);transition:transform .09s ease,background-color .25s,box-shadow .09s,border-color .4s}
.key.s{font-size:11.5px}
.key:active,.key.pr{transform:scale(.92);box-shadow:none;border-color:var(--line);filter:brightness(.96)}
.k-num{background:var(--knum)}.k-fn{background:var(--kfn)}.k-op{background:var(--kop)}
.k-acc{background:linear-gradient(135deg,var(--kacc),var(--kacc2));color:var(--kaccfg);border-color:var(--kacc)}.k-del{background:var(--kdel);color:var(--kdelfg)}
nav{position:relative;display:flex;margin:6px 10px calc(8px + env(safe-area-inset-bottom));background:var(--card);border:1.5px solid var(--line);border-radius:20px;box-shadow:var(--glow);overflow:hidden}
nav .ind{position:absolute;top:0;bottom:0;left:0;width:calc(100% / 6);background:linear-gradient(135deg,var(--kacc),var(--kacc2));border-radius:18px;transition:transform .38s cubic-bezier(.3,1.25,.5,1)}
nav button{position:relative;flex:1;border:0;background:transparent;color:var(--dim);padding:8px 0 7px;font-size:10.5px;font-weight:700;transition:color .25s;touch-action:manipulation}
nav button svg{display:block;margin:0 auto 2px;width:21px;height:21px;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
nav button.on{color:var(--kaccfg)}
.list{list-style:none;margin:0;padding:0}
.list li{display:flex;gap:8px;align-items:center;border:1px solid var(--line2);background:var(--inbg);border-radius:12px;padding:11px;margin-bottom:6px;font:13px ui-monospace,Menlo,Consolas,monospace;word-break:break-all;animation:up .3s both;transition:transform .12s}
.list li:active{transform:scale(.98)}
.list li span{flex:1}.list li small{color:var(--dim)}
.list li .x{border:1px solid var(--line2);background:var(--kdel);color:var(--kdelfg);border-radius:10px;padding:7px 11px;font-weight:800}
.empty{color:var(--dim);font-size:13px;padding:16px;text-align:center}

.gwrap{position:relative}
.gbar{display:flex;gap:6px;overflow-x:auto;padding-bottom:8px;scrollbar-width:none}
.gbar::-webkit-scrollbar{display:none}
.gb{flex:0 0 auto;min-width:42px;height:38px;border:1px solid var(--line2);background:var(--kfn);color:var(--text);border-radius:12px;font-weight:800;font-size:12px;padding:0 11px;touch-action:manipulation;transition:transform .12s,background-color .25s}
.gb:active{transform:scale(.92)}
.gb.on{background:linear-gradient(135deg,var(--kacc),var(--kacc2));color:var(--kaccfg);border-color:var(--kacc)}
.gb.fsonly{display:none}
#cv{width:100%;height:46vh;display:block;background:var(--inbg);border:1px solid var(--line2);border-radius:14px;touch-action:none;cursor:crosshair}
#gtip{position:absolute;pointer-events:none;background:var(--card);color:var(--text);border:1.5px solid var(--line);border-radius:10px;padding:5px 10px;font:700 12px ui-monospace,Menlo,monospace;opacity:0;transition:opacity .18s;white-space:nowrap;box-shadow:var(--glow);z-index:3}
#galg{margin-top:10px}
.arow{display:flex;align-items:center;gap:7px;margin-bottom:6px}
.adot{width:30px;height:30px;border-radius:50%;border:2.5px solid var(--line);flex:0 0 auto;padding:0;transition:transform .12s,background-color .25s}
.adot:active{transform:scale(.85)}
.ain{flex:1;min-width:0;font:15px ui-monospace,Menlo,Consolas,monospace;background:var(--inbg);color:var(--text);border:1.5px solid var(--line2);border-radius:12px;padding:10px;outline:none;-webkit-user-select:text;user-select:text}
.ain:focus{border-color:var(--line)}
.adel{width:34px;height:34px;flex:0 0 auto;border:1px solid var(--line2);background:var(--kdel);color:var(--kdelfg);border-radius:10px;font-weight:800}
.aerr{font-size:11px;color:var(--err);margin:-2px 0 8px 37px}
.ainfo{font-size:11px;color:var(--dim);margin:-2px 0 8px 37px}
.slrow{border:1px solid var(--line2);background:var(--inbg);border-radius:12px;padding:8px 10px;margin-bottom:7px}
.sltop{display:flex;align-items:center;gap:9px}
.sltop input[type=range]{flex:1;min-width:0;accent-color:var(--line)}
.sln{font:800 16px ui-monospace,Menlo,monospace;color:var(--line);min-width:18px}
.slv{font:700 12px ui-monospace,Menlo,monospace;min-width:48px;text-align:right}
.slp{width:36px;height:32px;border:0;border-radius:10px;background:linear-gradient(135deg,var(--kacc),var(--kacc2));color:var(--kaccfg);font-weight:800}
.slrow2{display:flex;align-items:center;gap:6px;margin-top:6px;color:var(--dim)}
.slmm{width:62px;font:12px ui-monospace,Menlo,monospace;background:var(--card);color:var(--text);border:1px solid var(--line2);border-radius:8px;padding:5px}
.mk-wrap{display:flex;gap:5px;overflow-x:auto;padding:8px 0 2px;scrollbar-width:none}
.mk-wrap::-webkit-scrollbar{display:none}
.mk{flex:0 0 auto;min-width:38px;height:36px;border:1px solid var(--line2);background:var(--kfn);color:var(--text);border-radius:10px;font:700 14px ui-monospace,Menlo,monospace;padding:0 9px;touch-action:manipulation}
.mk:active{background:var(--sel)}
body.gfs header,body.gfs nav{display:none}
body.gfs #v-graph .gwrap{position:fixed;inset:0;z-index:30;background:var(--bg)}
body.gfs #cv{height:100%;border-radius:0;border:0}
body.gfs .gbar{position:absolute;top:calc(8px + env(safe-area-inset-top));left:8px;right:8px;z-index:2;padding-bottom:0}
body.gfs .gb{background:color-mix(in srgb,var(--card) 88%,transparent);backdrop-filter:blur(6px)}
body.gfs .gb.on{background:linear-gradient(135deg,var(--kacc),var(--kacc2))}
body.gfs .gb.fsonly{display:block}
body.gfs #galg{position:fixed;left:0;right:0;bottom:0;max-height:58vh;overflow:auto;z-index:31;margin:0;background:var(--card);border-top:2px solid var(--line);border-radius:22px 22px 0 0;padding:14px 12px calc(14px + env(safe-area-inset-bottom));transform:translateY(105%);transition:transform .42s cubic-bezier(.2,.9,.25,1);box-shadow:0 -10px 40px rgba(0,0,0,.3)}
body.gfs.alg #galg{transform:none}

#preview{display:none;margin:8px 2px 0;padding:8px 12px;border:1px dashed var(--line2);border-radius:12px;background:var(--inbg);font-size:20px;overflow-x:auto;color:var(--text);animation:up .25s both}
.echoTex{font-size:15px;color:var(--dim);overflow-x:auto;margin-bottom:2px}
.resTex{overflow-x:auto;padding:4px 0;color:var(--text);cursor:pointer}
.atex{margin:-2px 0 7px 37px;font-size:16px;overflow-x:auto;color:var(--text)}
.tex{display:inline-block;white-space:nowrap;font-family:"Cambria Math","STIX Two Math","Latin Modern Math","Noto Serif",Georgia,"Times New Roman",serif;line-height:1.3;vertical-align:middle;-webkit-user-select:text;user-select:text}
.tex i{font-style:italic}.tex .mr{font-style:normal}
.tex .mo{margin:0 .22em}.tex .mu{margin:0 .04em 0 .02em}.tex .mt{font-family:system-ui,sans-serif;font-size:.8em}
.tex .sp{display:inline-block;width:.17em}
.tex .mf{display:inline-flex;flex-direction:column;align-items:center;vertical-align:middle;margin:0 .14em;text-align:center;line-height:1.2}
.tex .mfn{padding:0 .22em .12em;border-bottom:1.4px solid currentColor}
.tex .mfd{padding:.12em .22em 0}
.tex .mf.nob .mfn{border-bottom:0}
.tex .msp{display:inline-block;font-size:.72em;line-height:1.15;vertical-align:.7em;margin-left:.05em}
.tex .msp.big{vertical-align:1em}
.tex .msbn{display:inline-block;font-size:.72em;line-height:1.15;vertical-align:-.45em;margin-left:.05em}
.tex .mss{display:inline-flex;flex-direction:column;vertical-align:middle;font-size:.72em;line-height:1.2;margin-left:.05em}
.tex .msq{display:inline-grid;grid-template-columns:auto .9em auto;grid-template-rows:auto 1fr;vertical-align:middle;margin:0 .06em}
.tex .msi{grid-column:1;grid-row:1;align-self:start;justify-self:end;font-size:.55em;line-height:1;margin:0 -.6em 0 0;position:relative;z-index:1}
.tex .msr{grid-column:2;grid-row:1 / 3;display:block;width:100%;height:100%;min-height:1.25em;overflow:visible}
.tex .msb{grid-column:3;grid-row:1 / 3;border-top:1.4px solid currentColor;padding:.12em .12em 0 .06em;display:flex;align-items:center}
.tex .fnn{margin-right:.06em}
.tex .mov{display:inline-block;border-top:1.4px solid currentColor;padding:.12em .06em 0;line-height:1.1}
.tex .mcv{white-space:nowrap}
.tex .mpw{display:inline-block}
.tex .mdot{margin:0 .08em}
.tex .marr{font-size:.6em;margin:0 .28em;vertical-align:.12em}
.tex .ghost{display:inline-block;box-sizing:border-box;width:.6em;height:.92em;vertical-align:-.1em;border:1.5px dotted currentColor;border-radius:3px;opacity:.4}
.tex .marrl{display:inline-flex;flex-direction:column;align-items:stretch;vertical-align:middle;margin:0 .22em;font-size:.55em;line-height:1;white-space:nowrap}
.tex .marrt{text-align:center;padding:0 .25em .12em}
.tex .marrb{display:block;height:.8em;position:relative}
.tex .marrb::before{content:"";position:absolute;left:0;right:.1em;top:50%;border-top:1.2px solid currentColor}
.tex .marrb::after{content:"";position:absolute;right:0;top:50%;margin-top:-.3em;border-left:.5em solid currentColor;border-top:.3em solid transparent;border-bottom:.3em solid transparent}
.tex .mrows{display:inline-flex;flex-direction:column;align-items:flex-start;vertical-align:middle;gap:.1em}
.tex .msys .dl{width:.5em}
.tex .eint{display:inline-flex;align-items:stretch;vertical-align:middle;margin:0 .06em}
.tex .eis0{display:inline-flex;align-items:stretch}
.tex .eisg{flex:0 0 auto;width:.5em;min-height:1.9em;align-self:stretch;overflow:visible}
.tex .eis{display:inline-flex;flex-direction:column;justify-content:space-between;font-size:.68em;margin-left:.06em;line-height:1.1;align-self:stretch}
.tex .eis>span:last-child{margin-left:-.22em}
.tex .eib{display:inline-flex;align-items:center;padding:0 .14em}
.tex .mdx{font-style:normal;margin-left:.1em}
.tex .prm{display:inline-block;font-size:1.15em;line-height:1;vertical-align:.12em;margin-left:.02em}
.tex .ebig .mup,.tex .ebig .mdn{font-size:.6em;line-height:1.15;white-space:nowrap}
.tex .ebig .mup{margin-bottom:.1em}
.tex .ebig .mdn{margin-top:.1em}
.tex .esg{display:block;width:1.05em;height:1.55em;overflow:visible}
.tex .esg.esm{display:inline-block;width:.62em;height:.95em;vertical-align:-.12em;margin-right:.1em}
.mfbox .mtb td{padding:.07em .4em}
.tex .mvec{position:relative;display:inline-block}
.tex .mvec::before{content:"";position:absolute;left:.02em;right:.06em;top:.1em;border-top:1.2px solid currentColor}
.tex .mvec::after{content:"";position:absolute;right:0;top:.1em;margin-top:-.15em;border-left:.22em solid currentColor;border-top:.15em solid transparent;border-bottom:.15em solid transparent}
.tex .mbin{display:inline-flex;flex-direction:column;align-items:center;gap:.14em;vertical-align:middle}
.tex .mtil{position:relative;display:inline-block}
.tex .mtil::before{content:"~";position:absolute;left:0;right:0;top:-.42em;text-align:center;font-size:.8em;line-height:1}
.tex .esg.esl{width:.78em;height:1.2em;vertical-align:-.2em;margin-right:.12em}
.tex .mcal{font-family:"Cambria Math","STIX Two Math","Noto Sans Math","Noto Sans Symbols",serif;font-style:normal;margin-right:.04em}
.tex .mbig{display:inline-flex;flex-direction:column;align-items:center;vertical-align:middle;margin:0 .12em}
.tex .mbig .mop{font-size:1.7em;line-height:1}
.tex .mbig .mup,.tex .mbig .mdn{font-size:.68em;line-height:1.15}
.tex .mint{display:inline-flex;align-items:center;vertical-align:middle;margin-right:.1em}
.tex .mi{font-size:2.1em;line-height:1;font-weight:200;transform:scaleX(.8)}
.tex .mis{display:inline-flex;flex-direction:column;justify-content:space-between;font-size:.68em;margin-left:-.35em;min-height:2.6em;line-height:1.1}
.tex .mp{display:inline-flex;align-items:stretch;vertical-align:middle}
.tex .mpc{align-self:center}
.tex .dl{flex:0 0 auto;width:.46em;min-height:1.3em;align-self:stretch;overflow:visible}
.tex .dl.thin{width:.3em}
.tex .mtb{border-collapse:collapse;margin:0 .15em;display:inline-table;vertical-align:middle}
.tex .mtb td{padding:.12em .5em;text-align:center}
.tex .mtb.l td{text-align:left}
.tex .mov{border-top:1.3px solid currentColor}
.tex .mac{display:inline-flex;flex-direction:column;align-items:center;line-height:1}.tex .mah{font-size:.7em;line-height:.6}
pre.help{font:12px/1.45 ui-monospace,Menlo,Consolas,monospace;white-space:pre-wrap;margin:0;background:var(--inbg);border:1px solid var(--line2);border-radius:12px;padding:12px;-webkit-user-select:text;user-select:text}
.back{position:fixed;inset:0;background:rgba(0,0,0,.45);opacity:0;pointer-events:none;transition:opacity .3s;z-index:20}
.back.on{opacity:1;pointer-events:auto}
.sheet{position:fixed;left:0;right:0;bottom:0;z-index:21;background:var(--card);border-top:2px solid var(--line);border-radius:24px 24px 0 0;padding:14px 16px calc(20px + env(safe-area-inset-bottom));transform:translateY(105%);transition:transform .42s cubic-bezier(.2,.9,.25,1);box-shadow:0 -10px 40px rgba(0,0,0,.25)}
.sheet.on{transform:none}
.grab{width:42px;height:4px;border-radius:2px;background:var(--line2);margin:0 auto 12px}
.sheet h3{margin:0 0 10px;font-size:15px;color:var(--line);letter-spacing:1.5px}
.srow{margin-bottom:12px}
.srow label{display:block;font-size:11px;font-weight:700;color:var(--dim);margin-bottom:5px;letter-spacing:.5px}
.seg{display:flex;gap:4px;background:var(--inbg);border:1px solid var(--line2);border-radius:12px;padding:3px;overflow-x:auto;scrollbar-width:none}
.seg button{flex:1 0 auto;border:0;background:transparent;color:var(--text);font-weight:700;font-size:12.5px;padding:9px 12px;border-radius:9px;touch-action:manipulation}
.seg button.on{background:linear-gradient(135deg,var(--kacc),var(--kacc2));color:var(--kaccfg)}
.ver{font-size:10px;color:var(--dim);text-align:center;margin-top:6px}
#splash{position:fixed;inset:0;z-index:50;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;transition:opacity .6s ease,visibility .6s}
#splash.hide{opacity:0;visibility:hidden}
#splash .lg{width:96px;height:96px;filter:drop-shadow(0 0 18px color-mix(in srgb,var(--line) 45%,transparent))}
#splash .ring{transform-origin:22px 22px;animation:spin 2.4s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
#splash b{font-size:26px;letter-spacing:6px;color:var(--line);font-weight:800}
#splash small{color:var(--dim);font-size:12px;letter-spacing:1px;animation:pulse 1.4s ease-in-out infinite}
@keyframes pulse{50%{opacity:.35}}

.uhead{display:flex;gap:8px;align-items:center;margin-bottom:8px}.uhead .tabs{flex:1;padding-bottom:0;min-width:0}
#usq{width:100%;font:16px system-ui;background:var(--inbg);color:var(--text);border:1.5px solid var(--line2);border-radius:12px;padding:11px;outline:none;margin-bottom:8px;-webkit-user-select:text;user-select:text}
#usq:focus{border-color:var(--line)}
.ucards{display:grid;grid-template-columns:repeat(2,1fr);gap:8px}
.ucard{display:flex;align-items:center;gap:10px;text-align:left;border:1.5px solid color-mix(in srgb,var(--line) 60%,transparent);background:var(--card);color:var(--text);border-radius:16px;padding:9px 10px;touch-action:manipulation;transition:transform .12s,border-color .25s,background-color .25s;min-width:0}
.ucard:active{transform:scale(.97)}
.ucard.on{border-color:var(--line);background:color-mix(in srgb,var(--kacc) 14%,var(--card))}
.ucard .bd{flex:0 0 auto;min-width:42px;height:42px;padding:0 4px;border-radius:12px;display:grid;place-items:center;background:linear-gradient(135deg,var(--kacc),var(--kacc2));color:var(--kaccfg);font:800 12px ui-monospace,Menlo,Consolas,monospace}
.ucard b{display:block;font-size:14px;line-height:1.2}.ucard small{color:var(--dim);font-size:11px}
.uhd{font-size:15px;color:var(--line);letter-spacing:.8px;margin-bottom:8px}
.ubox{border:1.5px solid color-mix(in srgb,var(--line) 60%,transparent);background:var(--card);border-radius:16px;padding:10px}
.urow{display:flex;gap:7px;align-items:center}
#uin{flex:1;min-width:0;font:700 24px ui-monospace,Menlo,Consolas,monospace;background:var(--inbg);color:var(--text);border:1.5px solid var(--line2);border-radius:12px;padding:10px;outline:none;-webkit-user-select:text;user-select:text}
#uin:focus{border-color:var(--line)}
.ubtn{flex:0 0 auto;min-width:44px;height:46px;border:1px solid var(--line2);background:var(--kfn);color:var(--text);border-radius:12px;font-weight:800;font-size:12px;touch-action:manipulation;transition:transform .12s}
.ubtn:active{transform:scale(.92)}
.usel{width:100%;margin-top:8px;font:600 15px system-ui;background-color:var(--inbg);color:var(--text);border:1.5px solid var(--line2);border-radius:12px;padding:11px 34px 11px 11px;outline:none;-webkit-appearance:none;appearance:none;background-image:linear-gradient(45deg,transparent 50%,var(--line) 50%),linear-gradient(135deg,var(--line) 50%,transparent 50%);background-position:calc(100% - 19px) 50%,calc(100% - 13px) 50%;background-size:6px 6px,6px 6px;background-repeat:no-repeat}
.usel:focus{border-color:var(--line)}
.uswap{display:block;width:60%;margin:8px auto;flex:none}
.uout{flex:1;min-width:0;font:700 24px ui-monospace,Menlo,Consolas,monospace;overflow-x:auto;white-space:nowrap;padding:8px 2px;-webkit-user-select:text;user-select:text}
.uout small{font:600 13px system-ui;color:var(--dim);margin-left:8px}
.ucopy{flex:0 0 auto;padding:12px 14px}
.uinfo{font-size:11.5px;color:var(--dim);margin:8px 3px 0;min-height:15px}
@media (min-width:900px){.ucards{grid-template-columns:repeat(3,1fr)}}

/* ===== Layout: Hochformat (Standard) – alles auf einem Bildschirm, ohne Scrollen ===== */
html,body{overflow-x:hidden}
#app{max-width:100vw;overflow:hidden}
header{padding:5px 8px}
.hrow{flex-wrap:nowrap;min-width:0;gap:6px}
.brand{padding:3px 10px 3px 6px;gap:7px;min-width:0;flex:0 1 auto}.brand svg{width:30px;height:30px;flex:0 0 auto}
.brand b{font-size:clamp(14px,2.3vmin,21px);letter-spacing:1.5px;white-space:nowrap}.brand small{display:none}
.tools{padding:3px;gap:3px;flex:0 0 auto}.tool{height:30px;min-width:34px;font-size:11.5px}.tool svg{width:17px;height:17px}
main{display:flex;flex-direction:column;padding:6px 8px 2px;overflow-x:hidden}
.frame{padding:5px;margin-bottom:6px;border-radius:16px}.inner{padding:7px;border-radius:12px}
#v-calc.on{display:flex;flex-direction:column;flex:1 1 auto;min-height:0}
#v-calc .dsp{flex:0 1 auto;min-height:0;display:flex}
#v-calc .dsp>.inner{flex:1;display:flex;flex-direction:column;min-height:0}
#v-calc .kp{flex:1 1 0;min-height:0;display:flex;margin-bottom:2px}
#v-calc .kp>.inner{flex:1;display:flex;flex-direction:column;min-height:0;padding:5px}
#inp{font-size:clamp(17px,4.6vw,26px);padding:7px 9px}.kb{width:38px;height:38px;font-size:17px;flex:0 0 auto}.prompt{font-size:20px}
#preview{margin:5px 1px 0;padding:4px 10px;font-size:clamp(14px,4vw,20px);max-height:54px;flex:0 0 auto}
#status{margin:4px 3px;font-size:10px;flex:0 0 auto}
#result{flex:1 1 auto;min-height:40px;max-height:22vh;padding:6px 9px}
#result .main{margin:1px 0}
.actions{margin-top:5px;gap:5px;flex:0 0 auto}.btn{padding:7px 4px;font-size:clamp(10.5px,2.9vw,13px);border-radius:10px}
#ktabs{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:3px;overflow:visible;padding:0 0 4px;flex:0 0 auto}
#ktabs .tab{padding:6px 0;font-size:clamp(10px,2.9vw,13px);text-align:center;min-width:0;overflow:hidden;white-space:nowrap;border-radius:999px}
.tab .ts{display:none}
@media (max-width:999px){#ktabs .tf{display:none}#ktabs .ts{display:inline}}
#kpads{flex:1;display:flex;flex-direction:column;min-height:0}
.pad{grid-template-columns:repeat(6,minmax(0,1fr))}
.pad.on{flex:1;min-height:0;grid-auto-rows:minmax(0,1fr);gap:4px}
.key{min-height:0;min-width:0;padding:0 1px;overflow:hidden;font-size:clamp(15px,4.6vw,24px);border-radius:11px}
.key.s{font-size:clamp(9.5px,2.9vw,14px);letter-spacing:-.2px}
nav{margin:3px 8px calc(5px + env(safe-area-inset-bottom));border-radius:16px}
nav button{padding:5px 0 4px;font-size:10px}nav button svg{width:18px;height:18px;margin-bottom:1px}
nav .ind{border-radius:14px;transform:translateX(calc(var(--i,0) * 100%))}
.ucards{grid-template-columns:repeat(2,minmax(0,1fr))}
.uhead .tabs,#usubs,.gbar{flex-wrap:wrap;overflow:visible}
.sheet{max-height:92dvh;overflow:auto}
@media (max-height:640px){#status{display:none}#result .echo,.echoTex{display:none}}
@media (max-width:380px){.brand b{letter-spacing:.8px}.brand{padding-right:7px}.tool{min-width:30px}}

/* ===== Layout: Querformat – derselbe Bildschirm, breiter angeordnet (keine zweite Seite daneben) ===== */
@media (orientation:landscape) and (min-width:520px){
 #app{display:grid;grid-template-columns:auto minmax(0,1fr);grid-template-rows:auto minmax(0,1fr);height:100dvh;padding-left:env(safe-area-inset-left);padding-right:env(safe-area-inset-right)}
 header{grid-column:1/3;grid-row:1;padding:3px 8px}
 .brand{padding:2px 9px 2px 5px}.brand svg{width:24px;height:24px}.brand b{font-size:clamp(13px,3vh,19px)}
 .tool{height:26px;min-width:32px}.tools{padding:2px}
 main{grid-column:2;grid-row:2;min-height:0;padding:6px 8px 4px 4px}
 nav{grid-column:1;grid-row:2;flex-direction:column;width:60px;margin:6px 0 6px 8px;align-self:stretch}
 nav button{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:2px 0;font-size:9px}
 nav button svg{width:20px;height:20px;margin:0 0 1px}
 nav .ind{left:0;right:0;top:0;bottom:auto;width:100%;height:calc(100% / 6);transform:translateY(calc(var(--i,0) * 100%))}
 #v-calc.on{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,6fr);grid-template-rows:minmax(0,1fr);gap:8px}
 #v-calc .dsp,#v-calc .kp{margin:0;height:100%;min-height:0}
 #result{max-height:none;min-height:60px}
 #status{display:none}
 #preview{display:block;max-height:60px}
 .key{font-size:clamp(13px,min(3.8vh,2.6vw),24px)}.key.s{font-size:clamp(9.5px,min(2.4vh,1.7vw),14px)}
 #ktabs .tab{font-size:clamp(10px,min(2.8vh,1.5vw),13px);padding:5px 0}
 #v-graph .inner{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(0,1fr);gap:10px;align-items:start}
 #cv{height:calc(100dvh - 130px);min-height:200px}
 #galg{margin-top:0;max-height:calc(100dvh - 120px);overflow:auto}
 #v-units.on{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:8px;align-items:start}
 #v-units .frame{margin:0}
}
@media (orientation:landscape) and (min-width:520px) and (max-height:640px){#preview{display:block!important;max-height:44px;font-size:15px}}

/* ===== Rechner: nie scrollen – Kurze Bildschirme (Hochformat) bekommen eine kompaktere Anzeige ===== */
body[data-view=calc] main{overflow:hidden}
#v-calc .kp{flex-basis:0;flex-grow:1}
@media (orientation:portrait) and (max-height:700px){
 header{padding:3px 8px}.tool{height:28px}.brand svg{width:26px;height:26px}
 .frame{margin-bottom:4px}
 #result{min-height:34px;max-height:64px;padding:4px 8px}
 #result .ex,#result .ex-t{display:none}
 #result .main{font-size:20px!important}
 .actions{margin-top:4px;gap:4px}.btn{padding:5px 3px;font-size:clamp(10px,2.8vw,12px)}
 #inp{padding:5px 8px;font-size:clamp(16px,4.4vw,22px)}.kb{width:34px;height:34px}
 nav{margin:2px 8px calc(4px + env(safe-area-inset-bottom))}nav button{padding:3px 0 2px}
}

/* ===== Stabiles Layout: Änderungen im Anzeigebereich dürfen die Tastatur NIE bewegen ===== */
#v-calc .dsp{flex:0 0 auto}
#v-calc,#v-calc .dsp,#v-calc .kp{min-width:0}
#v-calc .dsp>.inner{flex:1 1 0;min-width:0}
#v-calc .kp>.inner{min-width:0}
#preview{display:block;flex:0 0 auto;height:clamp(40px,6.4vh,56px);margin:5px 1px 0;padding:2px 10px;overflow:hidden;animation:none;font-size:19px}
#preview.empty{opacity:.55;border-style:dashed}
#preview.empty::before{content:"Formel-Vorschau  ∫ ∑ √ …";color:var(--dim);font:12px system-ui;letter-spacing:.4px;line-height:44px}
#preview .tex{vertical-align:top}
#status{height:15px;line-height:15px;overflow:hidden;white-space:nowrap;flex:0 0 auto;margin:3px 3px}
#result{flex:0 0 auto;height:clamp(84px,15vh,136px);min-height:0;max-height:none;overflow:auto}
#result .ex{max-height:34px;overflow:hidden}
.echoTex{max-height:3.6em;overflow:hidden}
@media (orientation:portrait) and (max-height:700px){#result{height:64px}}
@media (orientation:landscape) and (min-width:520px){
 #v-calc .dsp>.inner{flex:1 1 0;min-width:0}
 #result{flex:1 1 auto;height:auto;min-height:60px}
 #preview{height:46px}
}
@media (orientation:portrait) and (max-height:640px){#preview{display:none!important}}

/* ===== Natürlicher Formel-Editor ===== */
.mfbox{flex:1;min-width:0;height:clamp(64px,11vh,92px);display:flex;background:var(--inbg);color:var(--text);border:1.5px solid var(--line2);border-radius:12px;padding:8px 10px;overflow:auto;font-size:26px;cursor:text;-webkit-user-select:none;user-select:none;scrollbar-width:thin}
.mfbox>.mfield{margin:auto 0;white-space:nowrap}
.mfbox .mcur{display:inline-block;position:relative;width:0;height:0;margin:0;border:0;vertical-align:baseline;animation:mfblink 1.05s steps(1) infinite}
.mfbox .mcur::before{content:"";position:absolute;left:-1px;bottom:-.24em;height:1.1em;border-left:2px solid var(--line)}
@keyframes mfblink{50%{opacity:0}}
.mfbox .slot.empty{display:inline-block;box-sizing:border-box;font-size:inherit;padding:0;color:inherit;text-align:inherit;width:.6em;height:.92em;line-height:1;vertical-align:-.1em;border:1.5px dashed var(--dim);border-radius:3px;opacity:.85}
.mfbox .slot.empty{position:relative}
.mfbox .slot.empty .mcur{position:absolute;left:50%;top:14%;height:72%;width:0;margin:0}
.mfbox .slot.empty .mcur::before{top:0;bottom:auto;height:100%;left:-1px}
.mfbox.empty .mfield::after{content:"Rechnung eingeben …";color:var(--dim);font:italic 15px system-ui;margin-left:4px}
.mfin{position:fixed;left:0;bottom:0;width:1px;height:1px;opacity:0;border:0;padding:0;pointer-events:none}
.kb.on{background:linear-gradient(135deg,var(--kacc),var(--kacc2));color:var(--kaccfg)}
@media (orientation:portrait) and (max-height:700px){.mfbox{height:58px;font-size:22px}}
@media (orientation:landscape) and (min-width:520px){.mfbox{height:clamp(56px,18vh,84px)}}
/* ===== Modi ===== */
.kbcol{display:flex;flex-direction:column;gap:4px;flex:0 0 auto}
.kb.mnu{font-size:9px;font-weight:800;letter-spacing:.3px;padding:0}
.mtag{display:inline-block;margin:0 6px 4px 0;border:1px solid var(--line2);background:var(--kop);color:var(--text);font-size:11px;font-weight:800;padding:4px 10px;border-radius:999px;touch-action:manipulation}
.mtag.xc{background:var(--kdel);color:var(--kdelfg)}
.optg{display:flex;flex-wrap:wrap;gap:6px;margin:4px 0 8px}
.seg{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
.seg button{border:1.5px solid var(--line2);background:var(--kop);color:var(--text);font:700 12.5px system-ui,sans-serif;padding:8px 11px;border-radius:999px;touch-action:manipulation}
.seg button.on{background:linear-gradient(135deg,var(--kacc),var(--kacc2));color:var(--kaccfg);border-color:var(--kacc)}
.mhead{margin:12px 2px 6px;font-size:11px;font-weight:800;letter-spacing:1.4px;text-transform:uppercase;color:var(--dim)}
.mlist{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.mrow{display:flex;align-items:center;gap:10px;text-align:left;border:1.5px solid var(--line2);background:var(--kfn);color:var(--text);border-radius:14px;padding:9px 10px;touch-action:manipulation;min-width:0}
.mrow:active{transform:scale(.97)}
.mrow.on{border-color:var(--kacc);background:var(--kop)}
.mbadge{flex:0 0 auto;display:flex;align-items:center;justify-content:center;width:36px;height:36px;border-radius:11px;background:linear-gradient(135deg,var(--kacc),var(--kacc2));color:var(--kaccfg)}
.mbadge svg{width:22px;height:22px}
.mtxt{display:flex;flex-direction:column;min-width:0}
.mtxt b{font-size:12.5px;line-height:1.2;overflow-wrap:anywhere;hyphens:auto}
.mtxt small{font-size:10.5px;color:var(--dim);line-height:1.25}
@media (min-width:700px),(max-height:520px){.mlist{grid-template-columns:repeat(3,1fr)}}
.kcbar{position:sticky;top:0;z-index:3;display:flex;align-items:center;gap:8px;padding:8px;margin:0 0 8px;border:1px solid var(--line2);border-radius:12px;background:var(--kop)}
.kcin{flex:1;min-width:0;font:600 13px ui-monospace,monospace;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.kcfilt{display:flex;gap:6px;overflow-x:auto;padding:8px 0 4px;scrollbar-width:none}
.kcfilt .chip{flex:0 0 auto;white-space:nowrap}
.chip.on{background:linear-gradient(135deg,var(--kacc),var(--kacc2));color:var(--kaccfg);border-color:var(--kacc)}
.kcgrid{display:grid;grid-template-columns:1fr;gap:6px}
.kcard{display:grid;grid-template-columns:58px 1fr auto;grid-template-areas:"s n i" "s v v";gap:2px 10px;align-items:center;text-align:left;border:1.5px solid var(--line2);background:var(--kfn);color:var(--text);padding:8px 10px;border-radius:12px;touch-action:manipulation;width:100%;min-width:0}
.kcard:active{transform:scale(.98)}
.kcsym{grid-area:s;display:flex;align-items:center;justify-content:center;height:42px;border-radius:10px;background:linear-gradient(135deg,var(--kacc),var(--kacc2));color:var(--kaccfg);font:700 17px/1 'Times New Roman',Georgia,serif;text-align:center;padding:0 2px;overflow:hidden}
.kcnm{grid-area:n;font-size:12.5px;font-weight:700;line-height:1.25;min-width:0}
.kcval{grid-area:v;font:600 12px ui-monospace,monospace;color:var(--dim);word-break:break-all}
.kcid{grid-area:i;font-size:10.5px;font-weight:700;border:1px solid var(--line2);border-radius:8px;padding:3px 8px;color:var(--dim)}
.kctoast{position:fixed;left:50%;bottom:calc(86px + env(safe-area-inset-bottom,0px));transform:translate(-50%,20px);opacity:0;pointer-events:none;transition:.25s;background:var(--kacc);color:var(--kaccfg);font-weight:800;font-size:13px;padding:9px 16px;border-radius:999px;z-index:30;max-width:90vw;text-align:center}
.kctoast.on{opacity:1;transform:translate(-50%,0)}
@media (min-width:700px),(max-height:520px){.kcgrid{grid-template-columns:1fr 1fr}}
.thead{display:flex;align-items:center;gap:10px;margin-bottom:8px}
.thead b{font-size:15px;color:var(--text)}
.thead .btn{flex:0 0 auto;padding:8px 12px}
.tlead{font-size:12px;color:var(--dim);margin:2px 0 8px;line-height:1.35}
.tlead.mono{font-family:ui-monospace,monospace;color:var(--text);word-break:break-all}
.tin{width:100%;box-sizing:border-box;border:1.5px solid var(--line2);background:var(--inbg);color:var(--text);font:600 15px ui-monospace,monospace;padding:9px 10px;border-radius:10px;min-width:0}
.tin:focus{outline:none;border-color:var(--line)}
.tin.cell{padding:6px 4px;text-align:center;font-size:14px}
.tin.cf{flex:1 1 0;width:0;min-width:34px;padding:8px 4px;text-align:center}
.tsel{border:1.5px solid var(--line2);background:var(--inbg);color:var(--text);font-weight:700;font-size:13px;padding:6px 8px;border-radius:9px}
.lb{font-size:11px;font-weight:700;color:var(--dim);letter-spacing:.4px;margin:8px 4px 4px 0}
.lb.w{flex:0 0 86px;margin:0}
.trow{display:flex;align-items:center;gap:8px;margin:8px 0;flex-wrap:wrap}
.frow{display:flex;align-items:center;gap:8px;margin:6px 0}
.lrow{display:flex;align-items:center;gap:4px;margin:6px 0}
.lrow .vn{flex:0 0 auto;font:700 13px ui-monospace,monospace;color:var(--text);white-space:nowrap}
.cgrid{display:grid;gap:6px;margin:8px 0}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}
.chip{border:1px solid var(--line2);background:var(--kop);color:var(--text);font:700 12.5px ui-monospace,monospace;padding:7px 10px;border-radius:9px;touch-action:manipulation}
.tgo{width:100%;margin:10px 0;padding:12px;font-size:14px}
.tres{margin-top:8px;min-height:20px}
.tres .resTex{margin:6px 0}
.tmain{margin:6px 0;font:700 20px ui-monospace,monospace;white-space:pre;overflow-x:auto;color:var(--text)}
.terr{margin:6px 0;color:var(--kdelfg);background:var(--kdel);border-radius:10px;padding:10px;white-space:pre-wrap;font:600 13px ui-monospace,monospace}
.tscroll{overflow:auto;max-width:100%;-webkit-overflow-scrolling:touch}
.tscroll.tall{max-height:46dvh}
.tbl{border-collapse:collapse;width:100%;font:600 13px ui-monospace,monospace;color:var(--text)}
.tbl th{position:sticky;top:0;background:var(--kop);padding:5px 6px;border:1px solid var(--line2);font-size:11px}
.tbl td{border:1px solid var(--line2);padding:2px;text-align:right;vertical-align:top}
.tbl.sht td{min-width:70px}
.tbl .sv{font-size:11px;color:var(--dim);padding:1px 3px;text-align:right;min-height:13px}
.tbl .sv.e{color:var(--kdelfg)}
.kv{display:flex;flex-direction:column;gap:2px}
.kvr{display:flex;justify-content:space-between;gap:12px;padding:6px 8px;border-radius:8px;background:var(--inbg);font:600 14px ui-monospace,monospace}
.kvr .k{color:var(--dim)} .kvr .v{color:var(--text);text-align:right;word-break:break-all}
.kv .sec{margin:8px 0 2px;font-size:11px;font-weight:800;letter-spacing:1px;color:var(--line)}
.chk{display:flex;align-items:center;gap:6px;margin:8px 0;font-size:13px;font-weight:700;color:var(--text)}
.tbig{margin:10px 0;text-align:center;font-size:34px;font-weight:900;letter-spacing:3px;padding:18px;border-radius:16px}
.tbig.ok{background:linear-gradient(135deg,#1f9d55,#157a41);color:#fff}
.tbig.no{background:linear-gradient(135deg,#d64545,#a82a2a);color:#fff}
.bnk{display:grid;grid-template-columns:repeat(6,1fr);gap:6px;margin:8px 0}
.bk{border:1.5px solid var(--line2);background:var(--knum);color:var(--text);font:800 14px ui-monospace,monospace;padding:11px 2px;border-radius:10px;touch-action:manipulation}
.bk:active{transform:scale(.93)}
.bk.off{opacity:.3}
.bk.del{background:var(--kdel);color:var(--kdelfg)}
.bk.acc{background:linear-gradient(135deg,var(--kacc),var(--kacc2));color:var(--kaccfg)}
.bnr{display:flex;flex-direction:column;gap:4px}
.bnl{display:flex;justify-content:space-between;gap:10px;padding:8px 10px;border-radius:10px;background:var(--inbg);border:1px solid var(--line2);font:700 15px ui-monospace,monospace}
.bnl.on{border-color:var(--line);background:var(--kop)}
.bnl .k{color:var(--dim)} .bnl .v{word-break:break-all;text-align:right}
.sheet#dsheet{z-index:23}
#msheet,#dsheet{max-height:92dvh;overflow-y:auto}
.tbl.sht td{min-width:84px}

</style>
</head>
<body>
<svg width="0" height="0" style="position:absolute"><defs><linearGradient id="lg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" style="stop-color:var(--g1)"/><stop offset="1" style="stop-color:var(--g2)"/></linearGradient></defs></svg>
<div id="splash" class="pattern">
 <svg class="lg" viewBox="0 0 48 48"><g class="ring"><circle cx="22" cy="22" r="15" fill="none" stroke="url(#lg)" stroke-width="4.5" stroke-dasharray="70 30"/></g><path d="M31 31l10 10" stroke="url(#lg)" stroke-width="4.5" stroke-linecap="round"/><path d="M16 15h12M16 15l7 7-7 7h12" fill="none" stroke="var(--text)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>
 <b>QUANTUMATOR</b><small>Rechenkern wird gestartet …</small>
</div>
<div id="app">
<header class="pattern"><div class="hrow">
 <div class="brand">
  <svg width="38" height="38" viewBox="0 0 48 48"><circle cx="22" cy="22" r="15" fill="none" stroke="url(#lg)" stroke-width="4.5"/><path d="M31 31l10 10" stroke="url(#lg)" stroke-width="4.5" stroke-linecap="round"/><path d="M16 15h12M16 15l7 7-7 7h12" fill="none" stroke="var(--text)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>
  <div><b>QUANTUMATOR</b><small>Super-Rechner · offline</small></div></div>
 <div class="tools">
  <button class="tool pill" id="tAngle"></button>
  <button class="tool" id="tTheme" aria-label="Design"></button>
  <button class="tool" id="tSet" aria-label="Einstellungen"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg></button>
 </div></div></header>
<main>
 <section class="view on" id="v-calc">
  <div class="frame pattern dsp"><div class="inner">
   <div class="irow"><div id="mf" class="mfbox empty" aria-label="Rechnung eingeben"></div>
   <div class="kbcol"><button class="kb" id="kbBtn" aria-label="Systemtastatur">⌨</button><button class="kb mnu" id="menuBtn" aria-label="Modi und Werkzeuge">Modi</button></div></div>
   <input id="mfin" class="mfin" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false">
   <div id="status"></div><div id="modeRow"></div>
   <div id="result"></div>
   <div class="actions"><button class="btn" id="copyBtn">Kopieren</button><button class="btn" id="useBtn">↥ Übernehmen</button><button class="btn del" id="clrBtn">Löschen</button></div>
  </div></div>
  <div class="frame pattern kp"><div class="inner">
   <div class="tabs" id="ktabs"></div><div id="kpads"></div>
  </div></div>
 </section>
 <section class="view" id="v-tools"><div class="frame pattern"><div class="inner">
   <div class="thead"><button class="btn" id="tBack">‹ Zurück</button><b id="tTitle"></b></div>
   <div id="tBody"></div></div></div></section>
 <section class="view" id="v-hist"><div class="frame pattern"><div class="inner">
   <ul class="list" id="hlist"></ul>
   <div class="actions"><button class="btn del" id="hclr">Verlauf leeren</button></div></div></div></section>
 <section class="view" id="v-vars"><div class="frame pattern"><div class="inner">
   <ul class="list" id="vlist"></ul>
   <div class="actions"><button class="btn del" id="vclr">Alle löschen</button></div></div></div></section>
 <section class="view" id="v-graph"><div class="frame pattern"><div class="inner">
   <div class="gwrap" id="gwrap">
    <div class="gbar" id="gbar">
     <button class="gb" id="gbFit">⌂ Einpassen</button><button class="gb" id="gbEq">1:1</button><button class="gb" id="gbGrid">Gitter</button>
     <button class="gb" id="gbSp">◎ Punkte</button><button class="gb" id="gbTr">⌖ Spur</button><button class="gb" id="g3d">3D</button>
     <button class="gb" id="gbFs">⤢</button><button class="gb fsonly" id="gbList">☰ Liste</button>
    </div>
    <canvas id="cv"></canvas><div id="gtip"></div>
   </div>
   <div id="galg">
    <div id="arows"></div>
    <div class="actions"><button class="btn acc" id="aAdd">＋ Objekt</button><button class="btn" id="aTpl">Vorlagen ▾</button></div>
    <div class="ex" id="tpl" hidden></div>
    <div id="slid" style="margin-top:10px"></div>
    <div class="mk-wrap" id="mkeys"></div>
    <div class="empty" style="padding:8px;font-size:11.5px;line-height:1.5">Ziehen = verschieben · zwei Finger = zoomen (waagerecht/senkrecht = nur eine Achse)<br>Tippen = Koordinaten · Doppeltippen = einpassen · ◎ = Nullstellen, Extrema, Schnittpunkte</div>
   </div>
  </div></div></section>
 <section class="view" id="v-units">
  <div class="frame pattern"><div class="inner">
   <div class="uhead"><div class="tabs" id="ugroups"></div>
    <button class="kb" id="uSearchBtn" aria-label="Suche"><svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg></button></div>
   <div id="usearch" hidden><input id="usq" placeholder="Einheit suchen … (z. B. Fuß, kWh, Mach, Quetta)" autocomplete="off" autocapitalize="off" spellcheck="false"><ul class="list" id="usres"></ul></div>
   <div class="ucards" id="ucards"></div>
  </div></div>
  <div class="frame pattern" id="uconv" hidden><div class="inner">
   <div class="uhd"><b id="uctitle"></b></div>
   <div class="tabs" id="usubs"></div>
   <div class="ubox">
    <div class="urow"><input id="uin" autocomplete="off" autocapitalize="off" spellcheck="false" inputmode="decimal" aria-label="Wert"><button class="ubtn" id="uPM" aria-label="Vorzeichen">±</button><button class="ubtn" id="uE" aria-label="Exponent">EXP</button></div>
    <select class="usel" id="ufrom" aria-label="Von Einheit"></select>
   </div>
   <button class="btn uswap" id="uSwap">⇅ Tauschen</button>
   <div class="ubox">
    <div class="urow"><div class="uout"><span id="uoutn">–</span><small id="uouts"></small></div><button class="btn ucopy" id="uCopy">Kopieren</button></div>
    <select class="usel" id="uto" aria-label="In Einheit"></select>
   </div>
   <div class="uinfo" id="uinfo"></div>
  </div></div>
 </section>
 <section class="view" id="v-help"><div class="frame pattern"><div class="inner"><pre class="help" id="helptxt"></pre></div></div></section>
</main>
<nav id="nav"><div class="ind" id="ind"></div>
 <button data-v="calc" class="on"><svg viewBox="0 0 24 24"><rect x="5" y="3" width="14" height="18" rx="3"/><path d="M8 7h8M8 12h.01M12 12h.01M16 12h.01M8 16h.01M12 16h.01M16 16h.01"/></svg>Rechner</button>
 <button data-v="hist"><svg viewBox="0 0 24 24"><path d="M3 12a9 9 0 1 0 3-6.7M3 4v4h4M12 8v5l3 2"/></svg>Verlauf</button>
 <button data-v="vars"><svg viewBox="0 0 24 24"><path d="M5 5l14 14M19 5L5 19"/></svg>Variablen</button>
 <button data-v="graph"><svg viewBox="0 0 24 24"><path d="M3 20h18M3 20V4M6 16c3-9 5-9 8-2s4 4 5-6"/></svg>Graph</button>
 <button data-v="help"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.4-1 .9-1 1.7M12 17h.01"/></svg>Hilfe</button>
 <button data-v="units"><svg viewBox="0 0 24 24"><rect x="2.5" y="7.5" width="19" height="9" rx="1.5"/><path d="M6.5 7.5v3M10.5 7.5v4.5M14.5 7.5v3M18.5 7.5v4.5"/></svg>Einheiten</button>
</nav>
</div>
<div class="back" id="back"></div>
<div class="back" id="back2"></div>
<div class="sheet" id="msheet"><div class="grab"></div><h3>Modi &amp; Werkzeuge</h3><div id="mgrid"></div><div id="mextra"></div></div>
<div class="sheet" id="dsheet"><div class="grab"></div><h3 id="dTitle"></h3><div id="dBody"></div></div>
<div class="sheet" id="sheet"><div class="grab"></div><h3>EINSTELLUNGEN</h3><div id="srows"></div><div class="ver">Quantumator 1.2 · rechnet 100 % offline auf diesem Gerät</div></div>
<script>
const KEYPADS = __KEYPADS__;
const HELP = __HELP__;
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const sleep = ms => new Promise(r => setTimeout(r, ms));
const st = Object.assign({deg:true,dec:true,digits:15,dark:false,haptic:true}, JSON.parse(localStorage.getItem('qm_set')||'{}'));
st.ang = st.ang || (st.deg === false ? 'rad' : 'deg'); st.deg = st.ang === 'deg';
let hist = JSON.parse(localStorage.getItem('qm_hist')||'[]'), lastText = '', busy = false, vars = [];
const saveSet = () => localStorage.setItem('qm_set', JSON.stringify(st));
const buzz = (n=6) => { if (st.haptic && navigator.vibrate) try { navigator.vibrate(n); } catch(e){} };
const SUN = '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>';
const MOON = '<svg viewBox="0 0 24 24"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>';

function applyTheme(){
  document.documentElement.dataset.theme = st.dark ? 'dark' : 'light';
  $('#themecolor').content = st.dark ? '#03050A' : '#ffffff';
  $('#tTheme').innerHTML = st.dark ? SUN : MOON;
  $('#tAngle').textContent = ({deg:'GRAD', rad:'RAD', gon:'GON'})[st.ang];
  setStatus(); if (typeof refreshColors === 'function'){ refreshColors(); draw(); } if (typeof unitsRefresh === 'function') unitsRefresh();
}
function setStatus(t){
  $('#status').textContent = t || (({deg:'Grad', rad:'Bogenmaß', gon:'Gon'})[st.ang] + ' · ' + (st.dec?'Dezimalkomma · Argumente mit ;':'Dezimalpunkt') + ' · ' + st.digits + ' Stellen');
}
$('#tTheme').onclick = () => { st.dark = !st.dark; saveSet(); applyTheme(); buzz(); };
$('#tAngle').onclick = () => { st.ang = ({deg:'rad', rad:'gon', gon:'deg'})[st.ang]; st.deg = st.ang === 'deg'; saveSet(); applyTheme(); buzz(); };

/* Einstellungen */
const SET = [
 {k:'ang', t:'Winkeleinheit', o:[['deg','Grad °'],['rad','Bogenmaß rad'],['gon','Gon g']]},
 {k:'numfmt', t:'Zahlenschreibweise', o:[['norm','Automatisch'],['fix','Feste Stellen'],['sci','Wissenschaftlich'],['eng','Technisch']]},
 {k:'exfmt', t:'Ergebnisanzeige', o:[['ex','Exakt'],['dec','Dezimal']]},
 {k:'mixed', t:'Brüche', o:[[false,'Unecht'],[true,'Gemischt (2 1/3)']]},
 {k:'cx', t:'Komplexe Zahlen', o:[['cart','a + bi'],['polar','Betrag ∠ Winkel']]},
 {k:'dec', t:'Dezimaltrenner', o:[[true,'Komma ,'],[false,'Punkt .']]},
 {k:'digits', t:'Nachkommastellen (Näherung)', o:[6,10,15,20,30,50,100].map(v => [v, String(v)])},
 {k:'dark', t:'Design', o:[[false,'☀ Tag (Gold)'],[true,'☾ Nacht (Blau)']]},
 {k:'haptic', t:'Vibration beim Tippen', o:[[true,'An'],[false,'Aus']]}];
function renderSheet(){
  const box = $('#srows'); box.innerHTML = '';
  SET.forEach(s => { const r = document.createElement('div'); r.className = 'srow';
    const l = document.createElement('label'); l.textContent = s.t; const g = document.createElement('div'); g.className = 'seg';
    s.o.forEach(([v, name]) => { const b = document.createElement('button'); b.textContent = name; if (st[s.k] === v) b.classList.add('on');
      b.onclick = () => { st[s.k] = v; if (s.k === 'ang') st.deg = v === 'deg'; saveSet(); applyTheme(); renderSheet(); buzz(); if (s.k === 'dec' && typeof scheduleParse === 'function') scheduleParse(); }; g.append(b); });
    r.append(l, g); box.append(r); });
}
const openSheet = on => { $('#sheet').classList.toggle('on', on); $('#back').classList.toggle('on', on); if (on) renderSheet(); };
$('#tSet').onclick = () => openSheet(true); $('#back').onclick = () => openSheet(false);

/* Navigation */
const navBtns = $$('#nav button');
let curView = 'calc';
function go(v){
  curView = v;
  const i = navBtns.findIndex(b => b.dataset.v === v);
  navBtns.forEach((b, j) => b.classList.toggle('on', j === i));
  $('#ind').style.setProperty('--i', i); document.body.dataset.view = v;
  $$('.view').forEach(x => x.classList.toggle('on', x.id === 'v-' + v));
  if (v === 'graph') graphShow();
  $('main').scrollTo({top:0});
}
navBtns.forEach(b => b.onclick = () => { go(b.dataset.v); buzz(); });

/*MF-BEGIN*/
/* ===== Natürlicher Formel-Editor: Baum aus Zeilen (Row) und Knoten (Node) ===== */
let _rid = 0;
const NDEF = {frac:2, sqrt:2, sup:1, sub:1, abs:1, int:4, sum:3, prod:3, lim:3, der:2, log:2, floor:1, ceil:1, conj:1, conv:1, rphi:2, pow:2, cart:2, eiphi:1};
const newRow = (owner, slot) => ({items:[], owner:owner || null, slot:slot || 0, id:++_rid});
function mkNode(t, a){
  const node = {t, a:a || {}, s:[], id:++_rid, row:null};
  const n = t === 'mat' ? node.a.r * node.a.c : t === 'fn' ? (node.a.n || 1) : t === 'tpl' ? CMD[node.a.k].n : NDEF[t];
  for (let i = 0; i < n; i++) node.s.push(newRow(node, i));
  return node;
}
const mkChar = c => ({t:'c', v:c});
function rowPut(row, idx, it){ row.items.splice(idx, 0, it); if (it.t !== 'c') it.row = row; }
function fillRow(row, text){ for (const c of text) rowPut(row, row.items.length, mkChar(c)); return row; }

/* ===== Befehls-Vorlagen (Gleichungen-Seite): Eingabefelder = Felder, Ergebnisplätze = blasse gepunktete Kästchen ===== */
const GH = '<span class="ghost"></span>';
const SVGP = (vb, d, cls) => '<svg class="' + cls + '" viewBox="' + vb + '" preserveAspectRatio="none"><path d="' + d + '" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="miter" stroke-linecap="butt" vector-effect="non-scaling-stroke"/></svg>';
const SIGD = 'M17.5 2.5H3L11.5 14L3 25.5H17.5M17.5 2.5V6.5M17.5 25.5V21.5', PID = 'M2 3.5H20M5.5 3.5V24.5M16.5 3.5V24.5M3 24.5H8M14 24.5H19.5';
const BIGSG = k => k === 'sum' ? SVGP('0 0 20 28', SIGD, 'esg') : SVGP('0 0 22 28', PID, 'esg');
const SIGSM = SVGP('0 0 20 28', SIGD, 'esg esm');
const OPx = c => '<span class="mo">' + c + '</span>';
const TXT = t => '<span class="mr">' + t + '</span>';
const IT = t => '<i>' + t + '</i>';
const ARR = t => '<span class="marrl"><span class="marrt">' + t + '</span><span class="marrb"></span></span>';
const MARR = '<span class="mo marr">▸</span>';
const FR = (a, b) => '<span class="mf"><span class="mfn">' + a + '</span><span class="mfd">' + b + '</span></span>';
const X0 = '<i>x</i><span class="msbn">0</span>';
const ROWS = (...r) => '<span class="mrows">' + r.map(x => '<span class="mcv">' + x + '</span>').join('') + '</span>';
const relT = (op, ser) => ({n:2, grab:1, p:[0, OPx(op), 1], ser:s => s[0] + ser + s[1]});
const CMD = {
  eq:relT('=', '='), lt:relT('&lt;', '<'), gt:relT('&gt;', '>'), le:relT('≤', '<='), ge:relT('≥', '>='),
  solve:{n:2, grab:1, p:[0, OPx('='), 1, MARR, IT('x')], ser:s => 'loese(' + s[0] + '=' + s[1] + ';x)'},
  sys:{n:4, p:[sl => '<span class="mp msys">' + texDl('{') + ROWS(sl(0) + OPx('=') + sl(1), sl(2) + OPx('=') + sl(3)) + '</span>'],
       vert:{0:[null, 2], 1:[null, 3], 2:[0, null], 3:[1, null]}, ser:s => s[0] + '=' + s[1] + '; ' + s[2] + '=' + s[3]},
  simp:{n:1, grab:1, p:[0, ARR('vereinf.')], ser:s => 'vereinfache(' + s[0] + ')'},
  expd:{n:1, grab:1, p:[0, ARR('expand')], ser:s => 'expandiere(' + s[0] + ')'},
  fakt:{n:1, grab:1, p:[0, OPx('='), '(', GH, ')(', GH, ')'], ser:s => 'faktorisiere(' + s[0] + ')'},
  kurz:{n:2, p:[sl => FR(sl(0), sl(1)), ARR('kürzen')], ser:s => 'kuerze(((' + s[0] + ')/(' + s[1] + ')))', vert:{0:[null, 1], 1:[0, null]}},
  part:{n:2, p:[sl => FR(sl(0), sl(1)), OPx('='), FR(GH, GH), OPx('+'), FR(GH, GH)], ser:s => 'partialbruch(((' + s[0] + ')/(' + s[1] + '));x)', vert:{0:[null, 1], 1:[0, null]}},
  nullst:{n:1, grab:1, p:[0, OPx('='), '0', MARR, IT('x') + OPx('=') + GH], ser:s => 'nullstellen(' + s[0] + ';x)'},
  einz:{n:2, grab:1, p:[0, texDl('|'), sl => '<span class="msbn">' + IT('x') + '=' + sl(1) + '</span>'], ser:s => 'subs(' + s[0] + ';x;' + s[1] + ')'},
  nlos:{n:2, grab:1, p:[0, OPx('='), '0, ', X0, OPx('='), 1, MARR, IT('x') + OPx('≈') + GH], ser:s => 'nloese(' + s[0] + ';x;' + s[1] + ')'},
  pdiv:{n:2, grab:1, p:[0, OPx('÷'), 1, ARR('Q, R')], ser:s => 'polydiv(' + s[0] + ';' + s[1] + ';x)'},
  koef:{n:1, grab:1, p:[0, ARR('Koeff.'), '[' + GH + ', ' + GH + ', …]'], ser:s => 'koeffizienten(' + s[0] + ';x)'},
  trig:{n:1, grab:1, p:[0, ARR('sin/cos')], ser:s => 'trigvereinfache(' + s[0] + ')'},
  extr:{n:1, grab:1, p:[TXT('f(x)') + OPx('='), 0, ARR('f′(x)=0')], ser:s => 'extrema(' + s[0] + ';x)'},
  wend:{n:1, grab:1, p:[TXT('f(x)') + OPx('='), 0, ARR('f″(x)=0')], ser:s => 'wendepunkte(' + s[0] + ';x)'},
  tang:{n:2, grab:1, p:[sl => ROWS(TXT('f(x)') + OPx('=') + sl(0), X0 + OPx('=') + sl(1) + MARR + IT('y') + OPx('=') + GH + IT('x') + OPx('+') + GH)], vert:{0:[null, 1], 1:[0, null]},
        ser:s => 'tangente(' + s[0] + ';x;' + s[1] + ')'},
  fdef:{n:1, p:[TXT('f(x)') + OPx('='), 0], ser:s => 'f(x)=' + s[0]},
  gdef:{n:1, p:[TXT('g(x)') + OPx('='), 0], ser:s => 'g(x)=' + s[0]},
};
const PRM = '<span class="prm">′</span>';
const LCAL = '<span class="mcal">ℒ</span>';
Object.assign(CMD, {
  arr:{n:2, grab:1, p:[0, OPx('→'), 1], ser:s => s[0] + '→' + s[1]},
  taylor:{n:3, grab:1, p:[sl => ROWS(TXT('f(x)') + OPx('=') + sl(0), X0 + OPx('=') + sl(1) + ', ' + IT('n') + OPx('=') + sl(2) + MARR + GH + OPx('+') + GH + IT('x') + OPx('+') + '…')],
         vert:{0:[null, 1], 1:[0, null], 2:[0, null]}, ser:s => 'taylor(' + s[0] + ';x;' + s[1] + ';' + s[2] + ')'},
  reihe:{n:3, grab:1, p:[sl => ROWS(TXT('f(x)') + OPx('=') + sl(0), X0 + OPx('=') + sl(1) + ', ' + IT('n') + OPx('=') + sl(2) + MARR + SIGSM + GH + '(' + IT('x') + '−' + X0 + ')<span class="msp">' + IT('k') + '</span>')],
         vert:{0:[null, 1], 1:[0, null], 2:[0, null]}, ser:s => 'reihe(' + s[0] + ';x;' + s[1] + ';' + s[2] + ')'},
  dgl:{n:1, p:[IT('y') + PRM + OPx('='), 0], ser:s => 'dgl(ableitung(y(x);x)=' + s[0].replace(/\by\b(?!\s*\()/g, 'y(x)') + ')'},
  lap:{n:1, p:[sl => '<span class="mp">' + LCAL + texDl('{') + '<span class="mpc">' + sl(0) + '</span>' + texDl('}') + '</span>'], ser:s => 'laplace(' + s[0] + ';t;s)'},
  ilap:{n:1, p:[sl => '<span class="mp">' + LCAL + '<span class="msp">−1</span>' + texDl('{') + '<span class="mpc">' + sl(0) + '</span>' + texDl('}') + '</span>'], ser:s => 'invlaplace(' + s[0] + ';s;t)'},
  nabla:{n:1, p:[TXT('∇'), 0], ser:s => 'gradient(' + s[0] + ';x;y)'},
  yp:{n:1, grab:1, p:[sl => '<span class="mp">' + texDl('(') + '<span class="mpc">' + sl(0) + '</span>' + texDl(')') + '</span>' + PRM], ser:s => 'ableitung(' + s[0] + ';x)'},
});
const PAR = h => '<span class="mp">' + texDl('(') + '<span class="mpc">' + h + '</span>' + texDl(')') + '</span>';
const MICON = (a, b, c, d) => '<span class="mp">' + texDl('[') + '<span class="mpc"><table class="mtb"><tr><td>' + a + '</td><td>' + b + '</td></tr><tr><td>' + c + '</td><td>' + d + '</td></tr></table></span>' + texDl(']') + '</span>';
Object.assign(CMD, {
  minv:{n:1, grab:1, p:[0, '<span class="msp">−1</span>'], ser:s => 'inv(' + s[0] + ')'},
  mtr:{n:1, grab:1, p:[0, '<span class="msp">T</span>'], ser:s => 'transp(' + s[0] + ')'},
  eigval:{n:1, grab:1, p:[sl => ROWS(TXT('det') + PAR(sl(0) + OPx('−') + IT('λ') + TXT('E')) + OPx('=') + '0', MARR + IT('λ') + OPx('=') + GH)], ser:s => 'eigenwerte(' + s[0] + ')'},
  eigvec:{n:1, grab:1, p:['<span class="mvec"><i>v</i></span>', sl => PAR(sl(0))], ser:s => 'eigenvektoren(' + s[0] + ')'},
  lgs:{n:4, p:[sl => '<span class="mp msys">' + texDl('{') + ROWS(sl(0) + OPx('=') + sl(1), sl(2) + OPx('=') + sl(3)) + '</span>'],
       vert:{0:[null, 2], 1:[null, 3], 2:[0, null], 3:[1, null]}, ser:s => s[0] + '=' + s[1] + '; ' + s[2] + '=' + s[3]},
  dot:{n:2, grab:1, p:[0, OPx('·'), 1], ser:s => 'skalar(' + s[0] + ';' + s[1] + ')'},
  cross:{n:2, grab:1, p:[0, OPx('×'), 1], ser:s => 'kreuz(' + s[0] + ';' + s[1] + ')'},
  norm:{n:1, p:[sl => '<span class="mp">' + texDl('|') + texDl('|') + '<span class="mpc">' + sl(0) + '</span>' + texDl('|') + texDl('|') + '</span>'], ser:s => 'norm(' + s[0] + ')'},
  ang:{n:2, p:[TXT('∠'), sl => PAR(sl(0) + OPx(',') + sl(1))], ser:s => 'winkel(' + s[0] + ';' + s[1] + ')'},
  ident:{n:1, p:[MICON(1, 0, 0, 1), sl => '<span class="msbn">' + sl(0) + '</span>'], ser:s => 'einheitsmatrix(' + s[0] + ')'},
  zero:{n:2, p:[MICON(0, 0, 0, 0), sl => '<span class="msbn">' + sl(0) + OPx('×') + sl(1) + '</span>'], ser:s => 'nullmatrix(' + s[0] + ';' + s[1] + ')'},
  mmul:{n:2, grab:1, p:[0, OPx('·'), 1], ser:s => '(' + s[0] + ')*(' + s[1] + ')'},
  aset:{n:1, p:[IT('A') + OPx('='), 0], ser:s => 'A=' + s[0]},
  bset:{n:1, p:[IT('B') + OPx('='), 0], ser:s => 'B=' + s[0]},
});
const BIN = (a, b) => '<span class="mbin"><span>' + a + '</span><span>' + b + '</span></span>';
const SIGL = SVGP('0 0 20 28', SIGD, 'esg esm esl');
const SUBB = (...a) => sl => '<span class="msbn">' + a.map(x => typeof x === 'number' ? sl(x) : x).join('') + '</span>';
const conv = (lab, sub, fn) => ({n:1, grab:1, p:[0, OPx('→'), TXT(lab) + '<span class="msbn">' + sub + '</span>'], ser:s => fn + '(' + s[0] + ')'});
Object.assign(CMD, {
  mod:{n:2, grab:1, p:[0, OPx('mod'), 1], ser:s => 'rest(' + s[0] + ';' + s[1] + ')'},
  pf:{n:1, grab:1, p:[0, OPx('='), GH, OPx('·'), GH, OPx('·') + '…'], ser:s => 'primfaktoren(' + s[0] + ')'},
  ispr:{n:1, grab:1, p:[0, OPx('prim?')], ser:s => 'istprim(' + s[0] + ')'},
  nextp:{n:1, grab:1, p:[0, ARR('nächste prim'), GH], ser:s => 'naechste_primzahl(' + s[0] + ')'},
  teil:{n:1, grab:1, p:[IT('D'), sl => PAR(sl(0)), OPx('='), '{', GH + ', ' + GH + ', …', '}'], ser:s => 'teiler(' + s[0] + ')'},
  fib:{n:1, p:[IT('F'), SUBB(0)], ser:s => 'fib(' + s[0] + ')'},
  ncr:{n:2, p:[sl => PAR(BIN(sl(0), sl(1)))], vert:{0:[null, 1], 1:[0, null]}, ser:s => 'binomial(' + s[0] + ';' + s[1] + ')'},
  npr:{n:2, p:[IT('P'), sl => PAR(BIN(sl(0), sl(1)))], vert:{0:[null, 1], 1:[0, null]}, ser:s => 'perm(' + s[0] + ';' + s[1] + ')'},
  minvm:{n:2, grab:1, p:[0, '<span class="msp">−1</span>', OPx('mod'), 1], ser:s => 'modinv(' + s[0] + ';' + s[1] + ')'},
  tobin:conv('Bin', '2', 'bin'), tohex:conv('Hex', '16', 'hex'), tooct:conv('Oct', '8', 'oct'),
  tobase:{n:2, grab:1, p:[0, OPx('→'), TXT('Basis'), SUBB(1)], ser:s => 'zubasis(' + s[0] + ';' + s[1] + ')'},
  frombase:{n:2, p:[TXT('Basis'), SUBB(0), ' ', 1, OPx('→'), GH], ser:s => 'vonbasis("' + s[1] + '";' + s[0] + ')'},
  rnd:{n:2, p:[0, OPx('≤'), TXT('Zufall'), OPx('≤'), 1], ser:s => '(' + s[0] + ')+((' + s[1] + ')-(' + s[0] + '))*zufall()'},
  mean:{n:1, p:['<span class="mov"><i>x</i></span>', sl => PAR(sl(0))], ser:s => 'mittel(' + s[0] + ')'},
  med:{n:1, p:['<span class="mtil"><i>x</i></span>', sl => PAR(sl(0))], ser:s => 'median(' + s[0] + ')'},
  pct:{n:2, grab:1, p:[0, OPx('%'), OPx('von'), 1], ser:s => 'prozent(' + s[0] + ';' + s[1] + ')'},
  phiN:{n:1, p:[TXT('Φ'), sl => PAR(sl(0))], ser:s => 'normcdf(' + s[0] + ';0;1)'},
  binom:{n:3, p:[sl => ROWS(IT('B') + PAR(IT('n') + OPx('=') + sl(0) + OPx(',') + IT('p') + OPx('=') + sl(1)), IT('P') + PAR(IT('X') + OPx('=') + sl(2)))],
         vert:{0:[null, 2], 1:[null, 2], 2:[0, null]}, ser:s => 'binompmf(' + s[0] + ';' + s[1] + ';' + s[2] + ')'},
  pois:{n:2, p:[sl => ROWS(IT('λ') + OPx('=') + sl(0), IT('P') + PAR(IT('X') + OPx('=') + sl(1)))], vert:{0:[null, 1], 1:[0, null]}, ser:s => 'poissonpmf(' + s[0] + ';' + s[1] + ')'},
  suml:{n:1, p:[SIGL, 0], ser:s => 'summe(' + s[0] + ')'},
});
function edTpl(ed, k){              // Vorlage einfügen; Vorhandenes links vom Cursor wird in das erste Feld übernommen
  const T = CMD[k]; edBeforeInsert(ed, 'op');
  const node = mkNode('tpl', {k}), {row, idx} = ed.cur;
  const taken = (T.grab && idx > 0) ? row.items.splice(0, idx) : [];
  taken.forEach(x => rowPut(node.s[0], node.s[0].items.length, x));
  const at = taken.length ? 0 : idx; rowPut(row, at, node);
  if (!taken.length) ed.cur = {row:node.s[0], idx:0};
  else if (node.s.length > 1) ed.cur = {row:node.s[1], idx:0};
  else ed.cur = {row:row, idx:at + 1};
}
function relink(row){
  row.items.forEach(it => { if (it.t !== 'c'){ it.row = row; it.s.forEach((r, i) => { r.owner = it; r.slot = i; relink(r); }); } });
  return row;
}
function edNew(){ const root = newRow(null, 0); return {root, cur:{row:root, idx:0}, done:false}; }
const isNode = it => it && it.t !== 'c';
const slotOrder = node => node.s;                  // Lese-/Cursor-Reihenfolge der Felder
function indexOfItem(it){ return it.row.items.indexOf(it); }

/* ---- Cursor-Bewegung ---- */
const slotOrd = o => (o.t === 'sqrt' ? (o.a.idx ? [1, 0] : [0]) : o.s.map((_, i) => i));   // Lese-Reihenfolge der sichtbaren Felder
function edRight(ed){
  const {row, idx} = ed.cur;
  if (idx < row.items.length){
    const it = row.items[idx];
    if (isNode(it) && it.s.length){ ed.cur = {row:it.s[slotOrd(it)[0]], idx:0}; return; }
    ed.cur.idx++; return;
  }
  const o = row.owner; if (!o) return;
  const ord = slotOrd(o), k = ord.indexOf(row.slot);
  if (k + 1 < ord.length) ed.cur = {row:o.s[ord[k + 1]], idx:0};
  else ed.cur = {row:o.row, idx:indexOfItem(o) + 1};
}
function edLeft(ed){
  const {row, idx} = ed.cur;
  if (idx > 0){
    const it = row.items[idx - 1];
    if (isNode(it) && it.s.length){ const ord = slotOrd(it), r = it.s[ord[ord.length - 1]]; ed.cur = {row:r, idx:r.items.length}; return; }
    ed.cur.idx--; return;
  }
  const o = row.owner; if (!o) return;
  const ord = slotOrd(o), k = ord.indexOf(row.slot);
  if (k > 0){ const r = o.s[ord[k - 1]]; ed.cur = {row:r, idx:r.items.length}; }
  else ed.cur = {row:o.row, idx:indexOfItem(o)};
}
/* vertikale Nachbarn je Knotenart: Feld -> [oben, unten] */
const VERT = {frac:{0:[null, 1], 1:[0, null]}, int:{2:[1, 0], 1:[null, 2], 0:[2, null]}, sum:{2:[1, 0], 1:[null, 2], 0:[2, null]},
  prod:{2:[1, 0], 1:[null, 2], 0:[2, null]}, lim:{2:[null, 0], 0:[2, null]}, der:{1:[null, 0], 0:[1, null]}, sqrt:{1:[null, 0], 0:[1, null]}, pow:{0:[1, null], 1:[null, 0]}};
function edVert(ed, dir){          // dir: -1 = hoch, +1 = runter
  let row = ed.cur.row, idx = ed.cur.idx;
  while (row.owner){
    const o = row.owner;
    if (o.t === 'mat'){
      const c = o.a.c, r = Math.floor(row.slot / c), col = row.slot % c, nr = r + dir;
      if (nr >= 0 && nr < o.a.r){ const t = o.s[nr * c + col]; ed.cur = {row:t, idx:Math.min(idx, t.items.length)}; return; }
    } else {
      const vt = o.t === 'tpl' ? CMD[o.a.k].vert : VERT[o.t], m = vt && vt[row.slot];
      const to = m ? m[dir < 0 ? 0 : 1] : null;
      if (to !== null && to !== undefined && !(o.t === 'sqrt' && !o.a.idx)){ const t = o.s[to]; ed.cur = {row:t, idx:Math.min(idx, t.items.length)}; return; }
    }
    idx = indexOfItem(o); row = o.row;
  }
}
/* ---- Einfügen ---- */
function edBeforeInsert(ed, kind){   // nach „=“ beginnt eine neue Rechnung (Operatoren verwenden Ans)
  if (!ed.done) return;
  ed.done = false;
  const op = kind === 'op';
  ed.root.items.length = 0; ed.cur = {row:ed.root, idx:0};
  if (op) fillRow(ed.root, 'ans'), ed.cur.idx = 3;
}
function edInsertChar(ed, c, kind){
  const isOp = kind || (/[+\-−×÷*]/.test(c) ? 'op' : 'ch');
  edBeforeInsert(ed, isOp);
  rowPut(ed.cur.row, ed.cur.idx, mkChar(c)); ed.cur.idx++;
}
function edInsertText(ed, text){      // „¦“ = Cursor-Position, „□“ wird ignoriert
  let caret = -1, k = 0;
  const chars = [...text.replace(/□/g, '')];
  edBeforeInsert(ed, /^[+\-−×÷*^]/.test(text) ? 'op' : 'ch');
  const row = ed.cur.row, start = ed.cur.idx;
  for (const c of chars){ if (c === '¦'){ caret = k; continue; } rowPut(row, start + k, mkChar(c)); k++; }
  ed.cur.idx = start + (caret >= 0 ? caret : k);
}
function edInsertNode(ed, node, enter, kind){
  edBeforeInsert(ed, kind || 'ch');
  const {row, idx} = ed.cur;
  rowPut(row, idx, node);
  if (enter === null || enter === undefined) ed.cur = {row, idx:idx + 1};
  else { const r = node.s[enter]; ed.cur = {row:r, idx:r.items.length}; }
  return node;
}
/* linker Operand für Bruch / Hochzahl: Zahl, Name, Klammer-Gruppe (mit Funktionsname), Hochzahl-Ketten oder ein Knoten */
function operandStart(row, idx){
  const it = row.items; let j = idx;
  const isCh = (k, re) => it[k] && it[k].t === 'c' && re.test(it[k].v);
  if (j > 0 && (it[j - 1].t === 'sup' || it[j - 1].t === 'sub')){ while (j > 0 && (it[j - 1].t === 'sup' || it[j - 1].t === 'sub')) j--; }
  if (j > 0 && isNode(it[j - 1]) && it[j - 1].t !== 'sup' && it[j - 1].t !== 'sub') return j - 1;
  if (j > 0 && isCh(j - 1, /^\)$/)){
    let d = 0, k = j - 1;
    for (; k >= 0; k--){ if (isCh(k, /^\)$/)) d++; else if (isCh(k, /^\($/)){ d--; if (d === 0) break; } }
    if (k < 0) return j;
    j = k; while (j > 0 && isCh(j - 1, /^[A-Za-zα-ωΑ-Ω]$/)) j--;
    return j;
  }
  const start = j;
  while (j > 0 && isCh(j - 1, /^[0-9.,A-Za-zα-ωΑ-Ωπ_!]$/)) j--;
  return j === start && start === idx ? idx : j;
}
function edFrac(ed){
  edBeforeInsert(ed, 'op');
  const {row, idx} = ed.cur, s = operandStart(row, idx), taken = row.items.splice(s, idx - s);
  const node = mkNode('frac');
  if (taken.length > 2 && taken[0].t === 'c' && taken[0].v === '(' && taken[taken.length - 1].t === 'c' && taken[taken.length - 1].v === ')'){
    let d = 0, ok = true; for (let k = 0; k < taken.length; k++){ const x = taken[k]; if (x.t === 'c' && x.v === '(') d++; else if (x.t === 'c' && x.v === ')'){ d--; if (d === 0 && k < taken.length - 1){ ok = false; break; } } }
    if (ok){ taken.pop(); taken.shift(); }
  }
  taken.forEach(x => rowPut(node.s[0], node.s[0].items.length, x));
  rowPut(row, s, node);
  const den = node.s[1]; ed.cur = {row:den, idx:0};
  if (!taken.length) ed.cur = {row:node.s[0], idx:0};
}
function edSup(ed, text){            // x² : feste Hochzahl, Cursor dahinter;  xʸ : leere Hochzahl, Cursor darin
  edBeforeInsert(ed, 'op');
  const node = mkNode('sup'); if (text) fillRow(node.s[0], text);
  rowPut(ed.cur.row, ed.cur.idx, node);
  if (text) ed.cur = {row:ed.cur.row, idx:ed.cur.idx + 1}; else ed.cur = {row:node.s[0], idx:0};
}
function edSub(ed){ edBeforeInsert(ed, 'op'); const node = mkNode('sub'); rowPut(ed.cur.row, ed.cur.idx, node); ed.cur = {row:node.s[0], idx:0}; }
function edStruct(ed, kind){
  let node;
  switch (kind){
    case 'sqrt': node = mkNode('sqrt'); return edInsertNode(ed, node, 0);
    case 'cbrt': node = mkNode('sqrt', {idx:true}); fillRow(node.s[1], '3'); return edInsertNode(ed, node, 0);
    case 'rootn': node = mkNode('sqrt', {idx:true}); return edInsertNode(ed, node, 1);
    case 'abs': return edInsertNode(ed, mkNode('abs'), 0);
    case 'int': node = mkNode('int', {lim:false}); fillRow(node.s[3], 'x'); return edInsertNode(ed, node, 2);
    case 'intd': node = mkNode('int', {lim:true}); fillRow(node.s[3], 'x'); return edInsertNode(ed, node, 0);
    case 'intn': node = mkNode('int', {lim:true, num:true}); fillRow(node.s[3], 'x'); return edInsertNode(ed, node, 0);
    case 'sum': node = mkNode('sum'); return edInsertNode(ed, node, 0);
    case 'prod': node = mkNode('prod'); return edInsertNode(ed, node, 0);
    case 'lim': node = mkNode('lim'); return edInsertNode(ed, node, 0);
    case 'limp': node = mkNode('lim', {side:'+'}); return edInsertNode(ed, node, 0);
    case 'limm': node = mkNode('lim', {side:'-'}); return edInsertNode(ed, node, 0);
    case 'der': node = mkNode('der', {n:1}); fillRow(node.s[0], 'x'); return edInsertNode(ed, node, 1);
    case 'der2': node = mkNode('der', {n:2}); fillRow(node.s[0], 'x'); return edInsertNode(ed, node, 1);
    case 'pder': node = mkNode('der', {n:1, p:true}); fillRow(node.s[0], 'x'); return edInsertNode(ed, node, 1);
    case 'logb': return edInsertNode(ed, mkNode('log'), 0);
    case 'mat': { const m = matOf(ed); if (m){ edMatGrow(ed, m.a.fn === 'vektor' ? 'row' : 'col'); return; } return edInsertNode(ed, mkNode('mat', {r:2, c:2, br:'['}), 0); }
    case 'vec': { const m = matOf(ed); if (m){ edMatGrow(ed, 'row'); return; } return edInsertNode(ed, mkNode('mat', {r:3, c:1, br:'(', fn:'vektor'}), 0); }
    case 'detm': { const m = matOf(ed); if (m){ edMatGrow(ed, 'row'); if (m.a.fn === 'det') edMatGrow(ed, 'col'); return; } return edInsertNode(ed, mkNode('mat', {r:2, c:2, br:'|', fn:'det'}), 0); }
    case 'conj': return edInsertNode(ed, mkNode('conj'), 0);
    case 'polar': return edInsertNode(ed, mkNode('conv', {label:'r∠φ', ser:'polar'}), 0);
    case 'kart': return edInsertNode(ed, mkNode('conv', {label:'a+bi', ser:'kart'}), 0);
    case 'rphi': return edInsertNode(ed, mkNode('rphi'), 0);
    case 'cart': return edInsertNode(ed, mkNode('cart'), 0);
    case 'eiphi': return edInsertNode(ed, mkNode('eiphi'), 0);
    case 'rootall': return edInsertNode(ed, mkNode('sqrt', {idx:true, fn:'wurzeln'}), 1);
    case 'floor': return edInsertNode(ed, mkNode('floor'), 0);
    case 'ceil': return edInsertNode(ed, mkNode('ceil'), 0);
    default: {
      const m = /^mat(\d)x(\d)$/.exec(kind);
      if (m){ node = mkNode('mat', {r:+m[1], c:+m[2]}); return edInsertNode(ed, node, 0); }
    }
  }
}
function edFn(ed, name, ser, n){ return edInsertNode(ed, mkNode('fn', {name, ser, n:n || 1}), 0); }
function edPow(ed){                 // zⁿ : vorhandener Operand wird zur Basis, Cursor in die Hochzahl
  edBeforeInsert(ed, 'op');
  const {row, idx} = ed.cur, s = operandStart(row, idx), taken = row.items.splice(s, idx - s);
  const node = mkNode('pow');
  taken.forEach(x => rowPut(node.s[0], node.s[0].items.length, x));
  rowPut(row, s, node);
  ed.cur = {row:(taken.length ? node.s[1] : node.s[0]), idx:0};
}
function edRecipRoot(ed){           // 1 / ⁿ√☐ : Bruch mit 1 im Zähler und n-ter Wurzel im Nenner, Cursor im Index
  edBeforeInsert(ed, 'op');
  const f = mkNode('frac'), q = mkNode('sqrt', {idx:true});
  fillRow(f.s[0], '1'); rowPut(f.s[1], 0, q); rowPut(ed.cur.row, ed.cur.idx, f);
  ed.cur = {row:q.s[1], idx:0};
}
function matOf(ed){ let row = ed.cur.row; while (row){ const o = row.owner; if (o && o.t === 'mat') return o; row = o ? o.row : null; } return null; }
function edMatGrow(ed, what){          // Zeile / Spalte hinzufügen (Cursor muss in einer Matrix stehen)
  let row = ed.cur.row; while (row && !(row.owner && row.owner.t === 'mat')) row = row.owner ? row.owner.row : null;
  if (!row) return false;
  const m = row.owner, old = m.s.slice(), r0 = m.a.r, c0 = m.a.c;
  if (what === 'row') m.a.r++; else m.a.c++;
  const ns = [];
  for (let r = 0; r < m.a.r; r++) for (let c = 0; c < m.a.c; c++) ns.push(r < r0 && c < c0 ? old[r * c0 + c] : newRow(m, 0));
  m.s = ns; relink(ed.root); return true;
}
/* ---- Löschen ---- */
function nodeEmpty(n){ return n.s.every(r => r.items.length === 0); }
function edBackspace(ed){
  ed.done = false;
  const {row, idx} = ed.cur;
  if (idx > 0){
    const it = row.items[idx - 1];
    if (it.t === 'c'){ row.items.splice(idx - 1, 1); ed.cur.idx--; return; }
    if (nodeEmpty(it) || it.t === 'sup' || it.t === 'sub' && nodeEmpty(it)){ row.items.splice(idx - 1, 1); ed.cur.idx--; return; }
    edLeft(ed); return;
  }
  const o = row.owner; if (!o) return;
  if (nodeEmpty(o)){ const pos = indexOfItem(o); o.row.items.splice(pos, 1); ed.cur = {row:o.row, idx:pos}; }
  else edLeft(ed);
}
function edClear(ed){ ed.root.items.length = 0; ed.cur = {row:ed.root, idx:0}; ed.done = false; }
/* Eingabe von der System-Tastatur: ^ / _ erzeugen Strukturen */
function edType(ed, c){
  if (c === '^') return edSup(ed, null);
  if (c === '/') return edFrac(ed);
  if (c === '_') return edSub(ed);
  if (c === '*') return edInsertChar(ed, '×');
  edInsertChar(ed, c);
}

/* ---- Leere Pflichtfelder prüfen ---- */
function edFirstEmpty(row){
  for (const it of row.items){
    if (!isNode(it)) continue;
    for (let i = 0; i < it.s.length; i++){
      const optional = (it.t === 'sqrt' && i === 1 && !it.a.idx) || (it.t === 'int' && i < 2 && !it.a.lim);
      if (optional) continue;
      if (it.s[i].items.length === 0) return it.s[i];
      const r = edFirstEmpty(it.s[i]); if (r) return r;
    }
  }
  return null;
}

/* ---- Baum -> Rechner-Syntax ---- */
function serRow(row){
  let out = '';
  for (const it of row.items){
    if (it.t === 'c'){ out += it.v === '−' ? '-' : it.v; continue; }
    const S = it.s.map(serRow);
    switch (it.t){
      case 'frac': out += '((' + S[0] + ')/(' + S[1] + '))'; break;
      case 'sqrt': out += it.a.idx ? (it.a.fn || 'wurzel') + '((' + S[0] + ');(' + S[1] + '))' : '√(' + S[0] + ')'; break;
      case 'sup': out += '^(' + S[0] + ')'; break;
      case 'sub': out += '_{' + S[0] + '}'; break;
      case 'abs': out += 'betrag(' + S[0] + ')'; break;
      case 'int': out += it.a.num ? 'nint(' + S[2] + ';' + (S[3] || 'x') + ';' + S[0] + ';' + S[1] + ')' : '(∫' + (it.a.lim ? '_{(' + S[0] + ')}^{(' + S[1] + ')}' : '') + ' (' + S[2] + ') d' + (S[3] || 'x') + ')'; break;
      case 'sum': out += '(∑_{' + S[0] + '}^{(' + S[1] + ')} (' + S[2] + '))'; break;
      case 'prod': out += '(∏_{' + S[0] + '}^{(' + S[1] + ')} (' + S[2] + '))'; break;
      case 'lim': out += '(lim_{' + S[0] + '→' + S[1] + (it.a.side || '') + '} (' + S[2] + '))'; break;
      case 'der': { const v = S[0] || 'x', d = it.a.p ? '∂' : 'd'; out += '(' + d + (it.a.n > 1 ? '^' + it.a.n : '') + '/' + d + v + (it.a.n > 1 ? '^' + it.a.n : '') + ' (' + S[1] + '))'; break; }
      case 'log': out += 'log((' + S[1] + ');(' + S[0] + '))'; break;
      case 'fn': out += it.a.ser + '(' + S.join(';') + ')'; break;
      case 'conj': out += 'konj(' + S[0] + ')'; break;
      case 'conv': out += it.a.ser + '(' + S[0] + ')'; break;
      case 'rphi': out += 'kart(' + S[0] + ';' + S[1] + ')'; break;
      case 'pow': out += '(' + S[0] + ')^(' + S[1] + ')'; break;
      case 'cart': out += '((' + S[0] + ')+(' + S[1] + ')*i)'; break;
      case 'eiphi': out += 'e^(i*(' + S[0] + '))'; break;
      case 'tpl': out += CMD[it.a.k].ser(S); break;
      case 'floor': out += 'boden(' + S[0] + ')'; break;
      case 'ceil': out += 'decke(' + S[0] + ')'; break;
      case 'mat': { const c = it.a.c, rows = []; for (let r = 0; r < it.a.r; r++){ const cells = []; for (let k = 0; k < c; k++) cells.push('(' + S[r * c + k] + ')'); rows.push('[' + cells.join(';') + ']'); } const mx = 'matrix([' + rows.join(';') + '])'; out += it.a.fn === 'det' ? 'det(' + mx + ')' : it.a.fn === 'vektor' ? 'vektor(' + S.join(';') + ')' : mx; break; }
    }
  }
  return out;
}
function edSerialize(ed){
  let t = serRow(ed.root), o = 0;
  for (const c of t){ if (c === '(') o++; else if (c === ')') o--; }
  return t + ')'.repeat(Math.max(0, o));
}
/* ---- JSON für den Verlauf ---- */
function rowToJSON(row){ return row.items.map(it => it.t === 'c' ? it.v : {t:it.t, a:it.a, s:it.s.map(rowToJSON)}); }
function rowFromJSON(arr, owner, slot){
  const row = newRow(owner, slot);
  arr.forEach(x => { if (typeof x === 'string') rowPut(row, row.items.length, mkChar(x));
    else { const n = {t:x.t, a:x.a || {}, s:[], id:++_rid, row:null}; n.s = x.s.map((r, i) => rowFromJSON(r, n, i)); rowPut(row, row.items.length, n); } });
  return row;
}
function edToJSON(ed){ return rowToJSON(ed.root); }
function edLoadJSON(ed, arr){ ed.root = rowFromJSON(arr, null, 0); relink(ed.root); ed.cur = {row:ed.root, idx:ed.root.items.length}; ed.done = false; }

/* ---- Text -> Baum (für Beispiele, Hilfe, „Aus Rechner“) ---- */
function findMatch(src, i){ let d = 0; for (let j = i; j < src.length; j++){ const c = src[j]; if (c === '(' || c === '[' || c === '{') d++; else if (c === ')' || c === ']' || c === '}'){ d--; if (d === 0) return j; } } return -1; }
const SUPMAP = {'⁰':'0','¹':'1','²':'2','³':'3','⁴':'4','⁵':'5','⁶':'6','⁷':'7','⁸':'8','⁹':'9','⁺':'+','⁻':'-','ⁿ':'n'};
const SUBMAP = {'₀':'0','₁':'1','₂':'2','₃':'3','₄':'4','₅':'5','₆':'6','₇':'7','₈':'8','₉':'9'};
function edParse(text){
  let src = text.replace(/[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿ]+/g, m => '^{' + [...m].map(c => SUPMAP[c]).join('') + '}').replace(/[₀₁₂₃₄₅₆₇₈₉]+/g, m => '_{' + [...m].map(c => SUBMAP[c]).join('') + '}');
  const ed = edNew();
  const sub = s => { const r = parseRow(s); return r; };
  function parseRow(s){
    const row = newRow(); let i = 0;
    const rest = () => s.slice(i);
    const operandAt = (k) => {              // Operand rechts ab Position k -> [Row, Ende]
      if (s[k] === '(') { const m = findMatch(s, k); if (m > 0) return [parseRow(s.slice(k + 1, m)), m + 1]; }
      let m = /^(√\(|wurzel\(|[A-Za-zα-ωπ_]+\(|)/.exec(s.slice(k)); let j = k;
      if (m && m[0]){ const open = k + m[0].length - 1, c = findMatch(s, open); if (c > 0) return [parseRow(s.slice(k, c + 1)), c + 1]; }
      m = /^(\d+[.,]?\d*!?|[A-Za-zα-ωπ]\w*!?|√\w+)/.exec(s.slice(k)); if (m) return [parseRow(m[0]), k + m[0].length];
      return [newRow(), k];
    };
    const termEnd = (k) => { let d = 0, j = k; for (; j < s.length; j++){ const c = s[j]; if ('([{'.includes(c)) d++; else if (')]}'.includes(c)){ if (d === 0) break; d--; } else if (d === 0 && '+-,;=<>'.includes(c) && j > k && !'^*/(+-'.includes(s[j - 1]) ) break; } return j; };
    const scripts = (k) => { let lo = null, hi = null; for (;;){ if (s[k] === '_' || s[k] === '^'){ const kind = s[k]; let val, e;
        if (s[k + 1] === '{'){ e = findMatch(s, k + 1); val = s.slice(k + 2, e); e++; } else { const m = /^[-\w.πα-ω]+/.exec(s.slice(k + 1)); if (!m) break; val = m[0]; e = k + 1 + m[0].length; }
        if (kind === '_') lo = val; else hi = val; k = e; } else break; } return [lo, hi, k]; };
    while (i < s.length){
      const c = s[i];
      if (c === '∫'){
        let [lo, hi, k] = scripts(i + 1);
        let d = 0, pos = -1, v = 'x';
        for (let j = k; j < s.length; j++){ const ch = s[j]; if ('([{'.includes(ch)) d++; else if (')]}'.includes(ch)) d--; else if (d === 0 && ch === 'd' && /^d[A-Za-zα-ω](?![\w])/.test(s.slice(j)) && j > k && s[j - 1] !== '/' && !/[A-Za-z_]/.test(s[j - 1])){ pos = j; v = s[j + 1]; break; } }
        if (pos < 0) pos = s.length;
        const n = mkNode('int', {lim: lo !== null}); let body = s.slice(k, pos).trim();
        if (body[0] === '(' && findMatch(body, 0) === body.length - 1) body = body.slice(1, -1);
        n.s[2] = parseRow(body); n.s[3] = fillRow(newRow(), v);
        if (lo !== null){ n.s[0] = parseRow(lo.replace(/^\((.*)\)$/, '$1')); n.s[1] = parseRow((hi || '').replace(/^\((.*)\)$/, '$1')); }
        rowPut(row, row.items.length, n); i = pos < s.length ? pos + 2 : s.length; continue;
      }
      if (c === '∑' || c === '∏'){
        const [lo, hi, k] = scripts(i + 1), e = termEnd(k), n = mkNode(c === '∑' ? 'sum' : 'prod');
        let body = s.slice(k, e).trim(); if (body[0] === '(' && findMatch(body, 0) === body.length - 1) body = body.slice(1, -1);
        n.s[0] = parseRow(lo || 'k=1'); n.s[1] = parseRow((hi || '').replace(/^\((.*)\)$/, '$1')); n.s[2] = parseRow(body); rowPut(row, row.items.length, n); i = e; continue;
      }
      if (rest().startsWith('lim_')){
        const [lo, , k] = scripts(i + 3), e = termEnd(k), n = mkNode('lim'); const parts = (lo || 'x→').split(/→|->/);
        let body = s.slice(k, e).trim(); if (body[0] === '(' && findMatch(body, 0) === body.length - 1) body = body.slice(1, -1);
        n.s[0] = parseRow(parts[0]); n.s[1] = parseRow(parts[1] || ''); n.s[2] = parseRow(body); rowPut(row, row.items.length, n); i = e; continue;
      }
      let m = /^([d∂])(?:\^\{?(\d)\}?)?\/[d∂]([A-Za-zα-ω])(?:\^\{?\d\}?)?/.exec(rest());
      if (m && (i === 0 || !/[A-Za-z0-9_]/.test(s[i - 1]))){
        const k = i + m[0].length, e = termEnd(k), n = mkNode('der', {n:+(m[2] || 1), p:m[1] === '∂'});
        let body = s.slice(k, e).trim(); if (body[0] === '(' && findMatch(body, 0) === body.length - 1) body = body.slice(1, -1);
        n.s[0] = fillRow(newRow(), m[3]); n.s[1] = parseRow(body); rowPut(row, row.items.length, n); i = e; continue;
      }
      if (c === '√' || c === '∛'){
        const [r, e] = operandAt(i + 1), n = mkNode('sqrt', c === '∛' ? {idx:true} : {}); n.s[0] = r; if (c === '∛') fillRow(n.s[1], '3');
        rowPut(row, row.items.length, n); i = e; continue;
      }
      m = /^(wurzel|betrag|log)\(/.exec(rest());
      if (m){ const open = i + m[0].length - 1, cl = findMatch(s, open);
        if (cl > 0){ const args = splitArgs(s.slice(open + 1, cl));
          if (m[1] === 'betrag'){ const n = mkNode('abs'); n.s[0] = parseRow(args[0]); rowPut(row, row.items.length, n); i = cl + 1; continue; }
          if (m[1] === 'wurzel'){ const n = mkNode('sqrt', args[1] ? {idx:true} : {}); n.s[0] = parseRow(args[0]); if (args[1]) n.s[1] = parseRow(args[1]); rowPut(row, row.items.length, n); i = cl + 1; continue; }
          if (m[1] === 'log' && args.length === 2){ const n = mkNode('log'); n.s[0] = parseRow(args[1]); n.s[1] = parseRow(args[0]); rowPut(row, row.items.length, n); i = cl + 1; continue; } } }
      if (c === '|'){ const e = s.indexOf('|', i + 1); if (e > 0){ const n = mkNode('abs'); n.s[0] = parseRow(s.slice(i + 1, e)); rowPut(row, row.items.length, n); i = e + 1; continue; } }
      if (c === '^' || c === '_'){
        let val, e;
        if (s[i + 1] === '{'){ e = findMatch(s, i + 1); val = s.slice(i + 2, e); e++; }
        else if (s[i + 1] === '('){ e = findMatch(s, i + 1); val = s.slice(i + 2, e); e++; }
        else { const mm = /^-?[\w.πα-ω]+/.exec(s.slice(i + 1)); if (mm){ val = mm[0]; e = i + 1 + mm[0].length; } }
        if (val !== undefined){ const n = mkNode(c === '^' ? 'sup' : 'sub'); n.s[0] = parseRow(val); rowPut(row, row.items.length, n); i = e; continue; }
      }
      if (c === '/'){
        const st = operandStart(row, row.items.length), [den, e] = operandAt(i + 1);
        if (den.items.length && row.items.length - st > 0 || den.items.length){
          const n = mkNode('frac'), taken = row.items.splice(st, row.items.length - st);
          let numRow = n.s[0]; taken.forEach(x => rowPut(numRow, numRow.items.length, x));
          if (taken.length === 1 && taken[0].t === 'c' && taken[0].v === ')'){ /* unvollständig */ }
          unwrapParens(numRow); n.s[1] = den; relinkOne(n); rowPut(row, row.items.length, n); i = e; continue;
        }
      }
      rowPut(row, row.items.length, mkChar(c === '*' ? '×' : c === '-' ? '−' : c)); i++;
    }
    return row;
  }
  function splitArgs(t){ const out = []; let d = 0, cur = ''; for (const c of t){ if ('([{'.includes(c)) d++; else if (')]}'.includes(c)) d--; if ((c === ';' || c === ',') && d === 0){ out.push(cur); cur = ''; } else cur += c; } out.push(cur); return out; }
  function unwrapParens(row){ const it = row.items; if (it.length >= 2 && it[0].t === 'c' && it[0].v === '(' && it[it.length - 1].t === 'c' && it[it.length - 1].v === ')'){ let d = 0, ok = true; for (let k = 0; k < it.length; k++){ if (it[k].t === 'c' && it[k].v === '(') d++; else if (it[k].t === 'c' && it[k].v === ')'){ d--; if (d === 0 && k < it.length - 1){ ok = false; break; } } } if (ok){ it.pop(); it.shift(); } } }
  function relinkOne(n){ n.s.forEach((r, i) => { r.owner = n; r.slot = i; }); }
  const r = parseRow(src); ed.root = r; relink(ed.root); ed.cur = {row:ed.root, idx:ed.root.items.length};
  /* äußere Klammern um genau einen Bruch/Integral/Summe… entfernen (stammen aus der Serialisierung) */
  (function unwrap(row){ const it = row.items; for (let k = 0; k + 2 < it.length + 0; k++){} for (let k = 0; k < it.length; k++){ if (it[k].t === 'c' && it[k].v === '(' && it[k + 1] && isNode(it[k + 1]) && it[k + 2] && it[k + 2].t === 'c' && it[k + 2].v === ')' && ['frac', 'int', 'sum', 'prod', 'lim', 'der'].includes(it[k + 1].t)){ it.splice(k + 2, 1); it.splice(k, 1); } } it.forEach(x => { if (isNode(x)) x.s.forEach(unwrap); }); })(ed.root);
  relink(ed.root);
  return ed;
}
function edFromText(text){ return edParse(text); }

/* ---- Darstellung (HTML) ---- */
const FUNC_RE = /(arcsin|arccos|arctan|asinh|acosh|atanh|sinh|cosh|tanh|asin|acos|atan|sin|cos|tan|cot|sec|csc|log|ln|lg|ld|exp|ggT|kgV|abs|max|min|det|inv|rang|spur)/g;
function upMask(row){
  const chars = row.items.map(it => it.t === 'c' ? it.v : '\u0000'), str = chars.join(''), mask = new Array(chars.length).fill(false);
  let m; FUNC_RE.lastIndex = 0;
  while ((m = FUNC_RE.exec(str))) for (let k = m.index; k < m.index + m[0].length; k++) mask[k] = true;
  return mask;
}
const escH = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
function edHTML(ed, opts){
  opts = opts || {}; const map = new Map(); ed.rowMap = map;
  const cur = ed.cur, showCur = opts.cursor !== false;
  const slot = (row, cls) => '<span class="slot' + (row.items.length ? '' : ' empty') + (cls ? ' ' + cls : '') + '" data-r="' + row.id + '">' + rowH(row) + '</span>';
  function rowH(row){
    map.set(row.id, row); const mask = upMask(row); let h = '', prev = 'none';
    for (let i = 0; i <= row.items.length; i++){
      if (showCur && cur.row === row && cur.idx === i) h += '<span class="mcur"></span>';
      if (i === row.items.length) break;
      const it = row.items[i], at = ' data-r="' + row.id + '" data-i="' + i + '"';
      if (it.t === 'c'){
        const v = it.v;
        if (/[A-Za-zα-ωΑ-Ω]/.test(v)) h += '<span class="mch' + (mask[i] ? ' mr' : ' mv') + '"' + at + '>' + (mask[i] ? v : '<i>' + v + '</i>') + '</span>';
        else if (/[+\-−×÷=<>≤≥≠]/.test(v)){ const un = (v === '−' || v === '-' || v === '+') && (prev === 'none' || prev === 'op' || prev === 'open'); h += '<span class="mch ' + (un ? 'mu' : 'mo') + '"' + at + '>' + escH(v === '-' ? '−' : v) + '</span>'; }
        else h += '<span class="mch"' + at + '>' + escH(v === ';' ? ';' : v) + '</span>';
        prev = /[+\-−×÷=<>≤≥≠]/.test(v) ? 'op' : (v === '(' || v === '[') ? 'open' : 'val';
        continue;
      }
      const S = it.s, sl = (k, c) => slot(S[k], c);
      let n;
      switch (it.t){
        case 'frac': n = '<span class="mf"' + at + '><span class="mfn">' + sl(0) + '</span><span class="mfd">' + sl(1) + '</span></span>'; break;
        case 'sqrt': n = '<span class="msq"' + at + '>' + (it.a.idx ? '<span class="msi">' + sl(1) + '</span>' : '') + '<svg class="msr" viewBox="0 0 12 20" preserveAspectRatio="none"><path d="M.5 12L2.8 10.5L5.5 18.5L11.5 .8" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"/></svg><span class="msb">' + sl(0) + '</span></span>'; break;
        case 'sup': n = '<span class="msp' + (/class="(mf|msq|mp)[ "]/.test('') ? ' big' : '') + '"' + at + '>' + sl(0) + '</span>'; break;
        case 'sub': n = '<span class="msbn"' + at + '>' + sl(0) + '</span>'; break;
        case 'abs': n = '<span class="mp"' + at + '>' + texDl('|') + '<span class="mpc">' + sl(0) + '</span>' + texDl('|') + '</span>'; break;
        case 'int': { const sg = '<svg class="eisg" viewBox="0 0 10 40" preserveAspectRatio="none"><path d="M8.8 1.5C8.2 .3 6.4 .3 5.8 2.4C5.4 4 5.2 6 5.2 9V31C5.2 34 5 36 4.6 37.6C4 39.7 2.2 39.7 1.2 38.5" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" vector-effect="non-scaling-stroke"/></svg>';
          n = '<span class="eint"' + at + '><span class="eis0">' + sg + (it.a.lim ? '<span class="eis"><span>' + sl(1) + '</span><span>' + sl(0) + '</span></span>' : '') + '</span><span class="eib">' + sl(2) + '</span></span><span class="mr mdx">d</span>' + sl(3) + (it.a.num ? '<span class="mo">≈</span><span class="ghost"></span>' : ''); break; }
        case 'sum': case 'prod': n = '<span class="mbig ebig"' + at + '><span class="mup">' + sl(1) + '</span>' + BIGSG(it.t) + '<span class="mdn">' + sl(0) + '</span></span>' + sl(2); break;
        case 'lim': n = '<span class="mbig ebig"' + at + '><span class="mop mr" style="font-size:1.1em">lim</span><span class="mdn">' + sl(0) + '<span class="mo">→</span>' + sl(1) + (it.a.side ? '<span class="msp">' + (it.a.side === '-' ? '−' : '+') + '</span>' : '') + '</span></span>' + sl(2); break;
        case 'der': { const dd = it.a.p ? '∂' : 'd', sn = it.a.n > 1 ? '<span class="msp">' + it.a.n + '</span>' : '';
          n = '<span class="mf"' + at + '><span class="mfn mr">' + dd + sn + sl(1) + '</span><span class="mfd mr">' + dd + sl(0) + sn + '</span></span>'; break; }
        case 'log': n = '<span class="mr fnn"' + at + '>log</span><span class="msbn">' + sl(0) + '</span><span class="mp">' + texDl('(') + '<span class="mpc">' + sl(1) + '</span>' + texDl(')') + '</span>'; break;
        case 'fn': { const nm = String(it.a.name).split('^'); n = '<span class="mr fnn"' + at + '>' + escH(nm[0]) + (nm[1] ? '<span class="msp">' + escH(nm[1].replace('-', '−')) + '</span>' : '') + '</span><span class="mp">' + texDl('(') + '<span class="mpc">' + it.s.map((_, k) => sl(k)).join('<span class="mo">;</span>') + '</span>' + texDl(')') + '</span>'; break; }
        case 'conj': n = '<span class="mov"' + at + '>' + sl(0) + '</span>'; break;
        case 'conv': n = '<span class="mcv"' + at + '>' + sl(0) + '<span class="mo marr">▸</span><span class="mr">' + escH(it.a.label) + '</span></span>'; break;
        case 'rphi': n = '<span class="mcv"' + at + '><span class="mr">r</span>=' + sl(0) + '<span class="mo">,</span><span class="mr">φ</span>=' + sl(1) + '<span class="mo">→</span><i>z</i></span>'; break;
        case 'pow': n = '<span class="mpw"' + at + '>' + sl(0) + '</span><span class="msp">' + sl(1) + '</span>'; break;
        case 'cart': n = '<span class="mcv"' + at + '>' + sl(0) + '<span class="mo">+</span>' + sl(1) + '<i>i</i></span>'; break;
        case 'eiphi': n = '<span class="mch mv"' + at + '><i>e</i></span><span class="msp"><i>i</i><span class="mdot">·</span>' + sl(0) + '</span>'; break;
        case 'tpl': { const T = CMD[it.a.k]; n = '<span class="mcv"' + at + '>' + T.p.map(x => typeof x === 'number' ? sl(x) : typeof x === 'function' ? x(sl) : x).join('') + '</span>'; break; }
        case 'floor': n = '<span class="mp"' + at + '>' + texDl('⌊') + '<span class="mpc">' + sl(0) + '</span>' + texDl('⌋') + '</span>'; break;
        case 'ceil': n = '<span class="mp"' + at + '>' + texDl('⌈') + '<span class="mpc">' + sl(0) + '</span>' + texDl('⌉') + '</span>'; break;
        case 'mat': { let t = '<table class="mtb">'; for (let r = 0; r < it.a.r; r++){ t += '<tr>'; for (let c = 0; c < it.a.c; c++) t += '<td>' + sl(r * it.a.c + c) + '</td>'; t += '</tr>'; } t += '</table>';
          const bl = it.a.br === '(' ? '(' : it.a.br === '|' ? '|' : '[', brr = it.a.br === '(' ? ')' : it.a.br === '|' ? '|' : ']';
          n = '<span class="mp"' + at + '>' + texDl(bl) + '<span class="mpc">' + t + '</span>' + texDl(brr) + '</span>'; break; }
      }
      h += n; prev = 'val';
    }
    return h;
  }
  return '<span class="tex mfield">' + rowH(ed.root) + '</span>';
}
function texDl(ch){ const d = ({'|':'M5 0V40','[':'M8 1H2.5V39H8',']':'M2 1H7.5V39H2','(':'M8.5 1C2 10 2 30 8.5 39',')':'M1.5 1C8 10 8 30 1.5 39','⌊':'M2.5 0V39H8','⌋':'M7.5 0V39H2','⌈':'M2.5 40V1H8','⌉':'M7.5 40V1H2','{':'M8 1Q4 1 4 6V16Q4 20 1 20Q4 20 4 24V34Q4 39 8 39','}':'M2 1Q6 1 6 6V16Q6 20 9 20Q6 20 6 24V34Q6 39 2 39'})[ch]; return '<svg class="dl' + (ch === '|' ? ' thin' : '') + '" viewBox="0 0 10 40" preserveAspectRatio="none"><path d="' + d + '" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" vector-effect="non-scaling-stroke"/></svg>'; }
/* Klick/Tipp auf die Darstellung -> Cursor setzen */
function edHit(ed, target, clientX){
  let el = target;
  while (el && el.nodeType === 1 && !(el.dataset && (el.dataset.i !== undefined || el.dataset.r !== undefined))) el = el.parentElement;
  if (!el || !el.dataset) return false;
  const row = ed.rowMap && ed.rowMap.get(+el.dataset.r); if (!row) return false;
  if (el.dataset.i !== undefined){
    const r = el.getBoundingClientRect(), after = clientX > r.left + r.width / 2, it = row.items[+el.dataset.i];
    if (it && it.t !== 'c' && it.s.length && !after && false) return false;
    ed.cur = {row, idx:+el.dataset.i + (after ? 1 : 0)};
  } else ed.cur = {row, idx:row.items.length};
  ed.done = false; return true;
}
/*MF-END*/

/* Tastatur */
const ktabs = $('#ktabs'), kpads = $('#kpads'), names = Object.keys(KEYPADS); let curTab = 0;
const KSHORT = {Basis:'Basis', Funktionen:'f(x)', Komplex:'a+bi', Gleichungen:'x=', Analysis:'∫dx', Matrix:'[ ]', Zahlen:'Zahl'};
names.forEach((name, i) => {
  const t = document.createElement('button'); t.className = 'tab' + (i?'':' on'); t.innerHTML = '<span class="tf">' + name + '</span><span class="ts">' + (KSHORT[name] || name) + '</span>'; t.title = name; t.onclick = () => { selectTab(i); buzz(); };
  const p = document.createElement('div'); p.className = 'pad' + (i?'':' on');
  KEYPADS[name].forEach(row => row.forEach(([label, ins, kind]) => {
    const k = document.createElement('button'); k.className = 'key k-' + kind + (label.length > 3 ? ' s' : ''); k.textContent = label;
    if (ins === '<DEL>' || ins === '<LEFT>' || ins === '<RIGHT>') holdRepeat(k, () => press(ins)); else k.onclick = () => { press(ins); buzz(); };
    p.appendChild(k);
  }));
  ktabs.appendChild(t); kpads.appendChild(p);
});
function selectTab(i){
  const dir = i >= curTab ? 1 : -1; curTab = i;
  $$('#ktabs .tab').forEach((x, j) => x.classList.toggle('on', j === i));
  $$('#kpads .pad').forEach((x, j) => { x.style.setProperty('--dir', dir); x.classList.toggle('on', j === i); });
}
let sx = 0, sy = 0;
kpads.addEventListener('touchstart', e => { sx = e.touches[0].clientX; sy = e.touches[0].clientY; }, {passive:true});
kpads.addEventListener('touchend', e => { const dx = e.changedTouches[0].clientX - sx, dy = e.changedTouches[0].clientY - sy;
  if (Math.abs(dx) > 60 && Math.abs(dx) > 2*Math.abs(dy)) { const n = curTab + (dx < 0 ? 1 : -1); if (n >= 0 && n < names.length) { selectTab(n); buzz(); } } }, {passive:true});
function holdRepeat(k, fn){
  let t1 = null, t2 = null;
  const stop = () => { clearTimeout(t1); clearInterval(t2); k.classList.remove('pr'); };
  k.addEventListener('pointerdown', e => { e.preventDefault(); k.classList.add('pr'); fn(); buzz(); t1 = setTimeout(() => { t2 = setInterval(() => { fn(); buzz(3); }, 55); }, 380); });
  ['pointerup','pointerleave','pointercancel'].forEach(ev => k.addEventListener(ev, stop));
}

/* ===== Natürlicher Formel-Editor (Eingabe) ===== */
const MFB = $('#mf'), MFIN = $('#mfin'); let ED = edNew(), kbOn = false;
function fitField(){
  let s = 26; MFB.style.fontSize = s + 'px';
  const wide = !!MFB.querySelector('.mrows');   // mehrzeilige Befehls-Vorlagen sollen auch in die Breite passen
  while (s > 13 && (MFB.scrollHeight > MFB.clientHeight + 2 || (wide && MFB.scrollWidth > MFB.clientWidth + 2))){ s -= 1; MFB.style.fontSize = s + 'px'; }
}
function mfRender(){
  MFB.innerHTML = edHTML(ED); MFB.classList.toggle('empty', ED.root.items.length === 0); fitField();
  const c = MFB.querySelector('.mcur'); if (!c) return;
  const r = c.getBoundingClientRect(), b = MFB.getBoundingClientRect();
  if (r.right > b.right - 10) MFB.scrollLeft += r.right - b.right + 30; else if (r.left < b.left + 10) MFB.scrollLeft -= b.left - r.left + 30;
  if (r.bottom > b.bottom - 4) MFB.scrollTop += r.bottom - b.bottom + 8; else if (r.top < b.top + 4) MFB.scrollTop -= b.top - r.top + 8;
}
const mfText = () => edSerialize(ED);
function mfSet(t){ if (!t){ edClear(ED); } else { ED = edFromText(t); } mfRender(); }
/* damit der übrige Code (Verlauf, Beispiele, Graph „Aus Rechner“) unverändert mit inp.value arbeiten kann */
const inp = {get value(){ return mfText(); }, set value(v){ mfSet(v); }, focus(){ if (kbOn) MFIN.focus(); }, blur(){}};
MFB.addEventListener('click', e => { if (!edHit(ED, e.target, e.clientX)) ED.cur = {row:ED.root, idx:ED.root.items.length}; ED.done = false; mfRender(); if (kbOn) MFIN.focus(); });
function kbReset(){ MFIN.value = '\u200b'; try { MFIN.setSelectionRange(1, 1); } catch(e){} }
MFIN.addEventListener('input', () => { const v = MFIN.value; if (v.length === 0) edBackspace(ED); else for (const c of v.replace(/\u200b/g, '')) edType(ED, c); kbReset(); mfRender(); });
MFIN.addEventListener('keydown', e => {
  const k = {Enter:() => calc(), ArrowLeft:() => edLeft(ED), ArrowRight:() => edRight(ED), ArrowUp:() => edVert(ED, -1), ArrowDown:() => edVert(ED, 1)}[e.key];
  if (k){ e.preventDefault(); k(); mfRender(); }
});
$('#kbBtn').onclick = () => { kbOn = !kbOn; $('#kbBtn').classList.toggle('on', kbOn); if (kbOn){ kbReset(); MFIN.focus(); } else MFIN.blur(); buzz(); };
$('#clrBtn').onclick = () => { edClear(ED); mfRender(); buzz(); };

/* Tasten der Basis-Seite: Strukturen werden direkt im Editor eingefügt */
const ACT = {
  '<C>':() => edClear(ED), '<DEL>':() => edBackspace(ED), '<LEFT>':() => edLeft(ED), '<RIGHT>':() => edRight(ED), '<UP>':() => edVert(ED, -1), '<DOWN>':() => edVert(ED, 1),
  '<EQ>':() => calc(), '<FRAC>':() => edFrac(ED), '<SQRT>':() => edStruct(ED, 'sqrt'), '<ABS>':() => edStruct(ED, 'abs'),
  '<SQ>':() => edSup(ED, '2'), '<SUP>':() => edSup(ED, null),
  '<CONJ>':() => edStruct(ED, 'conj'), '<POLAR>':() => edStruct(ED, 'polar'), '<KART>':() => edStruct(ED, 'kart'), '<RPHI>':() => edStruct(ED, 'rphi'),
  '<CART>':() => edStruct(ED, 'cart'), '<EIPHI>':() => edStruct(ED, 'eiphi'), '<ROOTALL>':() => edStruct(ED, 'rootall'), '<POW>':() => edPow(ED), '<RECIP>':() => edRecipRoot(ED),
  '<INT>':() => edStruct(ED, 'int'), '<INTD>':() => edStruct(ED, 'intd'), '<INTN>':() => edStruct(ED, 'intn'), '<DER>':() => edStruct(ED, 'der'), '<DER2>':() => edStruct(ED, 'der2'), '<PDER>':() => edStruct(ED, 'pder'),
  '<SUM>':() => edStruct(ED, 'sum'), '<PROD>':() => edStruct(ED, 'prod'), '<LIM>':() => edStruct(ED, 'lim'), '<LIMP>':() => edStruct(ED, 'limp'), '<LIMM>':() => edStruct(ED, 'limm'),
  '<MAT>':() => edStruct(ED, 'mat'), '<VEC>':() => edStruct(ED, 'vec'), '<DETM>':() => edStruct(ED, 'detm'),
  '<FLOOR>':() => edStruct(ED, 'floor'), '<CEIL>':() => edStruct(ED, 'ceil'),
  '<CBRT>':() => edStruct(ED, 'cbrt'), '<ROOTN>':() => edStruct(ED, 'rootn'), '<LOGB>':() => edStruct(ED, 'logb'),
  '<EXPE>':() => { edInsertChar(ED, 'e'); edSup(ED, null); }, '<TEN>':() => { edInsertText(ED, '10'); edSup(ED, null); },
};
function press(s){
  const tm = /^<TPL:(\w+)>$/.exec(s);
  if (tm){ edTpl(ED, tm[1]); mfRender(); return; }
  const fm = /^<FN:([^:]+):([^:]+):(\d)>$/.exec(s);
  if (fm){ edFn(ED, fm[1], fm[2], +fm[3]); mfRender(); return; }
  if (ACT[s]){ ACT[s](); mfRender(); return; }
  if (s === '<DEC>') s = st.dec ? ',' : '.';
  edInsertText(ED, s); mfRender();
}
function clearInp(){ edClear(ED); mfRender(); }
async function copyText(t){
  try { await navigator.clipboard.writeText(t); }
  catch(e){ const x = document.createElement('textarea'); x.value = t; document.body.appendChild(x); x.select(); document.execCommand('copy'); x.remove(); }
}
$('#copyBtn').onclick = async () => { if (!lastText) return; await copyText(lastText); setStatus('✓ Ergebnis kopiert'); buzz(12); setTimeout(() => setStatus(), 1500); };
$('#useBtn').onclick = () => { if (!lastText) return; press(lastText.split('\n')[0].replace(/\s+/g, ' ')); buzz(); };
mfRender();

/* Rechnen */
async function post(url, body){
  body = Object.assign({ang:st.ang, numfmt:st.numfmt || 'norm', dec:st.dec, digits:st.digits}, body);
  const r = await fetch(url, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
  return r.json();
}
function el(tag, text, cls){ const e = document.createElement(tag); if (cls) e.className = cls; e.textContent = text; return e; }
const EXAMPLES = ['x^2-4=0','∫₀³ x² dx','∑_{k=1}^{10} k²','lim_{x→0} sin(x)/x','d/dx x³','(3+4i)²','√2/2','x+y=5; x-y=1','det(matrix([[1;2];[3;4]]))','primfaktoren(360)'];
function showWelcome(){
  const box = $('#result'); box.innerHTML = '';
  box.append(el('div','Bereit.','main'));
  box.lastChild.style.fontSize = '22px';
  box.append(el('div','Beispiele zum Antippen','ex-t'));
  const w = document.createElement('div'); w.className = 'ex';
  EXAMPLES.forEach(x => { const c = el('button', x, 'xchip'); c.onclick = () => { inp.value = x; buzz(); calc(); }; w.append(c); });
  box.append(w);
}
function mathEl(tex, cls){ const d = document.createElement('div'); d.className = cls; try { d.innerHTML = texToHtml(tex, {dec:st.dec}); } catch(e){ return null; } return d; }
function altView(r){ const a = r.alt || {}; if (r.kind === 'err') return r; const q = Object.assign({}, r);
  if (st.cx === 'polar' && a.polar){ q.tex = a.polar; q.main = a.polar.replace(/\\angle/g, '∠').replace(/\^\{\\circ\}/g, '°').replace(/\\,\\mathrm\{(\w+)\}/g, ' $1'); }
  else if (st.mixed && a.mixed){ q.tex = a.mixed; q.main = a.mixed.replace(/\\frac\{(\d+)\}\{(\d+)\}/, ' $1/$2'); }
  else if (st.exfmt === 'dec' && a.dec){ q.tex = null; q.main = a.dec; }
  return q; }
function showResult(r){
  r = altView(r);
  const box = $('#result'); box.innerHTML = '';
  if (r.kind === 'err'){ box.append(el('div','Fehler','errh'), el('pre', r.msg, 'err')); lastText = ''; return; }
  const echo = r.itex ? mathEl(r.itex, 'echoTex') : null;
  box.append(echo || el('div', r.input, 'echo'));
  const m = el('pre', r.main, 'main'); const len = Math.max(...r.main.split('\n').map(x => x.length));
  m.style.fontSize = len > 34 ? '14px' : len > 22 ? '17px' : len > 12 ? '21px' : '26px';
  const f = r.tex ? mathEl(r.tex, 'resTex') : null;
  if (f){
    m.style.display = 'none';
    f.onclick = () => { f.style.display = 'none'; m.style.display = 'block'; };
    m.onclick = () => { m.style.display = 'none'; f.style.display = 'block'; };
    box.append(f, m); fitTex(f, 28, 13, false);
  } else box.append(m);
  (r.extra||[]).forEach(([l,t]) => box.append(el('div', l, 'lab'), el('pre', t, 'ext')));
  lastText = r.main; box.scrollTo({top:0});
}
async function calc(){
  if (busy) return;
  const fe = edFirstEmpty(ED.root);
  if (fe){ ED.cur = {row:fe, idx:0}; mfRender(); showResult({kind:'err', msg:'Bitte alle leeren Felder (gestrichelte Kästchen) ausfüllen.'}); buzz([20,40,20]); return; }
  const t = inp.value.trim(); if (!t) return;
  busy = true; setStatus('⏳ Berechne …');
  try {
    const res = await post('/api/eval', {text:t, deg:st.deg, dec:st.dec, digits:st.digits});
    showResult(res); buzz(res.kind === 'err' ? [20,40,20] : 14);
    if (res.kind !== 'err'){
      hist.push({inp:res.input, out:(res.main||'').split('\n')[0]}); hist = hist.slice(-200);
      localStorage.setItem('qm_hist', JSON.stringify(hist)); renderHist();
    }
    if (res.vars) { vars = res.vars; renderVars(); }
  } catch(e){ showResult({kind:'err', msg:'Keine Verbindung zum Rechenkern.\nBitte die App neu starten.'}); }
  busy = false; setStatus();
}
function renderHist(){
  const ul = $('#hlist'); ul.innerHTML = '';
  if (!hist.length) { ul.append(el('div','Noch keine Berechnungen.','empty')); return; }
  hist.slice().reverse().forEach(h => { const li = document.createElement('li');
    const s = document.createElement('span'); s.append(h.inp, document.createElement('br')); s.append(el('small','→ ' + h.out));
    li.append(s); li.onclick = () => { inp.value = h.inp; go('calc'); buzz(); }; ul.append(li); });
}
$('#hclr').onclick = () => { hist = []; localStorage.setItem('qm_hist','[]'); renderHist(); buzz(); };
function renderVars(){
  const ul = $('#vlist'); ul.innerHTML = '';
  if (!vars.length) { ul.append(el('div','Keine Variablen oder Funktionen.\nBeispiel:  a=5   oder   f(x)=x^2+1','empty')); ul.firstChild.style.whiteSpace = 'pre-line'; return; }
  vars.forEach(v => { const li = document.createElement('li'); const s = el('span', v.kind === 'v' ? v.name + ' = ' + v.text : v.text);
    li.onclick = () => { press(v.name); go('calc'); buzz(); };
    const x = el('button','✕','x'); x.onclick = async ev => { ev.stopPropagation(); const r = await post('/api/eval',{text:'vergiss '+v.name,deg:st.deg,dec:st.dec,digits:st.digits}); vars = r.vars||[]; renderVars(); buzz(); };
    li.append(s, x); ul.append(li); });
}
$('#vclr').onclick = async () => { const r = await post('/api/eval',{text:'vergiss alle',deg:st.deg,dec:st.dec,digits:st.digits}); vars = r.vars||[]; renderVars(); buzz(); };

/*GE-BEGIN*/
function sec(x){return 1/Math.cos(x);} function csc(x){return 1/Math.sin(x);} function cot(x){return 1/Math.tan(x);}
function sinc(x){return x===0?1:Math.sin(x)/x;}
function rroot(b,q){return b<0?-Math.pow(-b,1/q):Math.pow(b,1/q);}
function gamma(x){
  if(x<0.5) return Math.PI/(Math.sin(Math.PI*x)*gamma(1-x));
  x-=1; const c=[0.99999999999980993,676.5203681218851,-1259.1392167224028,771.32342877765313,-176.61502916214059,12.507343278686905,-0.13857109526572012,9.9843695780195716e-6,1.5056327351493116e-7];
  let a=c[0]; const t=x+7.5; for(let i=1;i<9;i++) a+=c[i]/(x+i);
  return Math.sqrt(2*Math.PI)*Math.pow(t,x+0.5)*Math.exp(-t)*a;
}
function factorial(n){return Math.round(n)===n&&n>=0&&n<=20?[1,1,2,6,24,120,720,5040,40320,362880,3628800,39916800,479001600,6227020800,87178291200,1307674368000,20922789888000,355687428096000,6402373705728000,121645100408832000,2432902008176640000][n]:gamma(n+1);}
function erf(x){const z=Math.abs(x),t=1/(1+0.5*z);const r=t*Math.exp(-z*z-1.26551223+t*(1.00002368+t*(0.37409196+t*(0.09678418+t*(-0.18628806+t*(0.27886807+t*(-1.13520398+t*(1.48851587+t*(-0.82215223+t*0.17087277)))))))));return x>=0?1-r:r-1;}
function erfc(x){return 1-erf(x);}
function Heaviside(x,h){return x<0?0:x>0?1:(h===undefined?0.5:h);}
function binomial(n,k){return factorial(n)/(factorial(k)*factorial(n-k));}
function LambertW(x){if(x<-1/Math.E)return NaN;let w=x<1?0:Math.log(x);for(let i=0;i<40;i++){const e=Math.exp(w),f=w*e-x;w-=f/(e*(w+1)-(w+2)*f/(2*w+2));}return w;}
function loggamma(x){return Math.log(Math.abs(gamma(x)));}
function compileJS(js){return new Function('x','y','t','P','return ('+js+');');}
function evalAt(f,x,y,t,P){try{const v=f(x,y,t,P);return typeof v==='number'?v:NaN;}catch(e){return NaN;}}
function niceStep(span,target){const raw=Math.max(span,1e-300)/target,mag=Math.pow(10,Math.floor(Math.log10(raw)));for(const m of [1,2,5,10])if(raw<=m*mag)return m*mag;return 10*mag;}
/* Marching Squares: liefert Strecken [x1,y1,x2,y2,…] in Pixeln */
function marchSegs(F,P,V,W,H,cell){
  const nx=Math.ceil(W/cell)+1,ny=Math.ceil(H/cell)+1,sx=(V.x1-V.x0)/W,sy=(V.y1-V.y0)/H,vals=new Float64Array(nx*ny);
  for(let j=0;j<ny;j++){const Y=V.y1-j*cell*sy;for(let i=0;i<nx;i++)vals[j*nx+i]=evalAt(F,V.x0+i*cell*sx,Y,0,P);}
  const out=[],it=(a,b)=>a/(a-b);
  for(let j=0;j<ny-1;j++)for(let i=0;i<nx-1;i++){
    const a=vals[j*nx+i],b=vals[j*nx+i+1],c=vals[(j+1)*nx+i+1],d=vals[(j+1)*nx+i];
    if(!(isFinite(a)&&isFinite(b)&&isFinite(c)&&isFinite(d)))continue;
    const code=(a>0?8:0)|(b>0?4:0)|(c>0?2:0)|(d>0?1:0);
    if(code===0||code===15)continue;
    if(Math.abs(a)>1e12||Math.abs(b)>1e12||Math.abs(c)>1e12||Math.abs(d)>1e12)continue;
    const top=[(i+it(a,b))*cell,j*cell],right=[(i+1)*cell,(j+it(b,c))*cell],bottom=[(i+it(d,c))*cell,(j+1)*cell],left=[i*cell,(j+it(a,d))*cell];
    const seg=(p,q)=>out.push(p[0],p[1],q[0],q[1]);
    switch(code){
      case 1:case 14:seg(left,bottom);break;
      case 2:case 13:seg(bottom,right);break;
      case 3:case 12:seg(left,right);break;
      case 4:case 11:seg(top,right);break;
      case 6:case 9:seg(top,bottom);break;
      case 7:case 8:seg(left,top);break;
      case 5:{const m=(a+b+c+d)/4;if(m>0){seg(left,top);seg(bottom,right);}else{seg(top,right);seg(left,bottom);}break;}
      case 10:{const m=(a+b+c+d)/4;if(m>0){seg(top,right);seg(left,bottom);}else{seg(left,top);seg(bottom,right);}break;}
    }
  }
  return out;
}
/* Spezialpunkte: Nullstellen N, Hoch H, Tief T, y-Achsenabschnitt Y, Schnittpunkte S */
function specialPoints(fl,P,x0,x1){
  const N=700,out=[],xs=new Float64Array(N+1),dx=(x1-x0)/N,ys=fl.map(()=>new Float64Array(N+1));
  for(let i=0;i<=N;i++)xs[i]=x0+i*dx;
  fl.forEach((o,k)=>{for(let i=0;i<=N;i++)ys[k][i]=evalAt(o.f,xs[i],0,0,P);});
  const ok=v=>isFinite(v)&&Math.abs(v)<1e7;
  const bis=(g,a,b)=>{let fa=g(a),fb=g(b);if(!(isFinite(fa)&&isFinite(fb)))return NaN;for(let n=0;n<60;n++){const m=(a+b)/2,fm=g(m);if(!isFinite(fm))return NaN;if((fa<0)===(fm<0)){a=m;fa=fm;}else{b=m;fb=fm;}}return (a+b)/2;};
  fl.forEach((o,k)=>{
    const f=x=>evalAt(o.f,x,0,0,P),Y=ys[k];let cnt=0;
    for(let i=0;i<N&&cnt<24;i++){const a=Y[i],b=Y[i+1];
      if(ok(a)&&ok(b)){
        if(a===0){out.push({x:xs[i],y:0,t:'N',c:o.c});cnt++;}
        else if(a*b<0){const r=bis(f,xs[i],xs[i+1]);if(isFinite(r)&&Math.abs(f(r))<1e-6*Math.max(1,Math.abs(a),Math.abs(b))){out.push({x:r,y:0,t:'N',c:o.c});cnt++;}}
      }
    }
    for(let i=1;i<N&&cnt<48;i++){const a=Y[i-1],b=Y[i],c=Y[i+1];
      if(ok(a)&&ok(b)&&ok(c)){const d1=b-a,d2=c-b;
        if((d1>0&&d2<0)||(d1<0&&d2>0)){const mx=d1>0;let lo=xs[i-1],hi=xs[i+1];
          for(let n=0;n<60;n++){const m1=lo+(hi-lo)/3,m2=hi-(hi-lo)/3,f1=f(m1),f2=f(m2);if(!isFinite(f1)||!isFinite(f2))break;if((f1<f2)===mx)lo=m1;else hi=m2;}
          const xm=(lo+hi)/2,ym=f(xm);
          if(isFinite(ym)&&Math.abs(ym)<1e7){if(Math.abs(ym)<1e-9)out.push({x:xm,y:0,t:'N',c:o.c});else out.push({x:xm,y:ym,t:mx?'H':'T',c:o.c});cnt++;}
        }}
    }
    if(x0<=0&&0<=x1){const y0=f(0);if(isFinite(y0))out.push({x:0,y:y0,t:'Y',c:o.c});}
  });
  for(let p=0;p<fl.length;p++)for(let q=p+1;q<fl.length;q++){
    const g=x=>evalAt(fl[p].f,x,0,0,P)-evalAt(fl[q].f,x,0,0,P);let cnt=0;
    for(let i=0;i<N&&cnt<20;i++){const a=ys[p][i]-ys[q][i],b=ys[p][i+1]-ys[q][i+1];
      if(ok(a)&&ok(b)){
        if(a===0){const yy=ys[p][i];if(ok(yy)){out.push({x:xs[i],y:yy,t:'S',c:'#8E4EC6'});cnt++;}}
        else if(a*b<0){const r=bis(g,xs[i],xs[i+1]);if(isFinite(r)&&Math.abs(g(r))<1e-6*Math.max(1,Math.abs(a),Math.abs(b))){out.push({x:r,y:evalAt(fl[p].f,r,0,0,P),t:'S',c:'#8E4EC6'});cnt++;}}
      }}
  }
  const tol=Math.abs(x1-x0)*1e-7,res=[];
  out.forEach(q=>{if(!res.some(r=>r.t===q.t&&Math.abs(r.x-q.x)<tol&&Math.abs(r.y-q.y)<1e-6+Math.abs(q.y)*1e-6))res.push(q);});
  return res;
}
function simpson(f,P,a,b,n){if(!isFinite(a)||!isFinite(b)||a===b)return 0;n=n||400;const h=(b-a)/n;let s=evalAt(f,a,0,0,P)+evalAt(f,b,0,0,P);for(let i=1;i<n;i++)s+=evalAt(f,a+i*h,0,0,P)*(i%2?4:2);return s*h/3;}
/*GE-END*/
/*GEO-BEGIN*/
const CURVE_KINDS = new Set(['func','implicit','param','polar','vline','line','segment','polygon','ineq']);
function mkG(V,W,H){return {V,W,H,sx:(V.x1-V.x0)/W,sy:(V.y1-V.y0)/H};}
const g2x=(g,px)=>g.V.x0+px*g.sx, g2y=(g,py)=>g.V.y1-py*g.sy, gX=(g,x)=>(x-g.V.x0)/g.sx, gY=(g,y)=>(g.V.y1-y)/g.sy;
function curveParam(it,P,t){const c=it.c;if(it.kind==='polar'){const r=evalAt(c.js,0,0,t,P);return [r*Math.cos(t),r*Math.sin(t)];}return [evalAt(c.jx,0,0,t,P),evalAt(c.jy,0,0,t,P)];}
/* jede Kurvenart als Streckenzug in Pixeln: [x1,y1,x2,y2,…] */
function curveSegs(it,P,g){
  const k=it.kind,c=it.c,W=g.W,H=g.H,out=[];
  if(k==='func'){
    let px0=0,py0=0,ok=false;
    for(let px=0;px<=W;px++){
      const y=evalAt(c.js,g2x(g,px),0,0,P);
      if(!isFinite(y)){ok=false;continue;}
      const py=gY(g,y);if(Math.abs(py)>1e5){ok=false;continue;}
      if(ok&&Math.abs(py-py0)<=H*1.5)out.push(px0,py0,px,py);
      px0=px;py0=py;ok=true;
    }
  }else if(k==='param'||k==='polar'){
    const a=evalAt(c.lo,0,0,0,P),b=evalAt(c.hi,0,0,0,P);
    if(isFinite(a)&&isFinite(b)&&a!==b){
      const N=2000,lim=Math.max(W,H)*2;let ok=false,px0=0,py0=0;
      for(let n=0;n<=N;n++){
        const p=curveParam(it,P,a+(b-a)*n/N);
        if(!isFinite(p[0])||!isFinite(p[1])){ok=false;continue;}
        const px=gX(g,p[0]),py=gY(g,p[1]);if(Math.abs(px)>1e5||Math.abs(py)>1e5){ok=false;continue;}
        if(ok&&Math.hypot(px-px0,py-py0)<=lim)out.push(px0,py0,px,py);
        px0=px;py0=py;ok=true;
      }
    }
  }else if(k==='implicit'||k==='ineq'){return marchSegs(c.js,P,g.V,W,H,4);}
  else if(k==='vline'){const x=evalAt(c.js,0,0,0,P);if(isFinite(x))out.push(gX(g,x),-2*H,gX(g,x),3*H);}
  else if(k==='line'||k==='segment'){
    const ax=gX(g,evalAt(c.jx1,0,0,0,P)),ay=gY(g,evalAt(c.jy1,0,0,0,P)),bx=gX(g,evalAt(c.jx2,0,0,0,P)),by=gY(g,evalAt(c.jy2,0,0,0,P));
    if([ax,ay,bx,by].every(isFinite)){
      if(k==='segment')out.push(ax,ay,bx,by);
      else{const dx=bx-ax,dy=by-ay,l=Math.hypot(dx,dy);if(l>1e-9){const m=(W+H)*4/l;out.push(ax-dx*m,ay-dy*m,ax+dx*m,ay+dy*m);}}
    }
  }else if(k==='polygon'){
    const pts=c.pts.map(p=>[gX(g,evalAt(p[0],0,0,0,P)),gY(g,evalAt(p[1],0,0,0,P))]);
    if(pts.every(p=>isFinite(p[0])&&isFinite(p[1])))for(let i=0;i<pts.length;i++){const a=pts[i],b=pts[(i+1)%pts.length];out.push(a[0],a[1],b[0],b[1]);}
  }
  return out;
}
function nearestOnSegs(s,px,py){
  let best=null,bd=Infinity;
  for(let i=0;i<s.length;i+=4){
    const ax=s[i],ay=s[i+1],dx=s[i+2]-ax,dy=s[i+3]-ay,l2=dx*dx+dy*dy;
    let t=l2>0?((px-ax)*dx+(py-ay)*dy)/l2:0;t=t<0?0:t>1?1:t;
    const qx=ax+t*dx,qy=ay+t*dy,d=(px-qx)*(px-qx)+(py-qy)*(py-qy);
    if(d<bd){bd=d;best={d:Math.sqrt(d),x:qx,y:qy,dx,dy};}
  }
  return best;
}
function segIntersect(ax,ay,bx,by,cx,cy,dx,dy){
  const rx=bx-ax,ry=by-ay,sx=dx-cx,sy=dy-cy,den=rx*sy-ry*sx;if(Math.abs(den)<1e-12)return null;
  const t=((cx-ax)*sy-(cy-ay)*sx)/den,u=((cx-ax)*ry-(cy-ay)*rx)/den;
  if(t<0||t>1||u<0||u>1)return null;return [ax+t*rx,ay+t*ry];
}
function clusterPts(pts,tol,limit){const res=[];for(const p of pts){if(!res.some(q=>Math.hypot(q[0]-p[0],q[1]-p[1])<tol))res.push(p);if(res.length>=limit)break;}return res;}
function interSegs(A,B,W,H,limit){
  const cell=24,gw=Math.ceil(W/cell)+1,gh=Math.ceil(H/cell)+1,grid=new Map(),cl=(v,m)=>v<0?0:v>m?m:v;
  for(let i=0;i<B.length;i+=4){
    const x0=Math.min(B[i],B[i+2]),x1=Math.max(B[i],B[i+2]),y0=Math.min(B[i+1],B[i+3]),y1=Math.max(B[i+1],B[i+3]);
    if(x1<0||x0>W||y1<0||y0>H)continue;
    for(let cx=cl(Math.floor(x0/cell),gw);cx<=cl(Math.floor(x1/cell),gw);cx++)for(let cy=cl(Math.floor(y0/cell),gh);cy<=cl(Math.floor(y1/cell),gh);cy++){const k=cy*(gw+1)+cx;let a=grid.get(k);if(!a){a=[];grid.set(k,a);}a.push(i);}
  }
  const out=[];
  for(let i=0;i<A.length&&out.length<limit*6;i+=4){
    const x0=Math.min(A[i],A[i+2]),x1=Math.max(A[i],A[i+2]),y0=Math.min(A[i+1],A[i+3]),y1=Math.max(A[i+1],A[i+3]);
    if(x1<0||x0>W||y1<0||y0>H)continue;
    const seen=new Set();
    for(let cx=cl(Math.floor(x0/cell),gw);cx<=cl(Math.floor(x1/cell),gw);cx++)for(let cy=cl(Math.floor(y0/cell),gh);cy<=cl(Math.floor(y1/cell),gh);cy++){
      const a=grid.get(cy*(gw+1)+cx);if(!a)continue;
      for(const j of a){if(seen.has(j))continue;seen.add(j);
        const p=segIntersect(A[i],A[i+1],A[i+2],A[i+3],B[j],B[j+1],B[j+2],B[j+3]);
        if(p&&p[0]>=-1&&p[0]<=W+1&&p[1]>=-1&&p[1]<=H+1)out.push(p);}
    }
  }
  return clusterPts(out,3,limit);
}
/* nächster Punkt auf der Kurve (Abstand in Pixel-Metrik) – für Spur und Verfeinerung */
function projectTo(it,x0,y0,g,P,segs,hint){
  const k=it.kind,c=it.c,sx=g.sx,sy=g.sy;
  const dd=(x,y)=>{const a=(x-x0)/sx,b=(y-y0)/sy;return a*a+b*b;};
  if(k==='func'){
    let lo=x0-12*sx,hi=x0+12*sx;
    for(let n=0;n<70;n++){const m1=lo+(hi-lo)/3,m2=hi-(hi-lo)/3,d1=dd(m1,evalAt(c.js,m1,0,0,P)),d2=dd(m2,evalAt(c.js,m2,0,0,P)),b1=!isFinite(d1),b2=!isFinite(d2);
      if(b1&&b2)break;if(b1)lo=m1;else if(b2)hi=m2;else if(d1<d2)hi=m2;else lo=m1;}
    const x=(lo+hi)/2,y=evalAt(c.js,x,0,0,P);return isFinite(y)?{x,y}:null;
  }
  if(k==='implicit'||k==='ineq'){
    let x=x0,y=y0;
    if(segs&&segs.length){const n=nearestOnSegs(segs,gX(g,x0),gY(g,y0));if(n){x=g2x(g,n.x);y=g2y(g,n.y);}}
    for(let n=0;n<40;n++){
      const F=evalAt(c.js,x,y,0,P);if(!isFinite(F))return null;
      const hx=sx*.05,hy=sy*.05,gx=(evalAt(c.js,x+hx,y,0,P)-evalAt(c.js,x-hx,y,0,P))/(2*hx),gy=(evalAt(c.js,x,y+hy,0,P)-evalAt(c.js,x,y-hy,0,P))/(2*hy);
      const n2=gx*gx+gy*gy;if(!(n2>0)||!isFinite(n2))break;
      const st=F/n2;x-=st*gx;y-=st*gy;
      if(Math.abs(st)*Math.sqrt(n2)<1e-13*(Math.abs(x)+Math.abs(y)+1e-300)+1e-300)break;
    }
    return {x,y};
  }
  if(k==='param'||k==='polar'){
    const a=evalAt(c.lo,0,0,0,P),b=evalAt(c.hi,0,0,0,P);if(!isFinite(a)||!isFinite(b))return null;
    const M=360,stp=(b-a)/M;let lo,hi,iters=70;
    if(hint!==undefined&&isFinite(hint)){lo=Math.max(a,hint-2*stp);hi=Math.min(b,hint+2*stp);iters=50;}   // lokale Suche (schnell)
    else{
      let bi=-1,bd=Infinity;
      for(let i=0;i<=M;i++){const p=curveParam(it,P,a+(b-a)*i/M);if(!isFinite(p[0])||!isFinite(p[1]))continue;const d=dd(p[0],p[1]);if(d<bd){bd=d;bi=i;}}
      if(bi<0)return null;
      lo=a+(b-a)*Math.max(0,bi-1)/M;hi=a+(b-a)*Math.min(M,bi+1)/M;
    }
    for(let n=0;n<iters;n++){const m1=lo+(hi-lo)/3,m2=hi-(hi-lo)/3,p1=curveParam(it,P,m1),p2=curveParam(it,P,m2),e1=dd(p1[0],p1[1]),e2=dd(p2[0],p2[1]);if(!isFinite(e1)||!isFinite(e2))break;if(e1<e2)hi=m2;else lo=m1;}
    const t=(lo+hi)/2,p=curveParam(it,P,t);return {x:p[0],y:p[1],t};
  }
  if(k==='vline'){const x=evalAt(c.js,0,0,0,P);return isFinite(x)?{x,y:y0}:null;}
  const s=segs&&segs.length?segs:curveSegs(it,P,g),n=nearestOnSegs(s,gX(g,x0),gY(g,y0));
  return n?{x:g2x(g,n.x),y:g2y(g,n.y),dx:n.dx,dy:n.dy}:null;
}
/* Tangentenrichtung in Pixel-Metrik (x/sx, y/sy) */
function tanDir(it,q,g,P,segs){
  const k=it.kind,c=it.c,sx=g.sx,sy=g.sy;
  if(k==='func'){const h=sx*.5,m=(evalAt(c.js,q.x+h,0,0,P)-evalAt(c.js,q.x-h,0,0,P))/(2*h);return isFinite(m)?[1/sx,m/sy]:null;}
  if(k==='implicit'||k==='ineq'){const hx=sx*.05,hy=sy*.05,fx=(evalAt(c.js,q.x+hx,q.y,0,P)-evalAt(c.js,q.x-hx,q.y,0,P))/(2*hx),fy=(evalAt(c.js,q.x,q.y+hy,0,P)-evalAt(c.js,q.x,q.y-hy,0,P))/(2*hy);return (isFinite(fx)&&isFinite(fy))?[-fy/sx,fx/sy]:null;}
  if(k==='param'||k==='polar'){const a=evalAt(c.lo,0,0,0,P),b=evalAt(c.hi,0,0,0,P),h=(b-a)*1e-6,p1=curveParam(it,P,q.t+h),p2=curveParam(it,P,q.t-h);return [(p1[0]-p2[0])/sx,(p1[1]-p2[1])/sy];}
  if(k==='vline')return [0,1/sy];
  if(q.dx!==undefined)return [q.dx,-q.dy];
  return null;
}
function slopeFromDir(d,g){if(!d)return null;const tx=d[0]*g.sx,ty=d[1]*g.sy;if(Math.abs(tx)<1e-12*Math.abs(ty))return Infinity;return ty/tx;}
/* Schnittpunkt zweier Kurven: Newton über Tangentenschnitt (quadratisch konvergent) */
function refineInter(A,B,x,y,g,P,sa,sb){
  const sx=g.sx,sy=g.sy;let px=x,py=y;
  if(A.kind==='implicit'||A.kind==='ineq')sa=null;   // Newton startet exakt am Schätzwert (nicht am Pixel-Streckenzug)
  if(B.kind==='implicit'||B.kind==='ineq')sb=null;
  let ha,hb;
  for(let n=0;n<12;n++){
    const qa=projectTo(A,px,py,g,P,sa,ha),qb=projectTo(B,px,py,g,P,sb,hb);if(!qa||!qb)return null;ha=qa.t;hb=qb.t;
    const ta=tanDir(A,qa,g,P),tb=tanDir(B,qb,g,P);
    const ax=qa.x/sx,ay=qa.y/sy,bx=qb.x/sx,by=qb.y/sy;
    let nx,ny;
    if(ta&&tb){const den=ta[0]*tb[1]-ta[1]*tb[0],sc=Math.hypot(ta[0],ta[1])*Math.hypot(tb[0],tb[1]);
      if(Math.abs(den)>1e-9*sc){const s=((bx-ax)*tb[1]-(by-ay)*tb[0])/den;nx=(ax+s*ta[0])*sx;ny=(ay+s*ta[1])*sy;}}
    if(nx===undefined){nx=(qa.x+qb.x)/2;ny=(qa.y+qb.y)/2;}
    const moved=Math.hypot((nx-px)/sx,(ny-py)/sy);px=nx;py=ny;if(moved<1e-10)break;
  }
  const qa=projectTo(A,px,py,g,P,sa,ha),qb=projectTo(B,px,py,g,P,sb,hb);if(!qa||!qb)return null;
  if(Math.hypot((qa.x-qb.x)/sx,(qa.y-qb.y)/sy)>.6)return null;
  return {x:(qa.x+qb.x)/2,y:(qa.y+qb.y)/2};
}
function paramExtrema(it,P,g){
  const c=it.c,a=evalAt(c.lo,0,0,0,P),b=evalAt(c.hi,0,0,0,P),out=[];if(!isFinite(a)||!isFinite(b)||a===b)return out;
  const N=1600,Y=new Float64Array(N+1);for(let n=0;n<=N;n++)Y[n]=curveParam(it,P,a+(b-a)*n/N)[1];
  for(let n=1;n<N&&out.length<24;n++){
    const y0=Y[n-1],y1=Y[n],y2=Y[n+1];if(!isFinite(y0+y1+y2))continue;const d1=y1-y0,d2=y2-y1;
    if((d1>0&&d2<0)||(d1<0&&d2>0)){const mx=d1>0;let lo=a+(b-a)*(n-1)/N,hi=a+(b-a)*(n+1)/N;
      for(let k=0;k<70;k++){const m1=lo+(hi-lo)/3,m2=hi-(hi-lo)/3,f1=curveParam(it,P,m1)[1],f2=curveParam(it,P,m2)[1];if(!isFinite(f1)||!isFinite(f2))break;if((f1<f2)===mx)lo=m1;else hi=m2;}
      const p=curveParam(it,P,(lo+hi)/2);if(isFinite(p[0])&&isFinite(p[1]))out.push({x:p[0],y:p[1],t:mx?'H':'T'});}
  }
  return out;
}
function implicitExtrema(it,P,g,segs){
  const out=[],f=(x,y)=>evalAt(it.c.js,x,y,0,P),hx=g.sx*.05,hy=g.sy*.05;
  const Fx=(x,y)=>(f(x+hx,y)-f(x-hx,y))/(2*hx),Fy=(x,y)=>(f(x,y+hy)-f(x,y-hy))/(2*hy);
  const cand=[];
  for(let i=0;i<segs.length&&cand.length<200;i+=4){
    const ax=g2x(g,segs[i]),ay=g2y(g,segs[i+1]),bx=g2x(g,segs[i+2]),by=g2y(g,segs[i+3]);
    const a1=Fx(ax,ay),b1=Fx(bx,by);if(isFinite(a1)&&isFinite(b1)&&a1*b1<=0&&!(a1===0&&b1===0))cand.push([(ax+bx)/2,(ay+by)/2,'y']);
    const a2=Fy(ax,ay),b2=Fy(bx,by);if(isFinite(a2)&&isFinite(b2)&&a2*b2<=0&&!(a2===0&&b2===0))cand.push([(ax+bx)/2,(ay+by)/2,'x']);
  }
  for(const [cx,cy,kind] of cand){
    const G=kind==='y'?Fx:Fy;let x=cx,y=cy,ok=false;
    for(let n=0;n<25;n++){
      const F0=f(x,y),G0=G(x,y);if(!isFinite(F0)||!isFinite(G0))break;
      const a=Fx(x,y),b=Fy(x,y),c1=(G(x+hx,y)-G(x-hx,y))/(2*hx),d1=(G(x,y+hy)-G(x,y-hy))/(2*hy);
      const det=a*d1-b*c1;if(!isFinite(det)||Math.abs(det)<1e-300)break;
      const dx=(F0*d1-b*G0)/det,dy=(a*G0-c1*F0)/det;x-=dx;y-=dy;
      if(Math.abs(dx)/g.sx+Math.abs(dy)/g.sy<1e-9){ok=true;break;}
    }
    if(!ok||Math.abs(f(x,y))>1e-6*(1+Math.abs(x)+Math.abs(y)))continue;
    let t='E';
    if(kind==='y'){const fxx=(Fx(x+hx,y)-Fx(x-hx,y))/(2*hx),fy=Fy(x,y);if(isFinite(fxx)&&isFinite(fy)&&fy!==0)t=(-fxx/fy<0)?'H':'T';}
    out.push({x,y,t});
  }
  return out;
}
/* ALLE Spezialpunkte: Nullstellen, y-Achsenabschnitt, Schnittpunkte, Extrema – für jede Kurvenart.
   Aufgeteilt in kleine Aufgaben, damit die Oberfläche beim Rechnen flüssig bleibt. */
function specialTasks(items,P,g){
  const funcs=items.filter(i=>i.kind==='func'),curves=items.filter(i=>CURVE_KINDS.has(i.kind)),cache=new Map(),tasks=[],W=g.W,H=g.H;
  const S=it=>{let s=cache.get(it);if(!s){s=curveSegs(it,P,g);cache.set(it,s);}return s;};
  const xAxis={kind:'line',c:{jx1:()=>0,jy1:()=>0,jx2:()=>1,jy2:()=>0}},yAxis={kind:'vline',c:{js:()=>0}};
  if(funcs.length)tasks.push(()=>specialPoints(funcs.map(i=>({f:i.c.js,c:i.col})),P,g.V.x0,g.V.x1));
  const cross=(A,B,type,col)=>()=>{
    const sa=S(A),sb=S(B),res=[];
    interSegs(sa,sb,W,H,24).forEach(p=>{const x=g2x(g,p[0]),y=g2y(g,p[1]),r=refineInter(A,B,x,y,g,P,sa,sb);res.push({x:r?r.x:x,y:r?r.y:y,t:type,c:col});});
    return res;
  };
  curves.forEach((A,i)=>{
    if(A.kind!=='func'){tasks.push(cross(A,xAxis,'N',A.col));tasks.push(cross(A,yAxis,'Y',A.col));}
    for(let j=i+1;j<curves.length;j++){const B=curves[j];if(A.kind==='func'&&B.kind==='func')continue;tasks.push(cross(A,B,'S','#8E4EC6'));}
    if(A.kind==='param'||A.kind==='polar')tasks.push(()=>paramExtrema(A,P,g).map(e=>({x:e.x,y:e.y,t:e.t,c:A.col})));
    else if(A.kind==='implicit'||A.kind==='ineq')tasks.push(()=>implicitExtrema(A,P,g,S(A)).map(e=>({x:e.x,y:e.y,t:e.t,c:A.col})));
  });
  return tasks;
}
function mergeSpecials(out,pts,g){
  pts.forEach(p=>{if(!isFinite(p.x)||!isFinite(p.y))return;const px=gX(g,p.x),py=gY(g,p.y);
    if(px<-4||px>g.W+4||py<-4||py>g.H+4)return;
    if(out.some(o=>o.t===p.t&&Math.hypot(gX(g,o.x)-px,gY(g,o.y)-py)<.8))return;out.push(p);});
}
function computeSpecials(items,P,g){const out=[];specialTasks(items,P,g).forEach(t=>mergeSpecials(out,t(),g));return out;}
/* Spur: welches Objekt liegt dem Finger am nächsten, und der Punkt darauf (inkl. Steigung) */
function traceOn(it,P,g,px,py,segs){
  const k=it.kind;
  if(k==='func'){const x=g2x(g,px),y=evalAt(it.c.js,x,0,0,P);if(!isFinite(y))return null;const h=g.sx*.5,m=(evalAt(it.c.js,x+h,0,0,P)-evalAt(it.c.js,x-h,0,0,P))/(2*h);return {x,y,m:isFinite(m)?m:null};}
  if(k==='point'){const x=evalAt(it.c.jx,0,0,0,P),y=evalAt(it.c.jy,0,0,0,P);return (isFinite(x)&&isFinite(y))?{x,y,m:null}:null;}
  const q=projectTo(it,g2x(g,px),g2y(g,py),g,P,segs);if(!q)return null;
  return {x:q.x,y:q.y,m:slopeFromDir(tanDir(it,q,g,P,segs),g)};
}
function pickTrace(items,P,g,px,py,segsOf){
  let best=-1,bd=Infinity;
  items.forEach((it,i)=>{
    let d=Infinity;
    if(it.kind==='point'){const x=evalAt(it.c.jx,0,0,0,P),y=evalAt(it.c.jy,0,0,0,P);if(isFinite(x)&&isFinite(y))d=Math.hypot(gX(g,x)-px,gY(g,y)-py);}
    else if(CURVE_KINDS.has(it.kind)){const n=nearestOnSegs(segsOf(it),px,py);if(n)d=n.d;}
    if(d<bd){bd=d;best=i;}
  });
  return best;
}
/* ===== 3D ===== */
function makePalette(c1,c2,n){const a=[];for(let i=0;i<n;i++){const t=i/(n-1);a.push('rgb('+Math.round(c1[0]+(c2[0]-c1[0])*t)+','+Math.round(c1[1]+(c2[1]-c1[1])*t)+','+Math.round(c1[2]+(c2[2]-c1[2])*t)+')');}return a;}
function sampleSurface(f,P,tx,ty,R,N){
  const n1=N+1,zv=new Float32Array(n1*n1);let zmin=Infinity,zmax=-Infinity;
  for(let i=0;i<=N;i++){const x=tx-R+2*R*i/N;for(let j=0;j<=N;j++){const z=evalAt(f,x,ty-R+2*R*j/N,0,P);zv[i*n1+j]=z;if(isFinite(z)){if(z<zmin)zmin=z;if(z>zmax)zmax=z;}}}
  return {zv,zmin,zmax,N};
}
function climb3(f,P,x,y,step,sign){
  let z=evalAt(f,x,y,0,P)*sign;
  for(let n=0;n<80;n++){let moved=false;
    for(const [dx,dy] of [[1,0],[-1,0],[0,1],[0,-1],[1,1],[1,-1],[-1,1],[-1,-1]]){const zz=evalAt(f,x+dx*step,y+dy*step,0,P)*sign;if(isFinite(zz)&&zz>z){z=zz;x+=dx*step;y+=dy*step;moved=true;break;}}
    if(!moved)step/=2;if(step<1e-12*(Math.abs(x)+Math.abs(y)+1))break;}
  return {x,y,z:z*sign};
}
function surfaceSpecials(f,P,tx,ty,R,s){
  const N=s.N,n1=N+1,out=[];let imx=-1,imn=-1,mx=-Infinity,mn=Infinity;
  for(let i=0;i<=N;i++)for(let j=0;j<=N;j++){const z=s.zv[i*n1+j];if(!isFinite(z))continue;if(z>mx){mx=z;imx=i*n1+j;}if(z<mn){mn=z;imn=i*n1+j;}}
  const at=(idx)=>[tx-R+2*R*Math.floor(idx/n1)/N,ty-R+2*R*(idx%n1)/N];
  if(imx>=0){const [x,y]=at(imx);const r=climb3(f,P,x,y,2*R/N,1);out.push({x:r.x,y:r.y,z:r.z,t:'H'});}
  if(imn>=0&&imn!==imx){const [x,y]=at(imn);const r=climb3(f,P,x,y,2*R/N,-1);out.push({x:r.x,y:r.y,z:r.z,t:'T'});}
  const z0=evalAt(f,0,0,0,P);if(isFinite(z0)&&Math.abs(0-tx)<=R&&Math.abs(0-ty)<=R)out.push({x:0,y:0,z:z0,t:'Y'});
  return out;
}
/*GEO-END*/





/*TEX-BEGIN*/
const TEX_GREEK={alpha:'α',beta:'β',gamma:'γ',delta:'δ',epsilon:'ε',varepsilon:'ε',zeta:'ζ',eta:'η',theta:'θ',vartheta:'ϑ',iota:'ι',kappa:'κ',lambda:'λ',mu:'μ',nu:'ν',xi:'ξ',pi:'π',rho:'ρ',sigma:'σ',tau:'τ',upsilon:'υ',phi:'φ',varphi:'φ',chi:'χ',psi:'ψ',omega:'ω',Gamma:'Γ',Delta:'Δ',Theta:'Θ',Lambda:'Λ',Xi:'Ξ',Pi:'Π',Sigma:'Σ',Phi:'Φ',Psi:'Ψ',Omega:'Ω'};
const TEX_BINOP={cdot:'·',times:'×',pm:'±',mp:'∓',div:'÷',wedge:'∧',vee:'∨',land:'∧',lor:'∨',cup:'∪',cap:'∩',circ:'∘',star:'⋆',bullet:'•'};
const TEX_REL={to:'→',rightarrow:'→',leftarrow:'←',leftrightarrow:'↔',Rightarrow:'⇒',Leftarrow:'⇐',Leftrightarrow:'⇔',implies:'⇒',le:'≤',leq:'≤',ge:'≥',geq:'≥',ne:'≠',neq:'≠',approx:'≈',sim:'∼',equiv:'≡',propto:'∝',in:'∈',notin:'∉',subset:'⊂',subseteq:'⊆',mid:'∣',ll:'≪',gg:'≫',mapsto:'↦'};
const TEX_ATOM={infty:'∞',partial:'∂',nabla:'∇',ldots:'…',cdots:'⋯',dots:'…',vdots:'⋮',degree:'°',prime:'′',emptyset:'∅',varnothing:'∅',forall:'∀',exists:'∃',neg:'¬',angle:'∠',triangle:'△',lbrace:'{',rbrace:'}',langle:'⟨',rangle:'⟩',lfloor:'⌊',rfloor:'⌋',lceil:'⌈',rceil:'⌉',hbar:'ℏ',ell:'ℓ',Re:'ℜ',Im:'ℑ',aleph:'ℵ',top:'⊤',bot:'⊥'};
const TEX_FUNCS=new Set(['sin','cos','tan','cot','sec','csc','arcsin','arccos','arctan','sinh','cosh','tanh','coth','ln','log','exp','max','min','det','gcd','lcm','arg','sup','inf','deg','dim','ker','mod','lg','sgn','Pr']);
const TEX_BIG={sum:'∑',prod:'∏',bigcup:'⋃',bigcap:'⋂',coprod:'∐'};
const TEX_INT={int:'∫',iint:'∬',iiint:'∭',oint:'∮'};
const TEX_BB={R:'ℝ',N:'ℕ',Z:'ℤ',Q:'ℚ',C:'ℂ',P:'ℙ'};
/* Klammern/Striche als dehnbare SVG-Zeichen: passen sich der Höhe des Inhalts an */
const TEX_DL={'(':'M8.5 1C2 10 2 30 8.5 39',')':'M1.5 1C8 10 8 30 1.5 39','[':'M8 1H2.5V39H8',']':'M2 1H7.5V39H2','|':'M5 0V40','‖':'M3.2 0V40M6.8 0V40',
 '{':'M8 1C4 1 5 8 5 12 5 17 3 19 1.5 20 3 21 5 23 5 28 5 32 4 39 8 39','}':'M2 1C6 1 5 8 5 12 5 17 7 19 8.5 20 7 21 5 23 5 28 5 32 6 39 2 39',
 '⌊':'M2.5 0V39H8','⌋':'M7.5 0V39H2','⌈':'M2.5 40V1H8','⌉':'M7.5 40V1H2','⟨':'M8 1L2 20L8 39','⟩':'M2 1L8 20L2 39'};
function texToHtml(src,opt){
  opt=opt||{};
  const esc=s=>String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
  const dl=ch=>{if(!ch)return '';const d=TEX_DL[ch];if(!d)return esc(ch);
    return '<svg class="dl'+(ch==='|'?' thin':'')+'" viewBox="0 0 10 40" preserveAspectRatio="none"><path d="'+d+'" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"/></svg>';};
  const toks=[];
  for(let k=0;k<src.length;){
    const c=src[k];
    if(c==='\\'){
      const n=src[k+1];
      if(n==='\\'){toks.push({t:'nl'});k+=2;continue;}
      const m=/^\\([A-Za-z]+)/.exec(src.slice(k));
      if(m){
        if((m[1]==='text'||m[1]==='mbox'||m[1]==='textbf')&&src[k+m[0].length]==='{'){
          let d=0,j=k+m[0].length;const st=j+1;
          for(;j<src.length;j++){if(src[j]==='{')d++;else if(src[j]==='}'){d--;if(d===0)break;}}
          toks.push({t:'text',v:src.slice(st,j)});k=j+1;continue;
        }
        toks.push({t:'cmd',v:m[1]});k+=m[0].length;continue;
      }
      toks.push({t:'cmd',v:n===undefined?'':n});k+=2;continue;
    }
    if(c==='{'||c==='}'||c==='^'||c==='_'||c==='&'){toks.push({t:c});k++;continue;}
    if(c===' '||c==='\n'||c==='\t'){k++;continue;}
    const m=/^\d+(?:[.,]\d+)?/.exec(src.slice(k));
    if(m){toks.push({t:'num',v:m[0]});k+=m[0].length;continue;}
    toks.push({t:'ch',v:c});k++;
  }
  let p=0,up=0;
  const peek=()=>toks[p];
  const isStop=st=>{const t=toks[p];if(!t)return true;
    if(t.t==='}'&&st.has('}'))return true;
    if((t.t==='&'||t.t==='nl')&&st.has('cell'))return true;
    if(t.t==='cmd'&&t.v==='right'&&st.has('right'))return true;
    if(t.t==='cmd'&&t.v==='end'&&st.has('end'))return true;
    return false;};
  const S_CLOSE=new Set(['}']);
  function seq(st){let h='',prev='none';while(!isStop(st)){const b=p;const r=item(prev);h+=r.h;prev=r.c;if(p===b)p++;}return h;}
  function group(){const t=peek();if(!t)return '';if(t.t==='{'){p++;const h=seq(S_CLOSE);if(peek()&&peek().t==='}')p++;return h;}return atom().h;}
  function chAtom(c){
    if(c==='+'||c==='-')return {h:'',k:'n',c:'bin',pm:c};
    if(/[A-Za-z]/.test(c))return {h:up>0?'<span class="mr">'+c+'</span>':'<i>'+c+'</i>',k:'n',c:'val'};
    if(c==='='||c==='<'||c==='>')return {h:'<span class="mo">'+esc(c)+'</span>',k:'n',c:'rel'};
    if(c==='*')return {h:'<span class="mo">∗</span>',k:'n',c:'bin'};
    if(c===',')return {h:',<span class="sp"></span>',k:'n',c:'bin'};
    if(c==='('||c==='[')return {h:esc(c),k:'n',c:'open'};
    if(c==="'")return {h:'′',k:'n',c:'val'};
    return {h:esc(c),k:'n',c:'val'};
  }
  function delim(t){if(!t)return '';if(t.t==='ch')return t.v==='.'?'':t.v;if(t.t==='cmd'){if(t.v==='{'||t.v==='lbrace')return '{';if(t.v==='}'||t.v==='rbrace')return '}';if(t.v==='|')return '‖';if(TEX_ATOM[t.v])return TEX_ATOM[t.v];return '';}if(t.t==='{')return '{';if(t.t==='}')return '}';return '';}
  function skipBraced(){if(peek()&&peek().t==='{'){while(peek()&&peek().t!=='}')p++;p++;}}
  function envName(){let n='';if(peek()&&peek().t==='{'){p++;while(peek()&&peek().t!=='}'){const t=toks[p++];n+=(t.v||'');}p++;}return n;}
  function atom(){
    const t=toks[p++];if(!t)return {h:'',k:'n',c:'val'};
    switch(t.t){
      case 'num':return {h:'<span class="mn">'+esc(opt.dec?t.v.replace('.',','):t.v)+'</span>',k:'n',c:'val'};
      case 'text':return {h:'<span class="mt">'+esc(t.v)+'</span>',k:'n',c:'val'};
      case '{':{const h=seq(S_CLOSE);if(peek()&&peek().t==='}')p++;return {h,k:'n',c:'val'};}
      case 'ch':return chAtom(t.v);
      case 'cmd':return cmd(t.v);
      case '&':case 'nl':return {h:'',k:'n',c:'val'};
      default:return {h:esc(t.t),k:'n',c:'val'};
    }
  }
  const V=h=>({h,k:'n',c:'val'});
  function cmd(v){
    if(TEX_GREEK[v])return V(v[0]===v[0].toUpperCase()?'<span class="mr">'+TEX_GREEK[v]+'</span>':'<i>'+TEX_GREEK[v]+'</i>');
    if(TEX_BINOP[v])return {h:'<span class="mo">'+TEX_BINOP[v]+'</span>',k:'n',c:'bin'};
    if(TEX_REL[v])return {h:'<span class="mo">'+TEX_REL[v]+'</span>',k:'n',c:'rel'};
    if(TEX_ATOM[v])return V(TEX_ATOM[v]);
    if(TEX_BIG[v]){while(peek()&&peek().t==='cmd'&&(peek().v==='limits'||peek().v==='nolimits'))p++;return {h:TEX_BIG[v],k:'big',c:'val'};}
    if(TEX_INT[v]){while(peek()&&peek().t==='cmd'&&(peek().v==='limits'||peek().v==='nolimits'))p++;return {h:TEX_INT[v],k:'int',c:'val'};}
    if(v==='lim'){while(peek()&&peek().t==='cmd'&&(peek().v==='limits'||peek().v==='nolimits'))p++;return {h:'<span class="mr">lim</span>',k:'big',c:'val'};}
    if(TEX_FUNCS.has(v))return V('<span class="mr">'+v+'</span><span class="sp"></span>');
    switch(v){
      case 'frac':case 'dfrac':case 'tfrac':{const a=group(),b=group();return V('<span class="mf"><span class="mfn">'+a+'</span><span class="mfd">'+b+'</span></span>');}
      case 'binom':case 'dbinom':{const a=group(),b=group();return V('<span class="mp">'+dl('(')+'<span class="mpc"><span class="mf nob"><span class="mfn">'+a+'</span><span class="mfd">'+b+'</span></span></span>'+dl(')')+'</span>');}
      case 'sqrt':{let idx='';if(peek()&&peek().t==='ch'&&peek().v==='['){p++;while(peek()&&!(peek().t==='ch'&&peek().v===']'))idx+=item('none').h;p++;}
        const b=group();
        return V('<span class="msq">'+(idx?'<span class="msi">'+idx+'</span>':'')+'<svg class="msr" viewBox="0 0 12 20" preserveAspectRatio="none"><path d="M.5 12L2.8 10.5L5.5 18.5L11.5 .8" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"/></svg><span class="msb">'+b+'</span></span>');}
      case 'left':{const o=delim(toks[p++]);const inner=seq(new Set(['right']));let c='';
        if(peek()&&peek().t==='cmd'&&peek().v==='right'){p++;c=delim(toks[p++]);}
        return V('<span class="mp">'+dl(o)+'<span class="mpc">'+inner+'</span>'+dl(c)+'</span>');}
      case 'right':return V('');
      case 'begin':{
        const env=envName();if(env==='array')skipBraced();
        const rows=[[]];
        for(;;){
          const cell=seq(new Set(['cell','end']));rows[rows.length-1].push(cell);
          const t=peek();if(!t)break;
          if(t.t==='&'){p++;continue;}
          if(t.t==='nl'){p++;rows.push([]);continue;}
          if(t.t==='cmd'&&t.v==='end'){p++;skipBraced();break;}
          p++;
        }
        const left=/^(array|aligned|cases)$/.test(env)||/^(align)/.test(env);
        const body='<table class="mtb'+(left?' l':'')+'">'+rows.map(r=>'<tr>'+r.map(c=>'<td>'+c+'</td>').join('')+'</tr>').join('')+'</table>';
        const D={pmatrix:['(',')'],bmatrix:['[',']'],Bmatrix:['{','}'],vmatrix:['|','|'],Vmatrix:['‖','‖'],cases:['{','']};
        const d=D[env];
        if(!d)return V(body);
        return V('<span class="mp">'+dl(d[0])+'<span class="mpc">'+body+'</span>'+dl(d[1])+'</span>');}
      case 'operatorname':case 'mathrm':case 'mathsf':case 'mathit':case 'textrm':{up++;const h=group();up--;return V('<span class="mr">'+h+'</span>');}
      case 'mathbf':case 'boldsymbol':case 'bm':{const h=group();return V('<b>'+h+'</b>');}
      case 'mathbb':{const t=peek();let h='';if(t&&t.t==='{'){p++;while(peek()&&peek().t!=='}'){const q=toks[p++];h+=TEX_BB[q.v]||q.v||'';}p++;}else{const q=toks[p++];h=q?(TEX_BB[q.v]||q.v):'';}return V(esc(h));}
      case 'mathcal':case 'mathscr':case 'mathfrak':{const h=group();return V('<i>'+h+'</i>');}
      case 'overline':case 'bar':{const h=group();return V('<span class="mov">'+h+'</span>');}
      case 'underline':{const h=group();return V('<u>'+h+'</u>');}
      case 'hat':case 'widehat':{const h=group();return V('<span class="mac"><span class="mah">^</span>'+h+'</span>');}
      case 'vec':{const h=group();return V('<span class="mac"><span class="mah">→</span>'+h+'</span>');}
      case 'tilde':case 'widetilde':{const h=group();return V('<span class="mac"><span class="mah">~</span>'+h+'</span>');}
      case 'dot':{const h=group();return V('<span class="mac"><span class="mah">˙</span>'+h+'</span>');}
      case 'displaystyle':case 'textstyle':case 'scriptstyle':case 'limits':case 'nolimits':case '!':case 'allowbreak':return V('');
      case 'big':case 'Big':case 'bigg':case 'Bigg':case 'bigl':case 'bigr':case 'Bigl':case 'Bigr':case 'biggl':case 'biggr':{return V(dl(delim(toks[p++])));}
      case ',':case ';':case ':':case ' ':case 'thinspace':case 'medspace':return V('<span class="sp"></span>');
      case 'quad':return V('<span class="sp" style="width:1em"></span>');
      case 'qquad':return V('<span class="sp" style="width:2em"></span>');
      case '{':return V('{');case '}':return V('}');
      case '|':return V(dl('‖'));
      case '%':case '#':case '&':case '_':case '$':return V(v);
      default:return V('<span class="mr">\\'+esc(v)+'</span>');
    }
  }
  function scriptArg(){const t=peek();if(!t)return '';if(t.t==='{'){p++;const h=seq(S_CLOSE);if(peek()&&peek().t==='}')p++;return h;}return atom().h;}
  function item(prev){
    const a=atom();let sub=null,sup=null;
    if(a.pm){const un=(prev==='none'||prev==='bin'||prev==='rel'||prev==='open');a.h='<span class="'+(un?'mu':'mo')+'">'+(a.pm==='-'?'−':'+')+'</span>';}
    while(peek()&&(peek().t==='^'||peek().t==='_')){const k=toks[p++].t;const arg=scriptArg();if(k==='^')sup=arg;else sub=arg;}
    let h;
    if(a.k==='int'){h='<span class="mint"><span class="mi">'+a.h+'</span>'+((sub!==null||sup!==null)?'<span class="mis"><span>'+(sup||'')+'</span><span>'+(sub||'')+'</span></span>':'')+'</span>';}
    else if(a.k==='big'){h=(sub===null&&sup===null)?'<span class="mbig"><span class="mop">'+a.h+'</span></span>':'<span class="mbig"><span class="mup">'+(sup||'')+'</span><span class="mop">'+a.h+'</span><span class="mdn">'+(sub||'')+'</span></span>';}
    else if(sub!==null&&sup!==null)h=a.h+'<span class="mss"><span>'+sup+'</span><span>'+sub+'</span></span>';
    else if(sup!==null)h=a.h+'<span class="msp'+(/class="(mf|msq|mp)[ "]/.test(sup)?' big':'')+'">'+sup+'</span>';
    else if(sub!==null)h=a.h+'<span class="msbn">'+sub+'</span>';
    else h=a.h;
    return {h,c:(sup!==null||sub!==null)?'val':a.c};
  }
  return '<span class="tex">'+seq(new Set())+'</span>';
}
/* Schrift so weit verkleinern, bis die Formel in die Box passt (Breite, optional Höhe) */
function fitTex(box,px,min,withHeight){
  box.style.fontSize=px+'px';
  if(!box.clientWidth)return;
  let s=px;
  while(s>min&&(box.scrollWidth>box.clientWidth+1||(withHeight&&box.scrollHeight>box.clientHeight+1))){s-=1;box.style.fontSize=s+'px';}
}
/*TEX-END*/



/* ===== Graph-Oberfläche ===== */
const GST = {grid:0, eq:false, sp:false, tr:false, d3:false};
let items = [], sl = {}, P = {}, V = {x0:-10,x1:10,y0:-6,y1:6}, W = 300, H = 300;
let selMark = null, specials = [], lastIn = null, parsedOnce = false, animOn = false, drawQ = false;
const view3 = {yaw:-0.7, pitch:0.55, tx:0, ty:0, R:5}, slUI = {}, COL = {p:[]};
const cv = $('#cv'), ctx = cv.getContext('2d'), tip = $('#gtip'), offc = document.createElement('canvas');
const GRIDS = ['Gitter','Fein','Polar','Aus'];
const TYPEC = {N:'#2E9E5B', H:'#E5484D', T:'#3E63DD', Y:'#F5A623', S:'#8E4EC6', E:'#E67E22'};
const TYPEN = {N:'Nullstelle', H:'Hochpunkt', T:'Tiefpunkt', Y:'y-Achsenabschnitt', S:'Schnittpunkt', E:'Randpunkt'};
function refreshColors(){
  const g = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  ['line','line2','dim','text','pat','inbg','bg','kacc','kacc2','g1','g2'].forEach(k => COL[k] = g('--' + k));
  COL.p = [0,1,2,3,4,5,6,7].map(i => g('--p' + i));
}
const colorOf = i => COL.p[i % 8] || '#888888';
function hexRGB(h){ h = (h || '#888888').replace('#',''); if (h.length === 3) h = h.split('').map(c => c+c).join(''); return [parseInt(h.slice(0,2),16)||0, parseInt(h.slice(2,4),16)||0, parseInt(h.slice(4,6),16)||0]; }
const X = x => (x - V.x0) / (V.x1 - V.x0) * W, Y = y => H - (y - V.y0) / (V.y1 - V.y0) * H;
const fmt2 = v => { const s = String(parseFloat(v.toPrecision(5))); return st.dec ? s.replace('.',',') : s; };
const fmt = v => { const s = String(parseFloat(v.toPrecision(10))); return st.dec ? s.replace('.',',') : s; };

/* Laden / Speichern */
(function(){
  let g = null; try { g = JSON.parse(localStorage.getItem('qm_g') || 'null'); } catch(e){}
  if (g && Array.isArray(g.items) && g.items.length){
    items = g.items.map(i => ({text:String(i.text || ''), vis:i.vis !== false}));
    if (g.V && isFinite(g.V.x0) && g.V.x1 > g.V.x0 && g.V.y1 > g.V.y0) V = g.V;
    if (g.GST) { Object.assign(GST, g.GST); GST.d3 = false; }
    if (g.sl) for (const n in g.sl) sl[n] = Object.assign({dir:1}, g.sl[n], {anim:false});
  } else items = [{text:'f(x)=sin(x)', vis:true}, {text:'a*x^2/10', vis:true}];
})();
let gsT = null;
function gsaveNow(){ try { localStorage.setItem('qm_g', JSON.stringify({items:items.map(i => ({text:i.text, vis:i.vis})), sl, V, GST})); } catch(e){} }
function gsaveSoon(){ clearTimeout(gsT); gsT = setTimeout(gsaveNow, 400); }

/* Zeichenfläche */
function sizeCanvas(){
  const d = window.devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight; if (!w || !h) return;
  W = w; H = h; cv.width = Math.round(w*d); cv.height = Math.round(h*d); ctx.setTransform(d,0,0,d,0,0);
  if (GST.eq) equalize(); draw();
}
new ResizeObserver(() => sizeCanvas()).observe(cv);
function requestDraw(){ if (drawQ) return; drawQ = true; requestAnimationFrame(() => { drawQ = false; draw(); }); }
function equalize(){ const cy = (V.y0 + V.y1)/2, sp = (V.x1 - V.x0) * H / W; V.y0 = cy - sp/2; V.y1 = cy + sp/2; }
function graphShow(){ sizeCanvas(); if (!parsedOnce){ parsedOnce = true; reparse(); } requestDraw(); }

/* Objekte (Algebra-Liste) */
function setNote(it, t, err){ const e = it.noteEl; if (!e) return; if (e.textContent !== t) e.textContent = t; e.className = err ? 'aerr' : 'ainfo'; e.style.display = t ? 'block' : 'none'; }
function updateNote(it){
  const r = it.res;
  if (it.texEl){ if (r && r.kind !== 'err' && r.tex){ try { it.texEl.innerHTML = texToHtml(r.tex, {dec:st.dec}); it.texEl.style.display = 'block'; } catch(e){ it.texEl.style.display = 'none'; } } else it.texEl.style.display = 'none'; }
  if (!r){ setNote(it, ''); return; }
  if (r.kind === 'err') setNote(it, r.msg, true);
  else if (r.kind === 'surface') setNote(it, GST.d3 ? '3D-Fläche' : 'Nur im 3D-Modus sichtbar (Knopf „3D“)');
  else if (r.kind === 'slider') setNote(it, 'Schieberegler ' + r.name + ' (siehe unten)');
  else if (r.kind === 'def') setNote(it, 'Definition gespeichert');
  else if (r.kind !== 'area') setNote(it, '');
}
function renderAlg(focusIdx){
  const box = $('#arows'); box.innerHTML = '';
  items.forEach((it, i) => {
    const wrap = document.createElement('div'), row = document.createElement('div'); row.className = 'arow';
    const dot = document.createElement('button'); dot.className = 'adot'; dot.setAttribute('aria-label', 'Sichtbarkeit');
    const paint = () => { dot.style.borderColor = colorOf(i); dot.style.background = it.vis ? colorOf(i) : 'transparent'; };
    paint(); dot.onclick = () => { it.vis = !it.vis; paint(); gsaveSoon(); requestDraw(); buzz(); };
    const inp = document.createElement('input'); inp.className = 'ain'; inp.value = it.text; inp.placeholder = 'f(x)=…   x²+y²=9   (1;2)   y>x^2';
    inp.autocomplete = 'off'; inp.autocapitalize = 'off'; inp.spellcheck = false; inp.setAttribute('autocorrect','off');
    inp.addEventListener('input', () => { it.text = inp.value; scheduleParse(); });
    inp.addEventListener('focus', () => { lastIn = inp; });
    inp.addEventListener('keydown', e => { if (e.key === 'Enter'){ e.preventDefault(); clearTimeout(ptimer); reparse(); inp.blur(); } });
    const del = document.createElement('button'); del.className = 'adel'; del.textContent = '✕';
    del.onclick = () => { items.splice(i, 1); if (!items.length) items.push({text:'', vis:true}); renderAlg(); scheduleParse(); buzz(); };
    row.append(dot, inp, del);
    const texEl = document.createElement('div'); texEl.className = 'atex'; texEl.style.display = 'none'; it.texEl = texEl;
    const note = document.createElement('div'); note.className = 'ainfo'; note.style.display = 'none';
    it.noteEl = note; it.inEl = inp; wrap.append(row, texEl, note); box.append(wrap); updateNote(it);
  });
  if (focusIdx !== undefined && items[focusIdx]) items[focusIdx].inEl.focus();
}
function addItem(text){ items.push({text:text || '', vis:true}); renderAlg(items.length - 1); if (text) scheduleParse(); buzz(); }
let ptimer = null, pseq = 0;
function scheduleParse(){ clearTimeout(ptimer); ptimer = setTimeout(reparse, 350); gsaveSoon(); }
function compileItem(it){
  const r = it.res; it.c = null;
  if (!r || ['err','empty','slider','def'].includes(r.kind)) return;
  try {
    const c = {};
    for (const k of ['js','jx','jy','lo','hi','jx1','jy1','jx2','jy2']) if (r[k] != null) c[k] = compileJS(r[k]);
    if (r.pts) c.pts = r.pts.map(p => [compileJS(p[0]), compileJS(p[1])]);
    for (const k in c) if (typeof c[k] === 'function') { try { c[k](1,1,1,P); } catch(e){ if (e instanceof ReferenceError) throw e; } }
    it.c = c;
  } catch(e){ it.res = {kind:'err', msg:'Nicht darstellbar: ' + e.message, params:[]}; }
}
async function reparse(){
  const my = ++pseq; let r;
  try { r = await post('/api/gparse', {entries:items.map(i => i.text), dec:st.dec}); }
  catch(e){ items.forEach(it => setNote(it, 'Keine Verbindung zum Rechenkern.', true)); return; }
  if (my !== pseq) return;
  (r.results || []).forEach((res, i) => { const it = items[i]; if (!it) return; it.res = res; });
  syncSliders();
  items.forEach(it => { compileItem(it); it.areaNote = false; updateNote(it); });
  gsaveSoon(); requestDraw();
}

/* Schieberegler */
function mkSlider(v){ const m = Math.max(5, Math.ceil(Math.abs(v) * 2)); return {v:v, defv:v, min:-m, max:m, anim:false, dir:1}; }
function syncSliders(){
  const need = new Set(), defs = {};
  items.forEach(it => { const r = it.res; if (!r) return; if (r.kind === 'slider'){ defs[r.name] = r; need.add(r.name); } (r.params || []).forEach(n => need.add(n)); });
  let changed = false;
  for (const n of need){
    const d = defs[n];
    if (!sl[n]){ sl[n] = mkSlider(d ? d.value : 1); changed = true; }
    else if (d && sl[n].defv !== d.value){ sl[n] = mkSlider(d.value); changed = true; }
  }
  for (const n of Object.keys(sl)) if (!need.has(n)){ delete sl[n]; changed = true; }
  for (const k of Object.keys(P)) if (!sl[k]) delete P[k];
  for (const n in sl) P[n] = sl[n].v;
  if (changed || Object.keys(slUI).length !== Object.keys(sl).length) renderSliders();
}
function setRange(r, s){ r.min = s.min; r.max = s.max; r.step = (s.max - s.min) / 400; r.value = s.v; }
function renderSliders(){
  const box = $('#slid'); box.innerHTML = ''; for (const k in slUI) delete slUI[k];
  const names = Object.keys(sl).sort(); if (!names.length) return;
  box.append(el('div', 'Schieberegler', 'ex-t'));
  names.forEach(n => {
    const s = sl[n], row = document.createElement('div'); row.className = 'slrow';
    const lab = el('span', n, 'sln'), val = el('span', fmt(s.v), 'slv');
    const range = document.createElement('input'); range.type = 'range'; setRange(range, s);
    range.oninput = () => { s.v = parseFloat(range.value); P[n] = s.v; val.textContent = fmt(s.v); requestDraw(); gsaveSoon(); };
    const play = el('button', s.anim ? '❚❚' : '▶', 'slp'); play.onclick = () => { s.anim = !s.anim; play.textContent = s.anim ? '❚❚' : '▶'; if (s.anim) startAnim(); buzz(); };
    const mk = (v, key) => { const i = document.createElement('input'); i.type = 'number'; i.value = v; i.className = 'slmm'; i.onchange = () => { const x = parseFloat(i.value); if (isFinite(x)){ s[key] = x; if (s.min >= s.max) s.max = s.min + 1; s.v = Math.min(s.max, Math.max(s.min, s.v)); P[n] = s.v; setRange(range, s); val.textContent = fmt(s.v); requestDraw(); gsaveSoon(); } }; return i; };
    const line2 = document.createElement('div'); line2.className = 'slrow2';
    line2.append(el('small', 'min'), mk(s.min, 'min'), el('small', 'max'), mk(s.max, 'max'));
    const top = document.createElement('div'); top.className = 'sltop'; top.append(lab, range, val, play);
    row.append(top, line2); box.append(row); slUI[n] = {range, val, play};
  });
}
function animTick(){
  let any = false;
  for (const n in sl){ const s = sl[n]; if (!s.anim) continue; any = true;
    s.v += s.dir * (s.max - s.min) / 260;
    if (s.v >= s.max){ s.v = s.max; s.dir = -1; } if (s.v <= s.min){ s.v = s.min; s.dir = 1; }
    P[n] = s.v; const u = slUI[n]; if (u){ u.range.value = s.v; u.val.textContent = fmt(s.v); } }
  if (any){ draw(); requestAnimationFrame(animTick); } else animOn = false;
}
function startAnim(){ if (!animOn){ animOn = true; requestAnimationFrame(animTick); } }

/* Zeichnen – 2D */

/* Spezialpunkte für ALLE Kurvenarten – wird im Ruhezustand neu berechnet, während des Verschiebens bleiben die alten Punkte stehen */
let specSig = '', specPend = '', specRun = 0;
function curveItems(){ const a = []; items.forEach((it, i) => { if (it.vis && it.c && it.res && CURVE_KINDS.has(it.res.kind)) a.push({kind:it.res.kind, c:it.c, col:colorOf(i)}); }); return a; }
function scheduleSpecials(){
  if (ptr.size > 0 || animOn) return;
  const sig = JSON.stringify([V.x0, V.x1, V.y0, V.y1, W, H, P, items.map(i => [i.text, i.vis])]);
  if (sig === specSig || sig === specPend) return;
  specPend = sig; const my = ++specRun;
  setTimeout(() => {
    if (my !== specRun) return;
    const g = mkG(V, W, H), tasks = specialTasks(curveItems(), P, g), out = []; let k = 0;
    if (!tasks.length){ specials = []; specSig = sig; requestDraw(); return; }
    const step = () => {
      if (my !== specRun) return;
      if (ptr.size > 0 || animOn){ specPend = ''; return; }
      const t0 = Date.now();
      do { mergeSpecials(out, tasks[k++](), g); } while (k < tasks.length && Date.now() - t0 < 10);
      specials = out.slice(); requestDraw();
      if (k < tasks.length) setTimeout(step, 0); else specSig = sig;
    };
    step();
  }, 140);
}
function drawSegs(s){ ctx.beginPath(); for (let k = 0; k < s.length; k += 4){ ctx.moveTo(s[k], s[k+1]); ctx.lineTo(s[k+2], s[k+3]); } ctx.stroke(); }
function drawGrid(){
  const mode = GST.grid, xs = niceStep(V.x1 - V.x0, 6), ys = niceStep(V.y1 - V.y0, 6);
  const sxp = (V.x1 - V.x0) / W, syp = (V.y1 - V.y0) / H;
  const ax = Math.min(Math.max(X(0), 4), W - 46), ay = Math.min(Math.max(Y(0), 4), H - 16);
  ctx.lineWidth = 1; ctx.strokeStyle = COL.line2; ctx.font = '10px system-ui'; ctx.fillStyle = COL.dim;
  if (mode === 2){
    const rm = Math.max(Math.hypot(V.x0, V.y0), Math.hypot(V.x1, V.y0), Math.hypot(V.x0, V.y1), Math.hypot(V.x1, V.y1));
    ctx.globalAlpha = .5;
    for (let k = 1; k * xs <= rm && k < 150; k++){ ctx.beginPath(); ctx.ellipse(X(0), Y(0), k*xs/sxp, k*xs/syp, 0, 0, 2*Math.PI); ctx.stroke(); }
    for (let a = 0; a < 12; a++){ const t = a * Math.PI / 6; ctx.beginPath(); ctx.moveTo(X(0), Y(0)); ctx.lineTo(X(rm*Math.cos(t)), Y(rm*Math.sin(t))); ctx.stroke(); }
    ctx.globalAlpha = 1;
    for (let k = 1; k * xs <= V.x1 && k < 150; k++) ctx.fillText(fmt(k*xs), X(k*xs) + 2, ay + 11);
  } else {
    if (mode === 1){ ctx.globalAlpha = .22; const mx = xs/5, my = ys/5;
      for (let v = Math.ceil(V.x0/mx)*mx; v <= V.x1; v += mx){ ctx.beginPath(); ctx.moveTo(X(v), 0); ctx.lineTo(X(v), H); ctx.stroke(); }
      for (let v = Math.ceil(V.y0/my)*my; v <= V.y1; v += my){ ctx.beginPath(); ctx.moveTo(0, Y(v)); ctx.lineTo(W, Y(v)); ctx.stroke(); } }
    ctx.globalAlpha = (mode === 3) ? 0 : .55;
    for (let v = Math.ceil(V.x0/xs)*xs; v <= V.x1; v += xs){ ctx.beginPath(); ctx.moveTo(X(v), 0); ctx.lineTo(X(v), H); ctx.stroke(); }
    for (let v = Math.ceil(V.y0/ys)*ys; v <= V.y1; v += ys){ ctx.beginPath(); ctx.moveTo(0, Y(v)); ctx.lineTo(W, Y(v)); ctx.stroke(); }
    ctx.globalAlpha = 1;
    for (let v = Math.ceil(V.x0/xs)*xs; v <= V.x1; v += xs) if (Math.abs(v) > xs/2) ctx.fillText(fmt(v), X(v) + 2, ay + 11);
    for (let v = Math.ceil(V.y0/ys)*ys; v <= V.y1; v += ys) if (Math.abs(v) > ys/2) ctx.fillText(fmt(v), ax + 3, Y(v) - 3);
  }
  ctx.strokeStyle = COL.line; ctx.lineWidth = 2;
  if (V.x0 <= 0 && 0 <= V.x1){ ctx.beginPath(); ctx.moveTo(X(0), 0); ctx.lineTo(X(0), H); ctx.stroke(); }
  if (V.y0 <= 0 && 0 <= V.y1){ ctx.beginPath(); ctx.moveTo(0, Y(0)); ctx.lineTo(W, Y(0)); ctx.stroke(); }
  ctx.fillStyle = COL.line; ctx.font = 'italic 12px system-ui'; ctx.fillText('x', W - 12, Math.min(Math.max(Y(0) - 6, 12), H - 4)); ctx.fillText('y', Math.min(Math.max(X(0) + 6, 4), W - 10), 12);
}
function drawFunc(f, col){
  ctx.strokeStyle = col; ctx.lineWidth = 2.6; ctx.beginPath();
  const sxp = (V.x1 - V.x0) / W, step = W > 700 ? 2 : 1; let on = false, prev = 0;
  for (let px = 0; px <= W; px += step){
    const y = evalAt(f, V.x0 + px * sxp, 0, 0, P); if (!isFinite(y)){ on = false; continue; }
    const py = Y(y); if (Math.abs(py) > 1e5){ on = false; continue; }
    if (on && Math.abs(py - prev) > H * 1.5) on = false;
    if (!on){ ctx.moveTo(px, py); on = true; } else ctx.lineTo(px, py);
    prev = py;
  }
  ctx.stroke();
}
function drawParam(fx, fy, lo, hi, col, polar){
  const a = evalAt(lo,0,0,0,P), b = evalAt(hi,0,0,0,P); if (!isFinite(a) || !isFinite(b) || a === b) return;
  ctx.strokeStyle = col; ctx.lineWidth = 2.4; ctx.lineJoin = 'round'; ctx.beginPath();
  const n = 1800, lim = Math.max(W, H) * 2; let on = false, px0 = 0, py0 = 0;
  for (let k = 0; k <= n; k++){
    const t = a + (b - a) * k / n; let x, y;
    if (polar){ const r = evalAt(fx,0,0,t,P); x = r * Math.cos(t); y = r * Math.sin(t); } else { x = evalAt(fx,0,0,t,P); y = evalAt(fy,0,0,t,P); }
    if (!isFinite(x) || !isFinite(y)){ on = false; continue; }
    const px = X(x), py = Y(y); if (Math.abs(px) > 1e5 || Math.abs(py) > 1e5){ on = false; continue; }
    if (on && Math.hypot(px - px0, py - py0) > lim) on = false;
    if (!on){ ctx.moveTo(px, py); on = true; } else ctx.lineTo(px, py);
    px0 = px; py0 = py;
  }
  ctx.stroke();
}
function drawIneq(it, col, cell){
  const f = it.c.js, op = it.res.op, nx = Math.ceil(W / cell), ny = Math.ceil(H / cell);
  offc.width = nx; offc.height = ny; const oc = offc.getContext('2d'), img = oc.createImageData(nx, ny), d = img.data, rgb = hexRGB(col);
  const sxp = (V.x1 - V.x0) / W, syp = (V.y1 - V.y0) / H;
  for (let j = 0; j < ny; j++){ const y = V.y1 - (j + .5) * cell * syp;
    for (let i = 0; i < nx; i++){ const v = evalAt(f, V.x0 + (i + .5) * cell * sxp, y, 0, P);
      if (isFinite(v) && (op === '<' ? v < 0 : op === '<=' ? v <= 0 : op === '>' ? v > 0 : v >= 0)){ const k = (j * nx + i) * 4; d[k] = rgb[0]; d[k+1] = rgb[1]; d[k+2] = rgb[2]; d[k+3] = 72; } } }
  oc.putImageData(img, 0, 0); ctx.imageSmoothingEnabled = false; ctx.drawImage(offc, 0, 0, nx, ny, 0, 0, nx * cell, ny * cell); ctx.imageSmoothingEnabled = true;
  ctx.strokeStyle = col; ctx.lineWidth = 2; ctx.setLineDash(op === '<' || op === '>' ? [7, 5] : []); drawSegs(marchSegs(f, P, V, W, H, cell)); ctx.setLineDash([]);
}
function drawArea(it, col){
  const c = it.c, lo = evalAt(c.lo,0,0,0,P), hi = evalAt(c.hi,0,0,0,P); if (!isFinite(lo) || !isFinite(hi) || lo === hi) return;
  const a = Math.min(lo, hi), b = Math.max(lo, hi), sxp = (V.x1 - V.x0) / W, n = Math.max(40, Math.min(700, Math.ceil((b - a) / sxp)));
  ctx.beginPath(); ctx.moveTo(X(a), Y(0));
  for (let k = 0; k <= n; k++){ const x = a + (b - a) * k / n, y = evalAt(c.js, x, 0, 0, P); if (isFinite(y)) ctx.lineTo(X(x), Y(Math.max(-1e5, Math.min(1e5, y)))); }
  ctx.lineTo(X(b), Y(0)); ctx.closePath(); ctx.globalAlpha = .28; ctx.fillStyle = col; ctx.fill(); ctx.globalAlpha = 1;
  ctx.strokeStyle = col; ctx.lineWidth = 1.5; ctx.setLineDash([5, 4]);
  [a, b].forEach(x => { ctx.beginPath(); ctx.moveTo(X(x), Y(0)); ctx.lineTo(X(x), Y(evalAt(c.js, x, 0, 0, P))); ctx.stroke(); }); ctx.setLineDash([]);
  it.areaNote = true; setNote(it, 'Integral ≈ ' + fmt2(simpson(c.js, P, lo, hi)) + '   (von ' + fmt2(lo) + ' bis ' + fmt2(hi) + ')');
}
function dot(x, y, col, r){ ctx.beginPath(); ctx.arc(x, y, r, 0, 2*Math.PI); ctx.fillStyle = col; ctx.fill(); ctx.lineWidth = 2; ctx.strokeStyle = COL.bg; ctx.stroke(); }
function pxy(fx, fy){ return [X(evalAt(fx,0,0,0,P)), Y(evalAt(fy,0,0,0,P))]; }
function draw(){
  if (!W || !H) return;
  ctx.clearRect(0, 0, W, H);
  if (GST.d3) return draw3D();
  drawGrid();
  const busy = ptr.size > 0 || animOn, cell = busy ? 6 : 3;
  items.forEach((it, i) => { if (!it.vis || !it.c) return; const k = it.res.kind, col = colorOf(i);
    if (k === 'ineq') drawIneq(it, col, cell);
    else if (k === 'area') drawArea(it, col);
    else if (k === 'polygon'){
      const pts = it.c.pts.map(p => pxy(p[0], p[1])); if (pts.some(p => !isFinite(p[0]) || !isFinite(p[1]))) return;
      ctx.beginPath(); pts.forEach((p, n) => n ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])); ctx.closePath();
      ctx.globalAlpha = .2; ctx.fillStyle = col; ctx.fill(); ctx.globalAlpha = 1; ctx.strokeStyle = col; ctx.lineWidth = 2.4; ctx.stroke();
      pts.forEach(p => dot(p[0], p[1], col, 4)); } });
  items.forEach((it, i) => { if (!it.vis || !it.c) return; const k = it.res.kind, c = it.c, col = colorOf(i);
    if (k === 'func') drawFunc(c.js, col);
    else if (k === 'implicit'){ ctx.strokeStyle = col; ctx.lineWidth = 2.4; ctx.lineCap = 'round'; drawSegs(marchSegs(c.js, P, V, W, H, busy ? 5 : 3)); }
    else if (k === 'vline'){ const x = evalAt(c.js,0,0,0,P); if (isFinite(x)){ ctx.strokeStyle = col; ctx.lineWidth = 2.6; ctx.beginPath(); ctx.moveTo(X(x), 0); ctx.lineTo(X(x), H); ctx.stroke(); } }
    else if (k === 'param') drawParam(c.jx, c.jy, c.lo, c.hi, col, false);
    else if (k === 'polar') drawParam(c.js, null, c.lo, c.hi, col, true);
    else if (k === 'segment' || k === 'line'){
      const a = pxy(c.jx1, c.jy1), b = pxy(c.jx2, c.jy2); if (![...a, ...b].every(isFinite)) return;
      let p = a, q = b; if (k === 'line'){ const dx = b[0] - a[0], dy = b[1] - a[1], l = Math.hypot(dx, dy); if (l < 1e-9) return; const m = (W + H) * 4 / l; p = [a[0] - dx * m, a[1] - dy * m]; q = [a[0] + dx * m, a[1] + dy * m]; }
      ctx.strokeStyle = col; ctx.lineWidth = 2.6; ctx.beginPath(); ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); ctx.stroke();
      if (k === 'segment'){ dot(a[0], a[1], col, 4); dot(b[0], b[1], col, 4); } } });
  items.forEach((it, i) => { if (!it.vis || !it.c || it.res.kind !== 'point') return; const p = pxy(it.c.jx, it.c.jy); if (!isFinite(p[0]) || !isFinite(p[1])) return;
    dot(p[0], p[1], colorOf(i), 6); if (it.res.label){ ctx.fillStyle = COL.text; ctx.font = 'bold 13px system-ui'; ctx.fillText(it.res.label, p[0] + 9, p[1] - 9); } });
  if (GST.sp){ specials.forEach(p => dot(X(p.x), Y(p.y), TYPEC[p.t] || '#888', 5)); scheduleSpecials(); }
  if (selMark){ const px = X(selMark.x), py = Y(selMark.y); ctx.strokeStyle = COL.line; ctx.lineWidth = 1; ctx.setLineDash([4, 4]);
    ctx.beginPath(); ctx.moveTo(px, 0); ctx.lineTo(px, H); ctx.moveTo(0, py); ctx.lineTo(W, py); ctx.stroke(); ctx.setLineDash([]);
    ctx.beginPath(); ctx.arc(px, py, 8, 0, 2*Math.PI); ctx.lineWidth = 2.5; ctx.strokeStyle = COL.text; ctx.stroke(); dot(px, py, COL.line, 4); }
}

/* Zeichnen – 3D (unbegrenztes Koordinatensystem: Verschieben + Zoomen wie in 2D; Cache + adaptive Auflösung für flüssiges Arbeiten am Handy) */
let last3v = null, spec3Scr = [];
const G3T = {cnt:10, wa:.4, zk:2, minSp:24};   /* Raster-Abstimmung: Linien je Fläche, Wand-Deckkraft, z-Schrittfaktor, Mindestabstand der Linien in px */
const bump3 = st => { const k = Math.pow(10, Math.floor(Math.log10(st))), m = st / k; return (m < 1.5 ? 2 : m < 3.5 ? 5 : 10) * k; };
function adaptStep(st, perUnit){ let n = 0; while (perUnit * st < G3T.minSp && n++ < 80) st = bump3(st); return st; }   /* Linien rücken auseinander, wenn eine Ebene schräg/kantig zu sehen ist */
let s3 = {key:'', list:[]}, spec3 = [], spec3Key = '', spec3T = null, sel3 = null, last3 = null, pal3 = [], pal3Key = '', bufs = {px:new Float32Array(0), py:new Float32Array(0)};
const surfList = () => { const a = []; items.forEach((it, i) => { if (it.vis && it.c && it.res && it.res.kind === 'surface') a.push({f:it.c.js, key:it.res.js, i}); }); return a; };
function scheduleSpec3(key, surf){
  if (ptr.size > 0 || animOn || key === spec3Key) return;
  clearTimeout(spec3T);
  spec3T = setTimeout(() => { spec3Key = key; spec3 = []; surf.forEach((s, k) => { const sm = s3.list[k]; if (sm) surfaceSpecials(s.f, P, view3.tx, view3.ty, view3.R, sm).forEach(p => spec3.push(p)); }); requestDraw(); }, 160);
}
function draw3D(){
  const surf = surfList(), busy = ptr.size > 0 || animOn;
  const Nhi = Math.max(30, Math.min(72, Math.round(Math.min(W, H) / 6))), N = busy ? Math.max(16, Math.round(Nhi / 2)) : Nhi, n1 = N + 1;
  const R = view3.R, tx = view3.tx, ty = view3.ty;
  const key = JSON.stringify([surf.map(s => s.key), P, tx, ty, R, N]);
  if (s3.key !== key){ s3.list = surf.map(s => sampleSurface(s.f, P, tx, ty, R, N)); s3.key = key; }
  let zmin = Infinity, zmax = -Infinity; const vals = [];
  s3.list.forEach(s => { if (s.zmin < zmin) zmin = s.zmin; if (s.zmax > zmax) zmax = s.zmax;
    const st = Math.max(1, Math.floor(s.zv.length / 700)); for (let k = 0; k < s.zv.length; k += st){ const z = s.zv[k]; if (isFinite(z)) vals.push(z); } });
  let zlo, zhi;
  if (!isFinite(zmin)){ zlo = -R; zhi = R; }
  else { zlo = zmin; zhi = zmax;
    if (vals.length > 20){ vals.sort((a, b) => a - b); const p2 = vals[Math.floor(vals.length * .02)], p98 = vals[Math.floor(vals.length * .98)], sp98 = p98 - p2;
      if (zmax - zmin > 20 * Math.max(sp98, 1e-300)){ zlo = p2 - sp98; zhi = p98 + sp98; } }
    if (zhi - zlo < 1e-300){ zlo -= 1; zhi += 1; } }
  const zabs = Math.max(Math.abs(zlo), Math.abs(zhi)), fz = zabs > 1.6 * R ? 1.6 * R / zabs : 1, zc = (zlo + zhi) / 2 * fz;
  const sc = Math.min(W, H) / (2.6 * R), cx = W / 2, cy = H / 2 + 8;
  const cyw = Math.cos(view3.yaw), syw = Math.sin(view3.yaw), cp = Math.cos(view3.pitch), spp = Math.sin(view3.pitch);
  const tmp = [0, 0];
  const proj = (x, y, z) => { const dx = x - tx, dy = y - ty, dz = Math.max(zlo, Math.min(zhi, z)) * fz - zc; tmp[0] = cx + (dx * cyw - dy * syw) * sc; tmp[1] = cy - ((dx * syw + dy * cyw) * spp + dz * cp) * sc; return tmp; };
  /* sichtbarer Bereich der Grundebene: die vier Bildschirmecken rückwärts projiziert -> Raster und Achsen füllen die ganze Fläche */
  const dz0 = Math.max(zlo, Math.min(zhi, 0)) * fz - zc, sppE = (spp < 0 ? -1 : 1) * Math.max(Math.abs(spp), .15);
  let gx0 = tx - R, gx1 = tx + R, gy0 = ty - R, gy1 = ty + R;
  [[0, 0], [W, 0], [0, H], [W, H]].forEach(([qx, qy]) => { const u = (qx - cx) / sc, w = ((cy - qy) / sc - dz0 * cp) / sppE, ax = tx + u * cyw + w * syw, ay = ty - u * syw + w * cyw;
    gx0 = Math.min(gx0, ax); gx1 = Math.max(gx1, ax); gy0 = Math.min(gy0, ay); gy1 = Math.max(gy1, ay); });
  last3v = {cx, cy, sc, cyw, syw, cp, spp:sppE, tx, ty, dz0};
  let stp = niceStep(2 * R, G3T.cnt); if ((gx1 - gx0) / stp > 150 || (gy1 - gy0) / stp > 150) stp = niceStep(Math.max(gx1 - gx0, gy1 - gy0), 60);
  const aspp = Math.abs(spp), dYn = Math.max(1e-9, Math.sqrt(syw * syw + cyw * cyw * spp * spp)), dXn = Math.max(1e-9, Math.sqrt(cyw * cyw + syw * syw * spp * spp));
  const stpFx = adaptStep(stp, aspp / dYn * sc), stpFy = adaptStep(stp, aspp / dXn * sc), tol = stp * 1e-9;
  /* Bodenraster (z = 0) */
  ctx.lineWidth = 1; ctx.strokeStyle = COL.line2; ctx.globalAlpha = .5; ctx.beginPath();
  for (let v = Math.ceil(gx0 / stpFx) * stpFx; v <= gx1 + tol; v += stpFx){ let a = proj(v, gy0, 0); ctx.moveTo(a[0], a[1]); a = proj(v, gy1, 0); ctx.lineTo(a[0], a[1]); }
  for (let v = Math.ceil(gy0 / stpFy) * stpFy; v <= gy1 + tol; v += stpFy){ let a = proj(gx0, v, 0); ctx.moveTo(a[0], a[1]); a = proj(gx1, v, 0); ctx.lineTo(a[0], a[1]); }
  ctx.stroke(); ctx.globalAlpha = 1;
  /* senkrechte Rasterwände (xz bei y = 0, yz bei x = 0): aus jedem Blickwinkel füllen Boden + Wände den Bildschirm */
  const projZ = (x, y, z) => { const dx = x - tx, dy = y - ty; tmp[0] = cx + (dx * cyw - dy * syw) * sc; tmp[1] = cy - ((dx * syw + dy * cyw) * spp + (z * fz - zc) * cp) * sc; return tmp; };
  const cpE = (cp < 0 ? -1 : 1) * Math.max(Math.abs(cp), .25), cyE = (cyw < 0 ? -1 : 1) * Math.max(Math.abs(cyw), .25), syE = (syw < 0 ? -1 : 1) * Math.max(Math.abs(syw), .25);
  let wx0 = Infinity, wx1 = -Infinity, wy0 = Infinity, wy1 = -Infinity, wz0 = Infinity, wz1 = -Infinity;
  [[0, 0], [W, 0], [0, H], [W, H]].forEach(([qx, qy]) => { const u = (qx - cx) / sc, vv = (cy - qy) / sc;
    const dyA = -ty, dxA = (u + dyA * syw) / cyE, dzA = (vv - (dxA * syw + dyA * cyw) * spp) / cpE;
    const dxB = -tx, dyB = (dxB * cyw - u) / syE, dzB = (vv - (dxB * syw + dyB * cyw) * spp) / cpE;
    wx0 = Math.min(wx0, tx + dxA); wx1 = Math.max(wx1, tx + dxA); wy0 = Math.min(wy0, ty + dyB); wy1 = Math.max(wy1, ty + dyB);
    wz0 = Math.min(wz0, (dzA + zc) / fz, (dzB + zc) / fz); wz1 = Math.max(wz1, (dzA + zc) / fz, (dzB + zc) / fz); });
  wx0 = Math.min(wx0, gx0); wx1 = Math.max(wx1, gx1); wy0 = Math.min(wy0, gy0); wy1 = Math.max(wy1, gy1);
  let stpW = stp; if ((wx1 - wx0) / stpW > 150 || (wy1 - wy0) / stpW > 150) stpW = niceStep(Math.max(wx1 - wx0, wy1 - wy0), 60);
  let zst = niceStep(stp * 8 * G3T.zk / fz, 8); if ((wz1 - wz0) / zst > 150) zst = niceStep(wz1 - wz0, 60);
  ctx.lineWidth = 1; ctx.strokeStyle = COL.line2; ctx.globalAlpha = G3T.wa; ctx.beginPath();
  const stpA = adaptStep(stpW, Math.abs(cyw) * sc), stpB = adaptStep(stpW, Math.abs(syw) * sc);
  const zstA = adaptStep(zst, fz * Math.abs(cp) * Math.abs(cyw) / Math.max(1e-9, Math.sqrt(cyw * cyw + syw * syw * spp * spp)) * sc), zstB = adaptStep(zst, fz * Math.abs(cp) * Math.abs(syw) / Math.max(1e-9, Math.sqrt(syw * syw + cyw * cyw * spp * spp)) * sc);
  for (let v = Math.ceil(wx0 / stpA) * stpA; v <= wx1 + stpA * 1e-9; v += stpA){ let a = projZ(v, 0, wz0); ctx.moveTo(a[0], a[1]); a = projZ(v, 0, wz1); ctx.lineTo(a[0], a[1]); }
  for (let v = Math.ceil(wy0 / stpB) * stpB; v <= wy1 + stpB * 1e-9; v += stpB){ let a = projZ(0, v, wz0); ctx.moveTo(a[0], a[1]); a = projZ(0, v, wz1); ctx.lineTo(a[0], a[1]); }
  for (let v = Math.ceil(wz0 / zstA) * zstA; v <= wz1 + zstA * 1e-9; v += zstA){ let a = projZ(wx0, 0, v); ctx.moveTo(a[0], a[1]); a = projZ(wx1, 0, v); ctx.lineTo(a[0], a[1]); }
  for (let v = Math.ceil(wz0 / zstB) * zstB; v <= wz1 + zstB * 1e-9; v += zstB){ let a = projZ(0, wy0, v); ctx.moveTo(a[0], a[1]); a = projZ(0, wy1, v); ctx.lineTo(a[0], a[1]); }
  ctx.stroke(); ctx.globalAlpha = 1;
  /* Achsen */
  const zA = Math.min(zlo, 0), zB = Math.max(zhi, 0), zpad = (zB - zA) * .1;
  ctx.lineWidth = 2; ctx.strokeStyle = COL.line; ctx.beginPath();
  let a = proj(gx0, 0, 0); ctx.moveTo(a[0], a[1]); a = proj(gx1, 0, 0); ctx.lineTo(a[0], a[1]);
  a = proj(0, gy0, 0); ctx.moveTo(a[0], a[1]); a = proj(0, gy1, 0); ctx.lineTo(a[0], a[1]);
  a = projZ(0, 0, wz0); ctx.moveTo(a[0], a[1]); a = projZ(0, 0, wz1); ctx.lineTo(a[0], a[1]); ctx.stroke();
  /* Flächen: von hinten nach vorn (ohne Sortieren) */
  if (bufs.px.length < n1 * n1){ bufs.px = new Float32Array(n1 * n1); bufs.py = new Float32Array(n1 * n1); }
  const PXa = bufs.px, PYa = bufs.py, span = Math.max(1e-300, zhi - zlo);
  if (pal3Key !== COL.g1 + COL.g2){ pal3 = makePalette(hexRGB(COL.g1), hexRGB(COL.g2), 48); pal3Key = COL.g1 + COL.g2; }
  const bg = hexRGB(COL.bg), lineCol = 'rgba(' + bg[0] + ',' + bg[1] + ',' + bg[2] + ',.4)';
  const outerX = Math.abs(syw) >= Math.abs(cyw), iS = syw > 0 ? N - 1 : 0, iD = syw > 0 ? -1 : 1, jS = cyw > 0 ? N - 1 : 0, jD = cyw > 0 ? -1 : 1;
  let lastZ = null;
  s3.list.forEach(s => {
    const zv = s.zv; lastZ = zv;
    for (let i = 0; i <= N; i++){ const dx = (tx - R + 2 * R * i / N) - tx;
      for (let j = 0; j <= N; j++){ const z = zv[i * n1 + j]; if (!isFinite(z)) continue; const dy = (ty - R + 2 * R * j / N) - ty, dz = Math.max(zlo, Math.min(zhi, z)) * fz - zc;
        PXa[i * n1 + j] = cx + (dx * cyw - dy * syw) * sc; PYa[i * n1 + j] = cy - ((dx * syw + dy * cyw) * spp + dz * cp) * sc; } }
    ctx.lineWidth = .6; ctx.strokeStyle = lineCol;
    const cell = (i, j) => {
      const A = i * n1 + j, B = (i + 1) * n1 + j, C = (i + 1) * n1 + j + 1, D = i * n1 + j + 1, za = zv[A], zb = zv[B], zcc = zv[C], zd = zv[D];
      if (!(isFinite(za) && isFinite(zb) && isFinite(zcc) && isFinite(zd))) return;
      let ci = Math.floor(((za + zb + zcc + zd) / 4 - zlo) / span * 47.999); ci = ci < 0 ? 0 : ci > 47 ? 47 : ci;
      ctx.beginPath(); ctx.moveTo(PXa[A], PYa[A]); ctx.lineTo(PXa[B], PYa[B]); ctx.lineTo(PXa[C], PYa[C]); ctx.lineTo(PXa[D], PYa[D]); ctx.closePath();
      ctx.fillStyle = pal3[ci]; ctx.fill(); if (!busy) ctx.stroke();
    };
    if (outerX){ for (let p = 0, i = iS; p < N; p++, i += iD) for (let q = 0, j = jS; q < N; q++, j += jD) cell(i, j); }
    else { for (let q = 0, j = jS; q < N; q++, j += jD) for (let p = 0, i = iS; p < N; p++, i += iD) cell(i, j); }
  });
  last3 = lastZ ? {N, n1, px:PXa, py:PYa, zv:lastZ, tx, ty, R} : null;
  /* Beschriftung der Achsen */
  ctx.font = '10px system-ui'; ctx.fillStyle = COL.dim;
  const lab = (t, x, y, z, dx, dy) => { const q = proj(x, y, z); if (q[0] > -20 && q[0] < W + 20 && q[1] > -10 && q[1] < H + 10) ctx.fillText(t, q[0] + dx, q[1] + dy); };
  const sx = niceStep(2 * R, 6), sz = niceStep(zB - zA, 5);
  for (let v = Math.ceil(gx0 / sx) * sx; v <= gx1 + sx * 1e-9; v += sx) if (Math.abs(v) > sx / 2) lab(fmt2(v), v, 0, 0, 3, 12);
  for (let v = Math.ceil(gy0 / sx) * sx; v <= gy1 + sx * 1e-9; v += sx) if (Math.abs(v) > sx / 2) lab(fmt2(v), 0, v, 0, 3, 12);
  { const qz = (t, z) => { const q = projZ(0, 0, z); if (q[0] > -20 && q[0] < W + 20 && q[1] > -10 && q[1] < H + 10) ctx.fillText(t, q[0] + 5, q[1] + 3); };
    const szz = niceStep(wz1 - wz0, 9);
    for (let v = Math.ceil(wz0 / szz) * szz; v <= wz1 + szz * 1e-9; v += szz) if (Math.abs(v) > szz / 2) qz(fmt2(v), v); }
  ctx.fillStyle = COL.line; ctx.font = 'italic bold 13px system-ui';
  lab('x', tx + R, 0, 0, 6, 4); lab('y', 0, ty + R, 0, 6, 4); { const q = projZ(0, 0, Math.min(wz1, zB + zpad)); ctx.fillText('z', q[0] + 6, q[1] - 2); }
  /* Besondere Punkte (Hoch-/Tiefpunkt, Wert bei 0) und Auswahl */
  spec3Scr = [];
  if (GST.sp){ spec3.forEach(p => { const q = proj(p.x, p.y, p.z); spec3Scr.push({p, sx:q[0], sy:q[1]}); dot(q[0], q[1], TYPEC[p.t] || '#888', 5); }); scheduleSpec3(key, surf); }
  if (sel3){ const q = proj(sel3.x, sel3.y, sel3.z); ctx.beginPath(); ctx.arc(q[0], q[1], 8, 0, 2 * Math.PI); ctx.lineWidth = 2.5; ctx.strokeStyle = COL.text; ctx.stroke(); dot(q[0], q[1], COL.line, 4); }
  if (!surf.length){ ctx.fillStyle = COL.dim; ctx.font = '13px system-ui'; ctx.textAlign = 'center'; ctx.fillText('Objekt eingeben:  z=sin(x)*cos(y)', W / 2, 24); ctx.textAlign = 'start'; }
}

/* Berühren, Verschieben, Zoomen, Spur */
const ptr = new Map(); let moved = false, downT = 0, downPos = null, lastTap = {t:0, x:0, y:0};
function showTip(px, py, text){ tip.textContent = text; tip.style.opacity = 1;
  const w = tip.offsetWidth || 120; tip.style.left = Math.max(4, Math.min(cv.offsetLeft + W - w - 4, cv.offsetLeft + px + 12)) + 'px'; tip.style.top = Math.max(4, cv.offsetTop + py - 40) + 'px'; }
function hideTip(){ tip.style.opacity = 0; selMark = null; sel3 = null; }
function coordText(x, y){ return '(' + fmt2(x) + ' | ' + fmt2(y) + ')'; }
function zoomXY(px, py, fx, fy){
  const cx = V.x0 + px / W * (V.x1 - V.x0), cy = V.y1 - py / H * (V.y1 - V.y0);
  const nx0 = cx - (cx - V.x0) * fx, nx1 = cx + (V.x1 - cx) * fx, ny0 = cy - (cy - V.y0) * fy, ny1 = cy + (V.y1 - cy) * fy;
  if (!(nx1 - nx0 > 1e-9 && nx1 - nx0 < 1e9 && ny1 - ny0 > 1e-9 && ny1 - ny0 < 1e9)) return;
  V = {x0:nx0, x1:nx1, y0:ny0, y1:ny1}; if (GST.eq) equalize(); requestDraw(); gsaveSoon();
}
/* 3D: Zoom = sichtbarer Bereich R, Verschieben = Zielpunkt in der Grundebene (unbegrenzt) */
const scale3 = () => Math.min(W, H) / (2.6 * view3.R);
function zoom3(f){ view3.R = Math.max(1e-9, Math.min(1e12, view3.R * f)); requestDraw(); }
function pan3(dx, dy){
  const sc = scale3(), se = Math.max(Math.abs(Math.sin(view3.pitch)), .25), c = Math.cos(view3.yaw), s = Math.sin(view3.yaw), a = -dx / sc, b = dy / (sc * se);
  view3.tx += a * c + b * s; view3.ty += -a * s + b * c; requestDraw();
}
function pick3(px, py, maxd){
  const L = last3; if (!L) return null; let best = null, bd = maxd * maxd; const N = L.N, n1 = L.n1;
  for (let i = 0; i <= N; i++) for (let j = 0; j <= N; j++){ const z = L.zv[i * n1 + j]; if (!isFinite(z)) continue;
    const dx = L.px[i * n1 + j] - px, dy = L.py[i * n1 + j] - py, d = dx * dx + dy * dy; if (d < bd){ bd = d; best = {x:L.tx - L.R + 2 * L.R * i / N, y:L.ty - L.R + 2 * L.R * j / N, z, sx:L.px[i * n1 + j], sy:L.py[i * n1 + j]}; } }
  return best;
}
function ground3(px, py){ const v = last3v; if (!v) return null; const u = (px - v.cx) / v.sc, w = ((v.cy - py) / v.sc - v.dz0 * v.cp) / v.spp;
  return {x:v.tx + u * v.cyw + w * v.syw, y:v.ty - u * v.syw + w * v.cyw, z:0, sx:px, sy:py}; }
function tap3(px, py){
  if (GST.sp){ let bp = null, bd = 26; spec3Scr.forEach(q => { const d = Math.hypot(q.sx - px, q.sy - py); if (d < bd){ bd = d; bp = q; } });
    if (bp){ const p = bp.p; sel3 = {x:p.x, y:p.y, z:p.z, sx:bp.sx, sy:bp.sy};
      showTip(bp.sx, bp.sy, (TYPEN[p.t] ? TYPEN[p.t] + ' ' : '') + '(' + fmt2(p.x) + ' | ' + fmt2(p.y) + ' | ' + fmt2(p.z) + ')'); buzz(8); requestDraw(); return; } }
  if (pick3(px, py, 44)){ show3(px, py, 44); return; }
  const g = ground3(px, py); if (!g){ hideTip(); requestDraw(); return; }
  sel3 = g; showTip(px, py, '(' + fmt2(g.x) + ' | ' + fmt2(g.y) + ' | 0)'); requestDraw();
}
function show3(px, py, maxd){ const r = pick3(px, py, maxd); if (!r){ hideTip(); requestDraw(); return; } sel3 = r; showTip(r.sx, r.sy, '(' + fmt2(r.x) + ' | ' + fmt2(r.y) + ' | ' + fmt2(r.z) + ')'); requestDraw(); }
/* Spur: funktioniert für JEDE Kurvenart – das dem Finger nächste Objekt wird festgehalten */
const TR = {items:[], idx:-1, segs:new Map(), g:null};
function traceItems(){ const a = []; items.forEach((it, i) => { if (!it.vis || !it.c || !it.res) return; const k = it.res.kind; if (CURVE_KINDS.has(k) || k === 'point') a.push({kind:k, c:it.c, col:colorOf(i)}); }); return a; }
function trSegs(it){ let s = TR.segs.get(it); if (!s){ s = curveSegs(it, P, TR.g); TR.segs.set(it, s); } return s; }
function traceBegin(px, py){ TR.items = traceItems(); TR.g = mkG(V, W, H); TR.segs = new Map(); TR.idx = TR.items.length ? pickTrace(TR.items, P, TR.g, px, py, trSegs) : -1; }
function traceMove(px, py){
  if (TR.idx < 0) return; const it = TR.items[TR.idx], r = traceOn(it, P, TR.g, px, py, it.kind === 'point' ? null : trSegs(it)); if (!r) return;
  selMark = {x:r.x, y:r.y};
  const sl = (r.m === null || r.m === undefined) ? '' : '   ' + (it.kind === 'func' ? 'f′' : 'm') + ' ≈ ' + (Math.abs(r.m) === Infinity ? '∞' : fmt2(r.m));
  showTip(X(r.x), Y(r.y), coordText(r.x, r.y) + sl); requestDraw();
}
function tap(px, py){
  const now = Date.now();
  if (now - lastTap.t < 320 && Math.hypot(px - lastTap.x, py - lastTap.y) < 30){ lastTap.t = 0; GST.d3 ? resetView3() : autoFit(); return; }
  lastTap = {t:now, x:px, y:py};
  if (GST.tr) return;
  if (GST.d3){ tap3(px, py); return; }
  let best = null, bd = 26;
  specials.forEach(p => { const d = Math.hypot(X(p.x) - px, Y(p.y) - py); if (d < bd){ bd = d; best = {x:p.x, y:p.y, t:(TYPEN[p.t] || '') + ' ' + coordText(p.x, p.y)}; } });
  items.forEach(it => { if (it.vis && it.c && it.res.kind === 'point'){ const x = evalAt(it.c.jx,0,0,0,P), y = evalAt(it.c.jy,0,0,0,P), d = Math.hypot(X(x) - px, Y(y) - py); if (d < bd){ bd = d; best = {x, y, t:(it.res.label ? it.res.label + ' ' : '') + coordText(x, y)}; } } });
  if (!best){
    const g = mkG(V, W, H), arr = traceItems().filter(i => i.kind !== 'point');
    if (arr.length){ const cache = new Map(), so = it => { let s = cache.get(it); if (!s){ s = curveSegs(it, P, g); cache.set(it, s); } return s; };
      const idx = pickTrace(arr, P, g, px, py, so);
      if (idx >= 0){ const n = nearestOnSegs(so(arr[idx]), px, py);
        if (n && n.d < 30){ const r = traceOn(arr[idx], P, g, px, py, so(arr[idx])); if (r) best = {x:r.x, y:r.y, t:coordText(r.x, r.y)}; } } } }
  if (best){ selMark = {x:best.x, y:best.y}; showTip(X(best.x), Y(best.y), best.t); buzz(8); } else hideTip();
  requestDraw();
}
cv.addEventListener('pointerdown', e => {
  cv.setPointerCapture(e.pointerId); ptr.set(e.pointerId, {x:e.offsetX, y:e.offsetY});
  if (ptr.size === 1){ moved = false; downT = Date.now(); downPos = {x:e.offsetX, y:e.offsetY};
    if (GST.tr){ if (GST.d3) show3(e.offsetX, e.offsetY, 1e4); else { traceBegin(e.offsetX, e.offsetY); traceMove(e.offsetX, e.offsetY); } } }
  else moved = true;
  if (!GST.tr) tip.style.opacity = 0;
});
cv.addEventListener('pointermove', e => {
  if (!ptr.has(e.pointerId)) return;
  const old = ptr.get(e.pointerId), nw = {x:e.offsetX, y:e.offsetY};
  if (ptr.size === 1){
    if (Math.hypot(nw.x - downPos.x, nw.y - downPos.y) > 6) moved = true;
    if (GST.tr){ if (GST.d3) show3(nw.x, nw.y, 1e4); else traceMove(nw.x, nw.y); }
    else if (GST.d3){ view3.yaw += (nw.x - old.x) * .01; view3.pitch = Math.max(-1.45, Math.min(1.45, view3.pitch + (nw.y - old.y) * .008)); requestDraw(); }
    else if (moved){ const sx = (V.x1 - V.x0) / W, sy = (V.y1 - V.y0) / H, dx = nw.x - old.x, dy = nw.y - old.y;
      V = {x0:V.x0 - dx * sx, x1:V.x1 - dx * sx, y0:V.y0 + dy * sy, y1:V.y1 + dy * sy}; selMark = null; requestDraw(); gsaveSoon(); }
  } else if (ptr.size === 2){
    const other = [...ptr.entries()].find(([id]) => id !== e.pointerId)[1];
    const ox = Math.abs(old.x - other.x), oy = Math.abs(old.y - other.y), nx = Math.abs(nw.x - other.x), ny = Math.abs(nw.y - other.y);
    const d0 = Math.hypot(ox, oy), d1 = Math.hypot(nx, ny);
    if (GST.d3){ if (d0 > 0 && d1 > 0) zoom3(d0 / d1); pan3((nw.x - old.x) / 2, (nw.y - old.y) / 2); }
    else if (d0 > 0 && d1 > 0){ let fx = d0 / d1, fy = d0 / d1; if (!GST.eq){ if (ox > 40 && nx > 10) fx = ox / nx; if (oy > 40 && ny > 10) fy = oy / ny; }
      zoomXY((nw.x + other.x) / 2, (nw.y + other.y) / 2, fx, fy); }
  }
  ptr.set(e.pointerId, nw);
});
['pointerup', 'pointercancel'].forEach(t => cv.addEventListener(t, e => {
  const single = ptr.size === 1; ptr.delete(e.pointerId);
  if (t === 'pointerup' && single && !moved && Date.now() - downT < 400) tap(e.offsetX, e.offsetY);
  if (!ptr.size) requestDraw();
}));
cv.addEventListener('wheel', e => { e.preventDefault(); const f = e.deltaY < 0 ? .85 : 1 / .85; if (GST.d3) zoom3(f); else zoomXY(e.offsetX, e.offsetY, f, f); }, {passive:false});

/* Einpassen */
function resetView3(){ view3.yaw = -0.7; view3.pitch = 0.55; view3.tx = 0; view3.ty = 0; view3.R = 5; hideTip(); requestDraw(); }
function autoFit(){
  if (GST.d3){ resetView3(); return; }
  const fy = [], bx = [], by = []; const sxp = (V.x1 - V.x0) / W; let hasF = false;
  items.forEach(it => { if (!it.vis || !it.c) return; const c = it.c, k = it.res.kind;
    if (k === 'func'){ hasF = true; for (let i = 0; i <= 300; i++){ const y = evalAt(c.js, V.x0 + (V.x1 - V.x0) * i / 300, 0, 0, P); if (isFinite(y)) fy.push(y); } }
    else if (k === 'param' || k === 'polar'){ const a = evalAt(c.lo,0,0,0,P), b = evalAt(c.hi,0,0,0,P);
      for (let i = 0; i <= 500; i++){ const t = a + (b - a) * i / 500; let x, y; if (k === 'polar'){ const r = evalAt(c.js,0,0,t,P); x = r * Math.cos(t); y = r * Math.sin(t); } else { x = evalAt(c.jx,0,0,t,P); y = evalAt(c.jy,0,0,t,P); } if (isFinite(x) && isFinite(y)){ bx.push(x); by.push(y); } } }
    else if (k === 'point'){ const x = evalAt(c.jx,0,0,0,P), y = evalAt(c.jy,0,0,0,P); if (isFinite(x) && isFinite(y)){ bx.push(x); by.push(y); } }
    else if (k === 'segment' || k === 'line'){ [[c.jx1, c.jy1], [c.jx2, c.jy2]].forEach(p => { const x = evalAt(p[0],0,0,0,P), y = evalAt(p[1],0,0,0,P); if (isFinite(x) && isFinite(y)){ bx.push(x); by.push(y); } }); }
    else if (k === 'polygon'){ c.pts.forEach(p => { const x = evalAt(p[0],0,0,0,P), y = evalAt(p[1],0,0,0,P); if (isFinite(x) && isFinite(y)){ bx.push(x); by.push(y); } }); } });
  if (!hasF && !bx.length) { V = {x0:-10, x1:10, y0:-6, y1:6}; if (GST.eq) equalize(); requestDraw(); return; }
  let y0, y1, x0 = V.x0, x1 = V.x1;
  if (fy.length > 4){ fy.sort((a, b) => a - b); let lo = fy[Math.floor(fy.length * .04)], hi = fy[Math.min(fy.length - 1, Math.floor(fy.length * .96))]; if (hi - lo < 1e-9){ lo -= 1; hi += 1; } const p = (hi - lo) * .25; y0 = lo - p; y1 = hi + p; }
  if (bx.length){ let a = Math.min(...bx), b = Math.max(...bx), c = Math.min(...by), d = Math.max(...by); if (b - a < 1e-9){ a -= 1; b += 1; } if (d - c < 1e-9){ c -= 1; d += 1; }
    const px = (b - a) * .2, py = (d - c) * .2; if (!hasF || !fy.length){ x0 = a - px; x1 = b + px; } else { x0 = Math.min(x0, a - px); x1 = Math.max(x1, b + px); }
    y0 = y0 === undefined ? c - py : Math.min(y0, c - py); y1 = y1 === undefined ? d + py : Math.max(y1, d + py); }
  if (y0 === undefined){ y0 = -5; y1 = 5; }
  V = {x0, x1, y0, y1}; if (GST.eq) equalize(); selMark = null; hideTip(); requestDraw(); gsaveSoon();
}

/* Werkzeugleiste, Vorlagen, Mathe-Tasten */
function syncBar(){
  $('#gbEq').classList.toggle('on', GST.eq); $('#gbSp').classList.toggle('on', GST.sp); $('#gbTr').classList.toggle('on', GST.tr);
  $('#g3d').classList.toggle('on', GST.d3); $('#gbGrid').textContent = GRIDS[GST.grid]; $('#gbFs').textContent = document.body.classList.contains('gfs') ? '⤡' : '⤢';
  items.forEach(updateNote);
}
$('#gbFit').onclick = () => { autoFit(); buzz(); };
$('#gbEq').onclick = () => { GST.eq = !GST.eq; if (GST.eq) equalize(); syncBar(); requestDraw(); gsaveSoon(); buzz(); };
$('#gbGrid').onclick = () => { GST.grid = (GST.grid + 1) % GRIDS.length; syncBar(); requestDraw(); gsaveSoon(); buzz(); };
$('#gbSp').onclick = () => { GST.sp = !GST.sp; syncBar(); requestDraw(); gsaveSoon(); buzz(); };
$('#gbTr').onclick = () => { GST.tr = !GST.tr; hideTip(); syncBar(); requestDraw(); gsaveSoon(); buzz(); };
$('#g3d').onclick = () => { GST.d3 = !GST.d3; hideTip(); syncBar(); requestDraw(); buzz(); };
$('#gbFs').onclick = () => { document.body.classList.toggle('gfs'); if (!document.body.classList.contains('gfs')) document.body.classList.remove('alg'); syncBar(); setTimeout(sizeCanvas, 60); buzz(); };
$('#gbList').onclick = () => { document.body.classList.toggle('alg'); buzz(); };
const TPL = [['Funktion','f(x)=x^2-2'], ['Parameter','a*sin(b*x)'], ['Schieber','a=2'], ['Kreis','x^2+y^2=9'], ['Ellipse','x^2/9+y^2/4=1'], ['Implizit','x^3+y^3=6*x*y'],
  ['Punkt','A=(1;2)'], ['Strecke','strecke((0;0);(3;4))'], ['Gerade','gerade((0;0);(2;1))'], ['Polygon','polygon((0;0);(3;0);(0;4))'], ['Kurve','(cos(t);sin(2*t));t=0..2*pi'],
  ['Polar','r=1+cos(t)'], ['Ungleichung','y>x^2'], ['Fläche','flaeche(x^2;0;2)'], ['Ableitung','ableitung(sin(x);x)'], ['Tangente','tangente(x^2;x;1)'], ['3D-Fläche','z=sin(x)*cos(y)']];
(function(){ const box = $('#tpl'); TPL.forEach(([n, t]) => { const b = el('button', n, 'xchip'); b.onclick = () => { addItem(t); box.hidden = true; }; box.append(b); });
  const b = el('button', '↧ aus Rechner', 'xchip'); b.onclick = () => { const t = inp.value.trim().replace(/^\s*[A-Za-z_]\w*(\(\s*\w+\s*\))?\s*(:=|=)\s*(?!=)/, ''); addItem(t); box.hidden = true; }; box.append(b); })();
$('#aAdd').onclick = () => addItem('');
$('#aTpl').onclick = () => { const b = $('#tpl'); b.hidden = !b.hidden; };
const MK = ['x','y','t','π','^','²','√(','(',')',';','|','sin(','cos(','tan(','ln(','e^(','abs(','sqrt(','<','>','=','a','b'];
(function(){ const box = $('#mkeys'); MK.forEach(k => { const b = el('button', k.replace(/\($/, ''), 'mk'); b.addEventListener('pointerdown', e => e.preventDefault());
  b.onclick = () => { const t = lastIn || (items[0] && items[0].inEl); if (!t) return; let s = k === 'π' ? 'pi' : k === '√(' ? 'sqrt(' : k === '²' ? '^2' : k;
    const a = t.selectionStart ?? t.value.length, z = t.selectionEnd ?? a; t.setRangeText(s, a, z, 'end'); t.focus(); t.dispatchEvent(new Event('input')); buzz(4); }; box.append(b); }); })();

/*UN-BEGIN*/
const NL = {
  c:{to:x=>x, from:b=>b}, f:{to:x=>(x-32)/1.8, from:b=>b*1.8+32}, k:{to:x=>x-273.15, from:b=>b+273.15}, r:{to:x=>(x-491.67)/1.8, from:b=>b*1.8+491.67},
  l100:{to:x=>x, from:b=>b}, kmpl:{to:x=>100/x, from:b=>100/b},
  mpgus:{to:x=>100*3.785411784/1.609344/x, from:b=>100*3.785411784/1.609344/b},
  mpguk:{to:x=>100*4.54609/1.609344/x, from:b=>100*4.54609/1.609344/b}
};
const unitToBase = (u, x) => u.k ? NL[u.k].to(x) : x * u.f;
const unitFromBase = (u, b) => u.k ? NL[u.k].from(b) : b / u.f;
const convertUnit = (x, a, b) => unitFromBase(b, unitToBase(a, x));
const normS = s => String(s).toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/µ/g, 'u').replace(/ß/g, 'ss');
function expandExp(s){
  const m = /^(-?)(\d)(?:\.(\d+))?e([+-]\d+)$/.exec(s); if (!m) return s;
  const sign = m[1], digits = m[2] + (m[3] || ''), exp = parseInt(m[4], 10);
  if (exp < 0) return sign + '0.' + '0'.repeat(-exp - 1) + digits;
  const pad = exp - (digits.length - 1);
  return sign + (pad >= 0 ? digits + '0'.repeat(pad) : digits.slice(0, exp + 1) + '.' + digits.slice(exp + 1));
}
const trimZeros = s => s.includes('.') ? s.replace(/0+$/, '').replace(/\.$/, '') : s;
const SUPS = {'0':'⁰','1':'¹','2':'²','3':'³','4':'⁴','5':'⁵','6':'⁶','7':'⁷','8':'⁸','9':'⁹','-':'⁻'};
/* Anzeige: Rechnung bleibt double – gekürzt wird NUR hier (Einstellung „Nachkommastellen“ + „Dezimaltrenner“) */
function fmtCore(x, pretty){
  if (!isFinite(x)) return '–';
  if (x === 0) return '0';
  const d = Math.max(0, Math.min(100, st.digits | 0)), ax = Math.abs(x), sep = st.dec ? ',' : '.';
  let s;
  if (ax < Math.pow(10, -d) || ax >= 1e15){
    let [m, e] = x.toExponential(14).split('e'); m = trimZeros(m).replace('.', sep); e = e.replace('+', '');
    return pretty ? m + '×10' + e.split('').map(c => SUPS[c] || c).join('') : m + 'e' + e;
  }
  s = x.toPrecision(15); if (s.includes('e')) s = expandExp(s);
  const dec = (s.split('.')[1] || '').length;
  if (dec > d) s = Number(s).toFixed(d);
  s = trimZeros(s); if (s === '-0' || s === '') s = '0';
  return s.replace('.', sep);
}
const fmtDisplay = x => fmtCore(x, true), fmtRaw = x => fmtCore(x, false);
/* Eingabe: Punkt UND Komma erlaubt, angezeigt wird immer der gewählte Trenner */
function sanitizeNum(v){
  v = String(v).replace(/−/g, '-').replace(/[^0-9.,eE+\-]/g, '');
  let out = '', sepSeen = false, eSeen = false;
  for (const c of v){
    if (c === '.' || c === ','){ if (sepSeen || eSeen) continue; sepSeen = true; out += st.dec ? ',' : '.'; }
    else if (c === 'e' || c === 'E'){ if (eSeen || !/\d/.test(out)) continue; eSeen = true; out += 'e'; }
    else if (c === '+' || c === '-'){ const l = out[out.length - 1]; if (out === '' || l === 'e') out += c; }
    else out += c;
  }
  return out;
}
function parseNum(v){
  const s = String(v).trim().replace(',', '.');
  return /^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(s) ? Number(s) : NaN;
}
const DIGS = '0123456789abcdefghijklmnopqrstuvwxyz';
function sanitizeRadix(v, base){
  v = String(v).toLowerCase().replace(/\s/g, ''); let out = '';
  for (let i = 0; i < v.length; i++){ const c = v[i]; if (c === '-' && out === '') out += c; else if (DIGS.indexOf(c) >= 0 && DIGS.indexOf(c) < base) out += c; }
  return out.toUpperCase();
}
function convRadix(str, from, to){
  let s = String(str).trim().toLowerCase().replace(/\s/g, ''), neg = false;
  if (s[0] === '-'){ neg = true; s = s.slice(1); } if (!s) return null;
  let n = 0n; const B = BigInt(from);
  for (const ch of s){ const v = DIGS.indexOf(ch); if (v < 0 || v >= from) return undefined; n = n * B + BigInt(v); }
  return (neg && n !== 0n ? '-' : '') + n.toString(to).toUpperCase();
}
function buildIndex(DB){
  const out = [];
  for (const key in DB.cats){ const c = DB.cats[key];
    c.subs.forEach((sb, si) => sb.units.forEach(u => out.push({cat:key, sub:si, unit:u, hay:normS(u.n + ' ' + u.s + ' ' + c.name + ' ' + (sb.name || ''))}))); }
  return out;
}
function searchUnits(idx, q){
  q = normS(q.trim()); if (!q) return [];
  const w = q.split(/\s+/), hits = idx.filter(e => w.every(t => e.hay.includes(t)));
  hits.sort((a, b) => (normS(b.unit.s) === q) - (normS(a.unit.s) === q) || (normS(b.unit.n).startsWith(q)) - (normS(a.unit.n).startsWith(q)));
  return hits.slice(0, 40);
}
/*UN-END*/


/* ===== Einheiten-Umrechner ===== */
const UNITS_DB = __UNITS__;
const UST = Object.assign({cat:null, sub:0, from:{}, to:{}, val:'1', subs:{}}, (() => { try { return JSON.parse(localStorage.getItem('qm_units') || '{}'); } catch(e){ return {}; } })());
const UIDX = buildIndex(UNITS_DB);
let uGroup = 'alltag', unitsReady = false;
const usave = () => { try { localStorage.setItem('qm_units', JSON.stringify({cat:UST.cat, sub:UST.sub, from:UST.from, to:UST.to, val:UST.val, subs:UST.subs})); } catch(e){} };
const ucount = c => c.subs.reduce((n, s) => n + s.units.length, 0);
const ukey = () => UST.cat + ':' + UST.sub;
const ucur = () => UNITS_DB.cats[UST.cat].subs[UST.sub];
const ufind = (s, id) => s.units.find(u => u.id === id) || s.units[0];
const groupOfCat = k => (UNITS_DB.groups.find(g => g.cats.includes(k)) || UNITS_DB.groups[0]).id;
function ensureUnits(){
  const s = ucur(), k = ukey();
  if (!s.units.some(u => u.id === UST.from[k])) UST.from[k] = s.def[0];
  if (!s.units.some(u => u.id === UST.to[k])) UST.to[k] = s.def[1];
}
function renderUnits(){
  const g = $('#ugroups'); g.innerHTML = '';
  UNITS_DB.groups.forEach(gr => { const b = el('button', gr.name, 'tab' + (gr.id === uGroup ? ' on' : '')); b.onclick = () => { uGroup = gr.id; renderUnits(); buzz(); }; g.append(b); });
  const box = $('#ucards'); box.innerHTML = '';
  UNITS_DB.groups.find(x => x.id === uGroup).cats.forEach(key => {
    const c = UNITS_DB.cats[key], b = document.createElement('button'); b.className = 'ucard' + (UST.cat === key ? ' on' : '');
    const tx = document.createElement('span'); tx.style.minWidth = 0; tx.append(el('b', c.name), el('small', ucount(c) + ' Einheiten'));
    b.append(el('span', c.badge, 'bd'), tx); b.onclick = () => { selectCat(key); buzz(); }; box.append(b);
  });
}
function selectCat(key, o){
  o = o || {}; const changed = UST.cat !== key;
  UST.cat = key; UST.sub = o.sub !== undefined ? o.sub : (UST.subs[key] || 0); UST.subs[key] = UST.sub;
  ensureUnits(); if (o.from) UST.from[ukey()] = o.from;
  if (changed || o.from) UST.val = ucur().units[0].radix ? '255' : '1';
  uGroup = groupOfCat(key); usave(); renderUnits(); renderConv();
  setTimeout(() => { const c = $('#uconv'); if (c && !c.hidden) c.scrollIntoView({behavior:'smooth', block:'nearest'}); }, 60);
}
function fillSelect(sel, units, cur){
  sel.innerHTML = ''; units.forEach(u => { const o = document.createElement('option'); o.value = u.id; o.textContent = u.n + (u.s ? '  (' + u.s + ')' : ''); if (u.id === cur) o.selected = true; sel.append(o); });
}
function renderConv(){
  const conv = $('#uconv'); if (!UST.cat){ conv.hidden = true; return; }
  conv.hidden = false; ensureUnits();
  const c = UNITS_DB.cats[UST.cat], s = ucur(), k = ukey();
  $('#uctitle').textContent = (c.name + (s.name ? ' · ' + s.name : '')).toUpperCase();
  const sb = $('#usubs'); sb.innerHTML = '';
  if (c.subs.length > 1){ sb.style.display = 'flex'; c.subs.forEach((x, i) => { const b = el('button', x.name, 'tab' + (i === UST.sub ? ' on' : '')); b.onclick = () => { UST.sub = i; UST.subs[UST.cat] = i; ensureUnits(); usave(); renderConv(); buzz(); }; sb.append(b); }); }
  else sb.style.display = 'none';
  fillSelect($('#ufrom'), s.units, UST.from[k]); fillSelect($('#uto'), s.units, UST.to[k]);
  const radix = !!s.units[0].radix; $('#uE').style.display = radix ? 'none' : ''; $('#uin').inputMode = radix ? 'text' : 'decimal';
  const fu = ufind(s, UST.from[k]);
  UST.val = radix ? sanitizeRadix(UST.val, fu.radix) : sanitizeNum(UST.val);
  $('#uin').value = UST.val; uCalc();
}
function uCalc(){
  if (!UST.cat) return; const s = ucur(), k = ukey(), fu = ufind(s, UST.from[k]), tu = ufind(s, UST.to[k]);
  const outN = $('#uoutn'), info = $('#uinfo'); UST.res = NaN; UST.resRaw = '';
  $('#uouts').textContent = tu.s;
  if (fu.radix){
    const r = convRadix(UST.val, fu.radix, tu.radix);
    outN.textContent = r === undefined ? '!' : r === null ? '–' : r; UST.resRaw = typeof r === 'string' ? r : '';
    info.textContent = 'Nur ganze Zahlen · Basis ' + fu.radix + ' → Basis ' + tu.radix; return;
  }
  const x = parseNum(UST.val);
  if (!isFinite(x)){ outN.textContent = '–'; info.textContent = ''; return; }
  const y = convertUnit(x, fu, tu); UST.res = y; outN.textContent = fmtDisplay(y);
  const one = convertUnit(1, fu, tu); info.textContent = '1 ' + fu.s + ' = ' + fmtDisplay(one) + ' ' + tu.s;
}
function unitsRefresh(){ if (unitsReady && UST.cat) renderConv(); }
$('#uin').addEventListener('input', e => {
  const t = e.target, pos = t.selectionStart, before = t.value, s = ucur(), fu = ufind(s, UST.from[ukey()]);
  const v = fu.radix ? sanitizeRadix(before, fu.radix) : sanitizeNum(before);
  if (v !== before){ t.value = v; const np = Math.max(0, pos - (before.length - v.length)); try { t.setSelectionRange(np, np); } catch(x){} }
  UST.val = v; usave(); uCalc();
});
$('#ufrom').onchange = e => { UST.from[ukey()] = e.target.value; usave(); renderConv(); };
$('#uto').onchange = e => { UST.to[ukey()] = e.target.value; usave(); renderConv(); };
$('#uPM').onclick = () => { UST.val = UST.val.startsWith('-') ? UST.val.slice(1) : '-' + UST.val; $('#uin').value = UST.val; usave(); uCalc(); buzz(); };
$('#uE').onclick = () => { if (/\d/.test(UST.val) && !UST.val.includes('e')){ UST.val += 'e'; $('#uin').value = UST.val; usave(); uCalc(); $('#uin').focus(); } buzz(); };
$('#uSwap').onclick = () => {
  const s = ucur(), k = ukey(), a = UST.from[k]; UST.from[k] = UST.to[k]; UST.to[k] = a;
  if (s.units[0].radix){ if (UST.resRaw) UST.val = UST.resRaw; } else if (isFinite(UST.res)) UST.val = fmtRaw(UST.res);
  usave(); renderConv(); buzz(10);
};
$('#uCopy').onclick = async () => { const t = $('#uoutn').textContent; if (!t || t === '–' || t === '!') return; await copyText(t); const b = $('#uCopy'); b.textContent = '✓ Kopiert'; buzz(12); setTimeout(() => { b.textContent = 'Kopieren'; }, 1300); };
function renderUsearch(q){
  const ul = $('#usres'); ul.innerHTML = ''; const hits = searchUnits(UIDX, q);
  if (!q.trim()){ return; }
  if (!hits.length){ ul.append(el('div', 'Keine Einheit gefunden.', 'empty')); return; }
  hits.forEach(h => { const li = document.createElement('li'), sp = document.createElement('span');
    sp.append(h.unit.n + (h.unit.s ? '  (' + h.unit.s + ')' : ''), document.createElement('br'), el('small', UNITS_DB.cats[h.cat].name + (UNITS_DB.cats[h.cat].subs[h.sub].name ? ' · ' + UNITS_DB.cats[h.cat].subs[h.sub].name : '')));
    li.append(sp); li.onclick = () => { $('#usearch').hidden = true; $('#usq').value = ''; selectCat(h.cat, {sub:h.sub, from:h.unit.id}); buzz(); }; ul.append(li); });
}
$('#uSearchBtn').onclick = () => { const p = $('#usearch'); p.hidden = !p.hidden; if (!p.hidden) $('#usq').focus(); else { $('#usq').value = ''; renderUsearch(''); } buzz(); };
$('#usq').addEventListener('input', e => renderUsearch(e.target.value));
function unitsInit(){
  if (UST.cat && !UNITS_DB.cats[UST.cat]) UST.cat = null;
  if (UST.cat){ uGroup = groupOfCat(UST.cat); if (UST.sub >= UNITS_DB.cats[UST.cat].subs.length) UST.sub = 0; }
  unitsReady = true; renderUnits(); renderConv();
}

/* ===== Modi: Komplexe Zahlen, Zahlensysteme, Matrizen, Vektoren, Statistik, Wahrscheinlichkeit, Wertetabelle, Tabellenblatt, Gleichungen, Ungleichungen, Aussage prüfen, Proportion + Werkzeuge ===== */
const h = (tag, a, ...c) => { const e = document.createElement(tag);
  if (a) for (const k in a){ const v = a[k]; if (k === 'cls') e.className = v; else if (k === 'html') e.innerHTML = v; else if (k === 'value' || k === 'checked' || k === 'disabled') e[k] = v; else if (k.slice(0, 2) === 'on') e[k] = v; else e.setAttribute(k, v); }
  c.flat(9).forEach(x => { if (x !== null && x !== undefined && x !== false) e.append(x instanceof Node ? x : document.createTextNode(String(x))); }); return e; };
const lsGet = (k, d) => { try { const v = JSON.parse(localStorage.getItem(k)); return v === null || v === undefined ? d : v; } catch(e){ return d; } };
const lsSet = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch(e){} };
const numIn = s => { const t = String(s).trim().replace(',', '.'); return t === '' ? NaN : Number(t); };
function fmtNum(v){ if (v === null || v === undefined || Number.isNaN(v)) return '–'; if (typeof v === 'string') return v; if (!isFinite(v)) return v > 0 ? '∞' : '−∞';
  let s = String(Number(v.toPrecision(12))); if (s.indexOf('e') >= 0){ const p = s.split('e'); s = p[0] + '·10^' + p[1].replace('+', ''); } if (st.dec) s = s.replace('.', ','); return s.replace('-', '−'); }
const sel = (val, opts, on) => { const s = h('select', {cls:'tsel'}); opts.forEach(o => { const a = Array.isArray(o) ? o : [o, o]; const op = h('option', {value:a[0]}, a[1]); if (String(a[0]) === String(val)) op.selected = true; s.append(op); }); s.onchange = () => on(s.value); return s; };
const segBtns = (items, cur, on) => h('div', {cls:'seg'}, items.map(a => h('button', {cls:a[0] === cur ? 'on' : '', onclick:() => { buzz(); on(a[0]); }}, a[1])));
const tin = (val, ph, extra) => h('input', Object.assign({cls:'tin', type:'text', inputmode:'text', autocomplete:'off', autocorrect:'off', autocapitalize:'off', spellcheck:'false', placeholder:ph || '', value:val === undefined ? '' : val}, extra || {}));
function insertAt(inp, t){ const a = inp.selectionStart == null ? inp.value.length : inp.selectionStart, b = inp.selectionEnd == null ? a : inp.selectionEnd; inp.value = inp.value.slice(0, a) + t + inp.value.slice(b); const p = a + t.length; try { inp.setSelectionRange(p, p); } catch(e){} inp.dispatchEvent(new Event('input')); inp.focus(); }
const chipRow = (items, inp) => h('div', {cls:'chips'}, items.map(a => h('button', {cls:'chip', onclick:() => { buzz(4); insertAt(inp, a[1]); }}, a[0])));
function showRes(box, r){ box.innerHTML = '';
  if (!r || r.kind === 'err' || r.error){ box.append(h('pre', {cls:'terr'}, (r && (r.msg || r.error)) || 'Fehler')); return false; }
  const f = r.tex ? mathEl(r.tex, 'resTex') : null;
  if (f){ box.append(f); try { fitTex(f, 28, 13, false); } catch(e){} } else box.append(h('pre', {cls:'tmain'}, r.main || ''));
  (r.extra || []).forEach(a => box.append(h('div', {cls:'lab'}, a[0]), h('pre', {cls:'ext'}, a[1]))); return true; }
const ev = text => post('/api/eval', {text});
function busyBtn(btn, fn){ btn.onclick = async () => { if (btn.disabled) return; btn.disabled = true; const t = btn.textContent; btn.textContent = '⏳'; buzz(); try { await fn(); } catch(e){ } btn.disabled = false; btn.textContent = t; }; return btn; }

/* ---------- Menü ---------- */
const mIc = d => '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' + d + '</svg>';
const ICON = {
  calc:mIc('<rect x="5" y="3" width="14" height="18" rx="3"/><path d="M8.5 8h7M8.5 12.5h1.5M12 12.5h1.5M15 12.5h.5M8.5 16.5h1.5M12 16.5h1.5M15 16.5h.5"/>'),
  cmplx:mIc('<path d="M3 12h18M12 3v18"/><circle cx="17" cy="7" r="1.7"/><path d="M12 12l4-4"/>'),
  basis:mIc('<text x="12" y="14.8" text-anchor="middle" font-size="7" font-family="ui-monospace,monospace" font-weight="800" fill="currentColor" stroke="none">1010</text><rect x="2.5" y="6.5" width="19" height="11" rx="3"/>'),
  verify:mIc('<circle cx="12" cy="12" r="8.5"/><path d="M8 12.5l3 3 5-6"/>'),
  mat:mIc('<path d="M8 4H5v16h3M16 4h3v16h-3"/><circle cx="10" cy="9" r="1"/><circle cx="14" cy="9" r="1"/><circle cx="10" cy="15" r="1"/><circle cx="14" cy="15" r="1"/>'),
  vec:mIc('<path d="M5 19L18 6M10 6h8v8"/>'),
  eqn:mIc('<path d="M5 9h14M5 15h14"/>'),
  ineq:mIc('<path d="M16 5L7 11l9 6M7 20h10"/>'),
  ratio:mIc('<circle cx="8" cy="8" r="2"/><circle cx="16" cy="16" r="2"/><path d="M18 5L6 19"/>'),
  stat:mIc('<path d="M4 20h16M6 16l4-5 3 3 5-7"/><circle cx="6" cy="16" r="1"/><circle cx="10" cy="11" r="1"/><circle cx="13" cy="14" r="1"/><circle cx="18" cy="7" r="1"/>'),
  dist:mIc('<path d="M3 19h18M4 19c3 0 3-12 8-12s5 12 8 12"/>'),
  table:mIc('<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 9h16M10 9v11"/>'),
  sheet:mIc('<rect x="3.5" y="5" width="17" height="14" rx="2"/><path d="M3.5 10h17M3.5 14.5h17M9 5v14M15 5v14"/>'),
  calcdlg:mIc('<path d="M4 7h10M4 12h16M4 17h10"/><circle cx="17" cy="7" r="1.5"/>'),
  solvedlg:mIc('<circle cx="11" cy="11" r="6"/><path d="M16 16l4 4M8.5 11h5"/>'),
  optn:mIc('<circle cx="12" cy="12" r="3"/><path d="M12 4v4M12 16v4M4 12h4M16 12h4"/>'),
  consts:mIc('<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c3 3 3 14 0 17M12 3.5c-3 3-3 14 0 17"/>'),
  setup:mIc('<circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1"/>')};
const MENUGROUPS = [
  ['Rechnen', [['calc', 'Standard-Rechner', 'Formeln und Terme'], ['cmplx', 'Komplexe Zahlen', 'a + bi · Betrag ∠ Winkel'], ['basis', 'Zahlensysteme', 'dezimal · hex · binär · oktal'], ['verify', 'Aussage prüfen', 'stimmt / stimmt nicht']]],
  ['Algebra', [['mat', 'Matrizen', 'bis 4 × 4'], ['vec', 'Vektoren', 'in 2D und 3D'], ['eqn', 'Gleichungen', 'Systeme und Polynome'], ['ineq', 'Ungleichungen', 'Lösungsbereiche'], ['ratio', 'Proportion', 'Dreisatz mit Unbekannter']]],
  ['Daten', [['stat', 'Statistik', 'Kennzahlen, Regression'], ['dist', 'Wahrscheinlichkeit', 'Normal, Binomial, Poisson'], ['table', 'Wertetabelle', 'f(x) und g(x)'], ['sheet', 'Tabellenblatt', 'Zellen mit Formeln']]]];
const TOOLLIST = [['calcdlg', 'Werte einsetzen', 'Variablen des Ausdrucks'], ['solvedlg', 'Nullstelle suchen', 'mit Startwert'], ['optn', 'Zusatzfunktionen', 'polar, runden, Zufall, Speicher'], ['consts', 'Physikalische Konstanten', 'Wert per Tipp einfügen'], ['setup', 'Einstellungen', 'Winkel, Format, Design']];
let curMode = 'calc';
function openMenu(on){ $('#msheet').classList.toggle('on', on); $('#back2').classList.toggle('on', on); if (on) buildMenu(); }
function closeDlg(){ $('#dsheet').classList.remove('on'); if (!$('#msheet').classList.contains('on')) $('#back2').classList.remove('on'); }
function buildMenu(){ const g = $('#mgrid'); g.innerHTML = '';
  const row = (a, extra) => h('button', {cls:'mrow' + (extra || '') + (a[0] === curMode ? ' on' : ''), onclick:() => { buzz(); openMode(a[0]); }}, h('span', {cls:'mbadge', html:ICON[a[0]]}), h('span', {cls:'mtxt'}, h('b', null, a[1]), h('small', null, a[2])));
  MENUGROUPS.forEach(grp => g.append(h('div', {cls:'mhead'}, grp[0]), h('div', {cls:'mlist'}, grp[1].map(a => row(a)))));
  const x = $('#mextra'); x.innerHTML = ''; x.append(h('div', {cls:'mhead'}, 'Werkzeuge'), h('div', {cls:'mlist'}, TOOLLIST.map(a => row(a, ' tl')))); }
function setMode(m){ curMode = m; const r = $('#modeRow'); r.innerHTML = '';
  if (m === 'cmplx') r.append(h('button', {cls:'mtag', onclick:() => { st.cx = st.cx === 'polar' ? 'cart' : 'polar'; saveSet(); setMode('cmplx'); buzz(); }}, 'Komplex · ' + (st.cx === 'polar' ? 'r∠θ' : 'a+bi') + ' ⇄'), h('button', {cls:'mtag xc', onclick:() => { setMode('calc'); selectTab(0); }}, '✕')); }
function showTools(){ $$('.view').forEach(x => x.classList.toggle('on', x.id === 'v-tools')); document.body.dataset.view = 'tools'; curView = 'tools'; $('main').scrollTo({top:0}); }
function openMode(id){ openMenu(false); closeDlg();
  if (id === 'calc'){ setMode('calc'); go('calc'); return; }
  if (id === 'cmplx'){ setMode('cmplx'); go('calc'); selectTab(names.indexOf('Komplex')); return; }
  if (id === 'calcdlg' || id === 'solvedlg' || id === 'optn') go('calc');
  if (id === 'calcdlg') return dlgCalc(); if (id === 'solvedlg') return dlgSolve(); if (id === 'optn') return dlgOptn(); if (id === 'setup'){ openSheet(true); return; }
  const T = TOOLS[id]; if (!T) return; setMode(id); $('#tTitle').textContent = T.title; const body = $('#tBody'); body.innerHTML = ''; T.build(body); showTools(); }
const TOOLS = {};
$('#menuBtn').onclick = () => { buzz(); openMenu(true); };
$('#back2').onclick = () => { openMenu(false); closeDlg(); $('#back2').classList.remove('on'); };
$('#tBack').onclick = () => { buzz(); setMode('calc'); go('calc'); };

/* ---------- Matrix / Vektor ---------- */
function gridTool(b, cfg){
  const store = lsGet(cfg.key, {}); let cur = cfg.names[0];
  const get = n => { if (!store[n]) store[n] = cfg.vec ? {r:3, c:1, v:['', '', '']} : {r:2, c:2, v:['', '', '', '']}; return store[n]; };
  const resize = (m, r, c) => { const nv = []; for (let i = 0; i < r; i++) for (let j = 0; j < c; j++) nv.push(i < m.r && j < m.c ? (m.v[i * m.c + j] || '') : ''); m.r = r; m.c = c; m.v = nv; lsSet(cfg.key, store); };
  const tabs = h('div'), dims = h('div', {cls:'trow'}), grid = h('div', {cls:'cgrid'}), out = h('div', {cls:'tres'}), expr = tin(cfg.def, cfg.ph);
  const draw = () => { tabs.replaceChildren(segBtns(cfg.names.map(n => [n, cfg.label(n)]), cur, v => { cur = v; draw(); })); const m = get(cur);
    dims.replaceChildren(h('span', {cls:'lb'}, cfg.vec ? 'Komponenten' : 'Zeilen'), sel(m.r, cfg.vec ? [2, 3] : [1, 2, 3, 4], v => { resize(m, +v, m.c); draw(); }), ...(cfg.vec ? [] : [h('span', {cls:'lb'}, 'Spalten'), sel(m.c, [1, 2, 3, 4], v => { resize(m, m.r, +v); draw(); })]));
    grid.style.gridTemplateColumns = 'repeat(' + m.c + ',minmax(0,1fr))'; grid.replaceChildren();
    for (let i = 0; i < m.r * m.c; i++){ const c = tin(m.v[i] || '', '0', {cls:'tin cell'}); c.oninput = () => { m.v[i] = c.value; lsSet(cfg.key, store); }; grid.append(c); } };
  const defText = n => { const m = store[n]; const q = x => '(' + (String(x).trim() || '0') + ')';
    if (cfg.vec) return n + '=vektor(' + m.v.slice(0, m.r).map(q).join(';') + ')';
    const rows = []; for (let i = 0; i < m.r; i++){ const row = []; for (let j = 0; j < m.c; j++) row.push(q(m.v[i * m.c + j])); rows.push('[' + row.join(';') + ']'); } return n + '=matrix([' + rows.join(';') + '])'; };
  const run = async () => { out.replaceChildren(h('div', {cls:'lab'}, '⏳'));
    for (const n of cfg.names){ const m = store[n]; if (!m || m.v.slice(0, m.r * m.c).every(x => String(x).trim() === '')) continue; const r = await ev(defText(n)); if (r.kind === 'err'){ showRes(out, r); return; } }
    showRes(out, await ev(expr.value)); };
  b.append(h('div', {cls:'tlead'}, cfg.lead), tabs, dims, grid, h('div', {cls:'lb'}, 'Rechnung'), expr, chipRow(cfg.chips, expr), busyBtn(h('button', {cls:'btn acc tgo'}, 'Berechnen'), run), out);
  expr.onkeydown = e => { if (e.key === 'Enter') run(); }; draw(); }
TOOLS.mat = {title:'Matrizen', build(b){ gridTool(b, {key:'qm_mats', names:['A', 'B', 'C'], label:n => 'Matrix ' + n, def:'A*B', ph:'z. B. A*B', lead:'Matrizen A, B und C füllen, dann eine Rechnung eingeben.',
  chips:[['A', 'A'], ['B', 'B'], ['C', 'C'], ['+', '+'], ['−', '-'], ['×', '*'], ['⁻¹', '^(-1)'], ['det', 'det('], ['Aᵀ', 'transp('], ['Rang', 'rang('], ['Spur', 'spur('], ['RREF', 'rref('], ['λ', 'eigenwerte('], ['inv', 'inv('], ['(', '('], [')', ')']]}); }};
TOOLS.vec = {title:'Vektoren', build(b){ gridTool(b, {key:'qm_vecs', vec:true, names:['a', 'b', 'c'], label:n => 'Vektor ' + n, def:'skalar(a;b)', ph:'z. B. kreuz(a;b)', lead:'Vektoren a, b und c füllen (2 oder 3 Komponenten), dann rechnen.',
  chips:[['a', 'a'], ['b', 'b'], ['c', 'c'], ['+', '+'], ['−', '-'], ['a·b', 'skalar('], ['a×b', 'kreuz('], ['|a|', 'norm('], ['∠', 'winkel('], ['Einheits-vektor', 'einheitsvektor('], [';', ';'], ['(', '('], [')', ')']]}); }};

/* ---------- Statistik ---------- */
const STYPES = [['1', 'Eine Variable'], ['lin', 'Linear'], ['quad', 'Quadratisch'], ['ln', 'Logarithmisch'], ['exp', 'Exponential (e)'], ['ab', 'Exponential (b)'], ['pot', 'Potenz'], ['inv', 'Reziprok']];
const STFORM = {'1':'Kennzahlen einer Messreihe', lin:'y = a + b·x', quad:'y = a + b·x + c·x²', ln:'y = a + b·ln x', exp:'y = a·e^(b·x)', ab:'y = a·b^x', pot:'y = a·x^b', inv:'y = a + b/x'};
TOOLS.stat = {title:'Statistik', build(b){
  const S = lsGet('qm_stat', null) || {type:'1', freq:false, est:'', rows:[['', '', ''], ['', '', ''], ['', '', ''], ['', '', ''], ['', '', ''], ['', '', '']]};
  const save = () => lsSet('qm_stat', S); const head = h('div'), tbl = h('div', {cls:'tscroll'}), out = h('div', {cls:'tres'}), estBox = h('div');
  const two = () => S.type !== '1';
  const draw = () => { head.replaceChildren(segBtns(STYPES, S.type, v => { S.type = v; save(); draw(); }), h('div', {cls:'tlead'}, STFORM[S.type]), h('label', {cls:'chk'}, h('input', {type:'checkbox', checked:S.freq, onchange:e => { S.freq = e.target.checked; save(); draw(); }}), ' Mit Häufigkeiten'));
    const cols = two() ? ['X', 'Y'] : ['X']; if (S.freq) cols.push('Anzahl'); const idx = two() ? (S.freq ? [0, 1, 2] : [0, 1]) : (S.freq ? [0, 2] : [0]);
    const t = h('table', {cls:'tbl'}); t.append(h('tr', null, h('th'), cols.map(c => h('th', null, c))));
    S.rows.forEach((r, i) => t.append(h('tr', null, h('th', null, i + 1), idx.map(k => { const c = tin(r[k], '', {cls:'tin cell'}); c.oninput = () => { r[k] = c.value; save(); }; return h('td', null, c); }))));
    tbl.replaceChildren(t); };
  const collect = () => { const X = [], Y = [], F = []; S.rows.forEach(r => { const x = numIn(r[0]); if (Number.isNaN(x)) return; const y = numIn(r[1]); if (two() && Number.isNaN(y)) return; const f = S.freq ? numIn(r[2]) : 1; X.push(x); if (two()) Y.push(y); F.push(Number.isNaN(f) ? 1 : f); }); return {X, Y, F}; };
  const kv = (k, v) => h('div', {cls:'kvr'}, h('span', {cls:'k'}, k), h('span', {cls:'v'}, fmtNum(v)));
  const run = async () => { const {X, Y, F} = collect(); if (!X.length){ out.replaceChildren(h('pre', {cls:'terr'}, 'Bitte mindestens einen Wert eingeben.')); return; }
    const est = two() && String(S.est).trim() !== '' ? {model:S.type, value:String(S.est).replace(',', '.')} : undefined;
    const r = await post('/api/stat', {x:X, y:two() ? Y : undefined, f:S.freq ? F : undefined, est}); if (r.error){ showRes(out, r); return; }
    const rows = [h('div', {cls:'sec'}, 'X-Werte'), kv('n', r.n), kv('x̄', r.xmean), kv('Σx', r.xsum), kv('Σx²', r.xsum2), kv('σx', r.xsigma), kv('sx', r.xs), kv('minX', r.xmin), kv('Q1', r.xq1), kv('Med', r.xmed), kv('Q3', r.xq3), kv('maxX', r.xmax)];
    if (r.xmode && r.xmode.length) rows.push(kv('Modus', r.xmode.map(fmtNum).join(', ')));
    if (two() && r.ymean !== undefined){ rows.push(h('div', {cls:'sec'}, 'Y-Werte'), kv('ȳ', r.ymean), kv('Σy', r.ysum), kv('Σy²', r.ysum2), kv('σy', r.ysigma), kv('sy', r.ys), kv('minY', r.ymin), kv('maxY', r.ymax), kv('Σxy', r.sumxy));
      const m = r.reg && r.reg[S.type]; rows.push(h('div', {cls:'sec'}, 'Regression'));
      if (!m) rows.push(h('pre', {cls:'terr'}, 'Mit diesen Werten nicht berechenbar.')); else { rows.push(h('div', {cls:'lab'}, m.name), kv('a', m.a), kv('b', m.b)); if (m.c !== undefined) rows.push(kv('c', m.c)); if (m.r !== undefined && m.r !== null) rows.push(kv('r', m.r), kv('r²', m.r * m.r)); }
      if (est){ rows.push(h('div', {cls:'sec'}, 'Schätzwerte für ' + S.est), kv('ŷ (x = ' + S.est + ')', r.est_y), kv('x̂ (y = ' + S.est + ')', r.est_x)); } }
    out.replaceChildren(h('div', {cls:'kv'}, rows)); };
  const ctl = h('div', {cls:'trow'}, h('button', {cls:'btn', onclick:() => { S.rows.push(['', '', '']); save(); draw(); }}, '+ Zeile'), h('button', {cls:'btn', onclick:() => { if (S.rows.length > 1) S.rows.pop(); save(); draw(); }}, '− Zeile'), h('button', {cls:'btn del', onclick:() => { S.rows = S.rows.map(() => ['', '', '']); save(); draw(); }}, 'Leeren'));
  const est = tin(S.est, 'x bzw. y für Schätzung (nur 2 Variablen)'); est.oninput = () => { S.est = est.value; save(); };
  b.append(head, tbl, ctl, h('div', {cls:'lb'}, 'Schätzwert (optional)'), est, busyBtn(h('button', {cls:'btn acc tgo'}, 'Berechnen'), run), out); draw(); }};

/* ---------- Verteilung ---------- */
const DIST = {
  norm:{name:'Normal', modes:{pd:['Dichte', [['x', 'x', ''], ['sigma', 'σ', '1'], ['mu', 'μ', '0']], v => 'normpdf(' + v.x + ';' + v.mu + ';' + v.sigma + ')'],
    cd:['Fläche von … bis', [['lo', 'Untere Grenze', '-oo'], ['hi', 'Obere Grenze', ''], ['sigma', 'σ', '1'], ['mu', 'μ', '0']], v => 'normcdf(' + v.lo + ';' + v.hi + ';' + v.mu + ';' + v.sigma + ')'],
    inv:['Quantil (Umkehrung)', [['p', 'Fläche (links)', ''], ['sigma', 'σ', '1'], ['mu', 'μ', '0']], v => 'invnorm(' + v.p + ';' + v.mu + ';' + v.sigma + ')']}},
  bin:{name:'Binomial', modes:{pd:['Einzelwahrscheinlichkeit', [['x', 'k', ''], ['n', 'n', ''], ['p', 'p', '']], v => 'binompmf(' + v.n + ';' + v.p + ';' + v.x + ')'],
    cd:['Summe bis k', [['x', 'k', ''], ['n', 'n', ''], ['p', 'p', '']], v => 'binomcdf(' + v.n + ';' + v.p + ';' + v.x + ')']}},
  poi:{name:'Poisson', modes:{pd:['Einzelwahrscheinlichkeit', [['x', 'k', ''], ['l', 'λ', '']], v => 'poissonpmf(' + v.l + ';' + v.x + ')'],
    cd:['Summe bis k', [['x', 'k', ''], ['l', 'λ', '']], v => 'poissoncdf(' + v.l + ';' + v.x + ')']}}};
TOOLS.dist = {title:'Wahrscheinlichkeit', build(b){
  const D = lsGet('qm_dist', null) || {t:'norm', m:'pd', v:{}}; const save = () => lsSet('qm_dist', D);
  const head = h('div'), form = h('div'), out = h('div', {cls:'tres'});
  const draw = () => { if (!DIST[D.t].modes[D.m]) D.m = 'pd'; const M = DIST[D.t].modes[D.m];
    head.replaceChildren(segBtns(Object.keys(DIST).map(k => [k, DIST[k].name]), D.t, v => { D.t = v; save(); draw(); out.replaceChildren(); }), segBtns(Object.keys(DIST[D.t].modes).map(k => [k, DIST[D.t].modes[k][0]]), D.m, v => { D.m = v; save(); draw(); out.replaceChildren(); }));
    form.replaceChildren(...M[1].map(f => { const key = D.t + D.m + f[0]; const i = tin(D.v[key] === undefined ? f[2] : D.v[key], f[2]); i.oninput = () => { D.v[key] = i.value; save(); }; i.onkeydown = e => { if (e.key === 'Enter') go2(); }; return h('div', {cls:'frow'}, h('span', {cls:'lb w'}, f[1]), i); })); };
  const go2 = async () => { const M = DIST[D.t].modes[D.m], v = {}; for (const f of M[1]){ const key = D.t + D.m + f[0], val = (D.v[key] === undefined ? f[2] : D.v[key]).trim(); if (val === ''){ showRes(out, {kind:'err', msg:'Bitte „' + f[1] + '“ ausfüllen.'}); return; } v[f[0]] = '(' + val + ')'; } showRes(out, await ev(M[2](v))); };
  b.append(head, form, busyBtn(h('button', {cls:'btn acc tgo'}, 'Berechnen'), go2), out); draw(); }};

/* ---------- Tabelle ---------- */
TOOLS.table = {title:'Wertetabelle', build(b){
  const T = lsGet('qm_tbl', null) || {f:'x^2', g:'', x0:'0', x1:'5', step:'1'}; const save = () => lsSet('qm_tbl', T); const out = h('div', {cls:'tres'});
  const row = (lab, key, ph) => { const i = tin(T[key], ph); i.oninput = () => { T[key] = i.value; save(); }; return h('div', {cls:'frow'}, h('span', {cls:'lb w'}, lab), i); };
  const run = async () => { const r = await post('/api/table', {f:T.f, g:T.g, x0:T.x0, x1:T.x1, step:T.step}); if (r.error || r.kind === 'err'){ showRes(out, r); return; }
    const t = h('table', {cls:'tbl'}); t.append(h('tr', null, h('th', null, 'x'), r.keys.map(k => h('th', null, k + '(x)')))); r.rows.forEach(rw => t.append(h('tr', null, h('td', null, fmtNum(rw.x)), r.keys.map(k => h('td', null, fmtNum(rw[k])))))); out.replaceChildren(h('div', {cls:'tscroll tall'}, t)); };
  b.append(row('f(x)', 'f', 'z. B. x^2-3'), row('g(x)', 'g', 'optional'), row('Start', 'x0', '0'), row('Ende', 'x1', '5'), row('Schritt', 'step', '1'), busyBtn(h('button', {cls:'btn acc tgo'}, 'Tabelle erstellen'), run), out); }};

/* ---------- Tabellenblatt ---------- */
TOOLS.sheet = {title:'Tabellenblatt', build(b){
  const cells = lsGet('qm_sheet', {}), COLS = ['A', 'B', 'C', 'D', 'E'], NR = 20, vcell = {}; let timer = null;
  const info = h('div', {cls:'lab'}, 'Zahlen oder Formeln mit „=“, z. B. =A1+B1 oder =summe(A1:A5)'); const t = h('table', {cls:'tbl sht'}); t.append(h('tr', null, h('th'), COLS.map(c => h('th', null, c))));
  async function recalc(){ const r = await post('/api/sheet', {cells}); if (r.error){ info.textContent = r.error; return; } info.textContent = 'Zahlen oder Formeln mit „=“, z. B. =A1+B1 oder =summe(A1:A5)';
    Object.keys(vcell).forEach(ref => { const c = r.cells[ref], sv = vcell[ref], tx = String(cells[ref] || '').trim(); if (!c || tx === ''){ sv.textContent = ''; sv.className = 'sv'; } else if (c.err){ sv.textContent = c.err; sv.className = 'sv e'; } else { const val = c.d || c.v; if (tx.charAt(0) === '=' && (val === 'zoo' || /nan/i.test(val))){ sv.textContent = 'Math ERROR'; sv.className = 'sv e'; } else { sv.textContent = tx.charAt(0) === '=' ? val : ''; sv.className = 'sv'; } } }); }
  for (let r = 1; r <= NR; r++) t.append(h('tr', null, h('th', null, r), COLS.map(c => { const ref = c + r, i = tin(cells[ref] || '', '', {cls:'tin cell'}), sv = h('div', {cls:'sv'}); vcell[ref] = sv; i.oninput = () => { cells[ref] = i.value; lsSet('qm_sheet', cells); clearTimeout(timer); timer = setTimeout(recalc, 350); }; return h('td', null, i, sv); })));
  b.append(info, h('div', {cls:'tscroll tall'}, t), h('div', {cls:'trow'}, h('button', {cls:'btn acc', onclick:recalc}, 'Berechnen'), h('button', {cls:'btn del', onclick:() => { Object.keys(cells).forEach(k => delete cells[k]); lsSet('qm_sheet', cells); b.innerHTML = ''; TOOLS.sheet.build(b); }}, 'Alles löschen')));
  if (Object.keys(cells).length) recalc(); }};

/* ---------- Gleichung / Funktion + Ungleichung ---------- */
const VN = ['x', 'y', 'z', 't'], PN = ['a', 'b', 'c', 'd', 'e'];
const polyText = (c, n) => { const t = []; for (let i = 0; i <= n; i++){ const e = n - i; t.push('(' + (String(c[i] || '').trim() || '0') + ')' + (e === 0 ? '' : e === 1 ? '*x' : '*x^' + e)); } return t.join('+'); };
TOOLS.eqn = {title:'Gleichungen', build(b){
  const E = lsGet('qm_eqn', null) || {k:'lgs2', c:{}}; const save = () => lsSet('qm_eqn', E); const head = h('div'), form = h('div'), out = h('div', {cls:'tres'});
  const KINDS = [['lgs2', '2 Unbek.'], ['lgs3', '3 Unbek.'], ['lgs4', '4 Unbek.'], ['p2', 'Polynom 2'], ['p3', 'Polynom 3'], ['p4', 'Polynom 4']];
  const val = key => E.c[key] || '';
  const draw = () => { head.replaceChildren(segBtns(KINDS, E.k, v => { E.k = v; save(); draw(); out.replaceChildren(); }));
    const mk = (key, ph) => { const i = tin(val(key), ph || '0', {cls:'tin cf'}); i.oninput = () => { E.c[key] = i.value; save(); }; return i; };
    if (E.k.slice(0, 3) === 'lgs'){ const n = +E.k.slice(3); form.replaceChildren(h('div', {cls:'tlead'}, 'a·x + b·y + … = d'), ...Array.from({length:n}, (_, i) => h('div', {cls:'lrow'}, Array.from({length:n}, (_, j) => [mk(E.k + 'c' + i + j), h('span', {cls:'vn'}, VN[j] + (j < n - 1 ? ' +' : ' ='))]), mk(E.k + 'r' + i)))); }
    else { const n = +E.k.slice(1); form.replaceChildren(h('div', {cls:'tlead'}, 'a·xⁿ + … + c = 0'), h('div', {cls:'lrow'}, Array.from({length:n + 1}, (_, i) => { const e = n - i; return [mk(E.k + PN[i]), h('span', {cls:'vn'}, e === 0 ? '= 0' : e === 1 ? 'x +' : 'x' + '²³⁴'[e - 2] + ' +')]; }))); } };
  const run = async () => { let text;
    if (E.k.slice(0, 3) === 'lgs'){ const n = +E.k.slice(3), eqs = []; for (let i = 0; i < n; i++){ const t = []; for (let j = 0; j < n; j++) t.push('(' + (val(E.k + 'c' + i + j).trim() || '0') + ')*' + VN[j]); eqs.push(t.join('+') + '=(' + (val(E.k + 'r' + i).trim() || '0') + ')'); } text = eqs.join('; '); }
    else { const n = +E.k.slice(1), c = []; for (let i = 0; i <= n; i++) c.push(val(E.k + PN[i])); text = polyText(c, n) + '=0'; }
    showRes(out, await ev(text)); };
  b.append(head, form, busyBtn(h('button', {cls:'btn acc tgo'}, 'Lösen'), run), out); draw(); }};
TOOLS.ineq = {title:'Ungleichungen', build(b){
  const E = lsGet('qm_ineq', null) || {n:2, op:'>', c:{}}; const save = () => lsSet('qm_ineq', E); const head = h('div'), form = h('div'), out = h('div', {cls:'tres'});
  const OPS = [['<', '<'], ['>', '>'], ['<=', '≤'], ['>=', '≥']];
  const draw = () => { head.replaceChildren(segBtns([[2, 'Grad 2'], [3, 'Grad 3'], [4, 'Grad 4']], +E.n, v => { E.n = +v; save(); draw(); out.replaceChildren(); }), segBtns(OPS, E.op, v => { E.op = v; save(); draw(); }));
    form.replaceChildren(h('div', {cls:'tlead'}, 'a·xⁿ + … + c  ' + OPS.find(o => o[0] === E.op)[1] + '  0'), h('div', {cls:'lrow'}, Array.from({length:E.n + 1}, (_, i) => { const e = E.n - i, key = E.n + PN[i], inp = tin(E.c[key] || '', '0', {cls:'tin cf'}); inp.oninput = () => { E.c[key] = inp.value; save(); }; return [inp, h('span', {cls:'vn'}, e === 0 ? '' : e === 1 ? 'x +' : 'x' + '²³⁴'[e - 2] + ' +')]; }))); };
  const run = async () => { const c = []; for (let i = 0; i <= E.n; i++) c.push(E.c[E.n + PN[i]] || ''); showRes(out, await ev(polyText(c, E.n) + E.op + '0')); };
  b.append(head, form, busyBtn(h('button', {cls:'btn acc tgo'}, 'Lösen'), run), out); draw(); }};

/* ---------- Aussage prüfen ---------- */
TOOLS.verify = {title:'Aussage prüfen', build(b){
  const i = tin(lsGet('qm_ver', ''), 'z. B. sin(30)=1/2   oder   2^10>1000'), out = h('div', {cls:'tres'});
  const run = async () => { lsSet('qm_ver', i.value); const r = await ev(i.value); if (r.kind === 'err'){ showRes(out, r); return; }
    const t = r.main || ''; if (/Wahr|Allgemeing/i.test(t)) out.replaceChildren(h('div', {cls:'tbig ok'}, 'STIMMT')); else if (/Falsch|Keine L/i.test(t)) out.replaceChildren(h('div', {cls:'tbig no'}, 'STIMMT NICHT'));
    else { showRes(out, r); out.prepend(h('div', {cls:'lab'}, 'Aussage enthält Variablen – Lösungsmenge:')); } };
  i.onkeydown = e => { if (e.key === 'Enter') run(); };
  b.append(h('div', {cls:'tlead'}, 'Eine Aussage mit =, <, >, ≤ oder ≥ eingeben – der Rechner prüft, ob sie stimmt.'), i, chipRow([['=', '='], ['<', '<'], ['>', '>'], ['≤', '<='], ['≥', '>='], ['(', '('], [')', ')'], ['√', 'sqrt('], ['sin', 'sin('], ['^', '^']], i), busyBtn(h('button', {cls:'btn acc tgo'}, 'Prüfen'), run), out); }};

/* ---------- Proportion ---------- */
TOOLS.ratio = {title:'Proportion', build(b){
  const R = lsGet('qm_ratio', null) || {f:'colon', v:['', '', '', '']}; const save = () => lsSet('qm_ratio', R); const head = h('div'), form = h('div'), out = h('div', {cls:'tres'});
  const draw = () => { head.replaceChildren(segBtns([['colon', 'Schreibweise  a : b = c : d'], ['frac', 'Schreibweise  a / b = c / d']], R.f, v => { R.f = v; save(); draw(); out.replaceChildren(); }));
    const mk = k => { const i = tin(R.v[k], 'gesucht', {cls:'tin cf'}); i.oninput = () => { R.v[k] = i.value; save(); }; return i; }; const op = R.f === 'colon' ? ':' : '/';
    form.replaceChildren(h('div', {cls:'tlead'}, 'Genau ein Feld leer lassen – dieser Wert wird berechnet.'), h('div', {cls:'lrow ratio'}, mk(0), h('span', {cls:'vn'}, op), mk(1), h('span', {cls:'vn'}, '='), mk(2), h('span', {cls:'vn'}, op), mk(3))); };
  const run = async () => { const e = R.v.map((x, k) => [x.trim(), k]).filter(a => a[0] === ''); if (e.length !== 1){ showRes(out, {kind:'err', msg:'Genau ein Feld muss leer bleiben (der gesuchte Wert).'}); return; }
    const w = R.v.map(x => x.trim() === '' ? 'x' : '(' + x.trim() + ')'); showRes(out, await ev('loese(' + w[0] + '/' + w[1] + '=' + w[2] + '/' + w[3] + ';x)')); };
  b.append(head, form, busyBtn(h('button', {cls:'btn acc tgo'}, 'Berechnen'), run), out); draw(); }};

/* ---------- Zahlensysteme (32 Bit, dezimal/hex/binär/oktal, and/or/xor/xnor/not/neg) ---------- */
function bnEval(src, base){
  const s = src.replace(/×/g, '*').replace(/÷/g, '/').replace(/−/g, '-'), toks = [], W = v => BigInt.asIntN(32, v), digs = '0123456789ABCDEF'.slice(0, base); let i = 0;
  while (i < s.length){ const c = s[i]; if (/\s/.test(c)){ i++; continue; }
    const kw = ['xnor', 'xor', 'and', 'or', 'not', 'neg'].find(k => s.slice(i, i + k.length).toLowerCase() === k);
    if (kw){ toks.push({w:kw}); i += kw.length; continue; }
    if (digs.indexOf(c.toUpperCase()) >= 0){ let v = 0n; while (i < s.length && digs.indexOf(s[i].toUpperCase()) >= 0){ v = v * BigInt(base) + BigInt(digs.indexOf(s[i].toUpperCase())); i++; }
      if (v > (base === 10 ? 2147483647n : 4294967295n)) throw new Error('Math ERROR'); toks.push({n:W(v)}); continue; }
    if ('+-*/()'.indexOf(c) >= 0){ toks.push({o:c}); i++; continue; }
    throw new Error('Syntax ERROR'); }
  let p = 0; const peek = () => toks[p], take = () => toks[p++], isW = (t, ...ws) => !!t && !!t.w && ws.indexOf(t.w) >= 0, isO = (t, ...os) => !!t && !!t.o && os.indexOf(t.o) >= 0;
  const prim = () => { const t = take(); if (!t) throw new Error('Syntax ERROR'); if (t.n !== undefined) return t.n; if (t.o === '('){ const v = orx(); const c = take(); if (!c || c.o !== ')') throw new Error('Syntax ERROR'); return v; } throw new Error('Syntax ERROR'); };
  const un = () => { const t = peek(); if (isW(t, 'not')){ take(); return W(~un()); } if (isW(t, 'neg')){ take(); return W(-un()); } if (isO(t, '-')){ take(); return W(-un()); } if (isO(t, '+')){ take(); return un(); } return prim(); };
  const mul = () => { let a = un(); while (isO(peek(), '*', '/')){ const o = take().o, b = un(); if (o === '/'){ if (b === 0n) throw new Error('Math ERROR'); a = W(a / b); } else a = W(a * b); } return a; };
  const add = () => { let a = mul(); while (isO(peek(), '+', '-')){ const o = take().o, b = mul(); a = W(o === '+' ? a + b : a - b); } return a; };
  const andx = () => { let a = add(); while (isW(peek(), 'and')){ take(); a = W(a & add()); } return a; };
  const orx = () => { let a = andx(); while (isW(peek(), 'or', 'xor', 'xnor')){ const o = take().w, b = andx(); a = o === 'or' ? W(a | b) : o === 'xor' ? W(a ^ b) : W(~(a ^ b)); } return a; };
  if (!toks.length) throw new Error('Syntax ERROR'); const r = orx(); if (p < toks.length) throw new Error('Syntax ERROR'); return r; }
function bnForms(v){ const u = BigInt.asUintN(32, v), n = v < 0n, u2 = (n ? u : v);
  const bin = (() => { let s = u2.toString(2); s = s.padStart(Math.ceil(s.length / 4) * 4, '0'); return s.replace(/(.{4})(?=.)/g, '$1 '); })();
  return [[10, 'Dezimal', v.toString()], [16, 'Hex', u2.toString(16).toUpperCase()], [2, 'Binär', bin], [8, 'Oktal', u2.toString(8)]]; }
TOOLS.basis = {title:'Zahlensysteme', build(b){
  let base = lsGet('qm_bnbase', 10); const disp = tin('', 'Ausdruck in der gewählten Basis', {inputmode:'none'}), out = h('div', {cls:'tres'}), seg = h('div'), pad = h('div', {cls:'bnk'});
  const run = () => { lsSet('qm_bnbase', base); try { const v = bnEval(disp.value, base); out.replaceChildren(h('div', {cls:'bnr'}, bnForms(v).map(a => h('div', {cls:'bnl' + (a[0] === base ? ' on' : '')}, h('span', {cls:'k'}, a[1]), h('span', {cls:'v'}, a[2]))))); } catch(e){ out.replaceChildren(h('pre', {cls:'terr'}, e.message || 'Fehler')); } };
  const draw = () => { seg.replaceChildren(segBtns([[10, 'Dezimal'], [16, 'Hex'], [2, 'Binär'], [8, 'Oktal']], base, v => { base = +v; lsSet('qm_bnbase', base); draw(); }));
    const keys = []; '0123456789ABCDEF'.split('').forEach(d => keys.push([d, d, '0123456789ABCDEF'.indexOf(d) < base]));
    [['(', '(', 1], [')', ')', 1], ['+', '+', 1], ['−', '-', 1], ['×', '*', 1], ['÷', '/', 1], ['and', ' and ', 1], ['or', ' or ', 1], ['xor', ' xor ', 1], ['xnor', ' xnor ', 1], ['not', ' not ', 1], ['neg', ' neg ', 1]].forEach(k => keys.push(k));
    pad.replaceChildren(...keys.map(k => h('button', {cls:'bk' + (k[2] ? '' : ' off'), disabled:!k[2], onclick:() => { buzz(4); insertAt(disp, k[1]); }}, k[0])), h('button', {cls:'bk del', onclick:() => { buzz(4); disp.value = disp.value.slice(0, -1); }}, 'DEL'), h('button', {cls:'bk del', onclick:() => { buzz(); disp.value = ''; out.replaceChildren(); }}, 'AC'), h('button', {cls:'bk acc', onclick:() => { buzz(); run(); }}, '='));
    if (disp.value) run(); };
  disp.onkeydown = e => { if (e.key === 'Enter') run(); };
  b.append(h('div', {cls:'tlead'}, 'Rechnet mit 32-Bit-Ganzzahlen. Zahlen in der gewählten Basis eingeben; Verknüpfungen: not, neg, and, or, xor, xnor.'), seg, disp, pad, out); draw(); }};

/* ---------- Dialoge: Werte einsetzen, Nullstelle suchen, Zusatzfunktionen ---------- */
const CONSTS = __CONSTS__;
/* ---------- Physikalische Konstanten (eigene Seite): Tippen fügt den Zahlenwert in die Rechner-Eingabe ein ---------- */
const CONSTGROUPS = __CONSTGROUPS__;
const SUPD = {'0':'⁰', '1':'¹', '2':'²', '3':'³', '4':'⁴', '5':'⁵', '6':'⁶', '7':'⁷', '8':'⁸', '9':'⁹', '-':'⁻'};
const splitConst = v => { const m = /^(-?)(\d+(?:\.\d+)?)(?:e([+-]?\d+))?$/i.exec(String(v)); return m ? {neg:m[1] === '-', mant:m[2], exp:m[3] ? parseInt(m[3], 10) : 0} : null; };
function constText(c){ const p = splitConst(c[3]); if (!p) return c[3] + (c[4] ? '  ' + c[4] : '');
  let t = (p.neg ? '−' : '') + (st.dec ? p.mant.replace('.', ',') : p.mant); if (p.exp) t += ' × 10' + String(p.exp).split('').map(ch => SUPD[ch] || ch).join(''); return t + (c[4] ? '  ' + c[4] : ''); }
function putConstValue(c){ const p = splitConst(c[3]); if (!p) return false;
  if (p.neg) press('−'); for (const ch of p.mant) press(ch === '.' ? '<DEC>' : ch);
  if (p.exp){ press('×'); press('1'); press('0'); press('<SUP>'); for (const ch of String(p.exp)) press(ch === '-' ? '−' : ch); press('<RIGHT>'); } return true; }
TOOLS.consts = {title:'Physikalische Konstanten', build(b){
  const q = tin('', 'Suchen (Name oder Symbol) …'), filt = h('div', {cls:'kcfilt'}), list = h('div'), bar = h('div', {cls:'kcbar'}), toast = h('div', {cls:'kctoast'}), byId = {}; let grp = 'Alle', tt = null;
  CONSTS.forEach(c => { byId[c[0]] = c; });
  const upd = () => { const t = mfText(); bar.replaceChildren(h('span', {cls:'kcin'}, t ? t.replace(/\*/g, '·') : 'Eingabe leer'), h('button', {cls:'btn acc', onclick:() => { buzz(); setMode('calc'); go('calc'); }}, 'Zum Rechner ›')); };
  const say = t => { toast.textContent = t; toast.classList.add('on'); clearTimeout(tt); tt = setTimeout(() => toast.classList.remove('on'), 1500); upd(); };
  const draw = () => { const s = q.value.trim().toLowerCase();
    filt.replaceChildren(...['Alle'].concat(CONSTGROUPS.map(g => g[0])).map(n => h('button', {cls:'chip' + (n === grp ? ' on' : ''), onclick:() => { grp = n; draw(); }}, n)));
    list.replaceChildren(); let total = 0;
    CONSTGROUPS.forEach(g => { if (grp !== 'Alle' && grp !== g[0]) return;
      const items = g[1].map(id => byId[id]).filter(c => c && (!s || (c[1] + ' ' + c[2] + ' ' + c[0]).toLowerCase().indexOf(s) >= 0)); if (!items.length) return; total += items.length;
      list.append(h('div', {cls:'mhead'}, g[0] + ' · ' + items.length), h('div', {cls:'kcgrid'}, items.map(c => h('button', {cls:'kcard', onclick:() => { if (putConstValue(c)){ buzz(10); say('✓ ' + c[2] + ' eingefügt'); } }},
        h('span', {cls:'kcsym'}, c[1]), h('span', {cls:'kcnm'}, c[2]), h('span', {cls:'kcid', onclick:e => { e.stopPropagation(); press(c[0]); buzz(6); say('✓ Kennung ' + c[0] + ' eingefügt'); }}, 'Name'), h('span', {cls:'kcval'}, constText(c))))));
    });
    if (!total) list.append(h('div', {cls:'tlead'}, 'Keine Konstante gefunden.')); };
  q.oninput = draw; b.append(bar, h('div', {cls:'tlead'}, 'Tippen fügt den Zahlenwert in die Eingabe des Rechners ein. „Name“ fügt stattdessen die Kennung (z. B. c_0) für symbolisches Rechnen ein.'), q, filt, list, toast); upd(); draw(); }};

function dlgOpen(title, fn){ $('#dTitle').textContent = title; const body = $('#dBody'); body.innerHTML = ''; fn(body); $('#dsheet').classList.add('on'); $('#back2').classList.add('on'); }
const curExpr = () => inp.value.trim();
const frow = (lab, i) => h('div', {cls:'frow'}, h('span', {cls:'lb w'}, lab), i);
async function dlgCalc(){ const text = curExpr();
  if (!text){ dlgOpen('Werte einsetzen', b => b.append(h('div', {cls:'tlead'}, 'Erst im Rechner einen Ausdruck mit Variablen eingeben (z. B. 2x+y), dann „Werte einsetzen“ öffnen.'))); return; }
  const cv = await post('/api/calcvars', {text}), vs = cv.vars || [];
  dlgOpen('Werte einsetzen', b => { const out = h('div', {cls:'tres'}), ins = {}; b.append(h('div', {cls:'tlead mono'}, text)); if (!vs.length) b.append(h('div', {cls:'lab'}, 'Der Ausdruck enthält keine Variablen.'));
    vs.forEach(v => { ins[v.name] = tin(v.value, 'Wert'); b.append(frow(v.name + ' =', ins[v.name])); });
    b.append(busyBtn(h('button', {cls:'btn acc tgo'}, 'Berechnen'), async () => { const values = {}; Object.keys(ins).forEach(k => values[k] = ins[k].value); showRes(out, await post('/api/calc', {text, values})); }), out); }); }
function dlgSolve(){ const text = curExpr();
  dlgOpen('Nullstelle suchen', b => { if (!text){ b.append(h('div', {cls:'tlead'}, 'Erst im Rechner eine Gleichung eingeben (z. B. cos(x)=x), dann „Nullstelle suchen“ öffnen.')); return; }
    const vr = tin('x', 'Variable'), s0 = tin('1', 'Startwert'), out = h('div', {cls:'tres'});
    b.append(h('div', {cls:'tlead mono'}, text), frow('Variable', vr), frow('Startwert', s0), busyBtn(h('button', {cls:'btn acc tgo'}, 'Lösen'), async () => {
      const k = text.indexOf('='), eqn = k >= 0 ? text : text + '=0', f = k >= 0 ? '(' + text.slice(0, k) + ')-(' + text.slice(k + 1) + ')' : text, v = vr.value.trim() || 'x';
      const r = await ev('nloese(' + f + ';' + v + ';' + (s0.value.trim() || '1') + ')'); const ok = showRes(out, r); if (ok) out.prepend(h('div', {cls:'lab'}, 'Numerische Lösung  ' + v + ' ='));
      const ex = await ev('loese(' + eqn + ';' + v + ')'); if (ex.kind !== 'err'){ out.append(h('div', {cls:'lab'}, 'Exakt')); const bx = h('div'); showRes(bx, ex); out.append(bx); } }), out); }); }
function dlgOptn(){ dlgOpen('Zusatzfunktionen', b => { const out = h('div', {cls:'tres'});
  const ins = t => () => { press(t); closeDlg(); $('#back2').classList.remove('on'); buzz(); };
  const grid = items => h('div', {cls:'optg'}, items.map(a => h('button', {cls:'chip', onclick:a[1]}, a[0])));
  const run = async t => { buzz(4); showRes(out, await ev(t)); };
  const r1 = tin('1', 'von'), r2 = tin('6', 'bis');
  b.append(h('div', {cls:'lb'}, 'Umwandeln und Runden'), grid([['Polarform', ins('<FN:polar:pol:2>')], ['Kartesisch', ins('<FN:kart:rec:2>')], ['→ Grad·Min·Sek', ins('<FN:gms:dms:1>')], ['Grad·Min·Sek →', ins('<FN:gms^-1:dmsin:3>')], ['Ganzteil', ins('<FN:ganzteil:ganzteil:1>')], ['Abrunden', ins('<FN:boden:boden:1>')], ['Runden', ins('<FN:runde:rnd:1>')], ['Betrag', ins('<ABS>')], ['Rest-Division', ins('<FN:rest:divrest:2>')]]),
    h('div', {cls:'lb'}, 'Zufall'), grid([['Zufallszahl 0 … 1', () => run('zufall()')]]), h('div', {cls:'frow'}, h('span', {cls:'lb w'}, 'Ganzzahl'), r1, r2), grid([['Würfeln (von … bis)', () => run('ranint(' + r1.value + ';' + r2.value + ')')]]),
    h('div', {cls:'lb'}, 'Speicher'), grid([['M+', () => run('M+')], ['M−', () => run('M-')], ['MC', () => run('M=0')], ['M einfügen', ins('M')]]), out); }); }

/* Start */
$('#helptxt').textContent = HELP;
applyTheme(); renderHist(); renderVars(); showWelcome(); renderAlg(); renderSliders(); syncBar(); unitsInit(); go('calc');
async function boot(){
  const t0 = Date.now();
  for (;;){
    try { const r = await (await fetch('/api/ready')).json();
      if (r.ready){ if (r.error) showResult({kind:'err', msg:r.error}); break; } } catch(e){}
    await sleep(350);
  }
  await sleep(Math.max(0, 1100 - (Date.now() - t0)));
  $('#splash').classList.add('hide');
  try { const s = await (await fetch('/api/state')).json(); vars = s.vars || []; renderVars(); } catch(e){}
}
boot();
</script>
</body>
</html>
"""

PAGE = (PAGE_TEMPLATE
        .replace("__KEYPADS__", json.dumps(KEYPADS, ensure_ascii=False))
        .replace("__HELP__", json.dumps(HELP_TEXT, ensure_ascii=False))
        .replace("__CONSTS__", json.dumps([list(c) for c in _KC], ensure_ascii=False))
        .replace("__CONSTGROUPS__", json.dumps([[g[0], list(g[1])] for g in _KG], ensure_ascii=False))
        .replace("__UNITS__", json.dumps(EDB.DB, ensure_ascii=False)))


if __name__ == "__main__":
    main()
