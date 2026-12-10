# ABOUTME: Re-tests the two leans of seam_doublet_prev_length_and_parity.py -- seam doublets after
# ABOUTME: long words, doublets ending on odd positions -- for robustness, origin and consequences.
"""Do the two doublet leans hold up, and what follows if they do.

`seam_doublet_prev_length_and_parity.py` found two uncorrected leans:

  A. seam doublets follow long words more often than short ones;
  B. a doublet's second rune sits at an odd position in its word more often than an even.

Neither survived a Bonferroni correction over that script's fourteen splits. This script
asks the questions a second look owes:

  1. Is each lean robust -- to the test statistic, to stratifying by section, to dropping
     any one section, to cutting the body in half?
  2. What is the family-wise p when the fourteen splits are calibrated jointly by the same
     shuffle, which Bonferroni over correlated tests overstates?
  3. Is either lean a property of plaintext? The author's solved pages and English prose
     in runeglish are measured the same way.
  4. Does the parity show in anything but the doublet rate -- the choice of clock, other
     moduli, unigrams, the pair table, other lags? A cipher that treats odd and even
     positions differently should show it there with far more data than 63 doublets.
  5. How does the seam rate after long words compare with chance, 1/29, and with the rate
     inside words?

Nulls. Every test shuffles the doublet flags over the opportunities that exist (all seams;
all within-word adjacent pairs), which keeps the doublet counts, every boundary and every
word length and destroys only the link between "is a doublet" and "where". The stratified
versions shuffle inside each section, so a section with a higher rate cannot pose as a
position effect. The exact placement test conditions on the host word itself: each doublet
is placed uniformly over the adjacent pairs of the word it is in.

Planted control. The tests of item 4 are run on prose enciphered by a digraphic
substitution that restarts at every word, a cipher that does treat the two parities
differently, to show they can see one. They cannot see a parity difference that leaves
both classes flat; the script says so where it reports them.

    python experiments/do_the_doublet_leans_hold_up.py [--trials 5000]
"""

from __future__ import annotations

import argparse
import math
import sys
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

import numpy as np
from scipy import stats as sps

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "experiments"))

import lp_corpus  # noqa: E402
import lp_plaintext_register  # noqa: E402
from ea_direction_test import PROSE_CACHE, PROSE_URL, prose_words  # noqa: E402

from aldegonde import c3301  # noqa: E402
from aldegonde.stats import rate_uniformity, wilson_interval  # noqa: E402

N = lp_corpus.N
ALPHA = 0.05
SEED = 3301
LONG = 8  # "long word" in the rate tables; the tests themselves use no threshold
LENGTH_CLASSES = ((1, 4), (5, 7), (LONG, 99))
PLANTS = 10


# ---------------------------------------------------------------- corpus views


class Body:
    """The clean corpus as arrays over adjacent pairs and over seams."""

    def __init__(self, *, join_pages: bool = False) -> None:
        tok = lp_corpus.load_tokenized(join_pages=join_pages)
        self.words = tok.words()
        stream = np.array(tok.stream)
        word = np.array(tok.word)
        section = np.array(tok.section)
        line = np.array(tok.line)
        length = np.array([len(w) for w in self.words])
        position = np.ones(len(stream), dtype=int)
        for i in range(1, len(stream)):
            position[i] = 1 if word[i] != word[i - 1] else position[i - 1] + 1

        second = np.arange(1, len(stream))  # index of the second rune of each pair
        same_word = word[second] == word[second - 1]
        doublet = stream[second] == stream[second - 1]
        self.n_runes = len(stream)

        # within-word adjacent pairs
        inside = second[same_word]
        self.in_doublet = doublet[same_word]
        self.in_position = position[inside]  # position of the second rune, from 1
        self.in_length = length[word[inside]]
        self.in_section = section[inside]
        self.in_first_half = inside < len(stream) // 2

        # seams
        seam = second[~same_word]
        self.seam_doublet = doublet[~same_word]
        self.seam_prev = length[word[seam - 1]]
        self.seam_next = length[word[seam]]
        self.seam_section = section[seam - 1]
        self.seam_first_half = seam < len(stream) // 2
        first_line = np.zeros(len(self.words), dtype=int)
        last_line = np.zeros(len(self.words), dtype=int)
        first_line[word[::-1]] = line[::-1]
        last_line[word] = line
        self.seam_prev_wraps = (first_line != last_line)[word[seam - 1]]

        # every adjacent pair, for the clock family
        self.all_doublet = doublet
        self.all_same_word = same_word
        self.all_new_line = line[second] != line[second - 1]
        self.all_new_section = section[second] != section[second - 1]
        self.all_new_page = np.array(tok.page)[second] != np.array(tok.page)[second - 1]
        closing = np.array([c if c else "end" for c in tok.closing])
        plain = sorted(Counter(closing).items(), key=lambda t: -t[1])[0][0]
        self.all_new_sentence = ~same_word & (closing[word[second - 1]] != plain)


def shuffled(
    flags: np.ndarray, strata: np.ndarray | None, rng: np.random.Generator
) -> np.ndarray:
    """The flags permuted, inside each stratum when strata are given."""
    if strata is None:
        return rng.permutation(flags)
    out = flags.copy()
    for value in np.unique(strata):
        mask = strata == value
        out[mask] = rng.permutation(flags[mask])
    return out


def shuffle_test(
    statistic,
    flags: np.ndarray,
    strata: np.ndarray | None,
    trials: int,
    rng: np.random.Generator,
) -> tuple[float, float, float, float]:
    """Observed statistic, null mean, null sd and two-sided Monte Carlo p."""
    observed = float(statistic(flags))
    null = np.array([statistic(shuffled(flags, strata, rng)) for _ in range(trials)])
    centre = null.mean()
    reach = int(np.sum(np.abs(null - centre) >= abs(observed - centre) - 1e-12))
    return observed, float(centre), float(null.std()), (reach + 1) / (trials + 1)


def mc(p: float, trials: int) -> str:
    """A Monte Carlo p with its binomial standard error."""
    return f"{p:.4f} +- {math.sqrt(p * (1 - p) / trials):.4f}"


def fisher(hits_a: int, n_a: int, hits_b: int, n_b: int) -> tuple[float, float]:
    """Odds ratio a/b and two-sided Fisher p for two rates."""
    odds, p = sps.fisher_exact([[hits_a, n_a - hits_a], [hits_b, n_b - hits_b]])
    return float(odds), float(p)


def split(flags: np.ndarray, group: np.ndarray) -> tuple[int, int, int, int]:
    """Hits and opportunities inside the group, then outside it."""
    return (
        int(flags[group].sum()),
        int(group.sum()),
        int(flags[~group].sum()),
        int((~group).sum()),
    )


# ---------------------------------------------------------------- A. the seam


def seam_checks(body: Body, trials: int, rng: np.random.Generator) -> dict[str, float]:
    """Lean A: seam doublets after long words."""
    flags, prev, nxt = body.seam_doublet, body.seam_prev, body.seam_next
    print(
        f"\nA. SEAM DOUBLETS AND THE LENGTH OF THE WORD BEFORE ({flags.sum()} in {len(flags)} seams)"
    )

    def mean_prev(f: np.ndarray) -> float:
        return float(prev[f].mean())

    out: dict[str, float] = {}
    for label, strata in (
        ("flags shuffled over all seams", None),
        ("inside each section", body.seam_section),
    ):
        obs, centre, sd, p = shuffle_test(mean_prev, flags, strata, trials, rng)
        print(
            f"  mean length before: {obs:.2f} against {centre:.2f} +- {sd:.2f} ({label}), p = {mc(p, trials)}"
        )
        out["stratified" if strata is not None else "plain"] = p
    p_mw = float(sps.mannwhitneyu(prev[flags], prev[~flags]).pvalue)
    out["mann_whitney"] = p_mw
    print(f"  rank test (Mann-Whitney, no threshold, outlier-proof): p = {p_mw:.4f}")

    common = np.array([Counter(prev.tolist())[length] for length in prev.tolist()])
    out["frequency"] = float(sps.mannwhitneyu(common[flags], common[~flags]).pvalue)
    print(
        f"  the same rank test on how COMMON the length before is (seams sharing that length): "
        f"{common[flags].mean():.0f} against {common.mean():.0f}, p = {out['frequency']:.4f}; "
        f"length and rarity move together above 3 runes, so this is the same lean read another way"
    )

    def mean_next(f: np.ndarray) -> float:
        return float(nxt[f].mean())

    obs, centre, sd, p = shuffle_test(mean_next, flags, None, trials, rng)
    print(
        f"  mean length AFTER:  {obs:.2f} against {centre:.2f} +- {sd:.2f}, p = {mc(p, trials)}"
    )
    out["after"] = p

    drops = []
    for section in np.unique(body.seam_section):
        keep = body.seam_section != section
        if flags[keep].sum() == flags.sum():
            continue
        drops.append(
            float(sps.mannwhitneyu(prev[keep & flags], prev[keep & ~flags]).pvalue)
        )
    out["worst_drop"] = max(drops)
    print(
        f"  dropping any one section that holds a seam doublet: rank p from {min(drops):.3f} to {max(drops):.3f}"
    )

    means = []
    for half, name in ((True, "first half"), (False, "second half")):
        m = body.seam_first_half == half
        p_half = float(sps.mannwhitneyu(prev[m & flags], prev[m & ~flags]).pvalue)
        means.append(float(prev[m & flags].mean() - prev[m].mean()))
        print(
            f"  {name}: {int(flags[m].sum())} doublets, mean before {prev[m & flags].mean():.2f} "
            f"against {prev[m].mean():.2f}, rank p = {p_half:.3f}"
        )
    out["halves_agree"] = float(means[0] > 0 and means[1] > 0)

    print(
        "\n  rate by length class of the word before, against chance 1/29 and the within-word rate:"
    )
    inside_hits, inside_n = int(body.in_doublet.sum()), len(body.in_doublet)
    print(f"    within words: {inside_hits}/{inside_n} = {inside_hits / inside_n:.4f}")
    for lo, hi in LENGTH_CLASSES:
        m = (prev >= lo) & (prev <= hi)
        h, n = int(flags[m].sum()), int(m.sum())
        ci = wilson_interval(h, n)
        p_chance = float(sps.binomtest(h, n, 1 / N).pvalue)
        _, p_inside = fisher(h, n, inside_hits, inside_n)
        hi_text = f"{hi}" if hi < 99 else "+"
        print(
            f"    before {lo}-{hi_text:<2}: {h:>2}/{n:<5} = {h / n:.4f} [{ci.low:.4f}, {ci.high:.4f}]  "
            f"x{h / n * N:.2f} of chance (p = {p_chance:.4f}); against within-word p = {p_inside:.4f}"
        )
        if lo == LONG:
            out["long_vs_chance"] = p_chance
            out["long_vs_inside"] = p_inside
            out["long_rate_ratio"] = h / n * N

    print(
        "  the same length classes INSIDE words (is it long words, or the seam after them?):"
    )
    for lo, hi in LENGTH_CLASSES:
        m = (body.in_length >= lo) & (body.in_length <= hi)
        last = m & (body.in_position == body.in_length)
        hi_text = f"{hi}" if hi < 99 else "+"
        print(
            f"    host {lo}-{hi_text:<2}: all pairs {int(body.in_doublet[m].sum())}/{int(m.sum())} = "
            f"{body.in_doublet[m].mean():.4f}; final pair only {int(body.in_doublet[last].sum())}/{int(last.sum())} = "
            f"{body.in_doublet[last].mean():.4f}"
        )
    host = body.in_length >= LONG
    final = host & (body.in_position == body.in_length)
    after_long = split(flags, prev >= LONG)[:2]
    _, out["seam_vs_long_inside"] = fisher(
        *after_long, int(body.in_doublet[host].sum()), int(host.sum())
    )
    _, out["seam_vs_final_pair"] = fisher(
        *after_long, int(body.in_doublet[final].sum()), int(final.sum())
    )
    print(
        f"    seam after a word of {LONG}+ against every pair inside such words: Fisher p = "
        f"{out['seam_vs_long_inside']:.4f}; against their final pair only: p = {out['seam_vs_final_pair']:.4f}"
    )

    long_prev = prev >= LONG
    wraps = body.seam_prev_wraps
    print(
        f"  sanity, line wraps: {int(wraps[long_prev].sum())}/{int(long_prev.sum())} words of {LONG}+ span a wrap; "
        f"of those before a seam doublet {int(wraps[long_prev & flags].sum())}/{int((long_prev & flags).sum())}"
    )
    return out


# ---------------------------------------------------------------- B. the parity


def placement_test(body: Body) -> tuple[int, float, float, float]:
    """Exact test: each doublet placed uniformly over its own word's adjacent pairs."""
    lengths = body.in_length[body.in_doublet]
    probs = [
        (length - 1) // 2 / (length - 1) for length in lengths
    ]  # odd positions 3, 5, ...
    dist = np.array([1.0])
    for p in probs:
        dist = np.convolve(dist, [1 - p, p])
    hits = int((body.in_position[body.in_doublet] % 2 == 1).sum())
    two_sided = float(dist[dist <= dist[hits] * (1 + 1e-9)].sum())
    sd = math.sqrt(sum(p * (1 - p) for p in probs))
    return hits, float(sum(probs)), sd, two_sided


def clock_family(body: Body) -> list[tuple[float, str, tuple[int, int, int, int]]]:
    """Parity of the second rune's count under clocks that reset at different units."""
    resets = {
        "word": ~body.all_same_word,
        "sentence mark": body.all_new_sentence,
        "line": body.all_new_line,
        "page": body.all_new_page,
        "section": body.all_new_section,
        "never": np.zeros(len(body.all_doublet), dtype=bool),
    }
    results = []
    for name, reset in resets.items():
        for separator_steps in (0, 1):
            if name == "word" and separator_steps:
                continue
            count = np.empty(len(reset) + 1, dtype=int)
            count[0] = 1
            for k in range(len(reset)):
                if reset[k]:
                    count[k + 1] = 1
                else:
                    count[k + 1] = (
                        count[k] + 1 + (separator_steps and not body.all_same_word[k])
                    )
            odd = count[1:] % 2 == 1
            cells = split(body.all_doublet, odd)
            _, p = fisher(*cells)
            label = f"reset at {name}" + (
                ", separator counts as a step" if separator_steps else ""
            )
            results.append((p, label, cells))
    return results


def parity_checks(
    body: Body, trials: int, rng: np.random.Generator
) -> dict[str, float]:
    """Lean B: the second rune of a within-word doublet at odd against even positions."""
    flags = body.in_doublet
    odd = body.in_position % 2 == 1
    print(
        f"\nB. WITHIN-WORD DOUBLETS AND THE PARITY OF THE SECOND RUNE ({flags.sum()} in {len(flags)} pairs)"
    )
    out: dict[str, float] = {}

    oh, on, eh, en = split(flags, odd)
    odds, p = fisher(oh, on, eh, en)
    out["fisher"] = p
    print(
        f"  odd {oh}/{on} = {oh / on:.4f}, even {eh}/{en} = {eh / en:.4f}, odds ratio odd/even {odds:.2f}, Fisher p = {p:.4f}"
    )

    hits, expected, sd, p_exact = placement_test(body)
    out["placement"] = p_exact
    print(
        f"  exact placement inside the host word: {hits} odd against {expected:.2f} +- {sd:.2f}, "
        f"two-sided p = {p_exact:.4f}"
    )

    def odd_count(f: np.ndarray) -> float:
        return float((f & odd).sum())

    strata = body.in_section * 100 + np.minimum(body.in_length, 99)
    obs, centre, sd, p = shuffle_test(odd_count, flags, strata, trials, rng)
    out["stratified"] = p
    print(
        f"  shuffled inside section x host length: {obs:.0f} against {centre:.2f} +- {sd:.2f}, p = {mc(p, trials)}"
    )

    drops = []
    for section in np.unique(body.in_section):
        keep = body.in_section != section
        if flags[keep].sum() == flags.sum():
            continue
        drops.append(fisher(*split(flags[keep], odd[keep])))
    out["worst_drop"] = max(p for _, p in drops)
    print(
        f"  dropping any one section that holds a doublet: odds ratio {min(o for o, _ in drops):.2f} to "
        f"{max(o for o, _ in drops):.2f}, p from {min(p for _, p in drops):.3f} to {max(p for _, p in drops):.3f}"
    )

    logs = []
    for half, name in ((True, "first half"), (False, "second half")):
        m = body.in_first_half == half
        cells = split(flags[m], odd[m])
        odds_half, p_half = fisher(*cells)
        a, na, b, nb = cells
        logs.append(
            (
                math.log(odds_half),
                math.sqrt(1 / a + 1 / (na - a) + 1 / b + 1 / (nb - b)),
            )
        )
        print(
            f"  {name}: odd {a}/{na}, even {b}/{nb}, odds ratio {odds_half:.2f}, p = {p_half:.3f}"
        )
    z = (logs[0][0] - logs[1][0]) / math.hypot(logs[0][1], logs[1][1])
    out["halves_p"] = float(2 * sps.norm.sf(abs(z)))
    out["second_half_odds"] = math.exp(logs[1][0])
    print(f"  do the halves differ: z = {z:+.2f}, p = {out['halves_p']:.3f}")

    print("\n  which modulus: rate by (position of second rune) mod m, seams left out")
    moduli = {}
    for m in range(2, 9):
        bins = {
            r: (
                int((body.in_position % m == r).sum()),
                int(flags[body.in_position % m == r].sum()),
            )
            for r in range(m)
        }
        moduli[m] = rate_uniformity(bins)
        print(
            f"    m = {m}: chi2 {moduli[m].chi2:5.2f} on {moduli[m].df} df, p = {moduli[m].p:.3f}"
        )
    best_m = min(moduli, key=lambda m: moduli[m].p)
    out["best_modulus"] = float(best_m)
    out["modulus_bonferroni"] = min(1.0, moduli[best_m].p * len(moduli))
    print(
        f"    best is m = {best_m}; Bonferroni over {len(moduli)} moduli p = {out['modulus_bonferroni']:.3f}"
    )

    print(
        "\n  which clock: parity of the second rune's count, every doublet, seams included"
    )
    family = sorted(clock_family(body))
    for p_clock, label, (a, na, b, nb) in family:
        print(
            f"    {label:<48} odd {a:>2}/{na:<5} even {b:>2}/{nb:<5} p = {p_clock:.3f}"
        )
    out["clock_best_is_word"] = float(family[0][1] == "reset at word")
    out["clock_bonferroni"] = min(1.0, family[0][0] * len(family))
    print(
        f"    best: {family[0][1]}; Bonferroni over {len(family)} clocks p = {out['clock_bonferroni']:.3f}"
    )
    return out


# ---------------------------------------------------------------- family calibration


def fourteen(
    body: Body, seam_flags: np.ndarray, in_flags: np.ndarray, all_flags: np.ndarray
) -> list[float]:
    """Analytic p of each of the first script's fourteen splits, for given doublet flags."""
    ps: list[float] = []
    for lengths in (body.seam_prev, body.seam_next):
        capped = np.minimum(lengths, 9)
        ps.append(
            rate_uniformity(
                {
                    k: (int((capped == k).sum()), int(seam_flags[capped == k].sum()))
                    for k in range(1, 10)
                }
            ).p
        )
        ps.append(
            float(sps.mannwhitneyu(lengths[seam_flags], lengths[~seam_flags]).pvalue)
        )
        ps.append(fisher(*split(seam_flags, lengths % 2 == 0))[1])
        ps.append(
            rate_uniformity(
                {
                    k: (
                        int((lengths % 5 == k).sum()),
                        int(seam_flags[lengths % 5 == k].sum()),
                    )
                    for k in range(5)
                }
            ).p
        )
    ps.append(fisher(*split(seam_flags, body.seam_prev == body.seam_next))[1])
    capped = np.minimum(body.in_position, 9)
    ps.append(
        rate_uniformity(
            {
                k: (int((capped == k).sum()), int(in_flags[capped == k].sum()))
                for k in range(2, 10)
            }
        ).p
    )
    ps.append(fisher(*split(in_flags, body.in_position % 2 == 0))[1])
    ps.append(fisher(*split(in_flags, (body.in_length - body.in_position) % 2 == 1))[1])
    ps.append(fisher(*split(in_flags, body.in_length % 2 == 0))[1])
    ps.append(fisher(*split(all_flags, np.arange(len(all_flags)) % 2 == 0))[1])
    return ps


def family_calibration(
    body: Body, trials: int, rng: np.random.Generator
) -> tuple[float, float]:
    """Family-wise p of the smallest of the fourteen p values, by joint shuffle."""
    observed = fourteen(body, body.seam_doublet, body.in_doublet, body.all_doublet)
    smallest = min(observed)
    reach = 0
    for _ in range(trials):
        seam_flags = rng.permutation(body.seam_doublet)
        in_flags = rng.permutation(body.in_doublet)
        all_flags = np.empty_like(body.all_doublet)
        all_flags[body.all_same_word] = in_flags
        all_flags[~body.all_same_word] = seam_flags
        if min(fourteen(body, seam_flags, in_flags, all_flags)) <= smallest:
            reach += 1
    return smallest, (reach + 1) / (trials + 1)


# ---------------------------------------------------------------- plaintext


def prose_corpus() -> list[list[int]] | None:
    """English prose in runeglish, or None when it is not cached and cannot be fetched."""
    if not PROSE_CACHE.exists():
        try:
            urllib.request.urlretrieve(PROSE_URL, PROSE_CACHE)  # noqa: S310
        except (urllib.error.URLError, OSError):
            return None
    words = [list(c3301.encode_english(w)) for w in prose_words(PROSE_CACHE)]
    return [w for w in words if w]


def plaintext_profile(name: str, words: list[list[int]]) -> dict[str, float]:
    """The same two measurements on a plaintext."""
    hits: Counter[int] = Counter()
    opportunities: Counter[int] = Counter()
    for w in words:
        for j in range(1, len(w)):
            opportunities[j + 1] += 1
            hits[j + 1] += w[j] == w[j - 1]
    oh = sum(h for k, h in hits.items() if k % 2)
    on = sum(n for k, n in opportunities.items() if k % 2)
    eh = sum(h for k, h in hits.items() if k % 2 == 0)
    en = sum(n for k, n in opportunities.items() if k % 2 == 0)
    odds, p = fisher(oh, on, eh, en)
    late_odds, late_p = fisher(oh, on, eh - hits[2], en - opportunities[2])
    print(f"\n  {name}: {len(words)} words, {sum(map(len, words))} runes")
    print(
        f"    within-word doubles: odd {oh}/{on} = {oh / on:.4f}, even {eh}/{en} = {eh / en:.4f}, odds ratio {odds:.2f}, p = {p:.4f}"
    )
    print(
        f"    position 2 alone: {hits[2]}/{opportunities[2]} = {hits[2] / opportunities[2]:.4f}; "
        f"leaving it out the odds ratio is {late_odds:.2f} (p = {late_p:.4f})"
    )
    prev = np.array([len(a) for a in words[:-1]])
    seam = np.array([a[-1] == b[0] for a, b in zip(words, words[1:], strict=False)])
    p_mw = float(sps.mannwhitneyu(prev[seam], prev[~seam]).pvalue)
    rates = []
    for lo, hi in LENGTH_CLASSES:
        m = (prev >= lo) & (prev <= hi)
        rates.append(
            f"{lo}-{hi if hi < 99 else '+'}: {int(seam[m].sum())}/{int(m.sum())} = {seam[m].mean():.4f}"
        )
    print(f"    seam doubles by length before: {'; '.join(rates)}")
    print(
        f"    mean length before a seam double {prev[seam].mean():.2f} against {prev.mean():.2f}, rank p = {p_mw:.4f}"
    )
    return {
        "odds": odds,
        "late_odds": late_odds,
        "position2": hits[2] / opportunities[2],
        "seam_shift": float(prev[seam].mean() - prev.mean()),
    }


# ---------------------------------------------------------------- parity elsewhere


def parity_elsewhere(
    words: list[list[int]], trials: int, rng: np.random.Generator, *, show: bool
) -> dict[str, float]:
    """Does position parity show in unigrams, in the pair table, or at other lags?"""
    unigram = np.zeros((2, N))
    for w in words:
        for j, r in enumerate(w):
            unigram[(j + 1) % 2, r] += 1
    keep = unigram.sum(axis=0) > 0
    chi2, p_uni, df, _ = sps.chi2_contingency(unigram[:, keep])

    first = np.array([w[j - 1] for w in words for j in range(1, len(w))])
    second = np.array([w[j] for w in words for j in range(1, len(w))])
    label = np.array([(j + 1) % 2 for w in words for j in range(1, len(w))])
    off = first != second  # the diagonal is the doublet rate, tested on its own

    def homogeneity(lab: np.ndarray) -> float:
        tables = np.zeros((2, N, N))
        np.add.at(tables, (lab[off], first[off], second[off]), 1)
        total = tables.sum(axis=0)
        mask = total > 0
        stat = 0.0
        for t in tables:
            expected = total * t.sum() / total.sum()
            stat += float((((t - expected) ** 2)[mask] / expected[mask]).sum())
        return stat

    observed = homogeneity(label)
    null = np.array([homogeneity(rng.permutation(label)) for _ in range(trials)])
    p_pair = (int(np.sum(null >= observed)) + 1) / (trials + 1)
    z_pair = (observed - null.mean()) / null.std()

    lag_ps = {}
    lag_rows = []
    for lag in range(2, 7):
        cells = [0, 0, 0, 0]  # odd hits, odd n, even hits, even n
        for w in words:
            for j in range(lag, len(w)):
                base = 0 if (j + 1) % 2 else 2
                cells[base + 1] += 1
                cells[base] += w[j] == w[j - lag]
        odds, lag_ps[lag] = fisher(*cells)
        lag_rows.append(f"lag {lag}: odds ratio {odds:.2f}, p = {lag_ps[lag]:.3f}")
    lag_family = min(1.0, min(lag_ps.values()) * len(lag_ps))

    if show:
        print(
            f"    unigrams, odd against even positions: chi2 {chi2:.1f} on {df} df, p = {p_uni:.3f}"
        )
        print(
            f"    pair table off the diagonal, pairs ending odd against pairs ending even: chi2 {observed:.0f} "
            f"against {null.mean():.0f} +- {null.std():.0f}, z = {z_pair:+.2f}, p = {mc(p_pair, trials)}"
        )
        print(f"    repeats at other lags by parity: {'; '.join(lag_rows)}")
        print(
            f"      smallest, Bonferroni over {len(lag_ps)} lags: p = {lag_family:.3f}"
        )
    return {
        "unigram": float(p_uni),
        "pair": p_pair,
        "pair_z": float(z_pair),
        "lags": lag_family,
    }


def digraphic_plant(
    prose: list[list[int]], runes: int, rng: np.random.Generator
) -> list[list[int]]:
    """Prose enciphered by a random digraph substitution that restarts at each word."""
    table = rng.permutation(N * N)
    single = rng.permutation(N)
    start = int(rng.integers(0, len(prose) // 2))
    out: list[list[int]] = []
    total = 0
    for w in prose[start:]:
        if total >= runes:
            break
        c: list[int] = []
        for j in range(0, len(w) - 1, 2):
            code = int(table[w[j] * N + w[j + 1]])
            c += [code // N, code % N]
        if len(w) % 2:
            c.append(int(single[w[-1]]))
        out.append(c)
        total += len(c)
    return out


# ---------------------------------------------------------------- main


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--trials", type=int, default=5000)
    args = parser.parse_args()
    rng = np.random.default_rng(SEED)
    body = Body()
    print(
        f"clean corpus: {body.n_runes} runes, {len(body.words)} words, {int(body.all_doublet.sum())} doublets"
    )

    seam = seam_checks(body, args.trials, rng)
    parity = parity_checks(body, args.trials, rng)

    print("\nC. THE FAMILY")
    smallest, family_p = family_calibration(body, max(200, args.trials // 5), rng)
    family_trials = max(200, args.trials // 5)
    print(
        f"  smallest of the first script's fourteen p values: {smallest:.4f}; a joint shuffle reaches it "
        f"in {mc(family_p, family_trials)} of runs"
    )
    two = min(1.0, 2 * min(seam["mann_whitney"], parity["fisher"]))
    print(
        f"  counting only the two splits the questions named (length before, parity): "
        f"rank p {seam['mann_whitney']:.4f} and Fisher p {parity['fisher']:.4f}; the smaller, doubled: {two:.4f}"
    )

    print("\nD. IS EITHER LEAN A PROPERTY OF PLAINTEXT")
    register = plaintext_profile(
        "the author's solved pages", lp_plaintext_register.corpus()
    )
    prose = prose_corpus()
    prose_stats = (
        plaintext_profile("English prose in runeglish", prose) if prose else None
    )
    if prose is None:
        print(
            "\n  prose not cached and not reachable; prose rows and the planted control are skipped"
        )
    position2 = body.in_doublet[body.in_position == 2]
    print(
        f"\n  the body at position 2: {int(position2.sum())}/{len(position2)} = {position2.mean():.4f}, "
        f"which is {position2.mean() / body.in_doublet.mean():.2f} of its own within-word rate"
    )

    print("\nE. DOES PARITY SHOW IN ANYTHING BUT THE DOUBLET RATE")
    print("  the body:")
    elsewhere = parity_elsewhere(body.words, args.trials // 5, rng, show=True)
    caught = None
    if prose:
        caught = [0, 0, 0]
        for _ in range(PLANTS):
            planted = parity_elsewhere(
                digraphic_plant(prose, body.n_runes, rng), 200, rng, show=False
            )
            caught[0] += planted["unigram"] < ALPHA
            caught[1] += planted["pair"] < ALPHA
            caught[2] += planted["lags"] < ALPHA
        print(
            f"  planted control, per-word digraphic substitution on prose, {PLANTS} keys: caught by unigrams "
            f"{caught[0]}/{PLANTS}, by the pair table {caught[1]}/{PLANTS}, by the lags {caught[2]}/{PLANTS}"
        )
        print(
            "  (these see a parity difference only where it leaves one class non-flat)"
        )

    # ---- verdicts, from the numbers above
    print("\nVERDICTS")
    seam_robust = (
        seam["stratified"] < ALPHA
        and seam["worst_drop"] < 2 * ALPHA
        and seam["halves_agree"]
        and seam["after"] > ALPHA
    )
    print(
        f"  A. seam after long words: {'robust to every check here' if seam_robust else 'not robust'} "
        f"(stratified p {seam['stratified']:.4f}, worst leave-one-out {seam['worst_drop']:.3f}); "
        f"family-wise p {family_p:.3f} over fourteen splits, {two:.3f} over the two questions asked."
    )

    def told(p: float) -> str:
        return "differs from" if p < ALPHA else "cannot be told from"

    print(
        f"     After a word of {LONG}+ the seam rate is {seam['long_rate_ratio']:.2f} of chance: it "
        f"{told(seam['long_vs_chance'])} chance (p {seam['long_vs_chance']:.2f}), {told(seam['long_vs_inside'])} the "
        f"within-word rate (p {seam['long_vs_inside']:.4f}), {told(seam['seam_vs_long_inside'])} the pairs inside "
        f"such words (p {seam['seam_vs_long_inside']:.4f}) and {told(seam['seam_vs_final_pair'])} their final pair "
        f"alone (p {seam['seam_vs_final_pair']:.2f})."
    )
    parity_robust = (
        parity["placement"] < ALPHA
        and parity["worst_drop"] < 2 * ALPHA
        and parity["second_half_odds"] > 1.25
    )
    print(
        f"  B. odd positions: {'robust to every check here' if parity_robust else 'not robust'} "
        f"(exact placement p {parity['placement']:.4f}, worst leave-one-out {parity['worst_drop']:.3f}, "
        f"second-half odds ratio {parity['second_half_odds']:.2f}); the best clock "
        f"{'is' if parity['clock_best_is_word'] else 'is not'} the word reset but its family p is "
        f"{parity['clock_bonferroni']:.2f}, and modulus {int(parity['best_modulus'])} leads the moduli at family p "
        f"{parity['modulus_bonferroni']:.2f}."
    )
    quiet = (
        elsewhere["unigram"] > ALPHA
        and elsewhere["pair"] > ALPHA
        and elsewhere["lags"] > ALPHA
    )
    control = (
        ""
        if caught is None
        else f" (control caught {max(caught)}/{PLANTS} by its best test)"
    )
    print(
        f"  E. parity outside the doublet rate: {'absent' if quiet else 'present'} in unigrams (p {elsewhere['unigram']:.2f}), "
        f"the pair table (p {elsewhere['pair']:.2f}) and lags 2-6 (family p {elsewhere['lags']:.2f}){control}."
    )
    sources = [("the solved pages", register)] + (
        [("prose", prose_stats)] if prose_stats else []
    )
    for name, source in sources:
        print(
            f"  D. {name}: plaintext doubles lean odd by {source['odds']:.2f}, but that is position 2 being empty "
            f"({source['position2']:.4f}); without it {source['late_odds']:.2f}. Seam doubles sit after words "
            f"{source['seam_shift']:+.2f} runes from average. "
            f"{'Neither lean is inherited from plaintext.' if source['late_odds'] < 1.1 and source['seam_shift'] < 0.5 else 'A plaintext origin is not excluded.'}"
        )


if __name__ == "__main__":
    main()
