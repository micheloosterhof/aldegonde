# ABOUTME: Length of the word before (and after) each seam doublet, and the even/odd position
# ABOUTME: of doublets inside a word, each against the opportunities that exist for it.
"""Two questions about where the doublets sit.

1. A seam doublet is the last rune of word w equal to the first rune of word w+1. How
   long is word w? A seam after a word of length L exists once per such word, so the
   denominator for length L is the number of seams whose left word has L runes.

2. A within-word doublet occupies positions (j, j+1), counted from 1. Is its second rune
   more often at an even or an odd position? The pair (j, j+1) exists only in words of
   more than j runes, so the denominator is the number of adjacent pairs at that j.
   The same is asked counting from the end of the word, and for the position in the
   whole stream.

Null, everywhere: the doublet flags are shuffled over the opportunities. That keeps the
doublet count, every boundary and every word length, and destroys only the link between
"is a doublet" and "where". It is the hypergeometric null, so Fisher's test and the
chi-square trend test are exact or near-exact for it; the heterogeneity tables with thin
cells are tested by Monte Carlo over the same shuffle.

Several splits are read off one small set of doublets, so they are a family. The script
prints the smallest p and its Bonferroni correction, and the verdict is taken from the
corrected value.

    python experiments/seam_doublet_prev_length_and_parity.py [--trials 20000]
"""

from __future__ import annotations

import argparse
import random
import sys
from collections import Counter
from pathlib import Path

from scipy import stats

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "experiments"))

import lp_corpus  # noqa: E402

LENGTH_CAP = 9
ALPHA = 0.05
SEED = 3301


def seams(words: list[list[int]]) -> list[tuple[int, int, bool]]:
    """(length of left word, length of right word, is a doublet) for every seam."""
    return [
        (len(a), len(b), a[-1] == b[0]) for a, b in zip(words, words[1:], strict=False)
    ]


def within_pairs(words: list[list[int]]) -> list[tuple[int, int, bool]]:
    """(position j of the first rune from 1, word length, is a doublet) per adjacent pair."""
    return [(j, len(w), w[j - 1] == w[j]) for w in words for j in range(1, len(w))]


def chi2_stat(table: dict[int, tuple[int, int]]) -> float:
    """Pearson chi-square of hits against opportunities, one rate for all cells."""
    hits = sum(h for h, _ in table.values())
    total = sum(n for _, n in table.values())
    rate = hits / total
    return sum(
        (h - n * rate) ** 2 / (n * rate)
        + ((n - h) - n * (1 - rate)) ** 2 / (n * (1 - rate))
        for h, n in table.values()
        if n
    )


def tabulate(keys: list[int], flags: list[bool]) -> dict[int, tuple[int, int]]:
    """Hits and opportunities per key."""
    n = Counter(keys)
    h = Counter(k for k, f in zip(keys, flags, strict=True) if f)
    return {k: (h[k], n[k]) for k in sorted(n)}


def shuffle_p(
    keys: list[int], flags: list[bool], trials: int, rng: random.Random
) -> float:
    """Monte Carlo p of the heterogeneity chi-square under shuffled doublet flags."""
    observed = chi2_stat(tabulate(keys, flags))
    shuffled = list(flags)
    reach = 0
    for _ in range(trials):
        rng.shuffle(shuffled)
        if chi2_stat(tabulate(keys, shuffled)) >= observed - 1e-12:
            reach += 1
    return (reach + 1) / (trials + 1)


def print_table(title: str, table: dict[int, tuple[int, int]], label: str) -> None:
    """One row per key: hits, opportunities, rate, expected hits, binomial two-sided p."""
    hits = sum(h for h, _ in table.values())
    total = sum(n for _, n in table.values())
    rate = hits / total
    print(f"\n{title}")
    print(
        f"  {label:>8} {'doublets':>8} {'of':>6} {'rate':>8} {'expected':>9} {'p(cell)':>8}"
    )
    for k, (h, n) in table.items():
        p = stats.binomtest(h, n, rate).pvalue if n else float("nan")
        shown = f"{k}+" if k == LENGTH_CAP and label.startswith("len") else str(k)
        print(f"  {shown:>8} {h:>8} {n:>6} {h / n:>8.4f} {n * rate:>9.2f} {p:>8.3f}")
    print(f"  {'all':>8} {hits:>8} {total:>6} {rate:>8.4f}")


def two_way(
    flags: list[bool], group: list[bool]
) -> tuple[int, int, int, int, float, float]:
    """Hits and opportunities in the two groups, odds ratio and Fisher p."""
    h1 = sum(1 for f, g in zip(flags, group, strict=True) if f and g)
    n1 = sum(group)
    h0 = sum(flags) - h1
    n0 = len(group) - n1
    odds, p = stats.fisher_exact([[h1, n1 - h1], [h0, n0 - h0]])
    return h1, n1, h0, n0, float(odds), float(p)


def detectable_ratio(
    n1: int, n0: int, hits: int, rng: random.Random, runs: int = 400
) -> float:
    """Smallest rate ratio group1/group0 that Fisher catches at ALPHA in 80% of draws.

    The total number of doublets is held at `hits`; each one falls in group 1 with the
    probability that the ratio and the two opportunity counts imply.
    """
    ratio = 1.0
    while ratio < 20:
        ratio += 0.25
        share = ratio * n1 / (ratio * n1 + n0)
        caught = 0
        for _ in range(runs):
            h1 = sum(1 for _ in range(hits) if rng.random() < share)
            h1 = min(h1, n1)
            h0 = hits - h1
            if stats.fisher_exact([[h1, n1 - h1], [h0, n0 - h0]])[1] < ALPHA:
                caught += 1
        if caught / runs >= 0.8:
            return ratio
    return float("inf")


def report(*, join_pages: bool, trials: int) -> None:
    """Both questions on one tokenization."""
    rng = random.Random(SEED)
    tok = lp_corpus.load_tokenized(join_pages=join_pages)
    words = tok.words()
    family: list[tuple[str, float]] = []

    print("=" * 78)
    print(f"join_pages={join_pages}: {len(tok.stream)} runes, {len(words)} words")
    print("=" * 78)

    # ---- 1. seam doublets by the length of the word before ----
    sm = seams(words)
    flags = [d for _, _, d in sm]
    prev = [min(a, LENGTH_CAP) for a, _, _ in sm]
    nxt = [min(b, LENGTH_CAP) for _, b, _ in sm]
    n_seam = sum(flags)
    print(
        f"\n1. SEAM DOUBLETS: {n_seam} in {len(sm)} seams, rate {n_seam / len(sm):.4f}"
    )

    raw_prev = sorted(a for a, _, d in sm if d)
    raw_next = sorted(b for _, b, d in sm if d)
    print(f"  lengths of the word before, sorted: {raw_prev}")
    print(f"  lengths of the word after,  sorted: {raw_next}")
    all_prev = [a for a, _, _ in sm]
    all_next = [b for _, b, _ in sm]
    mean_prev = sum(raw_prev) / n_seam
    mean_next = sum(raw_next) / n_seam
    print(
        f"  mean length before a seam doublet {mean_prev:.2f}, before any seam "
        f"{sum(all_prev) / len(sm):.2f}; after {mean_next:.2f} against {sum(all_next) / len(sm):.2f}"
    )

    for name, keys, raw in (("before", prev, all_prev), ("after", nxt, all_next)):
        table = tabulate(keys, flags)
        print_table(
            f"  by length of the word {name} (lengths {LENGTH_CAP}+ pooled)",
            table,
            "length",
        )
        p_het = shuffle_p(keys, flags, trials, rng)
        hit_lengths = [r for r, f in zip(raw, flags, strict=True) if f]
        miss_lengths = [r for r, f in zip(raw, flags, strict=True) if not f]
        p_mw = float(stats.mannwhitneyu(hit_lengths, miss_lengths).pvalue)
        print(
            f"  heterogeneity over lengths: chi2 {chi2_stat(table):.2f}, shuffle p = {p_het:.3f}"
        )
        print(f"  trend (Mann-Whitney, doublet seams against the rest): p = {p_mw:.3f}")
        family += [(f"seam/{name}/heterogeneity", p_het), (f"seam/{name}/trend", p_mw)]

        h1, n1, h0, n0, odds, p = two_way(flags, [r % 2 == 0 for r in raw])
        print(
            f"  parity of the length {name}: even {h1}/{n1} = {h1 / n1:.4f}, "
            f"odd {h0}/{n0} = {h0 / n0:.4f}, odds ratio {odds:.2f}, Fisher p = {p:.3f}"
        )
        family.append((f"seam/{name}/parity", p))
        if name == "before":
            need = detectable_ratio(n1, n0, n_seam, rng)
            print(
                f"    power: a rate ratio of {need:.2f} or its inverse is caught 80% of the time"
            )

        table5 = tabulate([r % 5 for r in raw], flags)
        print_table(f"  by length of the word {name}, mod 5", table5, "L mod 5")
        p5 = shuffle_p([r % 5 for r in raw], flags, trials, rng)
        print(f"  heterogeneity mod 5: shuffle p = {p5:.3f}")
        family.append((f"seam/{name}/mod5", p5))

    same = [a == b for a, b, _ in sm]
    h1, n1, h0, n0, odds, p = two_way(flags, same)
    print(
        f"\n  equal-length neighbours: {h1}/{n1} = {h1 / n1:.4f} against "
        f"{h0}/{n0} = {h0 / n0:.4f}, odds ratio {odds:.2f}, Fisher p = {p:.3f}"
    )
    family.append(("seam/equal lengths", p))

    closing = Counter(tok.closing[w] or "end" for w, (_, _, d) in enumerate(sm) if d)
    every = Counter(tok.closing[w] or "end" for w in range(len(sm)))
    print(
        "  separator at the seam, doublets / seams: "
        + ", ".join(
            f"{c!r} {closing[c]}/{every[c]}"
            for c in sorted(every, key=lambda c: -every[c])
        )
    )

    # ---- 2. within-word doublets by parity of position ----
    pairs = within_pairs(words)
    wflags = [d for _, _, d in pairs]
    n_in = sum(wflags)
    print(
        f"\n2. WITHIN-WORD DOUBLETS: {n_in} in {len(pairs)} adjacent pairs, rate {n_in / len(pairs):.4f}"
    )

    second = [min(j + 1, LENGTH_CAP) for j, _, _ in pairs]
    table = tabulate(second, wflags)
    print_table(
        f"  by position of the SECOND rune from the word start ({LENGTH_CAP}+ pooled)",
        table,
        "pos",
    )
    p_het = shuffle_p(second, wflags, trials, rng)
    print(f"  heterogeneity over positions: shuffle p = {p_het:.3f}")
    family.append(("within/position", p_het))

    h1, n1, h0, n0, odds, p = two_way(wflags, [(j + 1) % 2 == 0 for j, _, _ in pairs])
    print(
        f"  second rune at an EVEN position (pairs 1-2, 3-4, ...): {h1}/{n1} = {h1 / n1:.4f}\n"
        f"  second rune at an ODD position  (pairs 2-3, 4-5, ...): {h0}/{n0} = {h0 / n0:.4f}\n"
        f"  odds ratio even/odd {odds:.2f}, Fisher p = {p:.3f}"
    )
    family.append(("within/parity from start", p))
    need = detectable_ratio(n1, n0, n_in, rng)
    print(
        f"    power: a rate ratio of {need:.2f} or its inverse is caught 80% of the time"
    )

    print("  the same split inside each word-length class:")
    cmh: list[list[list[int]]] = []
    for lo, hi in ((2, 3), (4, 5), (6, 7), (8, 99)):
        sel = [(j, d) for j, length, d in pairs if lo <= length <= hi]
        e_h = sum(1 for j, d in sel if d and (j + 1) % 2 == 0)
        e_n = sum(1 for j, _ in sel if (j + 1) % 2 == 0)
        o_h = sum(1 for j, d in sel if d and (j + 1) % 2 == 1)
        o_n = len(sel) - e_n
        cmh.append([[e_h, e_n - e_h], [o_h, o_n - o_h]])
        o_rate = f"{o_h / o_n:.4f}" if o_n else "   -  "
        print(
            f"    length {lo}-{min(hi, 14):<2}: even {e_h:>2}/{e_n:<5} {e_h / e_n:.4f}   odd {o_h:>2}/{o_n:<5} {o_rate}"
        )
    num = sum(t[0][0] * t[1][1] / sum(map(sum, t)) for t in cmh)
    den = sum(t[0][1] * t[1][0] / sum(map(sum, t)) for t in cmh)
    print(
        f"    Mantel-Haenszel pooled odds ratio even/odd, stratified by length: {num / den:.2f}"
    )

    h1, n1, h0, n0, odds, p = two_way(
        wflags, [(length - j) % 2 == 0 for j, length, _ in pairs]
    )
    print(
        f"  counted from the word END, second rune even from the end: {h1}/{n1} = {h1 / n1:.4f}, "
        f"odd: {h0}/{n0} = {h0 / n0:.4f}, odds ratio {odds:.2f}, Fisher p = {p:.3f}"
    )
    family.append(("within/parity from end", p))

    h1, n1, h0, n0, odds, p = two_way(
        wflags, [length % 2 == 0 for _, length, _ in pairs]
    )
    print(
        f"  host word of EVEN length: {h1}/{n1} = {h1 / n1:.4f}, odd length: "
        f"{h0}/{n0} = {h0 / n0:.4f}, odds ratio {odds:.2f}, Fisher p = {p:.3f}"
    )
    family.append(("within/host length parity", p))

    # ---- all doublets by parity of the position in the stream ----
    stream = tok.stream
    sflags = [stream[i] == stream[i + 1] for i in range(len(stream) - 1)]
    h1, n1, h0, n0, odds, p = two_way(
        sflags, [(i + 2) % 2 == 0 for i in range(len(sflags))]
    )
    print(
        f"\n3. ALL {sum(sflags)} DOUBLETS by position in the whole stream (from 1): second rune even "
        f"{h1}/{n1}, odd {h0}/{n0}, odds ratio {odds:.2f}, Fisher p = {p:.3f}"
    )
    family.append(("stream parity", p))

    # ---- verdict ----
    family.sort(key=lambda t: t[1])
    name, p_min = family[0]
    corrected = min(1.0, p_min * len(family))
    print(
        f"\nFAMILY: {len(family)} tests. Smallest p = {p_min:.3f} ({name}); Bonferroni {corrected:.3f}."
    )
    below = [f"{n} (p = {p:.3f})" for n, p in family if p < ALPHA]
    print("  uncorrected p < 0.05: " + ("; ".join(below) if below else "none"))
    if corrected < ALPHA:
        print(f"  VERDICT: {name} survives the family correction.")
    else:
        print(
            "  VERDICT: no split survives the family correction; the doublets follow the opportunities."
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--trials", type=int, default=20000)
    args = parser.parse_args()
    for join_pages in (False, True):
        report(join_pages=join_pages, trials=args.trials)
        print()


if __name__ == "__main__":
    main()
