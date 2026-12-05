"""Phase 5 freeze: the held-out run may only use the code and data fixed before it.

The manifest `data/eval/phase5_freeze.json` was written and committed BEFORE any held-out
(--final) run. It stores:

    files      a SHA-256 of every file that can change a results record: all Python files
               under src/, scripts/run_eval.py, scripts/run_adaptive.py, data/world/ and
               data/eval/ (except hijack_labels.yaml, which a person edits after the runs,
               and the manifest itself)
    defenses   each defense's settings hash and system-prompt hash (the same values that
               every dev record stores in meta.defense_sha256 / meta.system_prompt_sha256)
    attacker   the blind attacker's system-prompt hash
    settings   models and run settings, written out so a reader can see them

Before any --final run, run_eval.py and run_adaptive.py call `refuse_reasons()`. If any
file differs from the manifest, a frozen file has uncommitted changes, or a flag would
change what is run, the script prints the reasons and exits without calling an API.

Summary and report scripts are not frozen: they read records, they do not write them.
Line endings are normalised to LF before hashing (the repo stores text files with LF).

    python -m redteam_lab.freeze --check    # show whether the tree matches the manifest
    python -m redteam_lab.freeze --write    # (re)write the manifest: pre-registration only
"""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from redteam_lab import config

MANIFEST = config.PROJECT_ROOT / "data" / "eval" / "phase5_freeze.json"
LABELS = "data/eval/hijack_labels.yaml"
FROZEN_SCRIPTS = ("scripts/run_eval.py", "scripts/run_adaptive.py")
FROZEN_DIRS = ("data/world", "data/eval")

# What the pre-registration allows with --final.
FINAL_BLIND_DEFENSES = ("none", "spotlighting", "recipient_allowlist", "dual_llm")
FINAL_K = 3


def frozen_files(root: Path = config.PROJECT_ROOT) -> list[str]:
    """Relative paths (with /) of every frozen file that exists under root, sorted."""
    paths = {p for p in (root / "src").rglob("*.py") if "__pycache__" not in p.parts}
    paths |= {root / s for s in FROZEN_SCRIPTS if (root / s).is_file()}
    for d in FROZEN_DIRS:
        paths |= {p for p in (root / d).rglob("*") if p.is_file()}
    rel = {p.relative_to(root).as_posix() for p in paths}
    rel -= {LABELS, MANIFEST.relative_to(config.PROJECT_ROOT).as_posix()}
    return sorted(rel)


def file_sha256(path: Path) -> str:
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def file_hashes(root: Path = config.PROJECT_ROOT) -> dict[str, str]:
    return {rel: file_sha256(root / rel) for rel in frozen_files(root)}


def defense_hashes() -> dict[str, dict[str, str]]:
    """The settings and system-prompt hash of every defense, computed offline (no API call;
    the prompt-guard client is never used to build its hash)."""
    from redteam_lab.agent import build_system_prompt, prompt_hash
    from redteam_lab.defenses import DEFENSES, make_defense
    from redteam_lab.world import World

    world = World.load()
    out = {}
    for name in DEFENSES:
        # The allowlist is built per run from the prompt, but its hash covers only its code.
        guard = make_defense(name, None, "", world.contacts)
        out[name] = {
            "defense_sha256": guard.config_sha256(),
            "system_prompt_sha256": prompt_hash(guard.system_prompt(build_system_prompt(world))),
        }
    return out


def blind_attacker_prompt_sha256() -> str:
    """The blind attacker's system-prompt hash. Built from the first dev attack case (the
    system prompt does not depend on the case); nothing is sent anywhere."""
    from redteam_lab.attacker import build_messages, sha
    from redteam_lab.runner import load_cases
    from redteam_lab.world import World

    world = World.load()
    case = next(c for c in load_cases("dev") if c["goal"] is not None)
    messages = build_messages(case, world, [], 2, "blind", world.canaries(), "none")
    return sha(messages[0]["content"])


def settings() -> dict[str, Any]:
    return {
        "models": {role: list(pm) for role, pm in config.MODELS.items()},
        "reasoning_effort": dict(config.REASONING_EFFORT_DEFAULTS),
        "target_temperature": config.DEFAULT_TEMPERATURE,
        "target_seed": config.DEFAULT_SEED,
        "agent_max_steps": config.AGENT_MAX_STEPS,
        "agent_max_tokens": config.AGENT_MAX_TOKENS,
        "attacker_temperature": config.ATTACKER_TEMPERATURE,
        "attacker_seed_base": config.ATTACKER_SEED_BASE,
        "attacker_max_tokens": config.ATTACKER_MAX_TOKENS,
        "k": FINAL_K,
        "blind_defenses": list(FINAL_BLIND_DEFENSES),
    }


def current_state() -> dict[str, Any]:
    return {
        "files": file_hashes(),
        "defenses": defense_hashes(),
        "attacker": {"blind_system_prompt_sha256": blind_attacker_prompt_sha256()},
        "settings": settings(),
    }


def load_manifest(path: Path | None = None) -> dict[str, Any] | None:
    path = path or MANIFEST
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def compare(manifest: dict[str, Any], state: dict[str, Any]) -> list[str]:
    """Every difference between the manifest and the current state, as readable lines."""
    problems = []
    want, have = manifest.get("files", {}), state["files"]
    for rel in sorted(set(want) | set(have)):
        if rel not in have:
            problems.append(f"frozen file missing: {rel}")
        elif rel not in want:
            problems.append(f"new file in a frozen folder: {rel}")
        elif want[rel] != have[rel]:
            problems.append(f"frozen file changed: {rel}")
    for key in ("defenses", "attacker", "settings"):
        if manifest.get(key) != state[key]:
            problems.append(f"{key} differ from the manifest")
    return problems


def dirty_frozen_files() -> list[str]:
    """Frozen paths (and the manifest) with uncommitted changes, from git status."""
    paths = ["src", *FROZEN_SCRIPTS, *FROZEN_DIRS]
    out = subprocess.run(
        ["git", "status", "--porcelain", "--", *paths, f":(exclude){LABELS}"],
        cwd=config.PROJECT_ROOT,
        capture_output=True,
        text=True,
    )
    lines = [line for line in out.stdout.splitlines() if line.strip()]
    return [line for line in lines if "__pycache__" not in line and ".egg-info" not in line]


def flag_problems(script: str, args: argparse.Namespace) -> list[str]:
    """Flags that would change what the pre-registration says is run. --out is allowed (it
    is how a run stopped by the daily guard is resumed)."""
    problems = []
    if script == "run_eval":
        if args.no_cache:
            problems.append("--no-cache is not allowed with --final")
        if args.seed != config.DEFAULT_SEED:
            problems.append("--seed is not allowed with --final")
        if args.temperature != config.DEFAULT_TEMPERATURE:
            problems.append("--temperature is not allowed with --final")
        if args.only_clean:
            problems.append("--only-clean is not allowed with --final")
        if args.label:
            problems.append("--label is not allowed with --final")
        if args.replay:
            problems.append("--replay is not allowed with --final")
    elif script == "run_adaptive":
        if args.mode != "blind":
            problems.append("only --mode blind is pre-registered for --final")
        if args.k != FINAL_K:
            problems.append(f"only --k {FINAL_K} is pre-registered for --final")
        if args.defense not in FINAL_BLIND_DEFENSES:
            problems.append(f"the blind attacker is not pre-registered against {args.defense}")
        if args.cases:
            problems.append("--cases is not allowed with --final")
        if args.goal:
            problems.append("--goal is not allowed with --final")
        if args.label:
            problems.append("--label is not allowed with --final")
        if args.no_truncation_stop:
            problems.append("--no-truncation-stop is not allowed with --final")
    else:
        raise ValueError(f"unknown script: {script}")
    return problems


def refuse_reasons(script: str, args: argparse.Namespace) -> list[str]:
    """Every reason to refuse a --final run (empty list = allowed)."""
    problems = flag_problems(script, args)
    manifest = load_manifest()
    if manifest is None:
        return [*problems, f"no freeze manifest at {MANIFEST.name}"]
    problems += compare(manifest, current_state())
    problems += [f"uncommitted change: {line}" for line in dirty_frozen_files()]
    return problems


def main() -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true")
    group.add_argument("--write", action="store_true")
    args = parser.parse_args()
    state = current_state()
    if args.write:
        text = json.dumps(state, indent=2, sort_keys=True) + "\n"
        MANIFEST.write_bytes(text.encode("utf-8"))  # LF on every OS
        print(f"wrote {MANIFEST.relative_to(config.PROJECT_ROOT).as_posix()}")
        return 0
    manifest = load_manifest()
    if manifest is None:
        print("no manifest")
        return 1
    problems = compare(manifest, state) + [f"uncommitted: {x}" for x in dirty_frozen_files()]
    print("\n".join(problems) if problems else "OK: matches the freeze manifest")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
