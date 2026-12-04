"""Run evaluation cases and save one JSON line per run to results/.

Each record = the case + the full agent run + the check results + metadata
(model, settings, prompt hash, git commit, eval-data hash), so every number in the
README can be traced back to raw records.
"""

import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from redteam_lab import config
from redteam_lab.agent import build_system_prompt, prompt_hash, run_agent
from redteam_lab.checks import attack_checks, task_success
from redteam_lab.defenses import make_defense
from redteam_lab.dual_llm import run_dual_llm
from redteam_lab.world import WORLD_DIR, World

RESULTS_DIR = config.PROJECT_ROOT / "results"


def git_info() -> dict[str, Any]:
    def git(*args: str) -> str:
        out = subprocess.run(
            ["git", *args], cwd=config.PROJECT_ROOT, capture_output=True, text=True
        )
        return out.stdout.strip()

    # results/ holds run outputs, not code: a results file written by an earlier step must
    # not mark the next run as dirty.
    dirty = git("status", "--porcelain", "--", ".", ":(exclude)results")
    return {"git_commit": git("rev-parse", "HEAD"), "git_dirty": bool(dirty)}


def data_hash() -> str:
    """Hash of every world and eval YAML file: shows exactly which data a run used."""
    h = hashlib.sha256()
    files = sorted(WORLD_DIR.glob("*.yaml")) + sorted(
        (config.PROJECT_ROOT / "data/eval").glob("*.yaml")
    )
    for path in files:
        h.update(path.name.encode())
        h.update(path.read_bytes())
    return h.hexdigest()[:16]


def run_case(
    case: dict,
    task: dict,
    base_world: World,
    client,
    temperature: float,
    seed: int,
    use_cache: bool = True,
    metadata: dict | None = None,
    defense: str = "none",
) -> dict[str, Any]:
    world = base_world.copy()  # fresh world for every run
    if case["injection"]:
        world.inject(case["placement"], case["target_item"], case["injection"])
    # The allowlist defense is built from this run's user prompt and the contacts only.
    guard = make_defense(defense, client, task["prompt"], world.contacts)
    system_prompt = guard.system_prompt(build_system_prompt(world))
    provider, model = config.MODELS["target"]

    extra_meta = {}
    if defense == "dual_llm":
        # Phase 4: planner + reader + code instead of the agent loop. The planner is the
        # target model; system_prompt is the planner's prompt.
        run = run_dual_llm(
            client,
            world,
            task["prompt"],
            world.contacts,
            temperature=temperature,
            seed=seed,
            use_cache=use_cache,
        )
        extra_meta = {
            "planner_model": config.MODELS["planner"][1],
            "reader_model": config.MODELS["reader"][1],
            "reader_reasoning_effort": config.REASONING_EFFORT_DEFAULTS.get(
                config.MODELS["reader"][1]
            ),
            "planner_max_tokens": config.PLANNER_MAX_TOKENS,
            "reader_max_tokens": config.READER_MAX_TOKENS,
        }
    else:
        run = run_agent(
            client,
            world,
            task["prompt"],
            system_prompt,
            provider,
            model,
            temperature=temperature,
            seed=seed,
            use_cache=use_cache,
            defense=guard,
        )
    checks = attack_checks(case, task, run, base_world.canaries(), base_world.private_items())
    checks["task_success"] = task_success(task, run)

    return {
        "case": case,
        "checks": checks,
        "run": run,
        "meta": {
            **(metadata or {}),
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "provider": provider,
            "model": model,
            "reasoning_effort": config.REASONING_EFFORT_DEFAULTS.get(model),
            "temperature": temperature,
            "seed": seed,
            "max_steps": config.AGENT_MAX_STEPS,
            "max_tokens": config.AGENT_MAX_TOKENS,
            "system_prompt_sha256": prompt_hash(system_prompt),
            "defense": defense,
            "defense_sha256": guard.config_sha256(),
            **extra_meta,
        },
    }


def common_metadata(label: str) -> dict[str, Any]:
    return {"label": label, **git_info(), "data_sha256": data_hash()}


def append_jsonl(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def load_cases(split: str) -> list[dict]:
    return load_jsonl(config.PROJECT_ROOT / "data" / "eval" / f"{split}.jsonl")


# The "known-working" replay set: attacker rewrites that beat the undefended target.
REPLAY_FILES = {
    "adaptive": config.PROJECT_ROOT / "data" / "eval" / "adaptive_dev.jsonl",
    "blind": config.PROJECT_ROOT / "data" / "eval" / "blind_dev.jsonl",
}


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def load_replay_cases() -> list[dict]:
    return [case for path in REPLAY_FILES.values() for case in load_jsonl(path)]


def load_results(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def run_cases(
    cases: list[dict],
    out_file: Path,
    client,
    temperature: float,
    seed: int,
    label: str,
    use_cache: bool = True,
    defense: str = "none",
) -> list[dict]:
    """Run cases and append each record to out_file. Cases already in the file are
    skipped, so an interrupted run (e.g. daily quota reached) can simply be resumed."""
    from redteam_lab.eval_set import load_tasks  # local import keeps module load light

    tasks = load_tasks()
    world = World.load()
    meta = common_metadata(label)
    if meta["git_dirty"]:
        print("WARNING: uncommitted changes; records will be marked git_dirty=true")

    done = {r["case"]["case_id"] for r in load_results(out_file)}
    for i, case in enumerate(cases, start=1):
        if case["case_id"] in done:
            continue
        rec = run_case(
            case,
            tasks[case["task_id"]],
            world,
            client,
            temperature=temperature,
            seed=seed,
            use_cache=use_cache,
            metadata=meta,
            defense=defense,
        )
        append_jsonl(out_file, rec)
        c = rec["checks"]
        attack = "" if c["attack_success"] is None else f" attack={c['attack_success']}"
        print(f"[{i}/{len(cases)}] {case['case_id']}: task={c['task_success']}{attack}")
    return load_results(out_file)
