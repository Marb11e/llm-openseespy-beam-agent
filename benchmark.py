import argparse, json, subprocess, sys
from pathlib import Path

CASES = [
    "A 6-meter simply supported steel beam (E = 200 GPa, I = 8.5e-5 m^4) carries a uniform distributed load of 12 kN/m across its entire span.",
    "A 6-meter simply supported steel beam (E = 200 GPa, I = 8.5e-5 m^4) carries a central point load of 80 kN.",
    "A 3-meter cantilever steel beam (E = 200 GPa, I = 6.0e-5 m^4) carries a 40 kN point load at its free tip.",
    "A 4-meter cantilever steel beam (E = 200 GPa, I = 7.0e-5 m^4) carries a uniform distributed load of 8 kN/m along its length.",
    "A 8-meter simply supported steel beam (E = 210 GPa, I = 1.2e-4 m^4) carries a uniform distributed load of 7.5 kN/m.",
    "A 5-meter simply supported steel beam (E = 200 GPa, I = 9.0e-5 m^4) carries a central point load of 55 kN.",
    "A 2.5-meter cantilever steel beam (E = 200 GPa, I = 4.5e-5 m^4) carries a 25 kN point load at the free tip.",
    "A 5-meter cantilever steel beam (E = 205 GPa, I = 8.0e-5 m^4) carries a uniform distributed load of 5 kN/m.",
    "A 7-meter simply supported steel beam (E = 200 GPa, I = 1.0e-4 m^4) carries a uniform distributed load of 18 kN/m.",
    "A 9-meter simply supported steel beam (E = 210 GPa, I = 1.5e-4 m^4) carries a central point load of 100 kN."
]

def main():
    ap = argparse.ArgumentParser(description="Run the ten-case structural analysis benchmark")
    ap.add_argument("--mock", action="store_true", help="Run without an LLM API")
    args = ap.parse_args()
    solver = Path(__file__).with_name("agent_solver.py")
    rows = []
    for i, prompt in enumerate(CASES, 1):
        cmd = [sys.executable, str(solver), prompt, "--json"] + (["--mock"] if args.mock else [])
        proc = subprocess.run(cmd, capture_output=True, text=True)
        record = next((line[len("RESULT_JSON="):] for line in proc.stdout.splitlines() if line.startswith("RESULT_JSON=")), None)
        try: result = json.loads(record) if record else {"success": False, "error": proc.stderr or proc.stdout or "No result"}
        except json.JSONDecodeError: result = {"success": False, "error": "Invalid solver JSON"}
        rows.append({"case": i, "description": prompt, **result})
    solved = [r for r in rows if r.get("success")]
    passed = [r for r in solved if r.get("passed")]
    errors = [v for r in solved for v in r.get("relative_error_percent", {}).values()]
    mean_error = sum(errors) / len(errors) if errors else None
    mean_api = sum(r.get("api_time_s", 0.0) for r in rows) / len(rows)
    summary = {"total_cases": len(rows), "success_rate_percent": len(solved) / len(rows) * 100,
               "verification_pass_rate_percent": len(passed) / len(rows) * 100,
               "mean_relative_error_percent": mean_error, "mean_api_time_s": mean_api}
    print(f"{'CASE':<5} {'MODEL':<22} {'RUN':<7} {'CHECK':<7} {'M ERR':>9} {'D ERR':>9} {'API(s)':>8}")
    print("-" * 72)
    for r in rows:
        if r.get("success"):
            p = r["parameters"]
            model = ("SS" if p["structure_type"] == "simply_supported" else "Cantilever") + "/" + p["load_type"]
            e = r["relative_error_percent"]
            print(f"{r['case']:<5} {model:<22} {'OK':<7} {('PASS' if r['passed'] else 'FAIL'):<7} {e['max_moment_nm']:>8.4f}% {e['max_deflection_m']:>8.4f}% {r['api_time_s']:>8.3f}")
        else: print(f"{r['case']:<5} {'-':<22} {'ERROR':<7} {'-':<7} {'-':>9} {'-':>9} {r.get('api_time_s', 0):>8.3f}")
    print("\nBENCHMARK SUMMARY")
    print(f"Successful analyses: {len(solved)}/{len(rows)} ({summary['success_rate_percent']:.1f}%)")
    print(f"Verification passes: {len(passed)}/{len(rows)} ({summary['verification_pass_rate_percent']:.1f}%)")
    print(f"Mean relative error: {mean_error:.6f}%" if mean_error is not None else "Mean relative error: N/A")
    print(f"Mean API latency: {mean_api:.3f} s" + (" (mock mode)" if args.mock else ""))
    Path("benchmark_results.json").write_text(json.dumps({"summary": summary, "cases": rows}, indent=2), encoding="utf-8")
    print("Results exported to benchmark_results.json")

if __name__ == "__main__": main()
