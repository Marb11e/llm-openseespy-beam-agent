import argparse, json, os, re, time

NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"

def validate(p):
    p = dict(p)
    p["structure_type"] = str(p["structure_type"]).lower()
    p["load_type"] = str(p["load_type"]).lower()
    for key in ("span_m", "elastic_modulus_pa", "second_moment_m4", "load_magnitude_si"):
        p[key] = float(p[key])
        if p[key] <= 0: raise ValueError(f"{key} must be positive")
    if p["structure_type"] not in ("simply_supported", "cantilever"): raise ValueError("Unsupported structure_type")
    if p["load_type"] not in ("uniform", "point"): raise ValueError("Unsupported load_type")
    L = p["span_m"]
    if p["load_type"] == "point":
        target = L / 2 if p["structure_type"] == "simply_supported" else L
        pos = p.get("load_position_m")
        p["load_position_m"] = target if pos is None else float(pos)
        if abs(p["load_position_m"] - target) > max(1e-6, L * 1e-4):
            raise ValueError("Closed-form verification currently supports center point loads on simply supported beams and tip loads on cantilevers")
    else: p["load_position_m"] = None
    return p

def mock_extract(text):
    s = text.lower()
    def find(pattern, label):
        m = re.search(pattern, s, re.I)
        if not m: raise ValueError(f"Mock parser could not find {label}; use explicit SI-compatible units")
        return m
    L = find(rf"({NUM})\s*[- ]?meters?\b|span(?:\s+of)?\s*({NUM})\s*m\b", "beam span")
    span = float(next(x for x in L.groups() if x))
    E = find(rf"\be\s*=\s*({NUM})\s*(gpa|mpa|pa)\b", "elastic modulus")
    I = find(rf"\bi\s*=\s*({NUM})\s*m(?:\^4|⁴)\b", "second moment of area")
    factors = {"gpa": 1e9, "mpa": 1e6, "pa": 1.0}
    emod = float(E.group(1)) * factors[E.group(2)]
    if "cantilever" in s: structure = "cantilever"
    elif "simply supported" in s: structure = "simply_supported"
    else: raise ValueError("Mock parser requires 'simply supported' or 'cantilever'")
    if any(w in s for w in ("uniform", "distributed", "udl")):
        load_type = "uniform"
        q = find(rf"({NUM})\s*(kn|n)\s*/\s*m\b", "uniform load")
        magnitude = float(q.group(1)) * (1e3 if q.group(2) == "kn" else 1.0)
    else:
        load_type = "point"
        force = find(rf"({NUM})\s*(kn|n)\b(?!\s*/)", "point load")
        magnitude = float(force.group(1)) * (1e3 if force.group(2) == "kn" else 1.0)
    position = re.search(rf"\b(?:at|located at)\s*({NUM})\s*m(?:eters?)?\b", s)
    load_position = float(position.group(1)) if position else None
    return validate({"structure_type": structure, "span_m": span, "elastic_modulus_pa": emod,
                     "second_moment_m4": float(I.group(1)), "load_type": load_type,
                     "load_magnitude_si": magnitude, "load_position_m": load_position})

def llm_extract(text):
    from openai import OpenAI
    key = os.getenv("OPENAI_API_KEY")
    if not key: raise EnvironmentError("Set OPENAI_API_KEY or run with --mock")
    client = OpenAI(api_key=key, base_url=os.getenv("OPENAI_BASE_URL") or None)
    prompt = f'''Extract a 2D beam problem from the user description. Return only a JSON object with exactly these keys:
structure_type (simply_supported or cantilever), span_m, elastic_modulus_pa, second_moment_m4,
load_type (uniform or point), load_magnitude_si, load_position_m (number or null).
Convert all values to SI: meters, pascals, m^4, N/m for uniform loads, and N for point loads.
Assume downward loading. Supported point-load locations are midspan for simply supported beams
and the free tip for cantilevers; reject other locations rather than approximating them. Never invent values.
Description: {text}'''
    t0 = time.perf_counter()
    response = client.chat.completions.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        messages=[{"role": "system", "content": "You extract engineering parameters precisely and output valid JSON only."},
                  {"role": "user", "content": prompt}],
        response_format={"type": "json_object"}, temperature=0)
    elapsed = time.perf_counter() - t0
    data = json.loads(response.choices[0].message.content)
    return validate(data), elapsed

def reference(p):
    L, E, I, w = p["span_m"], p["elastic_modulus_pa"], p["second_moment_m4"], p["load_magnitude_si"]
    if p["structure_type"] == "simply_supported":
        m, d = ((w * L**2 / 8, 5 * w * L**4 / (384 * E * I)) if p["load_type"] == "uniform"
                else (w * L / 4, w * L**3 / (48 * E * I)))
    else:
        m, d = ((w * L**2 / 2, w * L**4 / (8 * E * I)) if p["load_type"] == "uniform"
                else (w * L, w * L**3 / (3 * E * I)))
    return {"max_moment_nm": m, "max_deflection_m": d}

def build_opensees_script(p):
    L, E, I = p["span_m"], p["elastic_modulus_pa"], p["second_moment_m4"]
    uniform = p["load_type"] == "uniform"
    mag, pos = p["load_magnitude_si"], p["load_position_m"] or 0.0
    return f'''import openseespy.opensees as ops
ops.wipe()
ops.model("basic", "-ndm", 2, "-ndf", 3)
L, E, I = {L!r}, {E!r}, {I!r}
coords = sorted(set([round(i * L / 40.0, 12) for i in range(41)] + [{pos!r}]))
for tag, x in enumerate(coords, 1): ops.node(tag, x, 0.0)
ops.geomTransf("Linear", 1)
for tag in range(1, len(coords)): ops.element("elasticBeamColumn", tag, tag, tag + 1, 1.0, E, I, 1)
if {p["structure_type"]!r} == "simply_supported":
    ops.fix(1, 1, 1, 0); ops.fix(len(coords), 0, 1, 0)
else: ops.fix(1, 1, 1, 1)
ops.timeSeries("Linear", 1); ops.pattern("Plain", 1, 1)
if {uniform!r}:
    for tag in range(1, len(coords)): ops.eleLoad("-ele", tag, "-type", "-beamUniform", -{mag!r}, 0.0)
else:
    node_tag = min(range(1, len(coords) + 1), key=lambda n: abs(coords[n - 1] - {pos!r}))
    ops.load(node_tag, 0.0, -{mag!r}, 0.0)
ops.constraints("Plain"); ops.numberer("RCM"); ops.system("BandGeneral")
ops.algorithm("Linear"); ops.integrator("LoadControl", 1.0); ops.analysis("Static")
if ops.analyze(1) != 0: raise RuntimeError("OpenSeesPy static analysis did not converge")
ops.reactions()
ry, rm = ops.nodeReaction(1, 2), ops.nodeReaction(1, 3)
q = {mag!r} if {uniform!r} else 0.0
P = {mag!r} if not {uniform!r} else 0.0
a = {pos!r}
moments = [abs(-rm + ry * x - q * x * x / 2.0 - P * max(0.0, x - a)) for x in [L * i / 500.0 for i in range(501)]]
deflections = [abs(ops.nodeDisp(n, 2)) for n in range(1, len(coords) + 1)]
RESULT = {{"max_moment_nm": max(moments), "max_deflection_m": max(deflections)}}
ops.wipe()
'''

def run_numpy_fem(p):
    import numpy as np
    L, E, I = p["span_m"], p["elastic_modulus_pa"], p["second_moment_m4"]
    coords = sorted(set([round(i * L / 40, 12) for i in range(41)] +
                        ([round(p["load_position_m"], 12)] if p["load_type"] == "point" else [])))
    n, nd = len(coords), 2 * len(coords)
    K, f = np.zeros((nd, nd)), np.zeros(nd)
    for i in range(n - 1):
        le = coords[i + 1] - coords[i]
        k = E * I / le**3 * np.array([[12, 6*le, -12, 6*le], [6*le, 4*le**2, -6*le, 2*le**2],
                                      [-12, -6*le, 12, -6*le], [6*le, 2*le**2, -6*le, 4*le**2]])
        dofs = [2*i, 2*i+1, 2*i+2, 2*i+3]
        K[np.ix_(dofs, dofs)] += k
        if p["load_type"] == "uniform": f[dofs] -= p["load_magnitude_si"] * np.array([le/2, le**2/12, le/2, -le**2/12])
    if p["load_type"] == "point":
        j = min(range(n), key=lambda i: abs(coords[i] - p["load_position_m"]))
        f[2*j] -= p["load_magnitude_si"]
    fixed = [0, 2*(n-1)] if p["structure_type"] == "simply_supported" else [0, 1]
    free = [i for i in range(nd) if i not in fixed]
    d = np.zeros(nd); d[free] = np.linalg.solve(K[np.ix_(free, free)], f[free])
    reaction = K @ d - f
    ry, rm = reaction[0], reaction[1]
    q = p["load_magnitude_si"] if p["load_type"] == "uniform" else 0.0
    P = p["load_magnitude_si"] if p["load_type"] == "point" else 0.0
    a = p["load_position_m"] or 0.0
    moments = [abs(-rm + ry*x - q*x*x/2 - P*max(0.0, x-a)) for x in np.linspace(0, L, 501)]
    return {"max_moment_nm": float(max(moments)), "max_deflection_m": float(max(abs(d[0::2])))}

def run_fea(p, allow_fallback):
    ns = {}
    try:
        exec(build_opensees_script(p), ns)
        return ns["RESULT"], "OpenSeesPy"
    except ModuleNotFoundError as exc:
        if not allow_fallback or not str(exc.name).startswith("openseespy"): raise
        return run_numpy_fem(p), "Euler-Bernoulli FEM fallback (OpenSeesPy unavailable)"

def solve(description, mock=False):
    api_time = 0.0
    try:
        if mock: params = mock_extract(description)
        else: params, api_time = llm_extract(description)
        fea, engine = run_fea(params, mock)
        truth = reference(params)
        errors = {k: abs(fea[k] - truth[k]) / max(abs(truth[k]), 1e-12) * 100 for k in truth}
        return {"success": True, "parameters": params, "results": fea, "ground_truth": truth,
                "relative_error_percent": errors, "passed": all(v < 1.0 for v in errors.values()),
                "solver": engine, "api_time_s": api_time}
    except Exception as exc:
        return {"success": False, "error": str(exc), "api_time_s": api_time}

def main():
    parser = argparse.ArgumentParser(description="LLM-assisted beam analysis with OpenSeesPy verification")
    parser.add_argument("description", help="Natural-language beam description")
    parser.add_argument("--mock", action="store_true", help="Use deterministic local parameter extraction")
    parser.add_argument("--json", action="store_true", help="Emit a RESULT_JSON record for automation")
    args = parser.parse_args()
    result = solve(args.description, args.mock)
    if args.json: print("RESULT_JSON=" + json.dumps(result))
    elif not result["success"]: print("ANALYSIS FAILED: " + result["error"])
    else:
        p, r, e = result["parameters"], result["results"], result["relative_error_percent"]
        print("STRUCTURAL ANALYSIS RESULT")
        print(f"Model: {p['structure_type']} | Load: {p['load_type']} | Solver: {result['solver']}")
        print(f"Maximum bending moment: {r['max_moment_nm'] / 1e3:.4f} kN.m")
        print(f"Maximum deflection: {r['max_deflection_m'] * 1e3:.6f} mm")
        print(f"Moment error: {e['max_moment_nm']:.4f}% | Deflection error: {e['max_deflection_m']:.4f}%")
        print("Verification: " + ("PASS" if result["passed"] else "FAIL"))

if __name__ == "__main__": main()
