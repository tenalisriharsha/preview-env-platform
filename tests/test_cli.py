import re
import shutil
import subprocess
from pathlib import Path

import pytest

from previewctl.cli import main

REPO_K8S_BASE = Path(__file__).resolve().parent.parent / "k8s" / "base"


class TestNameCommand:
    def test_prints_namespace(self, capsys):
        assert main(["name", "--repo", "octocat/hello-world", "--pr", "12"]) == 0
        assert capsys.readouterr().out.strip() == "preview-cfffe7-hello-world-pr-12"


class TestRenderCommand:
    def test_writes_overlay_and_reports(self, tmp_path, capsys):
        out = tmp_path / "overlay"
        rc = main(
            [
                "render",
                "--repo", "octocat/hello-world",
                "--pr", "12",
                "--image", "app",
                "--out", str(out),
            ]
        )
        assert rc == 0
        text = (out / "kustomization.yaml").read_text()
        assert "namespace: preview-cfffe7-hello-world-pr-12" in text
        assert "newTag: pr-12" in text
        printed = capsys.readouterr().out
        assert "host=pr-12.preview.example.com" in printed

    def test_custom_tag_and_domain(self, tmp_path):
        out = tmp_path / "overlay"
        main(
            [
                "render",
                "--repo", "a/b", "--pr", "3",
                "--image", "app", "--tag", "abc123",
                "--domain", "prev.internal", "--out", str(out),
            ]
        )
        text = (out / "kustomization.yaml").read_text()
        assert "newTag: abc123" in text
        assert "value: pr-3.prev.internal" in text

    def test_new_name_flag(self, tmp_path):
        out = tmp_path / "overlay"
        main(
            [
                "render",
                "--repo", "a/b", "--pr", "3",
                "--image", "preview-app", "--new-name", "ghcr.io/a/b/preview-app",
                "--out", str(out),
            ]
        )
        text = (out / "kustomization.yaml").read_text()
        assert "newName: ghcr.io/a/b/preview-app" in text

    def test_base_is_written_relative_to_overlay(self, tmp_path, monkeypatch):
        """--base is cwd-relative; kustomize reads it relative to the overlay."""
        base = tmp_path / "repo" / "k8s" / "base"
        base.mkdir(parents=True)
        monkeypatch.chdir(tmp_path / "repo")
        out = tmp_path / "repo" / "rendered" / "pr-4"
        main(
            [
                "render",
                "--repo", "a/b", "--pr", "4",
                "--image", "app", "--base", "./k8s/base", "--out", str(out),
            ]
        )
        text = (out / "kustomization.yaml").read_text()
        (match,) = re.findall(r"resources:\n  - (.+)\n", text)
        assert (out / match).resolve() == base.resolve()

    def test_without_base_flag_either_fails_clearly_or_builds(
        self, tmp_path, monkeypatch, capsys
    ):
        """Issue #12: omitting --base must not silently write a broken overlay.

        The CLI's --base default ("../../base") doesn't correspond to this
        repo's actual Kustomize base (k8s/base), so running `render` from a
        repo root without --base either must error out immediately with a
        clear message, or must produce an overlay that `kubectl kustomize`
        can actually build.
        """
        if shutil.which("kubectl") is None:
            pytest.skip("kubectl not available")

        repo = tmp_path / "repo"
        shutil.copytree(REPO_K8S_BASE, repo / "k8s" / "base")
        monkeypatch.chdir(repo)

        out = repo / "rendered" / "pr-9"
        rc = main(
            [
                "render",
                "--repo", "octocat/demo",
                "--pr", "9",
                "--image", "preview-app",
                "--out", str(out),
            ]
        )
        captured = capsys.readouterr()

        if rc != 0:
            assert "Traceback" not in captured.err
            assert captured.err.strip() != ""
            return

        result = subprocess.run(
            ["kubectl", "kustomize", str(out)],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, (
            "render reported success but the overlay it wrote is broken: "
            f"{result.stderr}"
        )


class TestMarkDeployedCommand:
    def test_annotates_the_pr_namespace(self, monkeypatch, capsys):
        calls = []
        monkeypatch.setattr(
            "previewctl.cli.kube.annotate_last_deployed",
            lambda ns: calls.append(ns),
        )
        rc = main(["mark-deployed", "--repo", "a/b", "--pr", "3"])
        assert rc == 0
        assert calls == ["preview-86f7e4-b-pr-3"]
        assert capsys.readouterr().out == "annotated preview-86f7e4-b-pr-3\n"


class TestCommentCommand:
    def test_fails_without_token(self, monkeypatch, capsys):
        monkeypatch.delenv("GITHUB_TOKEN", raising=False)
        rc = main(["comment", "--repo", "a/b", "--pr", "1", "--sha", "abc"])
        assert rc == 2
        assert "GITHUB_TOKEN" in capsys.readouterr().err

    def test_upserts_via_client(self, monkeypatch, capsys):
        monkeypatch.setenv("GITHUB_TOKEN", "t")
        calls = []

        class StubClient:
            def __init__(self, token, repo):
                calls.append(("init", token, repo))

            def upsert_comment(self, pr, body):
                calls.append(("upsert", pr, body))
                return "created"

        monkeypatch.setattr("previewctl.cli.comment_mod.GitHubClient", StubClient)
        rc = main(["comment", "--repo", "a/b", "--pr", "7", "--sha", "deadbeef"])
        assert rc == 0
        assert calls[0] == ("init", "t", "a/b")
        _, pr, body = calls[1]
        assert pr == 7
        assert "preview-86f7e4-b-pr-7" in body


class TestTeardownCommand:
    def test_dry_run_deletes_nothing(self, monkeypatch, capsys):
        monkeypatch.setattr(
            "previewctl.cli.kube.delete_namespace",
            lambda ns: pytest.fail("should not delete on dry-run"),
        )
        rc = main(["teardown", "--repo", "a/b", "--pr", "3", "--dry-run"])
        assert rc == 0
        assert "would delete namespace preview-86f7e4-b-pr-3" in capsys.readouterr().out

    def test_deletes_namespace(self, monkeypatch, capsys):
        deleted = []

        def delete(namespace):
            deleted.append(namespace)
            return True

        monkeypatch.setattr("previewctl.cli.kube.delete_namespace", delete)
        assert main(["teardown", "--repo", "a/b", "--pr", "3"]) == 0
        assert deleted == ["preview-86f7e4-b-pr-3"]
        assert capsys.readouterr().out == "deleted namespace preview-86f7e4-b-pr-3\n"

    def test_missing_namespace_succeeds(self, monkeypatch, capsys):
        # A PR whose deploy never created the namespace must not fail teardown.
        monkeypatch.setattr("previewctl.cli.kube.delete_namespace", lambda ns: False)
        assert main(["teardown", "--repo", "a/b", "--pr", "3"]) == 0
        assert capsys.readouterr().out == (
            "namespace preview-86f7e4-b-pr-3 not found, nothing to delete\n"
        )


class TestCleanupCommand:
    def test_dry_run_reports_expired(self, monkeypatch, capsys):
        from datetime import datetime, timedelta, timezone

        from previewctl.cleanup import PreviewEnvironment

        now = datetime.now(timezone.utc)
        envs = [
            PreviewEnvironment("preview-a-pr-1", now - timedelta(days=2), pr=1),
            PreviewEnvironment("preview-a-pr-2", now - timedelta(minutes=5), pr=2),
        ]
        monkeypatch.setattr("previewctl.cli.kube.list_preview_environments", lambda: envs)
        monkeypatch.setattr(
            "previewctl.cli.kube.delete_namespace",
            lambda ns: pytest.fail("should not delete on dry-run"),
        )
        rc = main(["cleanup", "--ttl", "24h", "--dry-run"])
        assert rc == 0
        out = capsys.readouterr().out
        assert "would delete preview-a-pr-1" in out
        assert "preview-a-pr-2" not in out

    def test_deletes_only_expired(self, monkeypatch):
        from datetime import datetime, timedelta, timezone

        from previewctl.cleanup import PreviewEnvironment

        now = datetime.now(timezone.utc)
        envs = [
            PreviewEnvironment("preview-a-pr-1", now - timedelta(days=2), pr=1),
            PreviewEnvironment("preview-a-pr-2", now - timedelta(minutes=5), pr=2),
        ]
        deleted = []

        def delete(namespace):
            deleted.append(namespace)
            return True

        monkeypatch.setattr("previewctl.cli.kube.list_preview_environments", lambda: envs)
        monkeypatch.setattr("previewctl.cli.kube.delete_namespace", delete)
        assert main(["cleanup", "--ttl", "24h"]) == 0
        assert deleted == ["preview-a-pr-1"]

    def test_reports_namespace_already_gone(self, monkeypatch, capsys):
        from datetime import datetime, timedelta, timezone

        from previewctl.cleanup import PreviewEnvironment

        envs = [
            PreviewEnvironment(
                "preview-a-pr-1", datetime.now(timezone.utc) - timedelta(days=2), pr=1
            )
        ]
        monkeypatch.setattr("previewctl.cli.kube.list_preview_environments", lambda: envs)
        monkeypatch.setattr("previewctl.cli.kube.delete_namespace", lambda ns: False)
        assert main(["cleanup", "--ttl", "24h"]) == 0
        assert capsys.readouterr().out == "preview-a-pr-1 already gone (pr=1)\n"

    def test_one_failure_does_not_stop_the_sweep(self, monkeypatch, capsys):
        # A namespace someone labelled preview.env/platform=true without the
        # preview- prefix (refused by kube.delete_namespace), and one that
        # hits an API error, must not block deleting the others; the run
        # still exits 1 so the CronJob's Job is marked failed.
        from datetime import datetime, timedelta, timezone

        from previewctl import kube
        from previewctl.cleanup import PreviewEnvironment

        old = datetime.now(timezone.utc) - timedelta(days=2)
        envs = [
            PreviewEnvironment("kube-system", old),
            PreviewEnvironment("preview-a-pr-1", old, pr=1),
            PreviewEnvironment("preview-a-pr-2", old, pr=2),
        ]
        deleted = []

        def delete(namespace):
            if namespace == "kube-system":
                raise ValueError("refusing to delete non-preview namespace 'kube-system'")
            if namespace == "preview-a-pr-1":
                raise kube.KubectlError("Unable to connect to the server")
            deleted.append(namespace)
            return True

        monkeypatch.setattr("previewctl.cli.kube.list_preview_environments", lambda: envs)
        monkeypatch.setattr("previewctl.cli.kube.delete_namespace", delete)
        assert main(["cleanup", "--ttl", "24h"]) == 1
        assert deleted == ["preview-a-pr-2"]
        captured = capsys.readouterr()
        assert captured.out == "deleted preview-a-pr-2 (pr=2)\n"
        assert captured.err == (
            "error: kube-system: refusing to delete non-preview namespace "
            "'kube-system'\n"
            "error: preview-a-pr-1: Unable to connect to the server\n"
        )

    def test_nothing_to_clean(self, monkeypatch, capsys):
        monkeypatch.setattr("previewctl.cli.kube.list_preview_environments", lambda: [])
        assert main(["cleanup", "--ttl", "1h"]) == 0
        assert "nothing to clean up" in capsys.readouterr().out


class TestErrorsExitCleanly:
    """Bad input and unreachable services print one line, not a traceback."""

    def test_invalid_ttl(self, capsys):
        assert main(["cleanup", "--ttl", "1w"]) == 1
        err = capsys.readouterr().err
        assert err.startswith("error: invalid TTL '1w'")
        assert "Traceback" not in err

    def test_invalid_pr_number(self, capsys):
        assert main(["name", "--repo", "a/b", "--pr", "0"]) == 1
        assert capsys.readouterr().err == (
            "error: pr_number must be a positive integer\n"
        )

    def test_kubectl_failure(self, monkeypatch, capsys):
        from previewctl.kube import KubectlError

        def boom(namespace):
            raise KubectlError("Unable to connect to the server")

        monkeypatch.setattr("previewctl.cli.kube.delete_namespace", boom)
        assert main(["teardown", "--repo", "a/b", "--pr", "3"]) == 1
        assert capsys.readouterr().err == "error: Unable to connect to the server\n"

    def test_github_failure(self, monkeypatch, capsys):
        from previewctl.comment import GitHubError

        class FailingClient:
            def __init__(self, token, repo):
                pass

            def upsert_comment(self, pr, body):
                raise GitHubError("GitHub API GET ... failed: HTTP 401 Bad credentials")

        monkeypatch.setenv("GITHUB_TOKEN", "t")
        monkeypatch.setattr("previewctl.cli.comment_mod.GitHubClient", FailingClient)
        assert main(["comment", "--repo", "a/b", "--pr", "1", "--sha", "abc"]) == 1
        assert "HTTP 401 Bad credentials" in capsys.readouterr().err
