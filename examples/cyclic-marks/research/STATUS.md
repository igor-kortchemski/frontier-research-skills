# Circle problem at handoff

The [target](claims/C-0001.md) asks for the maximum at every size $n \ge 3$.
A solution needs both an upper bound and a construction attaining it.

- **Result.** The maximum is $\lfloor 2n/3 \rfloor$. The
  [triple count](claims/C-0002.md) bounds it, and the target proof gives
  a word for each remainder modulo three. Both claims are self-reviewed.
- **Routes.** The [linear approach](routes/R-0002.md) missed the join.
  The [cyclic argument](routes/R-0001.md) accounts for every position.
- **Last decision.** Accept the [enumeration](artifacts/E-0001.md) for
  [sizes 3 through 12](claims/C-0003.md) only. Its [task](tasks/T-0001/task.toml)
  is closed. No task, objection or reservation remains open.
- **Review.** All three claims are current and self-reviewed. An independent
  reviewer could reconstruct the multiplicity at $n=3$ and check the join
  in each construction without seeing the table.

The [ideas](ideas.md) record the failed shortcut and its replacement.
