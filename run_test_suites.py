from __future__ import annotations

import argparse
import json
from pathlib import Path
import shlex
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
DEFAULT_MANIFEST = ROOT / "tests" / "test_suites.json"


def load_manifest(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def placeholders() -> dict[str, str]:
    return {"python": sys.executable, "workspace": str(ROOT)}


def substitute(parts: list[str], values: dict[str, str]) -> list[str]:
    return [part.format(**values) for part in parts]


def suite_workdir(suite: dict) -> Path:
    return (ROOT / suite.get("cwd", ".")).resolve()


def ensure_bootstrapped(suite: dict, values: dict[str, str]) -> None:
    marker = suite.get("bootstrap_if_missing")
    if not marker:
        return
    workdir = suite_workdir(suite)
    if (workdir / marker).exists():
        return
    command = substitute(suite["bootstrap_command"], values)
    print(f"[bootstrap] {suite['name']}: {shlex.join(command)}")
    subprocess.run(command, cwd=workdir, check=True)


def run_suite(suite: dict, values: dict[str, str]) -> int:
    ensure_bootstrapped(suite, values)
    workdir = suite_workdir(suite)
    command = substitute(suite["command"], values)
    print(f"\n==> {suite['name']}\n{suite['description']}")
    print(f"cwd: {workdir}")
    print(f"cmd: {shlex.join(command)}")
    return subprocess.run(command, cwd=workdir).returncode


def filter_suites(all_suites: list[dict], names: list[str], tags: list[str]) -> list[dict]:
    suites = all_suites
    if names:
        wanted = set(names)
        suites = [suite for suite in suites if suite["name"] in wanted]
        missing = wanted - {suite["name"] for suite in suites}
        if missing:
            raise SystemExit(f"Unknown suite(s): {', '.join(sorted(missing))}")
    if tags:
        tagset = set(tags)
        suites = [suite for suite in suites if tagset.issubset(set(suite.get("tags", [])))]
    return suites


def print_suites(suites: list[dict]) -> None:
    for suite in suites:
        print(f"{suite['name']}: {suite['description']}")
        print(f"  tags: {', '.join(suite.get('tags', []))}")
        print(f"  cwd: {suite.get('cwd', '.')}")
        for path in suite.get("files", []):
            print(f"  file: {path}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run workspace test suites from a JSON manifest.")
    parser.add_argument("suites", nargs="*", help="Suite names to run. Defaults to all suites in the manifest.")
    parser.add_argument("--tag", action="append", default=[], help="Require suite tags. Can be repeated.")
    parser.add_argument("--list", action="store_true", help="List suites without running them.")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST), help="Path to the JSON manifest.")
    args = parser.parse_args()

    manifest_path = Path(args.manifest).resolve()
    manifest = load_manifest(manifest_path)
    suites = filter_suites(manifest.get("suites", []), args.suites, args.tag)
    if args.list:
        print_suites(suites)
        return 0
    if not suites:
        print("No suites matched the selection.")
        return 1

    values = placeholders()
    results = []
    for suite in suites:
        code = run_suite(suite, values)
        results.append((suite["name"], code))

    print("\nSummary")
    for name, code in results:
        print(f"  {name}: {'PASS' if code == 0 else f'FAIL ({code})'}")
    return 0 if all(code == 0 for _, code in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())