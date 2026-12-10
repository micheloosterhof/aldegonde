# ABOUTME: Tests the observation that seam doublets stay rare after a word of 5+ runes whose rune
# ABOUTME: sum is 0 mod 4: the cell itself, its family of look-alikes, and a replication inside words.
"""Seam doublets and the sum of the word before, mod 4.

Observation under test (Michel, December 2026): among seams whose left word has five or
more runes, the doublet rate rises with length (`do_the_doublet_leans_hold_up.py`), except
where the left word's rune sum is 0 mod 4, where it stays low.

Three questions:

  1. Is it true, and under which numbering of the runes? Index 0..28, index 1..29 and the
     Gematria primes are all tabulated.
  2. How often does a shuffle produce a cell that low somewhere? The observation picks one
     cell out of a family: three numberings, moduli 2 to 12, every residue, and two scopes
     (left word of five or more, or any). Every cell is scored by the lower-tail binomial
     p of its doublet count given its share of the seams, and the smallest over the family
     is calibrated by shuffling the doublet flags over the seams.
  3. Does it replicate on data the observation was not drawn from? Read as a rule on the
     stream -- "a rune repeats less often when the sum of its word so far is 0 mod 4" -- it
     applies equally to pairs inside words, where the sum runs through the first rune of
     the pair. The 63 within-word doublets were not looked at when the cell was chosen.

Null: the doublet flags are shuffled over the opportunities in scope. That keeps every word,
every sum and the doublet count, and destroys only the link between the sum and the doublet.

    python experiments/seam_doublet_left_word_sum.py [--trials 2000]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from scipy import stats as sps

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "experiments"))

import lp_corpus  # noqa: E402

from aldegonde import c3301  # noqa: E402

N = lp_corpus.N
ALPHA = 0.05
SEED = 3301
MIN_LENGTH = 5
MODULUS, RESIDUE = 4, 0
MODULI = range(2, 13)
NUMBERINGS = {
    "index 0..28": list(range(N)),
    "index 1..29": list(range(1, N + 1)),
    "Gematria primes": [c3301.r2v(r) for r in c3301.CICADA_ALPHABET],
}
CLAIMED = "index 0..28"


def pairs(
    words: list[list[int]],
) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, np.ndarray], np.ndarray]:
    """Every adjacent pair of the stream: runes so far in the word, is it a seam, is it a doublet.

    The running sum is taken through the first rune of the pair, so at a seam it is the sum
    of the whole left word.
    """
    so_far, seam, doublet, first_half = [], [], [], []
    sums: dict[str, list[int]] = {name: [] for name in NUMBERINGS}
    total = sum(len(w) for w in words)
    seen = 0
    for k, word in enumerate(words):
        running = dict.fromkeys(NUMBERINGS, 0)
        for j, rune in enumerate(word, start=1):
            seen += 1
            for name, values in NUMBERINGS.items():
                running[name] += values[rune]
            if j < len(word):
                following, at_seam = word[j], False
            elif k + 1 < len(words):
                following, at_seam = words[k + 1][0], True
            else:
                continue
            so_far.append(j)
            seam.append(at_seam)
            doublet.append(rune == following)
            first_half.append(seen <= total // 2)
            for name in NUMBERINGS:
                sums[name].append(running[name])
    return (
        np.array(so_far),
        np.array(seam),
        np.array(doublet),
        {name: np.array(v) for name, v in sums.items()},
        np.array(first_half),
    )


def cell(
    flags: np.ndarray, scope: np.ndarray, residues: np.ndarray, residue: int
) -> tuple[int, int, int, int, float]:
    """Doublets and pairs in the cell and outside it, and the lower-tail binomial p."""
    inside = scope & (residues == residue)
    outside = scope & (residues != residue)
    h0, n0, h1, n1 = (
        int(flags[inside].sum()),
        int(inside.sum()),
        int(flags[outside].sum()),
        int(outside.sum()),
    )
    return h0, n0, h1, n1, float(sps.binom.cdf(h0, h0 + h1, n0 / (n0 + n1)))


def show(label: str, c: tuple[int, int, int, int, float]) -> None:
    """One line for a cell against the rest of its scope."""
    h0, n0, h1, n1, p = c
    ratio = (h0 / n0) / (h1 / n1)
    print(
        f"  {label:<34} {h0:>2}/{n0:<5} = {h0 / n0:.4f}   rest {h1:>2}/{n1:<5} = {h1 / n1:.4f}   ratio {ratio:.2f}   p(this low) = {p:.4f}"
    )


def family(
    flags: np.ndarray, scopes: dict[str, np.ndarray], sums: dict[str, np.ndarray]
) -> list[tuple[float, str, str, int, int]]:
    """Lower-tail p of every cell: numbering x scope x modulus x residue."""
    out = []
    for scope_name, scope in scopes.items():
        hits_total, n_total = int(flags[scope].sum()), int(scope.sum())
        for name, values in sums.items():
            for modulus in MODULI:
                residues = values[scope] % modulus
                counts = np.bincount(residues, minlength=modulus)
                hits = np.bincount(residues[flags[scope]], minlength=modulus)
                ps = sps.binom.cdf(hits, hits_total, counts / n_total)
                out += [
                    (float(ps[r]), name, scope_name, modulus, r) for r in range(modulus)
                ]
    return out


def calibrate(
    flags: np.ndarray,
    domain: np.ndarray,
    scopes: dict[str, np.ndarray],
    sums: dict[str, np.ndarray],
    target: tuple[str, str, int, int],
    trials: int,
    rng: np.random.Generator,
) -> tuple[int, int, float, float, float]:
    """Rank of the target cell, family size, its p, and how often a shuffle has a cell as low."""
    observed = sorted(family(flags, scopes, sums))
    rank = next(i for i, row in enumerate(observed, start=1) if row[1:] == target)
    target_p = observed[rank - 1][0]
    best = np.empty(trials)
    for t in range(trials):
        shuffled = flags.copy()
        shuffled[domain] = rng.permutation(flags[domain])
        best[t] = min(row[0] for row in family(shuffled, scopes, sums))
    reach = (int(np.sum(best <= target_p)) + 1) / (trials + 1)
    return rank, len(observed), target_p, reach, float(np.median(best))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--trials", type=int, default=2000)
    args = parser.parse_args()
    rng = np.random.default_rng(SEED)
    words = lp_corpus.load_words()
    so_far, seam, doublet, sums, first_half = pairs(words)
    long_left = so_far >= MIN_LENGTH
    print(
        f"clean corpus: {len(words)} words, {int(seam.sum())} seams with {int(doublet[seam].sum())} doublets, "
        f"{int((~seam).sum())} within-word pairs with {int(doublet[~seam].sum())}"
    )

    print(
        f"\n1. THE CELL: seams whose left word has {MIN_LENGTH}+ runes, by its rune sum mod {MODULUS}"
    )
    for name, values in sums.items():
        row = []
        for r in range(MODULUS):
            h0, n0, *_ = cell(doublet, seam & long_left, values % MODULUS, r)
            row.append(f"{r}: {h0}/{n0} = {h0 / n0:.4f}")
        print(f"  {name:<16} " + "   ".join(row))
    claimed = sums[CLAIMED] % MODULUS
    low = {
        name: cell(doublet, seam & long_left, values % MODULUS, RESIDUE)
        for name, values in sums.items()
    }
    holds = [name for name, c in low.items() if c[0] / c[1] < c[2] / c[3]]
    print(
        f"  residue {RESIDUE} is below the rest under: {', '.join(holds) if holds else 'no numbering'}"
    )
    print(f"\n  under {CLAIMED}:")
    seam_cell = cell(doublet, seam & long_left, claimed, RESIDUE)
    show(f"left word {MIN_LENGTH}+, sum = {RESIDUE} mod {MODULUS}", seam_cell)
    show(
        f"left word under {MIN_LENGTH}",
        cell(doublet, seam & ~long_left, claimed, RESIDUE),
    )
    show("any left word", cell(doublet, seam, claimed, RESIDUE))
    for half, name in ((True, "first half"), (False, "second half")):
        show(
            f"left word {MIN_LENGTH}+, {name}",
            cell(doublet, seam & long_left & (first_half == half), claimed, RESIDUE),
        )
    without_last = np.array(
        [
            sums[CLAIMED][i] - words_last
            for i, words_last in enumerate(last_runes(words, seam, so_far))
        ]
    )
    show(
        "sum WITHOUT the word's last rune",
        cell(doublet, seam & long_left, without_last % MODULUS, RESIDUE),
    )

    print(
        f"\n2. THE FAMILY: {len(NUMBERINGS)} numberings x moduli {MODULI.start}-{MODULI.stop - 1} x residues x 2 scopes, seams only"
    )
    scopes = {f"left {MIN_LENGTH}+": seam & long_left, "any left": seam}
    rank, size, target_p, reach, median = calibrate(
        doublet,
        seam,
        scopes,
        sums,
        (CLAIMED, f"left {MIN_LENGTH}+", MODULUS, RESIDUE),
        args.trials,
        rng,
    )
    lowest = sorted(family(doublet, scopes, sums))[:3]
    print(
        f"  the cell ranks {rank} of {size} by how low it is (p = {target_p:.4f}); the three lowest:"
    )
    for p, name, scope_name, modulus, r in lowest:
        print(f"    {name}, {scope_name}, sum = {r} mod {modulus}: p = {p:.4f}")
    print(
        f"  a shuffle holds a cell at least that low in {reach:.3f} of {args.trials} runs (median lowest p {median:.4f})"
    )

    print(
        "\n3. REPLICATION inside words: sum of the word through the first rune of the pair"
    )
    within_long = cell(doublet, ~seam & long_left, claimed, RESIDUE)
    within_all = cell(doublet, ~seam, claimed, RESIDUE)
    show(f"{MIN_LENGTH}+ runes so far, sum = {RESIDUE} mod {MODULUS}", within_long)
    show(f"any, sum = {RESIDUE} mod {MODULUS}", within_all)
    seam_ratio = (seam_cell[0] / seam_cell[1]) / (seam_cell[2] / seam_cell[3])
    for label, c in ((f"{MIN_LENGTH}+ so far", within_long), ("any", within_all)):
        share = c[1] / (c[1] + c[3])
        expected_share = seam_ratio * share / (seam_ratio * share + 1 - share)
        tail = float(sps.binom.sf(c[0] - 1, c[0] + c[2], expected_share))
        print(
            f"    if the seam's ratio {seam_ratio:.2f} held here ({label}): {(c[0] + c[2]) * expected_share:.1f} expected, "
            f"{c[0]} seen, P(this many or more) = {tail:.4f}"
        )
    within_scopes = {f"left {MIN_LENGTH}+": ~seam & long_left, "any left": ~seam}
    w_rank, w_size, w_p, w_reach, _ = calibrate(
        doublet,
        ~seam,
        within_scopes,
        {CLAIMED: sums[CLAIMED]},
        (CLAIMED, f"left {MIN_LENGTH}+", MODULUS, RESIDUE),
        max(200, args.trials // 4),
        rng,
    )
    print(
        f"  among moduli {MODULI.start}-{MODULI.stop - 1} inside words the cell ranks {w_rank} of {w_size} (p = {w_p:.4f})"
    )

    print("\nVERDICT")
    true_text = (
        "true"
        if seam_cell[0] / seam_cell[1] < seam_cell[2] / seam_cell[3]
        else "not true"
    )
    print(
        f"  The observation is {true_text} under {CLAIMED}: {seam_cell[0]}/{seam_cell[1]} against {seam_cell[2]}/{seam_cell[3]}, "
        f"ratio {seam_ratio:.2f}, p = {seam_cell[4]:.3f} for that one cell."
    )
    selected = (
        "is what a scan of this size produces by chance"
        if reach > ALPHA
        else "is rarer than a scan of this size produces"
    )
    print(
        f"  As one cell of {size} it {selected} (rank {rank}; a shuffle matches it in {reach:.2f} of runs)."
    )
    same_way = within_long[0] / within_long[1] < within_long[2] / within_long[3]
    replicated = within_long[4] < ALPHA or within_all[4] < ALPHA
    print(
        f"  Inside words the rate leans {'the same way' if same_way else 'the other way'} "
        f"(ratio {(within_long[0] / within_long[1]) / (within_long[2] / within_long[3]):.2f} at {MIN_LENGTH}+ runes, "
        f"{(within_all[0] / within_all[1]) / (within_all[2] / within_all[3]):.2f} overall) and "
        f"{'replicates' if replicated else 'does not reach significance'} (p = {within_long[4]:.2f} and {within_all[4]:.2f})."
    )


def last_runes(
    words: list[list[int]], seam: np.ndarray, so_far: np.ndarray
) -> list[int]:
    """For every pair, the index value of the first rune of the pair (the word's last at a seam)."""
    values = NUMBERINGS[CLAIMED]
    out = []
    for k, word in enumerate(words):
        for j, rune in enumerate(word, start=1):
            if j < len(word) or k + 1 < len(words):
                out.append(values[rune])
    assert len(out) == len(seam) == len(so_far)
    return out


if __name__ == "__main__":
    main()
