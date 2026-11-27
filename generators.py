"""Parametric question generators.

Every template draws fresh random numbers each time it is called and computes the
answer in code, so the model answer is always consistent with the question.
A template returns a dict:  type, marks, question, options (mcq only), answer, explanation.
"""
import io
import math
import sqlite3
import contextlib
from fractions import Fraction
from collections import Counter
from itertools import product

TEMPLATES = {}  # subject -> list of dicts(fn, chapter, type, marks, name)

SUP = str.maketrans("-+0123456789", "⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹")


def tpl(subject, chapter, qtype, marks):
    def deco(fn):
        TEMPLATES.setdefault(subject, []).append(
            dict(fn=fn, chapter=chapter, type=qtype, marks=marks, name=fn.__name__))
        return fn
    return deco


# ---------------------------------------------------------------- helpers
def g(x, sig=3):
    """Format a number with sig significant figures; scientific form for very large/small."""
    if isinstance(x, Fraction):
        return fr(x)
    if x == 0:
        return "0"
    if abs(x) >= 1e5 or abs(x) < 1e-2:
        m, e = f"{x:.{sig - 1}e}".split("e")
        if "." in m:
            m = m.rstrip("0").rstrip(".")
        return f"{m} × 10{str(int(e)).translate(SUP)}"
    s = f"{x:.{sig}g}"
    if "e" in s:
        s = f"{x:.0f}"
    return s


def fr(f):
    f = Fraction(f)
    return str(f.numerator) if f.denominator == 1 else f"{f.numerator}/{f.denominator}"


def mcq(rng, question, correct, wrong, explanation):
    opts = [correct]
    for w in wrong:
        if w not in opts:
            opts.append(w)
    if len(opts) < 4:
        try:
            base = int(str(correct).split()[0])
            for k in (1, -1, 2, -2, 3, -3, 5):
                c = str(base + k) + (" " + " ".join(str(correct).split()[1:]) if " " in str(correct) else "")
                if c not in opts:
                    opts.append(c)
        except ValueError:
            pass
    assert len(opts) >= 4, (question, opts)
    opts = opts[:4]
    rng.shuffle(opts)
    return dict(type="mcq", marks=1, question=question, options=opts,
                answer="ABCD"[opts.index(correct)], explanation=explanation)


def near(correct, factors, sig=3):
    """Numeric distractors as formatted strings (different from the correct string)."""
    c = g(correct, sig)
    out = []
    for f in factors:
        s = g(correct * f, sig)
        if s != c and s not in out:
            out.append(s)
    return out


def short(question, answer, explanation, marks):
    return dict(type="short", marks=marks, question=question, options=None,
                answer=answer, explanation=explanation)


def long_(question, answer, explanation, marks=5):
    return dict(type="long", marks=marks, question=question, options=None,
                answer=answer, explanation=explanation)


def poly(terms):
    """terms: list of (coef, 'x²') -> '2x³ − 6x² + 4x + 5' style string (last term may have '')."""
    out = ""
    for i, (c, v) in enumerate(terms):
        if c == 0:
            continue
        sign = "−" if c < 0 else "+"
        mag = abs(c)
        body = (str(mag) if (mag != 1 or v == "") else "") + v
        out += (("−" if c < 0 else "") + body) if not out else f" {sign} {body}"
    return out or "0"


def ratio_str(fracs):
    from math import lcm, gcd
    L = 1
    for f in fracs:
        L = lcm(L, Fraction(f).denominator)
    ints = [int(Fraction(f) * L) for f in fracs]
    d = 0
    for x in ints:
        d = gcd(d, x)
    return ":".join(str(x // d) for x in ints)


def lin(p):
    return "x" if p == 0 else (f"x − {p}" if p > 0 else f"x + {-p}")


def ox_sup(n):  # charge as superscript e.g. 3+ -> ³⁺
    if n == 0:
        return ""
    s = ("" if abs(n) == 1 else str(abs(n))) + ("+" if n > 0 else "-")
    return s.translate(SUP)


# ================================================================= PHYSICS
@tpl("Physics", "Electric Charges and Fields", "mcq", 1)
def phy_coulomb(rng):
    q1, q2 = rng.choice([1, 2, 3, 4, 5]), rng.choice([2, 3, 4, 6])
    r = rng.choice([10, 20, 30, 40, 50])
    F = 9e9 * q1 * 1e-6 * q2 * 1e-6 / (r / 100) ** 2
    return mcq(rng, f"Two point charges of {q1} μC and {q2} μC are placed {r} cm apart in vacuum. "
               f"The magnitude of the electrostatic force between them is (k = 9 × 10⁹ N m² C⁻²):",
               g(F) + " N", [g(F * 4) + " N", g(F / 4) + " N", g(F * 100) + " N"],
               f"F = kq₁q₂/r² = 9×10⁹ × {q1}×10⁻⁶ × {q2}×10⁻⁶ / ({r/100})² = {g(F)} N.")


@tpl("Physics", "Electrostatic Potential and Capacitance", "short", 3)
def phy_capacitors(rng):
    c1, c2 = rng.sample([2, 3, 4, 6, 12], 2)
    V = rng.choice([6, 12, 24, 100])
    ceq = c1 * c2 / (c1 + c2)
    Q = ceq * V
    U = 0.5 * ceq * V ** 2
    return short(f"Two capacitors of capacitance {c1} μF and {c2} μF are connected in series across a {V} V battery. "
                 f"Calculate (a) the equivalent capacitance, (b) the charge on each capacitor, and (c) the total energy stored.",
                 f"(a) 1/C = 1/{c1} + 1/{c2} ⇒ C = {g(ceq)} μF.\n(b) Q = CV = {g(ceq)} μF × {V} V = {g(Q)} μC (same on each capacitor).\n(c) U = ½CV² = ½ × {g(ceq)} μF × ({V} V)² = {g(U)} μJ.",
                 "Series formula – 1; charge – 1; energy – 1.", 3)


@tpl("Physics", "Current Electricity", "short", 3)
def phy_resistors(rng):
    r1, r2 = rng.sample([2, 3, 4, 6, 12], 2)
    r3 = rng.choice([1, 2, 3, 4])
    V = rng.choice([6, 9, 12, 24])
    rp = r1 * r2 / (r1 + r2)
    req = rp + r3
    I = V / req
    Vp = I * rp
    return short(f"A {r1} Ω and a {r2} Ω resistor are connected in parallel, and this combination is connected in series with a {r3} Ω resistor across a {V} V battery of negligible internal resistance. "
                 f"Find (a) the total resistance, (b) the current drawn from the battery and (c) the potential difference across the parallel combination.",
                 f"(a) R_p = ({r1}×{r2})/({r1}+{r2}) = {g(rp)} Ω; R = R_p + {r3} = {g(req)} Ω.\n(b) I = V/R = {V}/{g(req)} = {g(I)} A.\n(c) V_p = I × R_p = {g(I)} × {g(rp)} = {g(Vp)} V.",
                 "Equivalent resistance – 1; current – 1; potential difference – 1.", 3)


@tpl("Physics", "Current Electricity", "short", 2)
def phy_cell(rng):
    E = rng.choice([1.5, 2, 3, 6, 9, 12])
    r = rng.choice([0.5, 1, 2])
    R = rng.choice([2, 4, 5, 8, 10])
    I = E / (R + r)
    V = I * R
    return short(f"A cell of emf {E} V and internal resistance {r} Ω is connected to an external resistor of {R} Ω. Find the current in the circuit and the terminal potential difference of the cell.",
                 f"I = E/(R + r) = {E}/({R} + {r}) = {g(I)} A.\nTerminal p.d. V = E − Ir = {E} − {g(I)}×{r} = {g(V)} V (= IR).",
                 "Current – 1; terminal voltage – 1.", 2)


@tpl("Physics", "Moving Charges and Magnetism", "mcq", 1)
def phy_lorentz(rng):
    v = rng.choice([1, 2, 5]) * 1e6
    B = rng.choice([0.1, 0.2, 0.5])
    F = 1.6e-19 * v * B
    return mcq(rng, f"An electron (e = 1.6 × 10⁻¹⁹ C) moves with a speed of {g(v)} m/s perpendicular to a uniform magnetic field of {B} T. The magnitude of the magnetic force on it is:",
               g(F) + " N", [g(F * 10) + " N", g(F / 10) + " N", "zero"],
               f"F = evB sin 90° = 1.6×10⁻¹⁹ × {g(v)} × {B} = {g(F)} N.")


@tpl("Physics", "Ray Optics and Optical Instruments", "short", 3)
def phy_lens(rng):
    while True:
        f = rng.choice([10, 12, 15, 20])
        u = -rng.choice([15, 20, 25, 30, 40, 60])
        if u + f != 0:
            break
    v = u * f / (u + f)
    m = v / u
    nature = "real and inverted" if v > 0 else "virtual and erect"
    return short(f"An object is placed {abs(u)} cm in front of a convex lens of focal length {f} cm. Using the lens formula, find the position of the image, the magnification and the nature of the image.",
                 f"1/v − 1/u = 1/f with u = −{abs(u)} cm, f = +{f} cm ⇒ 1/v = 1/{f} − 1/{abs(u)}.\nv = {g(v)} cm (on the {'opposite' if v > 0 else 'same'} side of the lens).\nm = v/u = {g(m)}.\nThe image is {nature}.",
                 "Lens formula with sign convention – 1; value of v – 1; m and nature – 1.", 3)


@tpl("Physics", "Dual Nature of Radiation and Matter", "short", 3)
def phy_photo(rng):
    while True:
        lam = rng.choice([200, 220, 250, 300, 310])
        phi = rng.choice([2.0, 2.3, 2.5, 3.0, 4.2])
        E = 1240 / lam
        if E > phi + 0.3:
            break
    K = E - phi
    lam0 = 1240 / phi
    return short(f"Light of wavelength {lam} nm falls on a metal surface of work function {phi} eV. Taking hc = 1240 eV nm, calculate (a) the maximum kinetic energy of the photoelectrons, (b) the stopping potential and (c) the threshold wavelength of the metal.",
                 f"(a) E = hc/λ = 1240/{lam} = {g(E)} eV; K_max = E − φ = {g(E)} − {phi} = {g(K)} eV.\n(b) eV₀ = K_max ⇒ V₀ = {g(K)} V.\n(c) λ₀ = hc/φ = 1240/{phi} = {g(lam0)} nm.",
                 "Photon energy – 1; K_max and V₀ – 1; threshold wavelength – 1.", 3)


@tpl("Physics", "Dual Nature of Radiation and Matter", "mcq", 1)
def phy_debroglie(rng):
    V = rng.choice([25, 100, 150, 400, 900])
    lam = 12.27 / math.sqrt(V)
    return mcq(rng, f"The de Broglie wavelength of an electron accelerated from rest through a potential difference of {V} V is approximately (use λ = 12.27/√V Å):",
               g(lam) + " Å", [g(lam * math.sqrt(2)) + " Å", g(lam / 2) + " Å", g(lam * 10) + " Å"],
               f"λ = 12.27/√{V} Å = {g(lam)} Å.")


@tpl("Physics", "Nuclei", "mcq", 1)
def phy_decay(rng):
    N0 = rng.choice([640, 800, 1600, 3200])
    T = rng.choice([2, 5, 10, 20])
    n = rng.choice([2, 3, 4])
    N = N0 / 2 ** n
    return mcq(rng, f"A radioactive sample initially contains {N0} undecayed nuclei. The half-life is {T} days. The number of undecayed nuclei after {n*T} days is:",
               g(N), [g(N0 / 2 ** (n - 1)), g(N0 / 2 ** (n + 1)), g(N0 / (2 * n + 1))],
               f"{n*T} days = {n} half-lives, so N = N₀/2^{n} = {N0}/{2**n} = {g(N)}.")


@tpl("Physics", "Alternating Current", "short", 2)
def phy_transformer(rng):
    Np = rng.choice([100, 200, 500])
    Ns = rng.choice([1000, 2000, 50, 25])
    Vp = rng.choice([220, 110, 230, 12])
    Is = rng.choice([0.5, 1, 2, 4])
    Vs = Vp * Ns / Np
    Ip = Is * Ns / Np
    kind = "step-up" if Ns > Np else "step-down"
    return short(f"An ideal transformer has {Np} turns in the primary and {Ns} turns in the secondary. The primary is connected to a {Vp} V a.c. supply. Find the secondary voltage, state whether it is step-up or step-down, and find the primary current if the secondary current is {Is} A.",
                 f"V_s = V_p × N_s/N_p = {Vp} × {Ns}/{Np} = {g(Vs)} V. It is a {kind} transformer.\nFor an ideal transformer V_pI_p = V_sI_s ⇒ I_p = I_s N_s/N_p = {Is} × {Ns}/{Np} = {g(Ip)} A.",
                 "Secondary voltage – ½; type – ½; primary current – 1.", 2)


@tpl("Physics", "Alternating Current", "short", 3)
def phy_resonance(rng):
    L = rng.choice([0.1, 0.2, 0.5, 1.0])
    C = rng.choice([0.25, 1, 4, 10]) * 1e-6
    R = rng.choice([10, 20, 50])
    V = rng.choice([100, 220])
    f0 = 1 / (2 * math.pi * math.sqrt(L * C))
    I = V / R
    Q = math.sqrt(L / C) / R
    return short(f"A series LCR circuit has L = {L} H, C = {C*1e6:g} μF and R = {R} Ω and is connected to a {V} V variable-frequency a.c. source. Calculate (a) the resonant frequency, (b) the current at resonance and (c) the quality factor of the circuit.",
                 f"(a) f₀ = 1/(2π√(LC)) = {g(f0)} Hz.\n(b) At resonance Z = R, so I = V/R = {V}/{R} = {g(I)} A.\n(c) Q = (1/R)√(L/C) = {g(Q)}.",
                 "Resonant frequency – 1; current – 1; Q-factor – 1.", 3)


@tpl("Physics", "Wave Optics", "mcq", 1)
def phy_ydse(rng):
    lam = rng.choice([500, 600, 550, 700])
    D = rng.choice([1, 1.5, 2])
    d = rng.choice([0.5, 1, 2])
    beta = lam * 1e-9 * D / (d * 1e-3) * 1e3  # mm
    return mcq(rng, f"In Young's double-slit experiment, the slit separation is {d} mm, the screen is {D} m from the slits and light of wavelength {lam} nm is used. The fringe width is:",
               g(beta) + " mm", [g(beta * 2) + " mm", g(beta / 2) + " mm", g(beta * 10) + " mm"],
               f"β = λD/d = {lam}×10⁻⁹ × {D} / ({d}×10⁻³) m = {g(beta)} mm.")


@tpl("Physics", "Electromagnetic Induction", "mcq", 1)
def phy_motional(rng):
    B = rng.choice([0.2, 0.4, 0.5])
    l = rng.choice([0.5, 1, 2])
    v = rng.choice([2, 5, 10])
    e = B * l * v
    return mcq(rng, f"A straight conductor of length {l} m moves with a speed of {v} m/s perpendicular to a uniform magnetic field of {B} T. The emf induced across its ends is:",
               g(e) + " V", [g(e * 2) + " V", g(e / 2) + " V", g(e * 10) + " V"],
               f"ε = Blv = {B} × {l} × {v} = {g(e)} V.")


# ================================================================ CHEMISTRY
SOLUTES = [("NaOH", 40), ("KOH", 56), ("H₂SO₄", 98), ("NaCl", 58.5), ("Na₂CO₃", 106)]


@tpl("Chemistry", "Solutions", "short", 2)
def che_molarity(rng):
    name, M = rng.choice(SOLUTES)
    mol = rng.choice([0.1, 0.2, 0.25, 0.5])
    mass = M * mol
    V = rng.choice([250, 500, 1000])
    molar = mol / (V / 1000)
    return short(f"{g(mass)} g of {name} (molar mass {M} g mol⁻¹) is dissolved in water to make {V} mL of solution. Calculate the number of moles of solute and the molarity of the solution.",
                 f"n = mass/M = {g(mass)}/{M} = {g(mol)} mol.\nMolarity = n/V(L) = {g(mol)}/{V/1000:g} = {g(molar)} mol L⁻¹.",
                 "Moles – 1; molarity – 1.", 2)


@tpl("Chemistry", "Solutions", "short", 3)
def che_dtf(rng):
    name, M = rng.choice([("glucose", 180), ("urea", 60), ("sucrose", 342)])
    w2 = M * rng.choice([0.05, 0.1, 0.15, 0.25])
    w1 = rng.choice([100, 200, 500])
    Kf = 1.86
    m = (w2 / M) / (w1 / 1000)
    dT = Kf * m
    return short(f"{g(w2)} g of {name} (molar mass {M} g mol⁻¹) is dissolved in {w1} g of water. Calculate the molality of the solution, the depression in freezing point and the freezing point of the solution. (Kf for water = 1.86 K kg mol⁻¹)",
                 f"Molality m = (w₂/M₂)/(w₁ in kg) = ({g(w2)}/{M})/{w1/1000:g} = {g(m)} mol kg⁻¹.\nΔT_f = K_f × m = 1.86 × {g(m)} = {g(dT)} K.\nFreezing point = 0 − {g(dT)} = −{g(dT)} °C.",
                 "Molality – 1; ΔT_f – 1; freezing point – 1.", 3)


@tpl("Chemistry", "Solutions", "short", 2)
def che_osmotic(rng):
    name, M = rng.choice([("glucose", 180), ("urea", 60), ("sucrose", 342)])
    mol = rng.choice([0.01, 0.02, 0.05])
    V = rng.choice([0.5, 1, 2])
    T = rng.choice([300, 310])
    C = mol / V
    pi = C * 0.0821 * T
    return short(f"{g(M*mol)} g of {name} (molar mass {M} g mol⁻¹) is dissolved in water to make {V:g} L of solution at {T} K. Calculate the osmotic pressure of the solution. (R = 0.0821 L atm K⁻¹ mol⁻¹)",
                 f"C = n/V = {g(mol)}/{V:g} = {g(C)} mol L⁻¹.\nπ = CRT = {g(C)} × 0.0821 × {T} = {g(pi)} atm.",
                 "Concentration – 1; π = CRT with answer – 1.", 2)


@tpl("Chemistry", "Chemical Kinetics", "short", 3)
def che_firstorder(rng):
    th = rng.choice([10, 20, 30, 40, 50])
    k = 0.693 / th
    return short(f"The half-life of a first-order reaction is {th} minutes. Calculate (a) the rate constant, (b) the time required for 75% of the reactant to react and (c) the percentage of reactant remaining after {3*th} minutes.",
                 f"(a) k = 0.693/t½ = 0.693/{th} = {g(k)} min⁻¹.\n(b) 75% completion needs two half-lives = {2*th} min.\n(c) {3*th} min = 3 half-lives, so remaining = 100/2³ = 12.5%.",
                 "Rate constant – 1; time – 1; percentage remaining – 1.", 3)


@tpl("Chemistry", "Chemical Kinetics", "mcq", 1)
def che_halflives(rng):
    th = rng.choice([10, 20, 30])
    n = rng.choice([2, 3, 4])
    rem = 100 / 2 ** n
    return mcq(rng, f"A first-order reaction has a half-life of {th} minutes. The percentage of the reactant remaining after {n*th} minutes is:",
               g(rem) + " %", [g(100 / 2 ** (n - 1)) + " %", g(100 / 2 ** (n + 1)) + " %", g(100 - 100 / 2 ** n) + " %"],
               f"{n*th} min = {n} half-lives ⇒ remaining = 100/2^{n} = {g(rem)} %.")


@tpl("Chemistry", "Electrochemistry", "short", 3)
def che_nernst(rng):
    a, b = rng.sample([-2, -1, 0, 1], 2)  # log of concentrations
    zn, cu = 10.0 ** a, 10.0 ** b
    E = 1.10 - (0.0591 / 2) * math.log10(zn / cu)
    return short(f"Calculate the emf of the cell Zn | Zn²⁺ ({g(zn)} M) || Cu²⁺ ({g(cu)} M) | Cu at 298 K. Given E°cell = 1.10 V. Write the Nernst equation used.",
                 f"Cell reaction: Zn + Cu²⁺ → Zn²⁺ + Cu, n = 2.\nE = E° − (0.0591/n) log([Zn²⁺]/[Cu²⁺]) = 1.10 − (0.0591/2) log({g(zn)}/{g(cu)})\n= 1.10 − 0.02955 × ({a - b}) = {E:.3f} V.",
                 "Nernst equation – 1; substitution – 1; result – 1.", 3)


@tpl("Chemistry", "Electrochemistry", "short", 3)
def che_faraday(rng):
    metal, M, n = rng.choice([("copper", 63.5, 2), ("silver", 108, 1), ("aluminium", 27, 3), ("zinc", 65.4, 2)])
    I = rng.choice([2, 5, 10])
    t = rng.choice([10, 20, 30, 60])
    Q = I * t * 60
    m = M * Q / (n * 96500)
    return short(f"A current of {I} A is passed for {t} minutes through a solution of a {metal} salt (molar mass {M} g mol⁻¹, charge of ion = +{n}). Calculate the charge passed and the mass of {metal} deposited. (1 F = 96500 C mol⁻¹)",
                 f"Q = I t = {I} × {t*60} = {Q} C.\nm = M Q/(nF) = {M} × {Q}/({n} × 96500) = {g(m)} g.",
                 "Charge – 1; formula – 1; mass – 1.", 3)


@tpl("Chemistry", "Electrochemistry", "short", 2)
def che_conductivity(rng):
    kappa = rng.choice([2.5e-4, 5e-4, 1.2e-3, 1.5e-2])
    C = rng.choice([0.01, 0.05, 0.1])
    lam = kappa * 1000 / C
    return short(f"The conductivity of a {C} mol L⁻¹ solution of an electrolyte is {g(kappa)} S cm⁻¹. Calculate its molar conductivity.",
                 f"Λm = κ × 1000/C = {g(kappa)} × 1000/{C} = {g(lam)} S cm² mol⁻¹.",
                 "Formula – 1; calculation – 1.", 2)


UNPAIRED = [("Ti³⁺", 1), ("V³⁺", 2), ("Cr³⁺", 3), ("Fe²⁺", 4), ("Mn²⁺", 5), ("Fe³⁺", 5), ("Co²⁺", 3), ("Ni²⁺", 2), ("Cu²⁺", 1)]


@tpl("Chemistry", "The d- and f-Block Elements", "mcq", 1)
def che_spin(rng):
    ion, n = rng.choice(UNPAIRED)
    mu = math.sqrt(n * (n + 2))
    vals = sorted({round(math.sqrt(k * (k + 2)), 2) for k in range(1, 6)})
    correct = f"{mu:.2f} BM"
    wrong = [f"{v:.2f} BM" for v in vals if f"{v:.2f} BM" != correct]
    rng.shuffle(wrong)
    return mcq(rng, f"The spin-only magnetic moment of {ion} is: (Atomic numbers: Ti 22, V 23, Cr 24, Mn 25, Fe 26, Co 27, Ni 28, Cu 29)",
               correct, wrong, f"{ion} has {n} unpaired electron(s); μ = √(n(n+2)) = √({n}×{n+2}) = {mu:.2f} BM.")


LIG = {"NH₃": (0, 1), "H₂O": (0, 1), "Cl": (-1, 1), "CN": (-1, 1), "en": (0, 2), "C₂O₄": (-2, 2)}


def _complex(rng):
    metal = rng.choice(["Co", "Fe", "Cr", "Ni"])
    ox = rng.choice([2, 3])
    while True:
        l1, l2 = rng.sample(list(LIG), 2)
        n1, n2 = rng.randint(1, 5), rng.randint(1, 4)
        CN = n1 * LIG[l1][1] + n2 * LIG[l2][1]
        if CN in (4, 6):
            break
    charge = ox + n1 * LIG[l1][0] + n2 * LIG[l2][0]

    def lig(l, n):
        s = l if l == "Cl" else f"({l})"
        return s + (str(n).translate(str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")) if n > 1 else "")
    formula = f"[{metal}{lig(l1, n1)}{lig(l2, n2)}]{ox_sup(charge)}"
    return metal, ox, CN, formula


@tpl("Chemistry", "Coordination Compounds", "mcq", 1)
def che_complex_ox(rng):
    metal, ox, CN, formula = _complex(rng)
    return mcq(rng, f"The oxidation state of the central metal ion in the complex ion {formula} is "
               f"(NH₃, H₂O and en are neutral; Cl⁻ and CN⁻ carry −1; C₂O₄²⁻ carries −2):",
               f"+{ox}", [x for x in ["+1", "+2", "+3", "+4", "0"] if x != f"+{ox}"][:3],
               f"Charge on complex = oxidation state + sum of ligand charges ⇒ oxidation state = +{ox}.")


@tpl("Chemistry", "Coordination Compounds", "mcq", 1)
def che_complex_cn(rng):
    metal, ox, CN, formula = _complex(rng)
    opts = [str(x) for x in (2, 3, 4, 5, 6, 8) if x != CN]
    rng.shuffle(opts)
    return mcq(rng, f"The coordination number of the central metal in {formula} is (en = ethane-1,2-diamine and C₂O₄²⁻ = oxalate are bidentate ligands):",
               str(CN), opts[:3], "Coordination number = number of donor atoms attached to the metal (monodentate ligands count 1, bidentate ligands count 2).")


# ================================================================== BIOLOGY
def _gametes(geno):
    """geno like 'AaBb' -> list of gametes."""
    pairs = [geno[i:i + 2] for i in range(0, len(geno), 2)]
    return ["".join(c) for c in product(*[list(p) for p in pairs])]


def _cross(p1, p2):
    kids = Counter()
    for a in _gametes(p1):
        for b in _gametes(p2):
            kid = "".join("".join(sorted(x + y, key=lambda c: (c.islower(), c))) for x, y in zip(
                [a[i:i + 1] for i in range(len(a))], [b[i:i + 1] for i in range(len(b))]))
            kids[kid] += 1
    return kids


def _ratio(counter):
    vals = list(counter.values())
    d = math.gcd(*vals)
    return ":".join(str(v // d) for v in sorted(vals, reverse=True))


@tpl("Biology", "Principles of Inheritance and Variation", "short", 2)
def bio_monohybrid(rng):
    p1, p2 = rng.choice([("Tt", "Tt"), ("Tt", "tt"), ("TT", "tt"), ("TT", "Tt")])
    kids = _cross(p1, p2)
    pheno = Counter()
    for k, v in kids.items():
        pheno["Tall" if "T" in k else "Dwarf"] += v
    return short(f"In pea plants, tallness (T) is completely dominant over dwarfness (t). A {p1} plant is crossed with a {p2} plant. Work out the genotypic and phenotypic ratios of the offspring using a Punnett square.",
                 "Gametes of parent 1: " + ", ".join(_gametes(p1)) + "; parent 2: " + ", ".join(_gametes(p2)) + ".\nGenotypes: " +
                 ", ".join(f"{k} = {v}/4" for k, v in sorted(kids.items())) + f" (genotypic ratio {_ratio(kids)}).\nPhenotypes: " +
                 ", ".join(f"{k} = {v}/4" for k, v in sorted(pheno.items())) + f" (phenotypic ratio {_ratio(pheno)}).",
                 "Gametes – ½; Punnett square – 1; ratios – ½.", 2)


@tpl("Biology", "Principles of Inheritance and Variation", "mcq", 1)
def bio_dihybrid(rng):
    p1, p2 = rng.choice([("AaBb", "AaBb"), ("AaBb", "aabb"), ("AaBb", "aaBb"), ("AaBb", "AABb")])
    kids = _cross(p1, p2)
    pheno = Counter()
    for k, v in kids.items():
        pheno[("A" in k, "B" in k)] += v
    ratio = _ratio(pheno)
    choices = ["9:3:3:1", "1:1:1:1", "3:3:1:1", "3:1", "1:1", "1:2:1"]
    wrong = [c for c in choices if c != ratio]
    return mcq(rng, f"Two genes A and B assort independently; A and B are completely dominant over a and b. The phenotypic ratio expected in the offspring of the cross {p1} × {p2} is:",
               ratio, wrong[:3], f"Enumerating gametes of both parents gives phenotype classes in the ratio {ratio}.")


@tpl("Biology", "Principles of Inheritance and Variation", "short", 2)
def bio_bloodgroup(rng):
    a, b = rng.choice([("IAi", "IBi"), ("IAIB", "ii"), ("IAi", "IAi"), ("IBi", "ii"), ("IAIB", "IAIB"), ("IAIA", "IBi")])

    def gam(s):
        return [s[:2].replace("I", "I"), s[2:]] if len(s) == 4 else [s[:2], s[2:]]

    def alleles(s):
        out, i = [], 0
        while i < len(s):
            if s[i] == "I":
                out.append(s[i:i + 2]); i += 2
            else:
                out.append(s[i]); i += 1
        return out
    ph = {}
    for x in alleles(a):
        for y in alleles(b):
            s = {x, y}
            if s == {"IA", "IB"}:
                grp = "AB"
            elif "IA" in s:
                grp = "A"
            elif "IB" in s:
                grp = "B"
            else:
                grp = "O"
            geno = "".join(sorted([x, y], key=lambda t: (t == "i", t)))
            ph.setdefault(grp, set()).add(geno)
    ordered = sorted(ph.items())
    return short(f"A man with genotype {a} marries a woman with genotype {b}. List all the possible blood groups (and the corresponding genotypes) of their children.",
                 "Possible children: " + "; ".join(f"group {k}: " + ", ".join(sorted(v)) for k, v in ordered) + ".",
                 "Gametes – 1; blood groups with genotypes – 1.", 2)


@tpl("Biology", "Molecular Basis of Inheritance", "mcq", 1)
def bio_chargaff(rng):
    A = rng.choice([20, 22, 24, 26, 28, 30, 32, 35])
    G = (100 - 2 * A) / 2
    return mcq(rng, f"In a double-stranded DNA molecule, adenine makes up {A}% of the bases. The percentage of guanine is:",
               f"{G:g}%", [f"{A}%", f"{100-2*A:g}%", f"{(100-A)/2:g}%"] if f"{(100-A)/2:g}%" != f"{G:g}%" else [f"{A}%", f"{100-2*A:g}%", f"{50+A:g}%"],
               f"A = T = {A}% ⇒ G + C = {100-2*A}% ⇒ G = C = {G:g}% (Chargaff's rule).")


@tpl("Biology", "Evolution", "short", 3)
def bio_hw(rng):
    q = rng.choice([0.04, 0.09, 0.16, 0.25, 0.36, 0.49])
    qf = math.sqrt(q)
    p = 1 - qf
    return short(f"In a population in Hardy–Weinberg equilibrium, the frequency of individuals showing the recessive phenotype is {q}. Calculate the frequency of the recessive allele, the dominant allele and the heterozygous individuals.",
                 f"q² = {q} ⇒ q = {qf:.2f}.\np = 1 − q = {p:.2f}.\nHeterozygotes = 2pq = 2 × {p:.2f} × {qf:.2f} = {2*p*qf:.4f}.",
                 "q – 1; p – 1; 2pq – 1.", 3)


@tpl("Biology", "Organisms and Populations", "mcq", 1)
def bio_popgrowth(rng):
    N = rng.choice([500, 800, 1000, 2000])
    B, D, I, E = rng.choice([100, 150, 200]), rng.choice([40, 60, 80]), rng.choice([10, 20, 30]), rng.choice([5, 15, 25])
    Nt = N + (B + I) - (D + E)
    return mcq(rng, f"A population has {N} individuals at time t. During the next interval there are {B} births, {D} deaths, {I} immigrants and {E} emigrants. The population size at time t+1 is:",
               str(Nt), [str(N + B - D), str(N + B + I - D + E), str(N + D + E - B - I)],
               f"Nₜ₊₁ = Nₜ + [B + I] − [D + E] = {N} + {B+I} − {D+E} = {Nt}.")


# ============================================================== MATHEMATICS
def mat(m):
    return "[[" + "],[".join(",".join(fr(x) for x in row) for row in m) + "]]"


@tpl("Mathematics", "Determinants", "mcq", 1)
def mat_det2(rng):
    a, b, c, d = [rng.randint(-5, 6) for _ in range(4)]
    det = a * d - b * c
    return mcq(rng, f"The value of the determinant |{a} {b}; {c} {d}| (rows separated by semicolon) is:",
               str(det), [str(a * d + b * c), str(-det) if det else "1", str(a * b - c * d)],
               f"Determinant = ad − bc = ({a})({d}) − ({b})({c}) = {det}.")


@tpl("Mathematics", "Determinants", "short", 2)
def mat_det3(rng):
    m = [[rng.randint(-3, 4) for _ in range(3)] for _ in range(3)]
    det = (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
           + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
    return short(f"Evaluate the determinant of the matrix {mat(m)} (rows in brackets).",
                 f"Expanding along the first row: {m[0][0]}({m[1][1]*m[2][2]-m[1][2]*m[2][1]}) − ({m[0][1]})({m[1][0]*m[2][2]-m[1][2]*m[2][0]}) + ({m[0][2]})({m[1][0]*m[2][1]-m[1][1]*m[2][0]}) = {det}.",
                 "Correct expansion – 1; value – 1.", 2)


@tpl("Mathematics", "Application of Derivatives", "mcq", 1)
def mat_tangent(rng):
    a, b, c = rng.randint(1, 4), rng.randint(-5, 5), rng.randint(-6, 6)
    x0 = rng.randint(-2, 3)
    s = 3 * a * x0 ** 2 + 2 * b * x0 + c
    return mcq(rng, f"The slope of the tangent to the curve y = {a}x³ + ({b})x² + ({c})x + 1 at x = {x0} is:",
               str(s), [str(s + a), str(3 * a * x0 ** 2 + b * x0 + c), str(-s), str(s + 2 * a), str(s - 1)],
               "dy/dx = " + poly([(3 * a, "x²"), (2 * b, "x"), (c, "")]) + f"; at x = {x0} it equals {s}.")


@tpl("Mathematics", "Integrals", "mcq", 1)
def mat_defint(rng):
    a, b, c = rng.choice([3, 6, 9, 3]), rng.choice([2, 4, 6]), rng.randint(1, 5)
    k = rng.choice([1, 2, 3])
    val = Fraction(a * k ** 3, 3) + Fraction(b * k ** 2, 2) + c * k
    return mcq(rng, f"The value of ∫₀^{k} ({a}x² + {b}x + {c}) dx is:",
               fr(val), [fr(val + k), fr(val - k), fr(val * 2)],
               f"∫ = [{a//3}x³ + {b//2}x² + {c}x] from 0 to {k} = {fr(val)}.")


@tpl("Mathematics", "Probability", "short", 2)
def mat_prob(rng):
    r, b = rng.randint(3, 7), rng.randint(2, 6)
    n = r + b
    pr = Fraction(r, n) * Fraction(r - 1, n - 1)
    pd = 2 * Fraction(r, n) * Fraction(b, n - 1)
    return short(f"A bag contains {r} red and {b} blue balls. Two balls are drawn one after another without replacement. Find the probability that (a) both are red, (b) they are of different colours.",
                 f"(a) P(RR) = {r}/{n} × {r-1}/{n-1} = {fr(pr)}.\n(b) P(different colours) = P(RB) + P(BR) = 2 × {r}/{n} × {b}/{n-1} = {fr(pd)}.",
                 "Part (a) – 1; part (b) – 1.", 2)


@tpl("Mathematics", "Probability", "short", 3)
def mat_bayes(rng):
    p = rng.choice([30, 40, 60, 70])
    d1, d2 = rng.sample([1, 2, 3, 4, 5], 2)
    num = p * d1
    den = p * d1 + (100 - p) * d2
    ans = Fraction(num, den)
    return short(f"Machine A produces {p}% of the items in a factory and machine B produces the rest. {d1}% of the items from A and {d2}% of the items from B are defective. An item is chosen at random and found to be defective. Find the probability that it was produced by machine A.",
                 f"P(A) = {p/100:g}, P(B) = {(100-p)/100:g}, P(D|A) = {d1/100:g}, P(D|B) = {d2/100:g}.\nBayes' theorem: P(A|D) = P(A)P(D|A)/[P(A)P(D|A) + P(B)P(D|B)]\n= ({p}×{d1})/({p}×{d1} + {100-p}×{d2}) = {num}/{den} = {fr(ans)}.",
                 "Writing the probabilities – 1; Bayes' formula – 1; simplification – 1.", 3)


@tpl("Mathematics", "Application of Derivatives", "long", 5)
def mat_maxmin(rng):
    p, q = sorted(rng.sample(range(-3, 5), 2))
    c = rng.choice([0, 5, 10])

    def f(x):
        return 2 * x ** 3 - 3 * (p + q) * x ** 2 + 6 * p * q * x + c
    fp, fq = f(p), f(q)
    return long_("Find the points of local maxima and local minima, and the corresponding local maximum and minimum values, of the function f(x) = "
                 + poly([(2, "x³"), (-3 * (p + q), "x²"), (6 * p * q, "x"), (c, "")]) + ".",
                 "f′(x) = " + poly([(6, "x²"), (-6 * (p + q), "x"), (6 * p * q, "")]) + f" = 6({lin(p)})({lin(q)}). Setting f′(x) = 0 gives x = {p} and x = {q}.\nf″(x) = " + poly([(12, "x"), (-6 * (p + q), "")]) + f".\nAt x = {p}: f″ = {12*p-6*(p+q)} < 0 ⇒ local maximum, value f({p}) = {fp}.\nAt x = {q}: f″ = {12*q-6*(p+q)} > 0 ⇒ local minimum, value f({q}) = {fq}.",
                 "f′(x) and critical points – 2; second derivative test – 2; values – 1.", 5)


@tpl("Mathematics", "Matrices", "short", 3)
def mat_inverse(rng):
    while True:
        a, b, c, d = [rng.randint(-3, 5) for _ in range(4)]
        det = a * d - b * c
        if det != 0:
            break
    inv = [[Fraction(d, det), Fraction(-b, det)], [Fraction(-c, det), Fraction(a, det)]]
    return short(f"Find the inverse of the matrix A = {mat([[a, b], [c, d]])}.",
                 f"|A| = ({a})({d}) − ({b})({c}) = {det} ≠ 0, so A⁻¹ exists.\nadj A = {mat([[d, -b], [-c, a]])}.\nA⁻¹ = (1/|A|) adj A = {mat(inv)}.",
                 "Determinant – 1; adjoint – 1; inverse – 1.", 3)


@tpl("Mathematics", "Vector Algebra", "mcq", 1)
def mat_cross(rng):
    a = [rng.randint(-3, 4) for _ in range(3)]
    b = [rng.randint(-3, 4) for _ in range(3)]
    cr = [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]

    def v(x):
        return f"({x[0]})i + ({x[1]})j + ({x[2]})k"
    wrong = [[-x for x in cr], [cr[1], cr[2], cr[0]], [cr[0], -cr[1], cr[2]], [cr[2], cr[0], cr[1]], [cr[0], cr[1], -cr[2]]]
    if len({v(w) for w in wrong} - {v(cr)}) < 3:
        return mat_cross(rng)
    return mcq(rng, f"If a = {v(a)} and b = {v(b)}, then a × b equals:",
               v(cr), [v(w) for w in wrong], f"a × b = i(a₂b₃ − a₃b₂) − j(a₁b₃ − a₃b₁) + k(a₁b₂ − a₂b₁) = {v(cr)}.")


@tpl("Mathematics", "Three Dimensional Geometry", "short", 3)
def mat_plane(rng):
    a, b, c = rng.choice([(1, 2, 2), (2, 3, 6), (2, 6, 3), (3, 4, 12), (4, 4, 7), (1, 4, 8)])
    N = int(math.isqrt(a * a + b * b + c * c))
    assert N * N == a * a + b * b + c * c
    x0, y0, z0 = [rng.randint(-3, 4) for _ in range(3)]
    k = rng.randint(-6, 9)
    num = abs(a * x0 + b * y0 + c * z0 - k)
    return short(f"Find the perpendicular distance of the point ({x0}, {y0}, {z0}) from the plane {a}x + {b}y + {c}z = {k}.",
                 f"Distance = |a x₁ + b y₁ + c z₁ − k| / √(a² + b² + c²) = |{a}({x0}) + {b}({y0}) + {c}({z0}) {'− ' + str(k) if k >= 0 else '+ ' + str(-k)}| / √({a*a}+{b*b}+{c*c}) = {num}/{N} = {fr(Fraction(num, N))} units.",
                 "Formula – 1; substitution – 1; result – 1.", 3)


@tpl("Mathematics", "Application of Integrals", "short", 3)
def mat_area(rng):
    k = rng.choice([1, 2, 3, 4, 6])
    a = rng.choice([1, 2, 3])
    area = Fraction(k * a ** 3, 3)
    return short(f"Using integration, find the area of the region bounded by the curve y = {k}x², the x-axis and the lines x = 0 and x = {a}.",
                 f"Area = ∫₀^{a} {k}x² dx = {k}[x³/3] from 0 to {a} = {k} × {a**3}/3 = {fr(area)} square units.",
                 "Setting up the integral – 1; integration – 1; result – 1.", 3)


@tpl("Mathematics", "Linear Programming", "long", 5)
def mat_lpp(rng):
    a, b = rng.randint(2, 9), rng.randint(2, 9)
    p = rng.randint(2, 5)
    s = p + rng.randint(2, 5)
    pts = [(0, 0), (p, 0), (p, s - p), (0, s)]
    zs = [(x, y, a * x + b * y) for x, y in pts]
    best = max(zs, key=lambda t: t[2])
    tab = "\n".join(f"  ({x}, {y}): Z = {a}({x}) + {b}({y}) = {z}" for x, y, z in zs)
    return long_(f"Solve the following linear programming problem graphically: Maximise Z = {a}x + {b}y subject to x + y ≤ {s}, x ≤ {p}, x ≥ 0, y ≥ 0.",
                 f"The feasible region is the quadrilateral with corner points (0, 0), ({p}, 0), ({p}, {s-p}) and (0, {s}).\nValues of Z at the corner points:\n{tab}\nMaximum value of Z = {best[2]} at ({best[0]}, {best[1]}).",
                 "Feasible region/corner points – 2; evaluating Z – 2; conclusion – 1.", 5)


@tpl("Mathematics", "Relations and Functions", "mcq", 1)
def mat_relcount(rng):
    n = rng.choice([2, 3, 4])
    kind = rng.choice(["refl", "sym", "func"])
    if kind == "refl":
        q, val = f"The number of reflexive relations on a set with {n} elements is:", 2 ** (n * n - n)
        wrong = [2 ** (n * n), 2 ** (n * (n + 1) // 2), n ** 2]
        ex = f"A reflexive relation must contain the {n} pairs (a, a); each of the remaining {n*n-n} pairs may be present or not: 2^{n*n-n}."
    elif kind == "sym":
        q, val = f"The number of symmetric relations on a set with {n} elements is:", 2 ** (n * (n + 1) // 2)
        wrong = [2 ** (n * n), 2 ** (n * n - n), 2 * n]
        ex = f"A symmetric relation is determined by the {n*(n+1)//2} unordered pairs {{a, b}} (including a = b): 2^{n*(n+1)//2}."
    else:
        m = n + 1
        q, val = f"The number of functions from a set with {n} elements to a set with {m} elements is:", m ** n
        wrong = [n ** m, n * m, 2 ** (n * m)]
        ex = f"Each of the {n} elements has {m} possible images: {m}^{n}."
    return mcq(rng, q, str(val), [str(w) for w in wrong], ex)


INV = [("sin⁻¹(1/2)", "π/6"), ("sin⁻¹(√3/2)", "π/3"), ("cos⁻¹(1/2)", "π/3"), ("cos⁻¹(−1/2)", "2π/3"),
       ("tan⁻¹(1)", "π/4"), ("tan⁻¹(√3)", "π/3"), ("tan⁻¹(−1)", "−π/4"), ("sin⁻¹(−1/2)", "−π/6"), ("cos⁻¹(−√3/2)", "5π/6")]


@tpl("Mathematics", "Inverse Trigonometric Functions", "mcq", 1)
def mat_invtrig(rng):
    expr, val = rng.choice(INV)
    others = list({v for _, v in INV if v != val})
    rng.shuffle(others)
    return mcq(rng, f"The principal value of {expr} is:", val, others[:3], f"By the definition of the principal value branch, {expr} = {val}.")


DES = [("d²y/dx² + (dy/dx)³ + y = 0", 2, 1), ("(d²y/dx²)³ + (dy/dx)² = x", 2, 3), ("dy/dx + y = sin x", 1, 1),
       ("(dy/dx)⁴ + d³y/dx³ = 0", 3, 1), ("d³y/dx³ + x(d²y/dx²)² = 0", 3, 1), ("(d³y/dx³)² + (dy/dx)⁵ = 0", 3, 2)]


@tpl("Mathematics", "Differential Equations", "mcq", 1)
def mat_de(rng):
    eq, o, d = rng.choice(DES)
    s = o + d
    return mcq(rng, f"The sum of the order and the degree of the differential equation {eq} is:",
               str(s), [str(s + 1), str(s - 1), str(s + 2)], f"Order = {o}, degree = {d}, sum = {s}.")


# ========================================================== COMPUTER SCIENCE
def run_code(code):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        exec(code, {"__builtins__": __builtins__}, {})
    return buf.getvalue().rstrip("\n")


@tpl("Computer Science", "Python Revision Tour", "mcq", 1)
def cs_slice(rng):
    L = [rng.randint(1, 20) for _ in range(rng.randint(6, 8))]
    i, j = rng.randint(0, 2), rng.randint(4, len(L))
    st = rng.choice([1, 2, 3])
    code = f"L = {L}\nprint(L[{i}:{j}:{st}])"
    out = run_code(code)
    wrong = [str(L[i:j + 1:st]), str(L[i + 1:j:st]), str(L[::-1][i:j:st]), str(L[i:j - 1:st]), str(L[i:j:st][::-1])]
    if len(set(wrong) - {out}) < 3:
        return cs_slice(rng)
    return mcq(rng, f"What will be the output of the following code?\n{code}", out, wrong,
               "A slice L[start:stop:step] includes start and excludes stop.")


@tpl("Computer Science", "Python Revision Tour", "mcq", 1)
def cs_string(rng):
    w = rng.choice(["COMPUTER", "PROGRAMMING", "DATABASE", "NETWORK", "SCIENCE", "PYTHON"])
    k = rng.randint(1, 3)
    code = f"s = '{w}'\nprint(s[{k}:{k+4}].lower() + s[-{k}:])"
    out = run_code(code)
    wrong = [w[k:k + 4] + w[-k:], w[k:k + 4].lower() + w[:k], w[k - 1:k + 3].lower() + w[-k:]]
    return mcq(rng, f"What will be the output of the following code?\n{code}", out, wrong,
               "s[a:b] returns characters at index a to b−1, lower() converts to lowercase and s[−k:] gives the last k characters.")


@tpl("Computer Science", "Functions", "mcq", 1)
def cs_func(rng):
    a, b, c = rng.randint(2, 6), rng.randint(2, 5), rng.randint(1, 4)
    code = f"def calc(x, y={b}, z={c}):\n    return x * y + z\n\nprint(calc({a}), calc({a}, z=0), calc({a}, {c}))"
    out = run_code(code)
    r = [a * b + c, a * b, a * c + c]
    wrong = [f"{r[0]} {r[1]} {a*c}", f"{a*b} {a*b+c} {r[2]}", f"{r[0]} {r[0]} {r[2]}"]
    return mcq(rng, f"What will be the output of the following code?\n{code}", out, wrong,
               "Default parameters are used when an argument is not supplied; calc(a, z=0) keeps y = default.")


@tpl("Computer Science", "Data Structures (Stack)", "short", 2)
def cs_stack(rng):
    items = rng.sample(range(1, 30), 5)
    code_lines = ["S = []"]
    for it in items[:4]:
        code_lines.append(f"S.append({it})")
    code_lines.append("x = S.pop()")
    code_lines.append(f"S.append({items[4]})")
    code_lines.append("y = S.pop()")
    code_lines.append("print(S, x, y, len(S))")
    code = "\n".join(code_lines)
    return short(f"Write the output of the following code, which implements stack operations using a list:\n{code}",
                 f"Output: {run_code(code)}\nExplanation: the stack grows by append() and pop() removes the most recently pushed element (LIFO).",
                 "Correct list – 1; correct values of x, y and length – 1.", 2)


@tpl("Computer Science", "Python Revision Tour", "short", 2)
def cs_dict(rng):
    keys = rng.sample(["pen", "book", "bag", "ink", "map", "box", "cup"], 4)
    vals = [rng.randint(10, 90) for _ in range(4)]
    code = (f"D = {{'{keys[0]}': {vals[0]}, '{keys[1]}': {vals[1]}, '{keys[2]}': {vals[2]}}}\n"
            f"D['{keys[3]}'] = {vals[3]}\nD['{keys[0]}'] += 5\ndel D['{keys[1]}']\nprint(len(D), sum(D.values()), list(D.keys()))")
    return short(f"Write the output of the following code:\n{code}", f"Output: {run_code(code)}",
                 "Each correct part of the output – ⅔ (total 2).", 2)


@tpl("Computer Science", "Database Management (SQL)", "short", 3)
def cs_sql(rng):
    names = rng.sample(["Asha", "Ravi", "Meena", "Kabir", "Isha", "Neha", "Omar"], 6)
    depts = [rng.choice(["Sales", "HR", "IT"]) for _ in range(6)]
    sal = [rng.choice([30, 35, 40, 45, 50, 55, 60]) * 1000 for _ in range(6)]
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE EMP (Name TEXT, Dept TEXT, Salary INT)")
    con.executemany("INSERT INTO EMP VALUES (?,?,?)", list(zip(names, depts, sal)))
    q1 = "SELECT Dept, COUNT(*), SUM(Salary) FROM EMP GROUP BY Dept ORDER BY Dept;"
    rows = con.execute(q1).fetchall()
    thr = rng.choice([40000, 45000])
    q2 = f"SELECT Name FROM EMP WHERE Salary > {thr} ORDER BY Name;"
    r2 = [r[0] for r in con.execute(q2).fetchall()]
    table = "Table EMP\nName | Dept | Salary\n" + "\n".join(f"{n} | {d} | {s}" for n, d, s in zip(names, depts, sal))
    return short(f"Consider the following table:\n{table}\nWrite the output of the queries:\n(a) {q1}\n(b) {q2}",
                 "(a) " + "; ".join(f"{d}, {c}, {s}" for d, c, s in rows) + "\n(b) " + (", ".join(r2) if r2 else "(no rows)"),
                 "Part (a) – 2 (grouping 1, aggregates 1); part (b) – 1.", 3)


# ================================================================= ECONOMICS
@tpl("Economics", "Determination of Income and Employment", "short", 2)
def eco_multiplier(rng):
    mpc = rng.choice([0.5, 0.6, 0.75, 0.8, 0.9])
    dI = rng.choice([100, 200, 500, 1000])
    k = 1 / (1 - mpc)
    return short(f"In an economy the marginal propensity to consume is {mpc}. If investment increases by ₹ {dI} crore, calculate the investment multiplier and the total increase in national income.",
                 f"Multiplier k = 1/(1 − MPC) = 1/(1 − {mpc}) = {g(k)}.\nΔY = k × ΔI = {g(k)} × {dI} = ₹ {g(k*dI)} crore.",
                 "Multiplier – 1; ΔY – 1.", 2)


@tpl("Economics", "National Income and Related Aggregates", "short", 3)
def eco_ni(rng):
    C, I, G = rng.choice([800, 900, 1000]), rng.choice([200, 250, 300]), rng.choice([300, 350, 400])
    X, M = rng.choice([150, 200]), rng.choice([100, 180, 220])
    D, NFIA, NIT = rng.choice([60, 80, 100]), rng.choice([-20, 10, 30]), rng.choice([100, 120, 140])
    gdp = C + I + G + X - M
    ndp = gdp - D
    nnp = ndp + NFIA - NIT
    return short(f"From the following data (₹ crore) calculate (a) GDP at market price, (b) NDP at market price and (c) National income (NNP at factor cost): "
                 f"Private final consumption expenditure {C}; Gross domestic capital formation {I}; Government final consumption expenditure {G}; Exports {X}; Imports {M}; Depreciation {D}; Net factor income from abroad {NFIA}; Net indirect tax {NIT}.",
                 f"(a) GDP_MP = C + I + G + (X − M) = {C} + {I} + {G} + ({X} − {M}) = ₹ {gdp} crore.\n(b) NDP_MP = GDP_MP − Depreciation = {gdp} − {D} = ₹ {ndp} crore.\n(c) NNP_FC = NDP_MP + NFIA − NIT = {ndp} + ({NFIA}) − {NIT} = ₹ {nnp} crore.",
                 "Each part – 1.", 3)


@tpl("Economics", "Money and Banking", "short", 2)
def eco_credit(rng):
    dep = rng.choice([1000, 2000, 5000])
    lrr = rng.choice([0.05, 0.1, 0.2, 0.25])
    mm = 1 / lrr
    return short(f"The legal reserve ratio is {int(lrr*100)}% and an initial deposit of ₹ {dep} is made in a bank. Calculate the money multiplier and the maximum total deposits (money) that the banking system can create.",
                 f"Money multiplier = 1/LRR = 1/{lrr} = {g(mm)}.\nMaximum total deposits = initial deposit × multiplier = {dep} × {g(mm)} = ₹ {g(dep*mm)} (additional credit created = ₹ {g(dep*mm - dep)}).",
                 "Multiplier – 1; total deposits – 1.", 2)


@tpl("Economics", "Government Budget and the Economy", "short", 3)
def eco_budget(rng):
    rr, kr = rng.choice([400, 500, 600]), rng.choice([40, 60, 80])
    re_ = rr + rng.choice([60, 80, 100])
    ce = rng.choice([150, 200, 250])
    interest = rng.choice([40, 50, 60])
    fd = re_ + ce - rr - kr
    rd = re_ - rr
    pd_ = fd - interest
    return short(f"From the following data (₹ crore) calculate (a) revenue deficit, (b) fiscal deficit and (c) primary deficit: Revenue receipts {rr}; Capital receipts excluding borrowings {kr}; Revenue expenditure {re_}; Capital expenditure {ce}; Interest payments {interest}.",
                 f"(a) Revenue deficit = Revenue expenditure − Revenue receipts = {re_} − {rr} = ₹ {rd} crore.\n(b) Fiscal deficit = Total expenditure − Total receipts excluding borrowings = ({re_} + {ce}) − ({rr} + {kr}) = ₹ {fd} crore.\n(c) Primary deficit = Fiscal deficit − Interest payments = {fd} − {interest} = ₹ {pd_} crore.",
                 "Each part – 1.", 3)


@tpl("Economics", "Determination of Income and Employment", "mcq", 1)
def eco_k_mcq(rng):
    mpc = rng.choice([0.5, 0.6, 0.75, 0.8, 0.9])
    k = 1 / (1 - mpc)
    return mcq(rng, f"If the marginal propensity to consume is {mpc}, the value of the investment multiplier is:",
               g(k), [g(1 / mpc), g(mpc / (1 - mpc) + 2), g(1 - mpc)],
               f"k = 1/(1 − MPC) = 1/{1-mpc:.2g} = {g(k)}.")


@tpl("Economics", "Balance of Payments", "mcq", 1)
def eco_bot(rng):
    X, M = rng.choice([800, 900, 1200]), rng.choice([700, 1000, 1500])
    bot = X - M
    word = "surplus" if bot > 0 else "deficit"
    return mcq(rng, f"If the exports of goods of a country are ₹ {X} crore and its imports of goods are ₹ {M} crore, the balance of trade is:",
               f"{word} of ₹ {abs(bot)} crore", [f"{'deficit' if bot>0 else 'surplus'} of ₹ {abs(bot)} crore", f"surplus of ₹ {X+M} crore", "zero"],
               f"Balance of trade = exports − imports = {X} − {M} = {bot}, a {word}.")


# =============================================================== ACCOUNTANCY
def _fr_list(xs):
    tot = sum(xs)
    return [Fraction(x, tot) for x in xs]


RATIO_PAIRS = [((5, 3, 2), (3, 3, 4)), ((3, 2, 1), (2, 2, 2)), ((2, 2, 1), (3, 1, 1)), ((4, 3, 3), (5, 3, 2)), ((1, 1, 1), (2, 2, 1))]


@tpl("Accountancy", "Change in Profit Sharing Ratio", "short", 3)
def acc_sacrifice(rng):
    old, new = rng.choice(RATIO_PAIRS)
    o, n = _fr_list(old), _fr_list(new)
    diff = [a - b for a, b in zip(o, n)]
    names = "ABC"
    lines = [f"{names[i]}: {fr(o[i])} − {fr(n[i])} = {fr(diff[i])} " + ("(sacrifice)" if diff[i] > 0 else "(gain)" if diff[i] < 0 else "(no change)") for i in range(3)]
    return short(f"A, B and C share profits in the ratio {old[0]}:{old[1]}:{old[2]}. They decide to share future profits in the ratio {new[0]}:{new[1]}:{new[2]}. Calculate the sacrificing/gaining ratio of each partner.",
                 "Sacrifice (or gain) = Old share − New share.\n" + "\n".join(lines) + "\nA positive value is a sacrifice and a negative value is a gain.",
                 "Old and new shares – 1; differences – 1; interpretation – 1.", 3)


@tpl("Accountancy", "Goodwill", "short", 2)
def acc_goodwill(rng):
    profits = [rng.choice([30, 40, 45, 50, 60, 70]) * 1000 for _ in range(3)]
    yp = rng.choice([2, 3])
    avg = Fraction(sum(profits), 3)
    return short(f"The profits of a firm for the last three years were ₹ {profits[0]:,}, ₹ {profits[1]:,} and ₹ {profits[2]:,}. Calculate the value of goodwill on the basis of {yp} years' purchase of the average profit.",
                 f"Average profit = ({profits[0]:,} + {profits[1]:,} + {profits[2]:,})/3 = ₹ {fr(avg)}.\nGoodwill = Average profit × {yp} = ₹ {fr(avg*yp)}.",
                 "Average profit – 1; goodwill – 1.", 2)


@tpl("Accountancy", "Admission of a Partner", "short", 3)
def acc_admission(rng):
    a, b = rng.choice([(3, 2), (2, 1), (3, 1), (5, 3), (4, 1)])
    n = rng.choice([4, 5, 6])
    new_share = Fraction(1, n)
    rem = 1 - new_share
    ra, rb = rem * Fraction(a, a + b), rem * Fraction(b, a + b)
    sa, sb = Fraction(a, a + b) - ra, Fraction(b, a + b) - rb
    return short(f"A and B are partners sharing profits in the ratio {a}:{b}. They admit C as a new partner for 1/{n} share in the profits, which he acquires from A and B in their old ratio. Calculate the new profit sharing ratio and the sacrificing ratio.",
                 f"C's share = 1/{n}. Remaining share = 1 − 1/{n} = {fr(rem)}.\nA's new share = {fr(rem)} × {a}/{a+b} = {fr(ra)}; B's new share = {fr(rem)} × {b}/{a+b} = {fr(rb)}.\nNew ratio A : B : C = {fr(ra)} : {fr(rb)} : {fr(new_share)} = {ratio_str([ra, rb, new_share])}.\n"
                 f"Sacrifice: A = {fr(Fraction(a, a+b))} − {fr(ra)} = {fr(sa)}; B = {fr(Fraction(b, a+b))} − {fr(rb)} = {fr(sb)}. Sacrificing ratio = {a}:{b} (the old ratio, because C took his share in the old ratio).",
                 "C's share – ½; new shares of A and B – 1½; sacrificing ratio – 1.", 3)


@tpl("Accountancy", "Accounting for Share Capital", "short", 3)
def acc_forfeit(rng):
    n = rng.choice([100, 200, 300, 500])
    called = rng.choice([7, 8])
    paid = rng.choice([4, 5, 6])
    if paid > called:
        paid = called - 1
    r = rng.choice([8, 9])
    amt_paid = n * paid
    arrears = n * (called - paid)
    reissue_loss = n * (10 - r)
    capres = amt_paid - reissue_loss
    return short(f"X Ltd. forfeited {n} equity shares of ₹ 10 each, ₹ {called} called up, on which the shareholder had paid ₹ {paid} per share. All the forfeited shares were re-issued at ₹ {r} per share as fully paid up. Pass the journal entries for forfeiture and re-issue and calculate the amount transferred to Capital Reserve.",
                 f"Forfeiture: Share Capital A/c Dr ₹ {n*called:,}; To Share Forfeiture A/c ₹ {amt_paid:,}; To Calls-in-Arrears A/c ₹ {arrears:,}.\n"
                 f"Re-issue: Bank A/c Dr ₹ {n*r:,}; Share Forfeiture A/c Dr ₹ {reissue_loss:,}; To Share Capital A/c ₹ {n*10:,}.\n"
                 f"Capital Reserve = Share Forfeiture balance − loss on re-issue = {amt_paid:,} − {reissue_loss:,} = ₹ {capres:,}.",
                 "Forfeiture entry – 1; re-issue entry – 1; capital reserve – 1.", 3)


@tpl("Accountancy", "Accounting Ratios", "short", 3)
def acc_ratios(rng):
    inv, tr, cash, pre = rng.choice([40, 60, 80]) * 1000, rng.choice([50, 70, 90]) * 1000, rng.choice([20, 30]) * 1000, rng.choice([5, 10]) * 1000
    tp, sp = rng.choice([60, 80, 100]) * 1000, rng.choice([10, 20]) * 1000
    CA, CL = inv + tr + cash + pre, tp + sp
    quick = CA - inv - pre
    return short(f"From the following information calculate the current ratio and the quick (liquid) ratio: Inventory ₹ {inv:,}; Trade receivables ₹ {tr:,}; Cash and cash equivalents ₹ {cash:,}; Prepaid expenses ₹ {pre:,}; Trade payables ₹ {tp:,}; Short-term provisions ₹ {sp:,}.",
                 f"Current assets = {inv:,} + {tr:,} + {cash:,} + {pre:,} = ₹ {CA:,}.\nCurrent liabilities = {tp:,} + {sp:,} = ₹ {CL:,}.\nCurrent ratio = CA/CL = {CA:,}/{CL:,} = {CA/CL:.2f} : 1.\nQuick assets = CA − Inventory − Prepaid expenses = ₹ {quick:,}.\nQuick ratio = {quick:,}/{CL:,} = {quick/CL:.2f} : 1.",
                 "Current assets and liabilities – 1; current ratio – 1; quick ratio – 1.", 3)


# ------------------------------------------------------------ long-answer templates
@tpl("Physics", "Alternating Current", "long", 5)
def phy_long_lcr(rng):
    R = rng.choice([30, 40, 60, 80])
    L = rng.choice([0.2, 0.3, 0.5])
    C = rng.choice([20, 40, 50, 100]) * 1e-6
    f = rng.choice([50, 60])
    V = rng.choice([100, 200, 220])
    w = 2 * math.pi * f
    XL, XC = w * L, 1 / (w * C)
    Z = math.sqrt(R ** 2 + (XL - XC) ** 2)
    I = V / Z
    phi = math.degrees(math.atan((XL - XC) / R))
    pf = R / Z
    P = I ** 2 * R
    kind = "lags behind" if XL > XC else "leads"
    return long_(f"A series LCR circuit with R = {R} Ω, L = {L} H and C = {C*1e6:g} μF is connected to a {V} V, {f} Hz a.c. source. Calculate (a) the inductive and capacitive reactances, (b) the impedance, (c) the rms current, (d) the phase angle and say whether the current leads or lags the voltage, and (e) the average power consumed.",
                 f"(a) X_L = 2πfL = {g(XL)} Ω; X_C = 1/(2πfC) = {g(XC)} Ω.\n(b) Z = √(R² + (X_L − X_C)²) = {g(Z)} Ω.\n(c) I = V/Z = {g(I)} A.\n(d) tan φ = (X_L − X_C)/R ⇒ φ = {g(abs(phi))}°; the current {kind} the voltage.\n(e) P = I²R = {g(P)} W (power factor cos φ = {g(pf)}).",
                 "Reactances – 1; impedance – 1; current – 1; phase angle with lead/lag – 1; power – 1.", 5)


@tpl("Chemistry", "Electrochemistry", "long", 5)
def che_long_cell(rng):
    a, b = rng.sample([-2, -1, 0, 1], 2)
    E0 = 1.10
    n = 2
    dG = -n * 96500 * E0 / 1000
    logK = n * E0 / 0.0591
    E = E0 - (0.0591 / n) * (a - b)
    dG_actual = -n * 96500 * E / 1000
    return long_(f"For the Daniell cell Zn | Zn²⁺ ({g(10.0**a)} M) || Cu²⁺ ({g(10.0**b)} M) | Cu, E°cell = 1.10 V at 298 K. Calculate (a) the standard Gibbs energy change ΔG° of the cell reaction, (b) the equilibrium constant (as log K_c), and (c) the emf and ΔG of the cell under the given concentrations. (F = 96500 C mol⁻¹)",
                 f"Cell reaction: Zn + Cu²⁺ ⇌ Zn²⁺ + Cu, n = 2.\n(a) ΔG° = −nFE° = −2 × 96500 × 1.10 = {g(dG)} kJ mol⁻¹.\n(b) log K_c = nE°/0.0591 = 2 × 1.10/0.0591 = {g(logK)}.\n(c) E = E° − (0.0591/2) log([Zn²⁺]/[Cu²⁺]) = 1.10 − 0.02955 × ({a - b}) = {E:.3f} V; ΔG = −nFE = {g(dG_actual)} kJ mol⁻¹.",
                 "ΔG° – 1½; log K – 1½; emf – 1; ΔG – 1.", 5)


@tpl("Accountancy", "Accounting for Partnership Firms – Fundamentals", "long", 5)
def acc_long_appropriation(rng):
    ca, cb = rng.choice([200000, 300000, 400000]), rng.choice([100000, 150000, 200000])
    rate = rng.choice([5, 6, 8, 10])
    sal = rng.choice([12000, 18000, 24000])
    profit = rng.choice([90000, 120000, 150000])
    ra, rb = rng.choice([(3, 2), (2, 1), (1, 1), (3, 1)])
    ia, ib = ca * rate // 100, cb * rate // 100
    rem = profit - ia - ib - sal
    sa, sb = rem * ra // (ra + rb), rem * rb // (ra + rb)
    exact = (rem * ra) % (ra + rb) == 0
    if rem <= 0 or not exact:
        return acc_long_appropriation(rng)
    return long_(f"A and B are partners with capitals of ₹ {ca:,} and ₹ {cb:,} respectively, sharing profits in the ratio {ra}:{rb}. The partnership deed provides for interest on capital at {rate}% p.a. and a salary of ₹ {sal:,} per year to A. The profit of the year before appropriation was ₹ {profit:,}. Prepare the Profit and Loss Appropriation Account.",
                 f"Profit and Loss Appropriation Account (for the year)\nDr:  Interest on capital – A ₹ {ia:,}; B ₹ {ib:,}; Salary to A ₹ {sal:,}; Profit transferred to A's capital ₹ {sa:,} and B's capital ₹ {sb:,}.\nCr:  Profit and Loss A/c (net profit) ₹ {profit:,}.\nTotal each side = ₹ {profit:,}.\nWorking: interest A = {ca:,} × {rate}% = {ia:,}; B = {cb:,} × {rate}% = {ib:,}. Divisible profit = {profit:,} − {ia:,} − {ib:,} − {sal:,} = {rem:,}, shared {ra}:{rb}.",
                 "Interest on capital – 1; salary – 1; divisible profit – 1; shares – 1; correct format and totals – 1.", 5)


@tpl("Economics", "Determination of Income and Employment", "long", 4)
def eco_long_equilibrium(rng):
    a = rng.choice([50, 100, 150])
    b = rng.choice([0.5, 0.6, 0.75, 0.8])
    I0 = rng.choice([100, 150, 200])
    dI = rng.choice([40, 50, 100])
    Y = (a + I0) / (1 - b)
    C = a + b * Y
    S = Y - C
    Y2 = (a + I0 + dI) / (1 - b)
    return long_(f"In an economy, the consumption function is C = {a} + {b}Y and autonomous investment is ₹ {I0} crore. Calculate (a) the equilibrium level of national income, (b) consumption and saving at equilibrium, and (c) the new equilibrium income if investment rises by ₹ {dI} crore.",
                 f"(a) At equilibrium Y = C + I ⇒ Y = {a} + {b}Y + {I0} ⇒ Y = {a + I0}/(1 − {b}) = ₹ {g(Y)} crore.\n(b) C = {a} + {b} × {g(Y)} = ₹ {g(C)} crore; S = Y − C = ₹ {g(S)} crore (= I = {I0}).\n(c) Multiplier = 1/(1 − {b}) = {g(1/(1-b))}; ΔY = {dI} × {g(1/(1-b))} = {g(dI/(1-b))}; new Y = ₹ {g(Y2)} crore.",
                 "Equilibrium income – 1½; consumption and saving – 1; new equilibrium – 1½.", 4)
