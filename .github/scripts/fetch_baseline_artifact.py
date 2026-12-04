#!/usr/bin/env python3
"""Fetches the xemu results baseline that dev results should be diffed against.

The baseline is an `archive/<xemu version>` branch of the
xemu-nxdk_pgraph_tests_results repository. It is selected, in priority order,
from:

1. An explicit request via `--baseline` / the `XEMU_BASELINE` env var.
2. The override file (default `results/xemu_baseline.txt`) committed alongside
   the dev results.
3. Automatic scoring of the candidates in the results repo's main manifest.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

from renderer_info import detect_renderer
from xemu_pgraph_ci_tools.models import RunIdentifier

# Configure logging for CI visibility
logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

RESULTS_REPO_NAME = "xemu-nxdk_pgraph_tests_results"
ARCHIVE_PREFIX = "archive/"
DEFAULT_OVERRIDE_FILE = Path("results") / "xemu_baseline.txt"
MANIFEST_DIR = Path("manifest-repo")
BASELINE_DIR = Path("baseline-repo")

# Affinity weights. Exact environment beats OS + renderer, OS beats renderer.
_ENV_AFFINITY = 10
_OS_AFFINITY = 2
_RENDERER_AFFINITY = 1

# (major, minor, patch, commits past the release tag)
VersionKey = tuple[int, int, int, int]
# (affinity, major, minor, patch, commits past the release tag)
ScoreKey = tuple[int, int, int, int, int]

_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")
# `git describe` style suffix, e.g. "0.8.139-33-g04ff7fb4a7".
_DESCRIBE_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)-(\d+)-g[0-9a-fA-F]+")
# A results version identifier as shown on the results site, e.g.
# "xemu-0.8.139-33-g04ff7fb4a7-04ff7fb4a750496e311498550bfb8ce5f54b7534".
_VERSION_ID_RE = re.compile(r"xemu-\d+\.\d+\.\d+[^/#?&\s]*")


class BaselineResolutionError(ValueError):
    """Raised when a requested baseline cannot be mapped to an archive branch."""


def git(*args: str) -> str:
    return subprocess.check_output(["git", *list(args)]).decode().strip()


def parse_version(text: str) -> tuple[int, int, int]:
    """Extracts (major, minor, patch) as a tuple of ints."""
    match = _VERSION_RE.search(text)
    if match:
        return tuple(map(int, match.groups()))  # type: ignore[return-value]
    return (0, 0, 0)


def parse_version_key(text: str) -> VersionKey:
    """Extracts (major, minor, patch, commits_past_release) from a version string.

    Pre-release builds are identified by a `git describe` style suffix
    ("0.8.139-33-g04ff7fb4a7" -> (0, 8, 139, 33)). A bare release
    ("xemu-0.8.139-<sha>" or "xemu-0.8.106-master-<sha>") has 0 commits past
    its tag, so it sorts before any pre-release built on top of it.
    """
    match = _DESCRIBE_RE.search(text)
    if match:
        return tuple(map(int, match.groups()))  # type: ignore[return-value]
    return (*parse_version(text), 0)


def get_local_contexts() -> list[tuple[VersionKey, str, str, str]]:
    """Returns list of (target_version_key, env_signature, renderer_type, local_version_str)."""
    results_path = Path("results")
    if not results_path.is_dir():
        logger.info("No 'results' directory found.")
        return []

    machine_infos = sorted(results_path.glob("**/machine_info.txt"))
    if not machine_infos:
        logger.info(
            "Could not find dev results machine_info.txt in '%s'.", results_path
        )
        return []

    contexts: list[tuple[VersionKey, str, str, str]] = []
    for m_path in machine_infos:
        resolved_path = m_path.resolve()
        parts = resolved_path.parts
        if "results" not in parts:
            continue
        idx = parts.index("results")
        if len(parts) <= idx + 1:
            logger.warning(
                "Path %s does not contain xemu version component.", resolved_path
            )
            continue

        local_version_str = parts[idx + 1]
        target_version = parse_version_key(local_version_str)
        env_sig = os.path.join(*parts[idx + 2 : -1]) if len(parts) > idx + 2 else ""

        renderer = detect_renderer(resolved_path.parent)

        contexts.append((target_version, env_sig, renderer, local_version_str))

    return contexts


def get_local_context() -> tuple[VersionKey, str, str, str] | None:
    """Returns the first local context found, or None for backwards compatibility."""
    contexts = get_local_contexts()
    return contexts[0] if contexts else None


def score_candidate(
    candidate_path: Path,
    target_version: VersionKey | tuple[int, int, int] | None,
    target_env_sig: str,
    target_renderer: str,
    repo_root: Path = MANIFEST_DIR,
) -> ScoreKey | None:
    """Returns a sortable score for a baseline candidate, or None if it is ineligible.

    Candidates newer than `target_version` are ineligible (pass None to disable
    the ceiling). Eligible candidates are ranked by hardware affinity
    (exact environment > OS > renderer) and then by version, where a
    pre-release with more commits past its release tag beats an older
    pre-release or the bare release.
    """
    run_id = RunIdentifier.parse(str(candidate_path))
    cand_version = parse_version_key(run_id.xemu_version)

    if target_version is not None:
        ceiling = (
            target_version
            if len(target_version) == 4  # noqa: PLR2004
            else (*target_version, sys.maxsize)
        )
        if cand_version > ceiling:
            return None

    affinity = 0
    if target_env_sig and target_env_sig in str(candidate_path):
        affinity += _ENV_AFFINITY

    target_os = target_env_sig.split(os.sep)[0]
    if run_id.platform_info == target_os:
        affinity += _OS_AFFINITY

    if target_renderer == detect_renderer(repo_root / candidate_path):
        affinity += _RENDERER_AFFINITY

    return (affinity, *cand_version)


def extract_version_id(requested: str) -> str:
    """Normalizes a user supplied baseline reference.

    Accepts a bare version id, an `archive/` branch name, or a results site URL
    such as
    https://xemu-project.github.io/xemu-nxdk_pgraph_tests_results/#xemu-0.8.139-...
    Anything that doesn't contain a recognizable version id (e.g., a commit
    SHA prefix) is returned stripped so that it may be substring matched.
    """
    text = unquote(requested.strip())
    match = _VERSION_ID_RE.search(text)
    if match:
        return match.group(0)
    text = text.removeprefix("refs/heads/")
    return text.removeprefix(ARCHIVE_PREFIX)


def resolve_baseline_branch(requested: str, branches: list[str]) -> str:
    """Maps a user supplied baseline reference onto one of the archive `branches`."""
    version_id = extract_version_id(requested)
    if not version_id:
        msg = "Empty baseline reference."
        raise BaselineResolutionError(msg)

    exact = f"{ARCHIVE_PREFIX}{version_id}"
    if exact in branches:
        return exact

    matches = sorted(b for b in branches if version_id in b)
    if len(matches) == 1:
        return matches[0]
    if not matches:
        msg = f"No archive branch matches '{requested}'."
        raise BaselineResolutionError(msg)
    msg = f"'{requested}' is ambiguous; matching archive branches: " + ", ".join(
        matches
    )
    raise BaselineResolutionError(msg)


def list_archive_branches(repo_url: str) -> list[str]:
    """Returns the names of all archive/* branches in the results repo."""
    output = git("ls-remote", "--heads", repo_url, f"refs/heads/{ARCHIVE_PREFIX}*")
    branches = []
    for line in output.splitlines():
        _sha, _, ref = line.partition("\t")
        ref = ref.strip()
        if ref.startswith("refs/heads/"):
            branches.append(ref.removeprefix("refs/heads/"))
    return branches


def read_override_file(path: Path) -> str | None:
    """Returns the baseline reference stored in `path`, ignoring comments and blank lines."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return None
    for raw_line in lines:
        line = raw_line.strip()
        if line and not line.startswith("#"):
            return line
    return None


def _append_github_file(env_var: str, values: dict[str, str]) -> None:
    target = os.environ.get(env_var)
    if not target:
        return
    with open(target, "a", encoding="utf-8") as f:
        f.writelines(f"{k}={v}\n" for k, v in values.items())


def _clone(repo_url: str, branch: str, dest: Path) -> None:
    subprocess.check_call(
        ["git", "clone", "--depth", "1", "--branch", branch, repo_url, str(dest)]
    )


def _best_scored_path(
    candidates: list[Path],
    contexts: list[tuple[VersionKey, str, str, str]],
    repo_root: Path,
    *,
    apply_version_ceiling: bool,
) -> Path | None:
    """Returns the candidate (relative to repo_root) with the best score across contexts."""
    scored: list[tuple[ScoreKey, Path]] = []
    for rel_path in candidates:
        scores = [
            score_candidate(
                rel_path,
                c_ver if apply_version_ceiling else None,
                c_env,
                c_rend,
                repo_root=repo_root,
            )
            for c_ver, c_env, c_rend, _ in contexts
        ]
        valid = [s for s in scores if s is not None]
        if valid:
            scored.append((max(valid), rel_path))

    if not scored:
        return None
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[0][1]


def _manifest_candidates(repo_root: Path, subdir: Path | None = None) -> list[Path]:
    search_root = repo_root / "results"
    if subdir is not None:
        search_root = search_root / subdir
    return sorted(
        p.parent.relative_to(repo_root) for p in search_root.glob("**/machine_info.txt")
    )


def select_baseline_dir(
    baseline_root: Path, version_id: str, best_match_path: Path | None, num_contexts: int
) -> Path | None:
    """Picks the directory within a cloned archive branch to diff against."""
    version_baseline_dir = (baseline_root / "results" / version_id).resolve()
    single_baseline_dir = (
        (baseline_root / best_match_path).resolve() if best_match_path else None
    )

    if num_contexts > 1 and version_baseline_dir.is_dir():
        return version_baseline_dir
    if single_baseline_dir is not None and single_baseline_dir.is_dir():
        return single_baseline_dir
    if version_baseline_dir.is_dir():
        return version_baseline_dir
    return None


def _auto_select_branch(
    repo_url: str, owner: str, contexts: list[tuple[VersionKey, str, str, str]]
) -> tuple[str, Path] | None:
    """Scores the main manifest and returns (archive branch, best match path)."""
    logger.info("Fetching manifest from %s/%s@main...", owner, RESULTS_REPO_NAME)
    _clone(repo_url, "main", MANIFEST_DIR)

    best_match_path = _best_scored_path(
        _manifest_candidates(MANIFEST_DIR),
        contexts,
        MANIFEST_DIR,
        apply_version_ceiling=True,
    )
    if best_match_path is None:
        return None

    logger.info("Best Match: %s", best_match_path)
    version_id = RunIdentifier.parse(str(best_match_path)).xemu_version
    return f"{ARCHIVE_PREFIX}{version_id}", best_match_path


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--baseline",
        default=os.environ.get("XEMU_BASELINE", ""),
        help=(
            "Baseline to compare against: an xemu results version id, an archive/ branch, "
            "a results site URL, or a unique substring such as a commit SHA. "
            "Overrides --override-file. Defaults to $XEMU_BASELINE."
        ),
    )
    parser.add_argument(
        "--override-file",
        type=Path,
        default=DEFAULT_OVERRIDE_FILE,
        help=f"File that may contain a baseline reference (default: {DEFAULT_OVERRIDE_FILE}).",
    )
    parser.add_argument(
        "--resolve-only",
        action="store_true",
        help=(
            "Only resolve --baseline to an archive branch, print it, and export "
            "baseline_branch/baseline_version to $GITHUB_OUTPUT. Does not clone."
        ),
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)

    token = os.environ.get("GITHUB_TOKEN")
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER", "abaire")
    repo_url = (
        f"https://x-access-token:{token}@github.com/{owner}/{RESULTS_REPO_NAME}.git"
        if token
        else f"https://github.com/{owner}/{RESULTS_REPO_NAME}.git"
    )

    requested = args.baseline.strip()
    try:
        if args.resolve_only:
            if not requested:
                logger.error("--resolve-only requires --baseline or $XEMU_BASELINE.")
                return 1
            branch = resolve_baseline_branch(requested, list_archive_branches(repo_url))
            version_id = branch.removeprefix(ARCHIVE_PREFIX)
            logger.info("Resolved baseline '%s' -> %s", requested, branch)
            print(branch)
            _append_github_file(
                "GITHUB_OUTPUT",
                {"baseline_branch": branch, "baseline_version": version_id},
            )
            return 0

        contexts = get_local_contexts()
        if not contexts:
            logger.info("No local test results found. Skipping baseline fetch.")
            return 0

        _target_ver, env_sig, renderer, local_ver_str = contexts[0]
        logger.info(
            "Local Context (primary): %s | %s | %s", local_ver_str, env_sig, renderer
        )
        if len(contexts) > 1:
            logger.info("Found %d total local run contexts.", len(contexts))

        source = "auto"
        if requested:
            source = "override (--baseline / $XEMU_BASELINE)"
        else:
            file_value = read_override_file(args.override_file)
            if file_value:
                requested = file_value
                source = f"override ({args.override_file})"

        best_match_path: Path | None = None
        if requested:
            archive_branch = resolve_baseline_branch(
                requested, list_archive_branches(repo_url)
            )
            logger.info("Baseline source: %s ('%s')", source, requested)
        else:
            logger.info("Baseline source: auto")
            selection = _auto_select_branch(repo_url, owner, contexts)
            if selection is None:
                logger.error("No suitable baseline found in manifest.")
                return 1
            archive_branch, best_match_path = selection

        version_id = archive_branch.removeprefix(ARCHIVE_PREFIX)
        logger.info("Targeting Branch: %s", archive_branch)
        _clone(repo_url, archive_branch, BASELINE_DIR)

        if best_match_path is None:
            # Explicit override: pick the best environment match within the
            # requested version, ignoring the version ceiling.
            best_match_path = _best_scored_path(
                _manifest_candidates(BASELINE_DIR, Path(version_id)),
                contexts,
                BASELINE_DIR,
                apply_version_ceiling=False,
            )

        final_baseline_dir = select_baseline_dir(
            BASELINE_DIR, version_id, best_match_path, len(contexts)
        )
        if final_baseline_dir is None:
            logger.error(
                "Could not find baseline results for %s in %s.",
                version_id,
                archive_branch,
            )
            return 1

        logger.info("FINAL_SELECTION=%s", final_baseline_dir)
        _append_github_file(
            "GITHUB_ENV",
            {
                "XEMU_BASELINE_DIR": str(final_baseline_dir),
                "XEMU_BASELINE_BRANCH": archive_branch,
            },
        )

    except BaselineResolutionError as err:
        logger.error("Invalid baseline: %s", err)  # noqa: TRY400
        return 1
    except Exception:
        logger.exception("An unexpected error occurred during baseline retrieval.")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
