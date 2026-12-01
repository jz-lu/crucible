#!/usr/bin/env python3
"""Render a review figure from frozen candidate data (requires matplotlib)."""
import argparse
import json
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path, help="Directory for the two separate figures")
    args = parser.parse_args()
    data = json.loads(args.input.read_text())
    if data.get("format") != "crucible-quantum-candidate-catalogue-v1":
        raise SystemExit("Expected the frozen quantum candidate catalogue")
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11,
                         "axes.titleweight": "normal", "axes.labelcolor": "#35443c",
                         "text.color": "#223e32", "xtick.color": "#59665f", "ytick.color": "#59665f"})
    args.output.mkdir(parents=True, exist_ok=True)
    shown = [r['log2_toffoli_gates'] for r in data['accounts']
             if (r['scheme_id'],r['version']) in {('teaching-dh-kem','7'),('rsa-kem','5')}]
    low, high = 5 * math.floor(min(shown) / 5), 5 * math.ceil(max(shown) / 5)
    if low == high:
        high += 5
    for scheme, version, title, filename in (
            ("teaching-dh-kem", "7", "A quantum attack on finite-field Diffie–Hellman", "dh-quantum.png"),
            ("rsa-kem", "5", "A quantum attack on RSA", "rsa-quantum.png")):
        fig, ax = plt.subplots(figsize=(11, 7.5), facecolor="#f7f8f4")
        fig.subplots_adjust(left=.12, right=.95, bottom=.24, top=.72)
        fig.text(.075, .92, title, fontsize=24, fontfamily="DejaVu Serif")
        fig.text(.075, .86, "Candidate for review · complete shared-secret recovery with at least ½ success", fontsize=11)
        fig.text(.075, .81, "Conventional logical gate counts; classical work and memory are reported separately.", fontsize=10.5, color="#59665f")
        rows = [r for r in data["accounts"] if (r["scheme_id"], r["version"]) == (scheme, version)]
        x = list(range(1, len(rows) + 1))
        ax.set_facecolor("#f7f8f4")
        ax.plot(x, [r["log2_toffoli_gates"] for r in rows], color="#296d52", lw=2.7)
        ax.set_xlabel("Stage in this scheme", labelpad=12)
        ax.set_xlim(1, len(rows))
        ax.set_xticks([1, 10, 20, 30, 40, 50])
        ax.set_ylim(low, high)
        ax.set_yticks(list(range(low, high + 1, 5)))
        ax.set_ylabel("log₂ Toffoli gates", labelpad=12)
        ax.grid(axis="y", color="#dce3dc", linewidth=.7)
        ax.spines[["top", "right", "left"]].set_visible(False)
        ax.spines["bottom"].set_color("#becabe")
        ax.tick_params(axis="both", length=0, pad=8)
        fig.text(.075, .12, "Upper bounds for a deliberately simple attack. Better quantum implementations are known.", fontsize=10.5, color="#59665f")
        fig.text(.075, .075, "Not physical qubits, elapsed time or a security lower bound. The full derivation accompanies the data.", fontsize=10, color="#59665f")
        target = args.output / filename
        fig.savefig(target, dpi=180, facecolor=fig.get_facecolor())
        plt.close(fig)
        print(target)


if __name__ == "__main__":
    main()
