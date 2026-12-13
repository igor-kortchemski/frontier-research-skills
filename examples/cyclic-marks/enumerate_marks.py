"""Exhaust all labelled circles of length 3 through 12 using integer counts."""

from itertools import product


def optimum(size):
    best = -1
    witness = None
    for symbols in product("01", repeat=size):
        word = "".join(symbols)
        if "111" in word + word[:2]:
            continue
        marks = word.count("1")
        if marks > best:
            best = marks
            witness = word
    return best, witness


if __name__ == "__main__":
    print("size\tmaximum\twitness")
    for size in range(3, 13):
        maximum, witness = optimum(size)
        print(size, maximum, witness, sep="\t")
