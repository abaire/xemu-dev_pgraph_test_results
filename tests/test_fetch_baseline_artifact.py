from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable

# Load fetch_baseline_artifact dynamically from .github/scripts
script_path = (
    Path(__file__).resolve().parent.parent
    / ".github"
    / "scripts"
    / "fetch_baseline_artifact.py"
)
spec = importlib.util.spec_from_file_location("fetch_baseline_artifact", script_path)
assert spec
assert spec.loader
fetch_baseline = importlib.util.module_from_spec(spec)
sys.modules["fetch_baseline_artifact"] = fetch_baseline
spec.loader.exec_module(fetch_baseline)

parse_version = fetch_baseline.parse_version
parse_version_key = fetch_baseline.parse_version_key
score_candidate = fetch_baseline.score_candidate
get_local_context = fetch_baseline.get_local_context
get_local_contexts = fetch_baseline.get_local_contexts
extract_version_id = fetch_baseline.extract_version_id
resolve_baseline_branch = fetch_baseline.resolve_baseline_branch
read_override_file = fetch_baseline.read_override_file
BaselineResolutionError = fetch_baseline.BaselineResolutionError

V139_RELEASE = "xemu-0.8.139-aa54c34cae1c09410d74c69a44210a9867fe2d16"
V139_27 = "xemu-0.8.139-27-g7632d78ea8-7632d78ea83ba3f0aa0eeeeae40a66b87714857a"
V139_33 = "xemu-0.8.139-33-g04ff7fb4a7-04ff7fb4a750496e311498550bfb8ce5f54b7534"
V138_RELEASE = "xemu-0.8.138-bf817de2b0354b7afe5e70efcd4f9c53bc7d4c67"

ARCHIVE_BRANCHES = [
    f"archive/{v}" for v in (V138_RELEASE, V139_RELEASE, V139_27, V139_33)
]

LINUX_GL_ENV = "Linux_x86_64/gl_Mesa_llvmpipe_(LLVM_20.1.2,_256_bits)/gslv_4.50"
LINUX_VK_ENV = "Linux_x86_64/vk_Mesa_llvmpipe_(LLVM_20.1.2,_256_bits)/gslv_4.50"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("XEMU_BASELINE", "GITHUB_ENV", "GITHUB_OUTPUT", "GITHUB_TOKEN"):
        monkeypatch.delenv(var, raising=False)


def _make_run(root: Path, version: str, env: str) -> Path:
    run_dir = root / "results" / version / env
    run_dir.mkdir(parents=True)
    (run_dir / "machine_info.txt").write_text("info\n", encoding="utf-8")
    is_vulkan = "/vk_" in f"/{env}"
    (run_dir / "renderer.json").write_text(
        f'{{"vulkan": {"true" if is_vulkan else "false"}}}', encoding="utf-8"
    )
    return run_dir


def test_parse_version() -> None:
    assert parse_version("xemu-0.8.135-master-12345") == (0, 8, 135)
    assert parse_version("0.8.35") == (0, 8, 35)
    assert parse_version("invalid") == (0, 0, 0)


def test_parse_version_key() -> None:
    assert parse_version_key(V139_33) == (0, 8, 139, 33)
    assert parse_version_key(V139_27) == (0, 8, 139, 27)
    assert parse_version_key(V139_RELEASE) == (0, 8, 139, 0)
    assert parse_version_key("xemu-0.8.106-master-1973482781c1") == (0, 8, 106, 0)
    assert parse_version_key("invalid") == (0, 0, 0, 0)


def test_score_candidate() -> None:
    cand_path = Path("results/xemu-0.8.134-master/Darwin_arm64/gl_Apple/gslv_4.10")
    target_ver = (0, 8, 135)
    target_env = "Darwin_arm64/gl_Apple/gslv_4.10"
    target_renderer = "OpenGL"

    score = score_candidate(cand_path, target_ver, target_env, target_renderer)
    assert score is not None

    # Newer candidate than target should be rejected
    cand_newer = Path("results/xemu-0.8.136-master/Darwin_arm64/gl_Apple/gslv_4.10")
    assert score_candidate(cand_newer, target_ver, target_env, target_renderer) is None

    # No ceiling accepts anything
    assert score_candidate(cand_newer, None, target_env, target_renderer) is not None


def test_score_prefers_highest_prerelease() -> None:
    target = (0, 8, 140, 5)
    scores = {
        version: score_candidate(
            Path("results") / version / LINUX_GL_ENV, target, LINUX_GL_ENV, "OpenGL"
        )
        for version in (V138_RELEASE, V139_RELEASE, V139_27, V139_33)
    }
    assert all(s is not None for s in scores.values())
    ranked = sorted(scores, key=lambda v: scores[v], reverse=True)
    assert ranked == [V139_33, V139_27, V139_RELEASE, V138_RELEASE]


def test_score_prerelease_ceiling() -> None:
    # A PR built 30 commits past 0.8.139 must not use results from 33 commits past.
    target = (0, 8, 139, 30)
    assert (
        score_candidate(
            Path("results") / V139_33 / LINUX_GL_ENV, target, LINUX_GL_ENV, "OpenGL"
        )
        is None
    )
    assert (
        score_candidate(
            Path("results") / V139_27 / LINUX_GL_ENV, target, LINUX_GL_ENV, "OpenGL"
        )
        is not None
    )


def test_score_affinity_beats_version() -> None:
    target = (0, 8, 140, 0)
    exact_old = score_candidate(
        Path("results") / V138_RELEASE / LINUX_GL_ENV, target, LINUX_GL_ENV, "OpenGL"
    )
    other_os_new = score_candidate(
        Path("results") / V139_33 / "Darwin_arm64/gl_Apple/gslv_4.10",
        target,
        LINUX_GL_ENV,
        "OpenGL",
    )
    assert exact_old is not None
    assert other_os_new is not None
    assert exact_old > other_os_new


def test_get_local_contexts_dual(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _make_run(tmp_path, "xemu-0.8.136-1234", "Linux_x86_64/gl_Mesa_llvmpipe/glsl_4.50")
    _make_run(tmp_path, "xemu-0.8.136-1234", "Linux_x86_64/vk_Mesa_llvmpipe/glsl_4.50")

    contexts = get_local_contexts()
    assert len(contexts) == 2
    renderers = {ctx[2] for ctx in contexts}
    assert renderers == {"OpenGL", "Vulkan"}
    assert {ctx[0] for ctx in contexts} == {(0, 8, 136, 0)}


def test_get_local_context_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Set cwd to tmp_path where results/ is empty or missing
    monkeypatch.chdir(tmp_path)
    assert get_local_context() is None
    assert fetch_baseline.main([]) == 0


@pytest.mark.parametrize(
    "requested",
    [
        V139_33,
        f"  {V139_33}\n",
        f"archive/{V139_33}",
        f"refs/heads/archive/{V139_33}",
        f"https://xemu-project.github.io/xemu-nxdk_pgraph_tests_results/#{V139_33}",
        f"https://abaire.github.io/xemu-nxdk_pgraph_tests_results/#{V139_33}/Linux_x86_64",
        "04ff7fb4a7",
        "04ff7fb4a750496e311498550bfb8ce5f54b7534",
    ],
)
def test_resolve_baseline_branch(requested: str) -> None:
    assert resolve_baseline_branch(requested, ARCHIVE_BRANCHES) == f"archive/{V139_33}"


def test_resolve_baseline_branch_release_not_ambiguous() -> None:
    # The bare release id is a prefix of nothing else, but must resolve exactly.
    assert (
        resolve_baseline_branch(V139_RELEASE, ARCHIVE_BRANCHES)
        == f"archive/{V139_RELEASE}"
    )


def test_resolve_baseline_branch_ambiguous() -> None:
    with pytest.raises(BaselineResolutionError, match="ambiguous") as exc_info:
        resolve_baseline_branch("0.8.139", ARCHIVE_BRANCHES)
    assert V139_27 in str(exc_info.value)
    assert V139_33 in str(exc_info.value)


@pytest.mark.parametrize("requested", ["xemu-0.9.0-deadbeef", "nope", "   "])
def test_resolve_baseline_branch_no_match(requested: str) -> None:
    with pytest.raises(BaselineResolutionError):
        resolve_baseline_branch(requested, ARCHIVE_BRANCHES)


def test_extract_version_id_url_encoded() -> None:
    assert (
        extract_version_id(
            "https://xemu-project.github.io/xemu-nxdk_pgraph_tests_results/%23" + V139_27
        )
        == V139_27
    )


def test_read_override_file(tmp_path: Path) -> None:
    path = tmp_path / "xemu_baseline.txt"
    assert read_override_file(path) is None

    path.write_text("", encoding="utf-8")
    assert read_override_file(path) is None

    path.write_text(
        f"# Pinned baseline\n\n  https://x.github.io/r/#{V139_27}  \n", encoding="utf-8"
    )
    assert read_override_file(path) == f"https://x.github.io/r/#{V139_27}"


def test_list_archive_branches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        fetch_baseline,
        "git",
        lambda *_args: (
            f"abc\trefs/heads/archive/{V139_27}\ndef\trefs/heads/archive/{V139_33}\n"
        ),
    )
    assert fetch_baseline.list_archive_branches("url") == [
        f"archive/{V139_27}",
        f"archive/{V139_33}",
    ]


# --- main() integration ----------------------------------------------------


def _fake_clone_factory(
    clones: list[str], archive_contents: dict[str, list[str]]
) -> Callable[[str, str, Path], None]:
    """Returns a _clone replacement that materializes results for each branch."""

    def _fake_clone(_repo_url: str, branch: str, dest: Path) -> None:
        clones.append(branch)
        if branch == "main":
            for version in (V138_RELEASE, V139_RELEASE, V139_27, V139_33):
                _make_run(dest, version, LINUX_GL_ENV)
                _make_run(dest, version, LINUX_VK_ENV)
            return
        version = branch.removeprefix("archive/")
        for env in archive_contents.get(version, [LINUX_GL_ENV, LINUX_VK_ENV]):
            _make_run(dest, version, env)

    return _fake_clone


@pytest.fixture
def pr_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    _make_run(tmp_path, "xemu-0.8.140-3-g1234567890-1234", LINUX_GL_ENV)
    _make_run(tmp_path, "xemu-0.8.140-3-g1234567890-1234", LINUX_VK_ENV)
    monkeypatch.setattr(fetch_baseline, "list_archive_branches", lambda _url: ARCHIVE_BRANCHES)
    github_env = tmp_path / "github_env"
    monkeypatch.setenv("GITHUB_ENV", str(github_env))
    return tmp_path


def _read_env(path: Path) -> dict[str, str]:
    return dict(
        line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines()
    )


def test_main_auto_prefers_latest_prerelease(
    pr_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clones: list[str] = []
    monkeypatch.setattr(fetch_baseline, "_clone", _fake_clone_factory(clones, {}))

    assert fetch_baseline.main([]) == 0
    assert clones == ["main", f"archive/{V139_33}"]
    env = _read_env(pr_workspace / "github_env")
    assert env["XEMU_BASELINE_BRANCH"] == f"archive/{V139_33}"
    assert Path(env["XEMU_BASELINE_DIR"]) == (
        pr_workspace / "baseline-repo" / "results" / V139_33
    ).resolve()


def test_main_override_file(
    pr_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clones: list[str] = []
    monkeypatch.setattr(fetch_baseline, "_clone", _fake_clone_factory(clones, {}))
    (pr_workspace / "results" / "xemu_baseline.txt").write_text(
        f"https://xemu-project.github.io/xemu-nxdk_pgraph_tests_results/#{V139_27}\n",
        encoding="utf-8",
    )

    assert fetch_baseline.main([]) == 0
    # Manifest is not consulted for explicit overrides.
    assert clones == [f"archive/{V139_27}"]
    env = _read_env(pr_workspace / "github_env")
    assert env["XEMU_BASELINE_BRANCH"] == f"archive/{V139_27}"
    assert Path(env["XEMU_BASELINE_DIR"]) == (
        pr_workspace / "baseline-repo" / "results" / V139_27
    ).resolve()


def test_main_env_overrides_file(
    pr_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clones: list[str] = []
    monkeypatch.setattr(fetch_baseline, "_clone", _fake_clone_factory(clones, {}))
    (pr_workspace / "results" / "xemu_baseline.txt").write_text(
        V139_27, encoding="utf-8"
    )
    monkeypatch.setenv("XEMU_BASELINE", V139_RELEASE)

    assert fetch_baseline.main([]) == 0
    assert clones == [f"archive/{V139_RELEASE}"]


@pytest.mark.usefixtures("pr_workspace")
def test_main_cli_overrides_env(monkeypatch: pytest.MonkeyPatch) -> None:
    clones: list[str] = []
    monkeypatch.setattr(fetch_baseline, "_clone", _fake_clone_factory(clones, {}))
    monkeypatch.setenv("XEMU_BASELINE", V139_RELEASE)

    assert fetch_baseline.main(["--baseline", V138_RELEASE]) == 0
    assert clones == [f"archive/{V138_RELEASE}"]


def test_main_override_ignores_version_ceiling_single_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _make_run(tmp_path, "xemu-0.8.138-2-g9908494ec6-9908", LINUX_GL_ENV)
    monkeypatch.setattr(fetch_baseline, "list_archive_branches", lambda _url: ARCHIVE_BRANCHES)
    github_env = tmp_path / "github_env"
    monkeypatch.setenv("GITHUB_ENV", str(github_env))
    clones: list[str] = []
    monkeypatch.setattr(
        fetch_baseline,
        "_clone",
        _fake_clone_factory(
            clones, {V139_33: [LINUX_VK_ENV, LINUX_GL_ENV, "Darwin_arm64/gl_Apple/gslv_4.10"]}
        ),
    )

    assert fetch_baseline.main(["--baseline", V139_33]) == 0
    env = _read_env(github_env)
    # Single local context selects the best matching environment directory.
    assert Path(env["XEMU_BASELINE_DIR"]) == (
        tmp_path / "baseline-repo" / "results" / V139_33 / LINUX_GL_ENV
    ).resolve()


def test_main_invalid_override_fails(
    pr_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clones: list[str] = []
    monkeypatch.setattr(fetch_baseline, "_clone", _fake_clone_factory(clones, {}))
    (pr_workspace / "results" / "xemu_baseline.txt").write_text(
        "0.8.139", encoding="utf-8"
    )

    assert fetch_baseline.main([]) == 1
    assert clones == []


def test_main_resolve_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(fetch_baseline, "list_archive_branches", lambda _url: ARCHIVE_BRANCHES)
    clones: list[str] = []
    monkeypatch.setattr(fetch_baseline, "_clone", _fake_clone_factory(clones, {}))
    github_output = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(github_output))
    monkeypatch.setenv(
        "XEMU_BASELINE",
        f"https://xemu-project.github.io/xemu-nxdk_pgraph_tests_results/#{V139_33}",
    )

    assert fetch_baseline.main(["--resolve-only"]) == 0
    assert clones == []
    assert _read_env(github_output) == {
        "baseline_branch": f"archive/{V139_33}",
        "baseline_version": V139_33,
    }


def test_main_resolve_only_requires_baseline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert fetch_baseline.main(["--resolve-only"]) == 1


def test_main_resolve_only_invalid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(fetch_baseline, "list_archive_branches", lambda _url: ARCHIVE_BRANCHES)
    assert fetch_baseline.main(["--resolve-only", "--baseline", "nope"]) == 1
