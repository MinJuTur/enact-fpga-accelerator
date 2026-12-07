"""Sequential key-level controller. Input last flags are consumed as supplied."""
from collections import OrderedDict
from dataclasses import dataclass
from random import Random

from .pe import accumulate, flag, product, quantize, unsigned


ORDERS = ("cell", "reverse", "bin", "gene", "random")
SEED = 1901
ZERO = (0, False)


@dataclass(frozen=True)
class Contribution:
    key: tuple[int, int]
    count: int
    q: int
    bypass: bool
    last: bool


def permutation(rows, order, seed=SEED):
    axes = {"cell": (0, 1, 2), "reverse": (0, 1, 2),
            "bin": (1, 0, 2), "gene": (2, 0, 1)}
    if order == "random":
        positions = list(range(len(rows)))
        Random(seed).shuffle(positions)
        return positions
    if order not in axes:
        raise ValueError("Unknown contribution order")
    positions = sorted(range(len(rows)), key=lambda pos: tuple(rows[pos][i] for i in axes[order]))
    return positions[::-1] if order == "reverse" else positions


def mark_last(rows, precision):
    final = {(cell, gene): pos for pos, (cell, _, gene, _, _) in enumerate(rows)}
    words = []
    for pos, (cell, _, gene, count, value) in enumerate(rows):
        key = cell, gene
        weight = quantize(value, precision)
        words.append(Contribution(key, count, weight.q, weight.bypass, pos == final[key]))
    return words


def verify_last(words):
    """Independently check last flags by scanning backward from the final word."""
    seen = set()
    for pos in reversed(range(len(words))):
        word = words[pos]
        if flag(word.last) != (word.key not in seen):
            raise ValueError(f"Incorrect last at position {pos} for key {word.key}")
        seen.add(word.key)


@dataclass
class Result:
    output: dict
    spills: int
    reloads: int
    peak_slots: int
    allocated_slots: int
    reuses: int


def run(words, precision, capacity=None):
    if capacity is not None and unsigned(capacity, 64) == 0:
        raise ValueError("Expected positive slot capacity")
    active, spilled, output = OrderedDict(), {}, {}
    states, free = [], []
    spills = reloads = peak_slots = reuses = 0
    for pos, word in enumerate(words):
        key = tuple(unsigned(component, 32) for component in word.key)
        if len(key) != 2:
            raise ValueError("Expected (cell, gene) key")
        last = flag(word.last)
        term = product(word.count, word.q, word.bypass, precision)
        if key in output:
            raise ValueError(f"Contribution after last at position {pos} for key {key}")
        if key not in active:
            if free:
                addr = free.pop()
                reuses += 1
            elif capacity is None or len(states) < capacity:
                addr = len(states)
                states.append(ZERO)
            else:
                victim, addr = active.popitem(last=False)
                spilled[victim] = states[addr]
                states[addr] = ZERO
                spills += 1
            if states[addr] != ZERO:
                raise RuntimeError("Allocating an uncleared slot")
            if key in spilled:
                states[addr] = spilled.pop(key)
                reloads += 1
            active[key] = addr
            peak_slots = max(peak_slots, len(active))
        addr = active[key]
        states[addr] = accumulate(states[addr], term, precision)
        if last:
            output[key] = states[addr]
            states[addr] = ZERO
            free.append(active.pop(key))
    if active or spilled:
        raise ValueError(f"Missing last: {len(active)} active keys, {len(spilled)} spilled keys")
    if any(state != ZERO for state in states) or sorted(free) != list(range(len(states))):
        raise RuntimeError("Uncleared or unaccounted slot at termination")
    return Result(output, spills, reloads, peak_slots, len(states), reuses)
