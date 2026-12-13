# How many marks fit on a circle?

Mark some of the positions on a circle of size $n \ge 3$. Every three
consecutive positions must include a blank. How many marks can you place?

Start with the word `1101`. A straight scan accepts it, but closing the circle
puts three marks together across the join. The [campaign status](research/STATUS.md)
shows how this counterexample led to a bound that works across the join.

## Replay the example

Run these commands from this directory with Python 3.11 or later. They use
the standard library and read only local files.

```sh
python3 -B enumerate_marks.py
python3 -B ../../skills/frontier-orchestrator/scripts/check_records.py --root research check
python3 -B ../../skills/frontier-orchestrator/scripts/check_records.py --root research summary
python3 -B ../../skills/frontier-orchestrator/scripts/check_records.py --root research affected C-0002
```

The first command prints [one maximum and witness per size](maxima.tsv).
The checker verifies the recorded file hashes and dependencies. Its summary
lists three self-reviewed claims. The [proof](research/claims/C-0001.md)
covers every size, while the [finite check](research/claims/C-0003.md)
independently tests the formula through size 12. Both were prepared as part
of this example, so none of the claims has independent review.

## What if a lemma changes?

Suppose the [upper bound](research/claims/C-0002.md) were restricted to
$n \ge 4$. The last command identifies the target and both routes as
affected. The finite calculation uses only the enumeration, so it still
covers size 3.

Run the following command from this directory to try the change on a
temporary copy.

```sh
python3 -B -m unittest discover -s ../../tests -p test_example.py
```

The test checks that the original proof loses its recorded support, then
marks the target for reassessment. It repairs the argument by checking
$n=3$ directly before citing the narrower lemma for larger circles.
