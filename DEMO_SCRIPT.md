# Replay the last-ticket race

Run each command from the repository root with Python 3.11–3.13. Start with a fresh database name. The first command deliberately returns exit 3 and prints a JSON counterexample.

```sh
python chronovm.py check examples/ticket_broken.json --por --sym --db ticket.db
```

The following ID is the full failing node for this exact model and these flags. If you change either, use the new report’s `node`.

```sh
python chronovm.py verify ticket.db a522bad6faf19b818145250b457b77eb5555fa37e3ca69edab22d509697a881f
python chronovm.py trace ticket.db a522bad6faf19b818145250b457b77eb5555fa37e3ca69edab22d509697a881f
```

`valid: true` means the stored execution replays correctly. The execution itself still fails.

| Step | What happened |
|---:|---|
| 0 and 4 | Both workers read one available ticket. |
| 6 | Worker 0 writes zero. |
| 8 | Worker 1 reads zero after it already passed the availability check. |
| 9 and 10 | Worker 1 subtracts one and stores −1. |

## Check the fix

```sh
python chronovm.py check examples/ticket_fixed.json --por --sym
```

An atomic compare-and-swap changes one to zero only if the slot still holds one. The second worker cannot decrement an empty inventory. The checker visits seven states and exits 0.

## See why reductions matter

```sh
python chronovm.py check examples/cas_leader_4t.json --depth 64
python chronovm.py check examples/cas_leader_4t.json --depth 64 --por --sym
```

Both searches return `safe` for the modeled final value. The visited counts are 5,265 and 56 respectively.

[Run a real Python race](SPEC.md#try-a-lost-update) · [Back to the quickstart](README.md)

## More model examples

This animation shows selected output for the Peterson and leader-election examples. IDs are shortened for display.

![Peterson failure trace, replay verification and leader-election search](docs/demo.svg)
