#!/usr/bin/env python3
"""Build compact, exact-profile quantum plots from the independently saved account.

This writes a catalogue, not an admission decision or a live note binding.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crucible.attack_models import quantum_catalogue
from scripts.check_quantum_efficient import EVIDENCE, check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    evidence = json.loads(EVIDENCE.read_text())
    if check() != evidence:
        raise SystemExit("Frozen quantum evidence is stale; regenerate and review it first.")
    data = quantum_catalogue.build(evidence)
    if args.check:
        if json.loads(quantum_catalogue.PATH.read_text()) != data:
            raise SystemExit("Quantum display catalogue differs from the checked account.")
    else:
        quantum_catalogue.PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"releases": len(data["releases"]), "points": sum(len(r["estimates"]) for r in data["releases"].values()), "check": args.check}))


if __name__ == "__main__":
    main()
