"""Write a synthetic support-agent trace dataset (OTLP/JSON Lines) for trying antumbra."""

import argparse
from pathlib import Path

from antumbra.synth import write_demo


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="Output directory.")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--n-prod", type=int, default=2000, help="Production runs to write.")
    parser.add_argument("--n-eval", type=int, default=40, help="Eval runs to write.")
    args = parser.parse_args()
    write_demo(args.out, seed=args.seed, n_prod=args.n_prod, n_eval=args.n_eval)
    print(f"wrote {args.out / 'prod'} and {args.out / 'evals'}")


if __name__ == "__main__":
    main()
