from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from assessment import create_guardrail_evidence, run_task
from tool_runtime import (
    ApprovalDenied,
    BudgetExceeded,
    RateLimitExceeded,
    StepLimitExceeded,
)


TASKS = ("task1", "task2", "task3", "task4", "task5")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Topic 11 advanced function-calling assessment")
    parser.add_argument("task", choices=(*TASKS, "all"))
    parser.add_argument("--approve", action="store_true", help="explicitly approve write tools")
    parser.add_argument("--dry-run", action="store_true", help="preview writes without side effects")
    parser.add_argument("--token-budget", type=int, default=2_000)
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument("--trace-dir", type=Path, default=Path("traces"))
    args = parser.parse_args(argv)

    selected = TASKS if args.task == "all" else (args.task,)
    for task in selected:
        approve = args.approve or args.task == "all"
        dry_run = args.dry_run or task == "task2"
        try:
            runtime, result = run_task(
                task,
                approve=approve,
                dry_run=dry_run,
                token_budget=args.token_budget,
                max_steps=args.max_steps,
            )
            trace_path = args.trace_dir / f"{task}.json"
            runtime.write_trace(trace_path)
            print(f"\n{task.upper()} result:")
            print(json.dumps(result, indent=2))
            print(f"Trace saved: {trace_path}")
        except (ApprovalDenied, BudgetExceeded, RateLimitExceeded, StepLimitExceeded) as error:
            print(f"{task.upper()} stopped: {error}")
            return 1
    if args.task == "all":
        evidence = create_guardrail_evidence()
        trace_path = args.trace_dir / "guardrails.json"
        evidence.write_trace(trace_path)
        print(f"\nGuardrail evidence trace saved: {trace_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
