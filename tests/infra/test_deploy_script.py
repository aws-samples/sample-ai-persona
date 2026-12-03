"""Checks for deploy.sh.

Does not touch AWS, Docker or CDK. Fake aws, docker, npx and npm are put at the head
of PATH and record their calls and fail, to verify the script stops where it should.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent.parent
SCRIPT = ROOT / "deploy.sh"

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("git") is None,
    reason="bash and git are required",
)


def _fake_tools(bin_dir: Path, calls: Path) -> None:
    bin_dir.mkdir()
    for tool in ("aws", "docker", "npx", "npm"):
        fake = bin_dir / tool
        fake.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{calls}"\nexit 97\n')
        fake.chmod(0o755)


def _run(
    args: list[str], cwd: Path, path_prefix: Path, *, stdin: str = ""
) -> subprocess.CompletedProcess:
    env = {"PATH": f"{path_prefix}:/usr/bin:/bin", "HOME": str(cwd), "LANG": "C.UTF-8"}
    return subprocess.run(
        ["bash", str(cwd / "deploy.sh"), *args],
        cwd=cwd,
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.fixture(scope="module")
def template_repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A Git work tree holding only deploy.sh and cdk/bin/app.ts (built once)."""
    repo = tmp_path_factory.mktemp("template") / "repo"
    (repo / "cdk" / "bin").mkdir(parents=True)
    shutil.copy(SCRIPT, repo / "deploy.sh")
    (repo / "cdk" / "bin" / "app.ts").write_text("// stub\n")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], cwd=repo, check=True)
    subprocess.run([*git, "add", "."], cwd=repo, check=True)
    subprocess.run([*git, "commit", "-q", "-m", "init"], cwd=repo, check=True)
    return repo


@pytest.fixture
def workspace(tmp_path: Path, template_repo: Path) -> tuple[Path, Path, Path]:
    """A per-test work tree (cloned from the template, so changes do not leak to other tests)."""
    repo = tmp_path / "repo"
    shutil.copytree(template_repo, repo, symlinks=True)
    calls = tmp_path / "calls.log"
    calls.touch()
    bin_dir = tmp_path / "bin"
    _fake_tools(bin_dir, calls)
    return repo, bin_dir, calls


def test_script_has_valid_bash_syntax():
    result = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_help_lists_the_three_options_without_touching_aws(workspace):
    repo, bin_dir, calls = workspace
    result = _run(["--help"], repo, bin_dir)

    assert result.returncode == 0
    for option in ("--restart-app", "--image-tag", "--region"):
        assert option in result.stdout
    # v0 options were removed
    for removed in ("--skip-cognito", "--skip-memory", "--self-signup"):
        assert removed not in result.stdout
    assert calls.read_text() == ""


def test_dirty_working_tree_stops_before_any_aws_call(workspace):
    repo, bin_dir, calls = workspace
    (repo / "uncommitted.txt").write_text("local change\n")

    result = _run([], repo, bin_dir)

    assert result.returncode != 0
    assert "作業ツリー" in result.stdout + result.stderr
    assert calls.read_text() == ""


GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]


@pytest.fixture
def image_workspace(workspace):
    """The workspace plus the real .dockerignore and files inside and outside the image."""
    repo, bin_dir, calls = workspace
    shutil.copy(ROOT / ".dockerignore", repo / ".dockerignore")
    for rel in ("cdk/parameters.ts", "Dockerfile", "src/app.py", "docs/guide.md"):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text("original\n")
    subprocess.run([*GIT, "add", "."], cwd=repo, check=True)
    subprocess.run([*GIT, "commit", "-q", "-m", "files"], cwd=repo, check=True)
    return repo, bin_dir, calls


@pytest.mark.parametrize(
    "rel",
    [
        "cdk/parameters.ts",
        "docs/guide.md",
        "scripts/new_tool.py",
        "cdk/lib/new-construct.ts",
    ],
)
def test_changes_outside_the_image_do_not_stop_the_deploy(image_workspace, rel):
    """Files excluded by .dockerignore do not change the image, so no commit is needed."""
    repo, bin_dir, calls = image_workspace
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text("edited by the user\n")

    result = _run([], repo, bin_dir)

    assert "未コミット" not in result.stdout + result.stderr
    # Passes the work tree check and reaches the AWS call (the fake aws fails)
    assert "aws sts get-caller-identity" in calls.read_text()


@pytest.mark.parametrize(
    "rel",
    [
        "src/app.py",
        "Dockerfile",
        ".dockerignore",
        "web/templates/new.html",
        "pyproject.toml",
    ],
)
def test_changes_inside_the_image_stop_before_any_aws_call(image_workspace, rel):
    repo, bin_dir, calls = image_workspace
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text("edited by the user\n")

    result = _run([], repo, bin_dir)

    assert result.returncode != 0
    assert "作業ツリー" in result.stdout + result.stderr
    assert rel in result.stdout + result.stderr
    assert calls.read_text() == ""


def test_negation_in_dockerignore_falls_back_to_checking_everything(image_workspace):
    """A `!` pattern re-includes files, so the script does not try to interpret it."""
    repo, bin_dir, calls = image_workspace
    with (repo / ".dockerignore").open("a") as f:
        f.write("!cdk/parameters.ts\n")
    subprocess.run([*GIT, "commit", "-q", "-am", "negation"], cwd=repo, check=True)
    (repo / "cdk" / "parameters.ts").write_text("edited by the user\n")

    result = _run([], repo, bin_dir)

    assert result.returncode != 0
    assert "作業ツリー" in result.stdout + result.stderr
    assert calls.read_text() == ""


def test_unknown_option_is_rejected(workspace):
    repo, bin_dir, calls = workspace
    result = _run(["--skip-cognito"], repo, bin_dir)
    assert result.returncode != 0
    assert calls.read_text() == ""


def test_unset_image_tag_is_refused(workspace):
    repo, bin_dir, calls = workspace
    result = _run(["--image-tag", "unset"], repo, bin_dir)
    assert result.returncode != 0
    assert "unset" in result.stdout + result.stderr
    assert calls.read_text() == ""


def test_region_option_reaches_every_cdk_deploy(workspace, tmp_path):
    """--region is passed to CDK as -c region=..., not only to bootstrap and the CLI."""
    repo, _, _ = workspace
    calls = tmp_path / "ok-calls.log"
    calls.touch()
    ok_bin = tmp_path / "ok-bin"
    ok_bin.mkdir()
    for tool in ("aws", "docker", "npx", "npm"):
        fake = ok_bin / tool
        fake.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{calls}"\necho 123\nexit 0\n')
        fake.chmod(0o755)

    result = _run(["--region", "us-west-2", "--image-tag", "abc1234"], repo, ok_bin)

    assert result.returncode == 0, result.stdout + result.stderr
    deploys = [
        line for line in calls.read_text().splitlines() if " cdk deploy " in line
    ]
    assert len(deploys) == 2  # Data/Edge and App
    assert all("-c region=us-west-2" in line for line in deploys)
    bootstraps = [
        line for line in calls.read_text().splitlines() if "cdk bootstrap" in line
    ]
    assert any("aws://123/us-west-2" in line for line in bootstraps)


# --nemotron-dataset-key becomes -c closedNemotronDatasetKey only with --closed


def _ok_tools(
    tmp_path: Path,
    *,
    resolver_ids: str = "",
    endpoint_az_count: str = "1",
    app_stack_exists: bool = True,
    bpa: str = "off\tallowed",
) -> tuple[Path, Path]:
    """Fake tools that succeed; aws answers the closed-network guard's queries.

    resolver_ids and endpoint_az_count are what the deployed App reports
    (empty resolver_ids means no Resolver Inbound Endpoint). bpa is the
    account's VPC Block Public Access mode and whether exclusions are allowed.
    """
    calls = tmp_path / "ok-calls.log"
    calls.touch()
    ok_bin = tmp_path / "ok-bin"
    ok_bin.mkdir()
    for tool in ("docker", "npx", "npm"):
        fake = ok_bin / tool
        fake.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{calls}"\necho 123\nexit 0\n')
        fake.chmod(0o755)
    missing = (
        ""
        if app_stack_exists
        else '  *"describe-stacks --stack-name AIPersonaDevClosed-App --region ap-northeast-1")\n'
        '    echo "Stack with id AIPersonaDevClosed-App does not exist" >&2; exit 254 ;;\n'
    )
    fake_aws = ok_bin / "aws"
    fake_aws.write_text(
        "#!/bin/sh\n"
        f'echo "aws $*" >> "{calls}"\n'
        'case "$*" in\n'
        f"{missing}"
        f'  *describe-stack-resources*Route53Resolver*) echo "{resolver_ids}" ;;\n'
        '  *describe-stack-resources*VPCEndpoint*) echo "vpce-1\tvpce-2" ;;\n'
        f'  *describe-vpc-endpoints*) echo "{endpoint_az_count}" ;;\n'
        f'  *describe-vpc-block-public-access-options*) printf "{bpa}\\n" ;;\n'
        "  *) echo 123 ;;\n"
        "esac\n"
        "exit 0\n"
    )
    fake_aws.chmod(0o755)
    return ok_bin, calls


_CLOSED = [
    "--closed",
    "--certificate-arn",
    "arn:aws:acm:ap-northeast-1:123456789012:certificate/0",
    "--domain-name",
    "ai-persona.closed.example",
    "--create-test-environment",
    "--image-tag",
    "abc1234",
]


def test_nemotron_dataset_key_needs_closed(workspace):
    repo, bin_dir, calls = workspace
    result = _run(["--nemotron-dataset-key", "closed/n.parquet"], repo, bin_dir)
    assert result.returncode != 0
    assert "--nemotron-dataset-key" in result.stdout + result.stderr
    assert calls.read_text() == ""


def test_nemotron_dataset_key_reaches_every_closed_cdk_deploy(workspace, tmp_path):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path)
    result = _run(
        [*_CLOSED, "--nemotron-dataset-key", "closed/n.parquet"], repo, ok_bin
    )
    assert result.returncode == 0, result.stdout + result.stderr
    deploys = [
        line for line in calls.read_text().splitlines() if " cdk deploy " in line
    ]
    assert len(deploys) == 2
    assert all("-c closedNemotronDatasetKey=closed/n.parquet" in d for d in deploys)


def test_closed_deploy_without_the_key_passes_no_key_context(workspace, tmp_path):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path)
    result = _run(_CLOSED, repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "closedNemotronDatasetKey" not in calls.read_text()


# --inference-scope is passed only to the context of the target Stage.
# Public uses -c inferenceScope=<value>, --closed uses -c closedInferenceScope=<value> (the closed
# synth also builds the public Stage, so a shared name would affect it too)


def _deploys(calls: Path) -> list[str]:
    return [line for line in calls.read_text().splitlines() if " cdk deploy " in line]


@pytest.mark.parametrize(
    ("base", "context", "other"),
    [
        (["--image-tag", "abc1234"], "-c inferenceScope=jp", "closedInferenceScope"),
        (_CLOSED, "-c closedInferenceScope=jp", "-c inferenceScope="),
    ],
    ids=["public", "closed"],
)
def test_inference_scope_reaches_only_the_target_stage(
    workspace, tmp_path, base, context, other
):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path)
    result = _run([*base, "--inference-scope", "jp"], repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    deploys = _deploys(calls)
    assert len(deploys) == 2
    assert all(context in d for d in deploys)
    assert not any(other in d for d in deploys)
    assert "推論の範囲: jp" in result.stdout


def test_without_inference_scope_no_context_and_the_default_is_shown(
    workspace, tmp_path
):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path)
    result = _run(["--image-tag", "abc1234"], repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "inferenceScope" not in calls.read_text()
    assert "推論の範囲: 指定なし（parameters.ts の値か global）" in result.stdout


def test_scope_is_shown_before_the_first_cdk_deploy(workspace, tmp_path):
    repo, _, _ = workspace
    ok_bin, _ = _ok_tools(tmp_path)
    result = _run(
        ["--image-tag", "abc1234", "--inference-scope", "global"], repo, ok_bin
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "推論の範囲: global" in result.stdout.split("Step 2")[0]


@pytest.mark.parametrize("value", ["us", "JP-East", ""])
def test_unknown_inference_scope_stops_before_any_aws_call(workspace, value):
    repo, bin_dir, calls = workspace
    result = _run(["--inference-scope", value], repo, bin_dir)
    assert result.returncode == 1
    assert "--inference-scope" in result.stdout + result.stderr
    assert calls.read_text() == ""


def test_help_lists_inference_scope(workspace):
    repo, bin_dir, calls = workspace
    result = _run(["--help"], repo, bin_dir)
    assert result.returncode == 0
    assert "--inference-scope" in result.stdout
    assert calls.read_text() == ""


# --endpoint-az-count, --create-resolver-endpoint and --resolver-allowed-cidrs are passed to the
# two cdk deploys as context only with --closed

_U2_OPTIONS = [
    "--endpoint-az-count",
    "2",
    "--create-resolver-endpoint",
    "--resolver-allowed-cidrs",
    "10.1.0.0/16,10.2.0.0/16",
]
_U2_CONTEXT = [
    "-c closedEndpointAzCount=2",
    "-c closedCreateResolverEndpoint=true",
    "-c closedResolverAllowedCidrs=10.1.0.0/16,10.2.0.0/16",
]


def test_closed_network_options_reach_every_closed_cdk_deploy(workspace, tmp_path):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path)
    result = _run([*_CLOSED, *_U2_OPTIONS], repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    deploys = _deploys(calls)
    assert len(deploys) == 2
    for context in _U2_CONTEXT:
        assert all(context in d for d in deploys), context


def test_closed_deploy_without_the_options_passes_no_u2_context(workspace, tmp_path):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path)
    result = _run(_CLOSED, repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    text = calls.read_text()
    for key in (
        "closedEndpointAzCount",
        "closedCreateResolverEndpoint",
        "closedResolverAllowedCidrs",
    ):
        assert key not in text


@pytest.mark.parametrize(
    "option",
    [
        ["--endpoint-az-count", "1"],
        ["--create-resolver-endpoint"],
        ["--resolver-allowed-cidrs", "10.1.0.0/16"],
    ],
    ids=["az-count", "create-resolver", "resolver-cidrs"],
)
def test_closed_network_options_need_closed(workspace, option):
    repo, bin_dir, calls = workspace
    result = _run(option, repo, bin_dir)
    assert result.returncode != 0
    assert option[0] in result.stdout + result.stderr
    assert calls.read_text() == ""


@pytest.mark.parametrize("value", ["0", "3", "two", ""])
def test_endpoint_az_count_other_than_1_or_2_stops_before_any_aws_call(
    workspace, value
):
    repo, bin_dir, calls = workspace
    result = _run([*_CLOSED, "--endpoint-az-count", value], repo, bin_dir)
    assert result.returncode == 1
    assert "--endpoint-az-count" in result.stdout + result.stderr
    assert calls.read_text() == ""


def test_help_lists_the_closed_network_options(workspace):
    repo, bin_dir, calls = workspace
    result = _run(["--help"], repo, bin_dir)
    assert result.returncode == 0
    for option in (
        "--endpoint-az-count",
        "--create-resolver-endpoint",
        "--resolver-allowed-cidrs",
    ):
        assert option in result.stdout
    assert calls.read_text() == ""


def test_redeploy_command_includes_the_closed_network_options(workspace, tmp_path):
    repo, _, _ = workspace
    ok_bin, _ = _ok_tools(tmp_path)
    result = _run([*_CLOSED, *_U2_OPTIONS], repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    redeploy = next(
        line for line in result.stdout.splitlines() if line.startswith("再デプロイ")
    )
    assert "--endpoint-az-count 2" in redeploy
    assert "--create-resolver-endpoint" in redeploy
    assert "--resolver-allowed-cidrs 10.1.0.0/16,10.2.0.0/16" in redeploy


# The Resolver and AZ count are passed only as arguments, so compare with the deployed App and stop
# to keep a redeploy that forgets them from removing the Resolver or collapsing endpoints into one AZ

_RESOLVER = ["--create-resolver-endpoint", "--resolver-allowed-cidrs", "10.1.0.0/16"]


def test_redeploy_without_the_resolver_option_stops_before_any_cdk_deploy(
    workspace, tmp_path
):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path, resolver_ids="rslvr-in-1")
    result = _run(_CLOSED, repo, ok_bin)
    assert result.returncode == 1
    output = result.stdout + result.stderr
    assert "rslvr-in-1" in output
    assert "--remove-resolver-endpoint" in output
    assert "cdk" not in calls.read_text()


@pytest.mark.parametrize(
    ("options", "context"),
    [
        (_RESOLVER, "-c closedCreateResolverEndpoint=true"),
        (["--remove-resolver-endpoint"], "-c closedCreateResolverEndpoint=false"),
    ],
    ids=["keep", "remove"],
)
def test_redeploy_with_an_explicit_resolver_choice_proceeds(
    workspace, tmp_path, options, context
):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path, resolver_ids="rslvr-in-1")
    result = _run([*_CLOSED, *options], repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    deploys = _deploys(calls)
    assert len(deploys) == 2
    assert all(context in d for d in deploys)


def test_remove_resolver_is_not_repeated_in_the_redeploy_command(workspace, tmp_path):
    repo, _, _ = workspace
    ok_bin, _ = _ok_tools(tmp_path, resolver_ids="rslvr-in-1")
    result = _run([*_CLOSED, "--remove-resolver-endpoint"], repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    redeploy = next(
        line for line in result.stdout.splitlines() if line.startswith("再デプロイ")
    )
    assert "resolver" not in redeploy


def test_create_and_remove_resolver_together_stop_before_any_aws_call(workspace):
    repo, bin_dir, calls = workspace
    result = _run([*_CLOSED, *_RESOLVER, "--remove-resolver-endpoint"], repo, bin_dir)
    assert result.returncode == 1
    assert "--remove-resolver-endpoint" in result.stdout + result.stderr
    assert calls.read_text() == ""


def test_redeploy_of_a_two_az_stack_without_the_az_count_stops(workspace, tmp_path):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path, endpoint_az_count="2")
    result = _run(_CLOSED, repo, ok_bin)
    assert result.returncode == 1
    assert "--endpoint-az-count" in result.stdout + result.stderr
    assert "cdk" not in calls.read_text()


@pytest.mark.parametrize("count", ["1", "2"])
def test_redeploy_of_a_two_az_stack_with_an_explicit_az_count_proceeds(
    workspace, tmp_path, count
):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path, endpoint_az_count="2")
    result = _run([*_CLOSED, "--endpoint-az-count", count], repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    assert all(f"-c closedEndpointAzCount={count}" in d for d in _deploys(calls))


def test_first_closed_deploy_skips_the_deployed_state_check(workspace, tmp_path):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path, app_stack_exists=False)
    result = _run(_CLOSED, repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "まだありません" in result.stdout
    assert "describe-stack-resources" not in calls.read_text()


def test_public_deploy_does_not_check_the_closed_stack(workspace, tmp_path):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(
        tmp_path, resolver_ids="rslvr-in-1", endpoint_az_count="2"
    )
    result = _run(["--image-tag", "abc1234"], repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "describe-stack-resources" not in calls.read_text()


# --allowed-ips is passed to the public Stage as -c allowedIpAddresses=<CIDRs> (CloudFront WAF IPSet),
# the same way as --inference-scope. The CDK synth validates the CIDRs.

_IPS = "203.0.113.0/24,198.51.100.1/32"


def test_allowed_ips_reach_every_public_cdk_deploy(workspace, tmp_path):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path)
    result = _run(["--image-tag", "abc1234", "--allowed-ips", _IPS], repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    deploys = _deploys(calls)
    assert len(deploys) == 2
    assert all(f"-c allowedIpAddresses={_IPS}" in d for d in deploys)


def test_public_deploy_without_allowed_ips_passes_no_context(workspace, tmp_path):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path)
    result = _run(["--image-tag", "abc1234"], repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "allowedIpAddresses" not in calls.read_text()


@pytest.mark.parametrize(
    "args",
    [
        ["--allowed-ips"],
        ["--allowed-ips", ""],
        ["--allowed-ips", ","],
        ["--allowed-ips", " , "],
    ],
    ids=["missing", "empty", "comma", "blank"],
)
def test_allowed_ips_without_a_value_stops_before_any_aws_call(workspace, args):
    repo, bin_dir, calls = workspace
    result = _run(args, repo, bin_dir)
    assert result.returncode != 0
    assert "--allowed-ips には" in result.stdout + result.stderr
    assert calls.read_text() == ""


def test_allowed_ips_is_refused_with_closed(workspace):
    repo, bin_dir, calls = workspace
    result = _run([*_CLOSED, "--allowed-ips", _IPS], repo, bin_dir)
    assert result.returncode != 0
    assert "公開の Stage だけ" in result.stdout + result.stderr
    assert calls.read_text() == ""


def test_redeploy_command_includes_allowed_ips(workspace, tmp_path):
    repo, _, _ = workspace
    ok_bin, _ = _ok_tools(tmp_path)
    result = _run(
        ["--image-tag", "abc1234", "--inference-scope", "jp", "--allowed-ips", _IPS],
        repo,
        ok_bin,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    redeploy = next(
        line for line in result.stdout.splitlines() if line.startswith("再デプロイ")
    )
    assert f"--inference-scope jp --allowed-ips {_IPS}" in redeploy


def test_help_lists_allowed_ips(workspace):
    repo, bin_dir, _ = workspace
    result = _run(["--help"], repo, bin_dir)
    assert "--allowed-ips" in result.stdout


def test_spaces_in_allowed_ips_are_removed(workspace, tmp_path):
    """A value like "a, b" reaches CDK and the redeploy command as one argument "a,b"."""
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path)
    spaced = "203.0.113.0/24, 198.51.100.1/32"
    result = _run(["--image-tag", "abc1234", "--allowed-ips", spaced], repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    assert all(f"-c allowedIpAddresses={_IPS} " in f"{d} " for d in _deploys(calls))
    redeploy = next(
        line for line in result.stdout.splitlines() if line.startswith("再デプロイ")
    )
    assert redeploy.endswith(f"--allowed-ips {_IPS}")


@pytest.mark.parametrize(
    ("args", "shown"),
    [
        (["--allowed-ips", _IPS], f"IP 制限: {_IPS}"),
        ([], "IP 制限: 指定なし（parameters.ts の値。既定はなし）"),
    ],
    ids=["given", "omitted"],
)
def test_ip_restriction_is_shown_before_the_first_cdk_deploy(
    workspace, tmp_path, args, shown
):
    repo, _, _ = workspace
    ok_bin, _ = _ok_tools(tmp_path)
    result = _run(["--image-tag", "abc1234", *args], repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    assert shown in result.stdout
    assert result.stdout.index(shown) < result.stdout.index("Step 1")


def test_closed_deploy_does_not_show_the_ip_restriction(workspace, tmp_path):
    repo, _, _ = workspace
    ok_bin, _ = _ok_tools(tmp_path)
    result = _run(_CLOSED, repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "IP 制限:" not in result.stdout


# VPC Block Public Access: with it on, CloudFront cannot create or update the VPC origin in the ALB
# subnets. deploy.sh asks before passing -c vpcBpaExclusion=true (the CDK then excludes those subnets).

_BPA_ON = "block-ingress\tallowed"


def test_bpa_on_and_agreed_passes_the_exclusion_context(workspace, tmp_path):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path, bpa=_BPA_ON)
    result = _run(["--image-tag", "abc1234"], repo, ok_bin, stdin="y\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "VPC Block Public Access" in result.stdout
    deploys = _deploys(calls)
    assert len(deploys) == 2
    assert all("-c vpcBpaExclusion=true" in d for d in deploys)


@pytest.mark.parametrize(
    "answer", ["n\n", "", "yes please\n"], ids=["no", "eof", "other"]
)
def test_bpa_on_and_not_agreed_stops_before_any_cdk_call(workspace, tmp_path, answer):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path, bpa=_BPA_ON)
    result = _run(["--image-tag", "abc1234"], repo, ok_bin, stdin=answer)
    assert result.returncode != 0
    assert "npx " not in calls.read_text()
    assert "--allow-bpa-exclusion" in result.stdout + result.stderr


def test_allow_bpa_exclusion_skips_the_question_and_is_kept_in_the_redeploy_command(
    workspace, tmp_path
):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path, bpa="block-bidirectional\tallowed")
    result = _run(["--image-tag", "abc1234", "--allow-bpa-exclusion"], repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    assert all("-c vpcBpaExclusion=true" in d for d in _deploys(calls))
    redeploy = next(
        line for line in result.stdout.splitlines() if line.startswith("再デプロイ")
    )
    assert redeploy.endswith("--allow-bpa-exclusion")


@pytest.mark.parametrize(
    "extra", [[], ["--allow-bpa-exclusion"]], ids=["plain", "flag"]
)
def test_bpa_off_passes_no_exclusion_context(workspace, tmp_path, extra):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path)
    result = _run(["--image-tag", "abc1234", *extra], repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "vpcBpaExclusion" not in calls.read_text()


def test_bpa_on_with_exclusions_not_allowed_stops_before_any_cdk_call(
    workspace, tmp_path
):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path, bpa="block-ingress\tnot-allowed")
    result = _run(["--image-tag", "abc1234", "--allow-bpa-exclusion"], repo, ok_bin)
    assert result.returncode != 0
    assert "not-allowed" in result.stdout + result.stderr
    assert "npx " not in calls.read_text()


def test_closed_deploy_does_not_check_bpa(workspace, tmp_path):
    repo, _, _ = workspace
    ok_bin, calls = _ok_tools(tmp_path, bpa=_BPA_ON)
    result = _run(_CLOSED, repo, ok_bin)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "block-public-access" not in calls.read_text()
    assert "vpcBpaExclusion" not in calls.read_text()


def test_allow_bpa_exclusion_is_refused_with_closed(workspace):
    repo, bin_dir, calls = workspace
    result = _run([*_CLOSED, "--allow-bpa-exclusion"], repo, bin_dir)
    assert result.returncode != 0
    assert "--allow-bpa-exclusion" in result.stdout + result.stderr
    assert calls.read_text() == ""


def test_help_lists_allow_bpa_exclusion(workspace):
    repo, bin_dir, _ = workspace
    result = _run(["--help"], repo, bin_dir)
    assert "--allow-bpa-exclusion" in result.stdout
