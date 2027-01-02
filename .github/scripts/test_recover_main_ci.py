import copy
import io
import json
import os
import subprocess
import tempfile
import textwrap
import unittest
import urllib.error
import urllib.parse
import zipfile
from pathlib import Path
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import recover_main_ci as recovery

original_api = recovery.api

REPO = "Jonathan-Harris1975/HIVE"
SHA = "a" * 40
OTHER = "b" * 40


def run(workflow, **changes):
    return {"id": 71, "head_sha": SHA, "head_branch": "main", "event": "workflow_dispatch",
        "path": ".github/workflows/" + workflow, "head_repository": {"full_name": REPO},
        "status": "completed", "conclusion": "success", **changes}


class Github:
    def __init__(self):
        self.sha = SHA
        self.runs = {}
        self.artifacts = []
        self.calls = []
        self.fail_post = False
        self.after_post = None
        self.run = {"id": 12, "path": ".github/workflows/trusted-automation.yml", "head_branch": "main",
            "event": "workflow_run", "head_sha": OTHER, "head_repository": {"full_name": REPO}, "run_attempt": 1}
        self.jobs = [{"name": recovery.JOB_NAME,
            "steps": [{"name": "Claim exact-main recovery attempt", "conclusion": "success"}]}]

    @property
    def posts(self):
        return [call for call in self.calls if call[0] == "POST"]

    def __call__(self, method, path, payload=None):
        self.calls.append((method, path, payload))
        if method == "POST":
            if self.fail_post:
                raise TimeoutError("synthetic private transport message must not be retained")
            if self.after_post:
                self.after_post()
            return None
        if path.endswith("git/ref/heads/main"):
            return {"object": {"sha": self.sha}}
        if "/actions/workflows/" in path:
            workflow = path.split("/actions/workflows/", 1)[1].split("/", 1)[0]
            rows = self.runs.get(workflow, [])
            return rows if isinstance(rows, dict) else {"total_count": len(rows), "workflow_runs": rows}
        if path.endswith("/actions/artifacts/5"):
            return self.artifacts[0]
        if "/actions/artifacts?" in path:
            return self.artifacts if isinstance(self.artifacts, dict) else {"total_count": len(self.artifacts), "artifacts": self.artifacts}
        if path.endswith("/actions/runs/12"):
            return self.run
        if path.endswith("/actions/runs/12/jobs?per_page=100"):
            return {"total_count": len(self.jobs), "jobs": self.jobs}
        raise AssertionError("Unexpected fixture endpoint: " + path)


class RecoverMainCITests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.receipt_path = Path(self.temporary.name) / recovery.RECEIPT_FILE
        self.github = Github()
        self.environment = {"GITHUB_RUN_ID": "12", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_JOB": "recover_main_ci",
            "GITHUB_WORKFLOW_REF": REPO + "/.github/workflows/trusted-automation.yml@refs/heads/main",
            "MAIN_CI_RECOVERY_RECEIPT_PATH": str(self.receipt_path), "GITHUB_OUTPUT": str(Path(self.temporary.name) / "output")}
        for patcher in (patch.object(recovery, "REPO", REPO), patch.object(recovery, "TOKEN", "fixture"),
                        patch.object(recovery, "api", self.github), patch.dict(os.environ, self.environment)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def trusted_artifact(self):
        self.github.artifacts = [{"id": 5, "name": "main-ci-recovery-" + SHA, "expired": False,
            "workflow_run": {"id": 12, "head_branch": "main", "repository_id": 3, "head_repository_id": 3}}]
        return {"schema_version": 1, "repository": REPO, "observed_main_sha": SHA,
            "recovery_job": "recover_main_ci", "workflow_ref": self.environment["GITHUB_WORKFLOW_REF"],
            "workflow_run_id": "12", "workflow_run_attempt": "1", "requested_workflows": ["ci.yml"],
            "attempts": [], "stage": "planned", "release_verified": False, "kind": "main_checks"}

    def plan_and_dispatch(self):
        planned = recovery.recover()
        if not planned:
            return False
        receipt = json.loads(self.receipt_path.read_text())
        self.last_claim = copy.deepcopy(receipt)
        self.github.artifacts = [{"id": 5, "name": recovery.claim_name(SHA, receipt["kind"]), "expired": False,
            "workflow_run": {"id": 12, "head_branch": "main", "repository_id": 3, "head_repository_id": 3}}]
        self.github.run["head_repository"] = {"full_name": recovery.REPO}
        with patch.object(recovery, "download_receipt", return_value=receipt), patch.dict(os.environ, {"MAIN_CI_CLAIM_ARTIFACT_ID": "5"}):
            return recovery.dispatch_claimed()

    def test_all_eight_repository_maps_dispatch_only_their_native_checks(self):
        for repository, workflows in recovery.REQUIRED_WORKFLOWS.items():
            with self.subTest(repository=repository), patch.object(recovery, "REPO", repository), patch.dict(os.environ, {
                    "GITHUB_WORKFLOW_REF": repository + "/.github/workflows/trusted-automation.yml@refs/heads/main"}):
                self.github.calls.clear()
                self.github.artifacts = []
                self.assertTrue(self.plan_and_dispatch())
                self.assertEqual([call[1].split("/workflows/", 1)[1].split("/", 1)[0] for call in self.github.posts], list(workflows))
                self.assertTrue(all(call[2] == {"ref": "main"} for call in self.github.posts))
        self.assertEqual(len(recovery.REQUIRED_WORKFLOWS["Jonathan-Harris1975/MAST"]), 3)
        self.assertIn("ebook-subsystem-ci.yml", recovery.REQUIRED_WORKFLOWS["Jonathan-Harris1975/jonathan-harris-website"])

    def test_recorded_failure_cancellation_skip_or_pending_is_not_retried(self):
        for status, conclusion in [("completed", "failure"), ("completed", "cancelled"),
                                   ("completed", "skipped"), ("queued", None), ("in_progress", None)]:
            with self.subTest(status=status, conclusion=conclusion):
                self.github.runs = {workflow: [run(workflow, status=status, conclusion=conclusion)]
                    for workflow in recovery.REQUIRED_WORKFLOWS[REPO]}
                self.assertFalse(recovery.recover())
                self.assertEqual(self.github.posts, [])

    def test_partial_inventory_holds_before_any_dispatch(self):
        self.github.runs["security.yml"] = {"total_count": 101, "workflow_runs": []}
        with self.assertRaises(recovery.RecoveryHold):
            recovery.recover()
        self.assertEqual(self.github.posts, [])

    def test_wrong_revision_branch_workflow_or_origin_holds(self):
        for change in ({"head_sha": OTHER}, {"head_branch": "untrusted"}, {"path": "elsewhere.yml"},
                       {"path": None}, {"head_repository": {"full_name": "other/repo"}}, {"status": None}):
            with self.subTest(change=change):
                self.github.runs["ci.yml"] = [run("ci.yml", **change)]
                with self.assertRaises(recovery.RecoveryHold):
                    recovery.recover()
                self.assertEqual(self.github.posts, [])

    def test_pull_request_run_does_not_replace_native_main_validation(self):
        self.github.runs["ci.yml"] = [run("ci.yml", event="pull_request")]
        self.assertTrue(self.plan_and_dispatch())
        self.assertTrue(any("/ci.yml/dispatches" in call[1] for call in self.github.posts))

    def test_main_moving_stops_remaining_dispatches_without_claiming_success(self):
        self.github.after_post = lambda: setattr(self.github, "sha", OTHER)
        self.assertTrue(self.plan_and_dispatch())
        self.assertEqual(len(self.github.posts), 1)
        receipt = json.loads(self.receipt_path.read_text())
        self.assertTrue(receipt["superseded_before_remaining_dispatches"])
        self.assertFalse(receipt["release_verified"])

    def test_unknown_dispatch_is_recorded_and_not_retried(self):
        self.github.fail_post = True
        with self.assertRaisesRegex(recovery.RecoveryHold, "acceptance is unknown"):
            self.plan_and_dispatch()
        self.assertEqual(len(self.github.posts), 1)
        receipt = json.loads(self.receipt_path.read_text())
        self.assertEqual(receipt["attempts"][0]["state"], "acceptance_unknown")
        self.assertNotIn("private", self.receipt_path.read_text())

    def test_prior_trusted_exact_revision_attempt_prevents_duplicate_dispatch(self):
        receipt = self.trusted_artifact()
        with patch.object(recovery, "download_receipt", return_value=receipt):
            with self.assertRaisesRegex(recovery.RecoveryHold, "attempt receipt exists"):
                recovery.recover()
        self.assertEqual(self.github.posts, [])

    def test_untrusted_artifact_cannot_establish_prior_attempt(self):
        self.trusted_artifact()
        self.github.run["event"] = "pull_request"
        with patch.object(recovery, "download_receipt") as download:
            with self.assertRaisesRegex(recovery.RecoveryHold, "trusted main automation"):
                recovery.recover()
            download.assert_not_called()
        self.assertEqual(self.github.posts, [])

    def test_default_branch_pull_request_target_claim_uses_real_pr_head_metadata(self):
        receipt = self.trusted_artifact()
        self.github.artifacts[0]["workflow_run"]["head_branch"] = "same-repository-change"
        self.github.run.update(event="pull_request_target", head_branch="same-repository-change")
        with patch.object(recovery, "download_receipt", return_value=receipt):
            with self.assertRaisesRegex(recovery.RecoveryHold, "attempt receipt exists"):
                recovery.recover()
        self.assertEqual(self.github.posts, [])

    def test_review_event_claim_cannot_impersonate_default_branch_definition(self):
        receipt = self.trusted_artifact()
        self.github.run["event"] = "pull_request_review"
        with patch.object(recovery, "download_receipt", return_value=receipt):
            with self.assertRaisesRegex(recovery.RecoveryHold, "trusted main automation"):
                recovery.recover()
        self.assertEqual(self.github.posts, [])

    def test_missing_receipt_claims_wrong_sha_or_attempt_hold(self):
        for changed in ({"observed_main_sha": OTHER}, {"workflow_run_attempt": "2"},
                        {"requested_workflows": []}, {"recovery_job": "untrusted"}, {"attempts": None}):
            with self.subTest(changed=changed):
                receipt = {**self.trusted_artifact(), **changed}
                with patch.object(recovery, "download_receipt", return_value=receipt):
                    with self.assertRaises(recovery.RecoveryHold):
                        recovery.recover()
                self.assertEqual(self.github.posts, [])

    def test_partial_artifact_listing_holds(self):
        self.github.artifacts = {"total_count": 1, "artifacts": []}
        with self.assertRaises(recovery.RecoveryHold):
            recovery.recover()
        self.assertEqual(self.github.posts, [])

    def test_only_default_branch_recovery_context_can_dispatch(self):
        with patch.dict(os.environ, {"GITHUB_WORKFLOW_REF": self.environment["GITHUB_WORKFLOW_REF"].replace("refs/heads/main", "refs/pull/7/merge")}):
            with self.assertRaises(recovery.RecoveryHold):
                recovery.recover()
        self.assertEqual(self.github.calls, [])

    def test_plan_never_dispatches_and_missing_durable_claim_is_refused(self):
        self.assertTrue(recovery.recover())
        self.assertEqual(self.github.posts, [])
        with patch.dict(os.environ, {"MAIN_CI_CLAIM_ARTIFACT_ID": ""}):
            with self.assertRaisesRegex(recovery.RecoveryHold, "retained exact-main claim"):
                recovery.dispatch_claimed()
        self.assertEqual(self.github.posts, [])

    def test_interrupted_dispatch_or_outcome_retention_keeps_prior_claim(self):
        receipt = self.trusted_artifact()
        self.github.jobs[0]["conclusion"] = "cancelled"
        self.github.jobs[0]["steps"].append({"name": "Dispatch claimed missing main checks", "conclusion": "cancelled"})
        with patch.object(recovery, "download_receipt", return_value=receipt):
            with self.assertRaisesRegex(recovery.RecoveryHold, "attempt receipt exists"):
                recovery.recover()
        self.assertEqual(self.github.posts, [])

    def test_claim_from_another_attempt_cannot_authorise_dispatch(self):
        self.assertTrue(recovery.recover())
        receipt = json.loads(self.receipt_path.read_text())
        self.trusted_artifact()
        receipt["workflow_run_attempt"] = "2"
        with patch.object(recovery, "download_receipt", return_value=receipt), patch.dict(os.environ, {"MAIN_CI_CLAIM_ARTIFACT_ID": "5"}):
            with self.assertRaises(recovery.RecoveryHold):
                recovery.dispatch_claimed()
        self.assertEqual(self.github.posts, [])

    def test_json_api_refuses_authenticated_redirects(self):
        opener = Mock()
        opener.open.side_effect = urllib.error.HTTPError("https://api.github.com/fixture", 302, "Found", {"Location": "https://untrusted.example"}, None)
        with patch.object(recovery.urllib.request, "build_opener", return_value=opener) as build:
            with self.assertRaises(urllib.error.HTTPError):
                original_api("GET", "/fixture")
            build.assert_called_once_with(recovery.NoRedirect)

    def completed_inventory(self, *, recent=False):
        updated = (datetime.now(timezone.utc) - timedelta(seconds=0 if recent else 600)).isoformat()
        self.github.runs = {workflow: [run(workflow, updated_at=updated)] for workflow in recovery.REQUIRED_WORKFLOWS[REPO]}

    def test_lost_native_consumer_reemits_successful_ci_once_under_a_separate_claim(self):
        self.completed_inventory()
        self.assertTrue(self.plan_and_dispatch())
        self.assertEqual(self.last_claim["kind"], "deployment_chain")
        self.assertEqual(self.last_claim["requested_workflows"], ["ci.yml"])
        self.assertEqual(len(self.github.posts), 1)
        self.assertTrue(self.github.posts[0][1].endswith("/ci.yml/dispatches"))
        with patch.object(recovery, "download_receipt", return_value=self.last_claim):
            with self.assertRaisesRegex(recovery.RecoveryHold, "attempt receipt exists"):
                recovery.recover()
        self.assertEqual(len(self.github.posts), 1)

    def test_recent_native_ci_waits_for_its_normal_consumer(self):
        self.completed_inventory(recent=True)
        self.assertFalse(recovery.recover())
        self.assertEqual(self.github.posts, [])

    def test_recorded_downstream_failure_pending_or_skip_is_not_retried(self):
        self.completed_inventory()
        workflow = recovery.DOWNSTREAM_WORKFLOWS[REPO]
        for status, conclusion in [("queued", None), ("completed", "failure"), ("completed", "skipped"), ("completed", "success")]:
            with self.subTest(status=status, conclusion=conclusion):
                self.github.runs[workflow] = [run(workflow, event="workflow_run", status=status, conclusion=conclusion)]
                self.assertFalse(recovery.recover())
                self.assertEqual(self.github.posts, [])

    def test_skipped_only_automatic_downstream_is_explicitly_held_without_passive_direct_scope(self):
        self.completed_inventory()
        workflow = recovery.DOWNSTREAM_WORKFLOWS[REPO]
        self.github.runs[workflow] = [run(workflow, event="workflow_run", conclusion="skipped")]
        with patch("builtins.print") as log:
            self.assertFalse(recovery.recover())
        self.assertTrue(any("skipped-only downstream evidence missing" in str(call) for call in log.call_args_list))
        self.assertEqual(self.github.posts, [])

    def test_missing_ci_completion_time_cannot_authorise_chain_reemission(self):
        self.completed_inventory()
        del self.github.runs["ci.yml"][0]["updated_at"]
        with self.assertRaises(recovery.RecoveryHold):
            recovery.recover()
        self.assertEqual(self.github.posts, [])

    def website_ready(self):
        website = "Jonathan-Harris1975/jonathan-harris-website"
        for patcher in (patch.object(recovery, "REPO", website), patch.dict(os.environ, {
            "GITHUB_WORKFLOW_REF": website + "/.github/workflows/trusted-automation.yml@refs/heads/main",
            "GITHUB_EVENT_NAME": "workflow_run",
        })):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.github.run["head_repository"] = {"full_name": website}
        self.old = (datetime.now(timezone.utc) - timedelta(seconds=600)).isoformat()
        self.github.runs = {workflow: [run(workflow, head_repository={"full_name": website},
                                                  updated_at=self.old)]
                            for workflow in recovery.REQUIRED_WORKFLOWS[website]}

    def website_downstream(self, **changes):
        return run("deployed-integration.yml", **{
            "head_repository": {"full_name": recovery.REPO},
            "event": "workflow_run", "updated_at": self.old, **changes,
        })

    def test_website_missing_downstream_uses_one_exact_passive_claim_not_ci_reemission(self):
        self.website_ready()
        self.assertTrue(self.plan_and_dispatch())
        self.assertEqual(self.last_claim["kind"], "deployment_verification")
        self.assertEqual(self.last_claim["requested_workflows"], ["deployed-integration.yml"])
        self.assertEqual(self.github.artifacts[0]["name"], "main-verification-recovery-" + SHA)
        self.assertEqual(len(self.github.posts), 1)
        self.assertTrue(self.github.posts[0][1].endswith("/deployed-integration.yml/dispatches"))
        self.assertEqual(self.github.posts[0][2], {"ref": "main", "inputs": {"expected_sha": SHA}})
        self.assertFalse(json.loads(self.receipt_path.read_text())["release_verified"])
        with patch.object(recovery, "download_receipt", return_value=self.last_claim):
            with self.assertRaisesRegex(recovery.RecoveryHold, "attempt receipt exists"):
                recovery.recover()
        self.assertEqual(len(self.github.posts), 1)

    def test_website_only_skipped_automatic_rows_can_use_passive_recovery(self):
        self.website_ready()
        self.github.runs["deployed-integration.yml"] = [
            self.website_downstream(conclusion="skipped", id=81),
            self.website_downstream(conclusion="skipped", id=82),
        ]
        self.assertTrue(self.plan_and_dispatch())
        self.assertEqual(len(self.github.posts), 1)
        self.assertEqual(self.github.posts[0][2], {"ref": "main", "inputs": {"expected_sha": SHA}})

    def test_website_recent_skipped_consumer_or_ci_is_held_during_grace(self):
        self.website_ready()
        now = datetime.now(timezone.utc).isoformat()
        self.github.runs["deployed-integration.yml"] = [
            self.website_downstream(conclusion="skipped", updated_at=now)]
        self.assertFalse(recovery.recover())
        self.github.runs["deployed-integration.yml"] = []
        self.github.runs["production-readiness.yml"][0]["updated_at"] = now
        self.assertFalse(recovery.recover())
        self.assertEqual(self.github.posts, [])

    def test_website_real_or_manual_or_mixed_attempts_are_never_retried(self):
        self.website_ready()
        automatic_skip = self.website_downstream(conclusion="skipped", id=81)
        for changes in ({"conclusion": "failure"}, {"conclusion": "cancelled"},
                        {"status": "in_progress", "conclusion": None},
                        {"status": "queued", "conclusion": None}, {"conclusion": "success"},
                        {"event": "workflow_dispatch", "conclusion": "skipped"}):
            with self.subTest(changes=changes):
                self.github.runs["deployed-integration.yml"] = [
                    automatic_skip, self.website_downstream(id=82, **changes)]
                self.assertFalse(recovery.recover())
        self.assertEqual(self.github.posts, [])

    def test_website_untrusted_recovery_event_cannot_mint_a_claim(self):
        self.website_ready()
        with patch.dict(os.environ, {"GITHUB_EVENT_NAME": "pull_request_review"}):
            self.assertFalse(recovery.recover())
        self.assertFalse(self.receipt_path.exists())
        self.assertEqual(self.github.posts, [])

    def test_website_unexpected_exact_downstream_event_fails_closed(self):
        self.website_ready()
        self.github.runs["deployed-integration.yml"] = [self.website_downstream(event="schedule")]
        with self.assertRaisesRegex(recovery.RecoveryHold, "Unexpected exact downstream event"):
            recovery.recover()
        self.assertEqual(self.github.posts, [])

    def test_website_natural_consumer_or_main_drift_after_claim_cancels_dispatch(self):
        self.website_ready()
        self.assertTrue(recovery.recover())
        receipt = json.loads(self.receipt_path.read_text())
        self.github.artifacts = [{"id": 5, "name": recovery.claim_name(SHA, receipt["kind"]), "expired": False,
            "workflow_run": {"id": 12, "head_branch": "main", "repository_id": 3, "head_repository_id": 3}}]
        self.github.runs["deployed-integration.yml"] = [self.website_downstream()]
        with patch.object(recovery, "download_receipt", return_value=receipt), patch.dict(
                os.environ, {"MAIN_CI_CLAIM_ARTIFACT_ID": "5"}):
            self.assertFalse(recovery.dispatch_claimed())
        self.assertEqual(self.github.posts, [])
        self.github.runs["deployed-integration.yml"] = []
        self.github.sha = OTHER
        self.receipt_path.write_text(json.dumps(receipt))
        with patch.object(recovery, "download_receipt", return_value=receipt), patch.dict(
                os.environ, {"MAIN_CI_CLAIM_ARTIFACT_ID": "5"}):
            self.assertFalse(recovery.dispatch_claimed())
        self.assertEqual(self.github.posts, [])

    def test_website_main_drift_during_inventory_prevents_passive_dispatch(self):
        self.website_ready()
        self.assertTrue(recovery.recover())
        receipt = json.loads(self.receipt_path.read_text())
        self.github.artifacts = [{"id": 5, "name": recovery.claim_name(SHA, receipt["kind"]), "expired": False,
            "workflow_run": {"id": 12, "head_branch": "main", "repository_id": 3, "head_repository_id": 3}}]
        def drift_in_inventory(method, path, payload=None):
            result = self.github(method, path, payload)
            if method == "GET" and "/workflows/deployed-integration.yml/runs?" in path:
                self.github.sha = OTHER
            return result
        with patch.object(recovery, "api", drift_in_inventory), patch.object(
                recovery, "download_receipt", return_value=receipt), patch.dict(
                os.environ, {"MAIN_CI_CLAIM_ARTIFACT_ID": "5"}):
            self.assertFalse(recovery.dispatch_claimed())
        self.assertEqual(self.github.posts, [])
        self.assertTrue(json.loads(self.receipt_path.read_text())["superseded_before_remaining_dispatches"])

    def test_website_tampered_claim_cannot_dispatch_other_workflow(self):
        self.website_ready()
        self.assertTrue(recovery.recover())
        receipt = json.loads(self.receipt_path.read_text())
        receipt["requested_workflows"] = ["production-readiness.yml"]
        self.receipt_path.write_text(json.dumps(receipt))
        self.github.artifacts = [{"id": 5, "name": recovery.claim_name(SHA, receipt["kind"]), "expired": False,
            "workflow_run": {"id": 12, "head_branch": "main", "repository_id": 3, "head_repository_id": 3}}]
        with patch.object(recovery, "download_receipt", return_value=receipt), patch.dict(
                os.environ, {"MAIN_CI_CLAIM_ARTIFACT_ID": "5"}):
            with self.assertRaises(recovery.RecoveryHold):
                recovery.dispatch_claimed()
        self.assertEqual(self.github.posts, [])

    def test_website_workflow_rechecks_immutable_main_before_observation_and_attestation(self):
        workflow = Path(__file__).resolve().parents[1] / "workflows/deployed-integration.yml"
        source = workflow.read_text()
        def script(step):
            block = source.split("      - name: " + step + "\n", 1)[1].split("\n      - name:", 1)[0]
            return textwrap.dedent(block.split("        run: |\n", 1)[1])
        pre = script("Validate expected deployed commit SHA")
        final = script("Record exact-SHA deployment attestation")
        self.assertLess(source.index("Validate expected deployed commit SHA"),
                        source.index("Wait for exact Cloudflare Pages release"))
        self.assertIn("expected_sha:", source)
        self.assertIn("required: true", source)
        self.assertNotIn("schedule:", source)
        self.assertNotIn("contents: write", source)
        with tempfile.TemporaryDirectory() as tmp:
            git = Path(tmp) / "git"
            git.write_text(
                '#!/bin/sh\ncase "$*" in\n'
                '"rev-parse HEAD") printf "%s\\n" "$FIXTURE_CHECKOUT";;\n'
                '"ls-remote --exit-code --refs origin refs/heads/main") printf "%s\\trefs/heads/main\\n" "$FIXTURE_MAIN";;\n'
                '*) exit 9;;\nesac\n')
            git.chmod(0o755)
            base = {"PATH": tmp + ":/usr/bin:/bin", "EXPECTED_DEPLOYMENT_SHA": SHA,
                    "FIXTURE_CHECKOUT": SHA, "FIXTURE_MAIN": SHA,
                    "AGENT_READINESS_SOURCE_SHA": OTHER, "GITHUB_REPOSITORY": "fixture/repo",
                    "GITHUB_RUN_ID": "99"}
            def execute(body, **changes):
                return subprocess.run(["bash", "-c", body], cwd=tmp,
                    env={**base, **changes}, capture_output=True, text=True)
            file = Path(tmp) / "deployment-attestation.json"
            for changes in ({"FIXTURE_MAIN": OTHER}, {"FIXTURE_CHECKOUT": OTHER},
                            {"EXPECTED_DEPLOYMENT_SHA": "not-a-sha"}):
                self.assertNotEqual(execute(pre, **changes).returncode, 0)
                self.assertNotEqual(execute(final, **changes).returncode, 0)
                self.assertFalse(file.exists())
            self.assertEqual(execute(pre).returncode, 0)
            self.assertEqual(execute(final).returncode, 0)
            self.assertEqual(json.loads(file.read_text())["sha"], SHA)
            self.assertEqual(json.loads(file.read_text())["agent_readiness_source_sha"], OTHER)

    def test_artifact_redirect_is_fetched_without_the_actions_credential(self):
        body = io.BytesIO()
        with zipfile.ZipFile(body, "w") as archive:
            archive.writestr(recovery.RECEIPT_FILE, '{"schema_version":1}')
        destination = "https://results.blob.core.windows.net/fixture/receipt?signature=fixture"
        opener = Mock()
        opener.open.side_effect = urllib.error.HTTPError("https://api.github.com/fixture", 302, "Found", {"Location": destination}, None)
        with patch.object(recovery.urllib.request, "build_opener", return_value=opener), patch.object(
                recovery.urllib.request, "urlopen", return_value=io.BytesIO(body.getvalue())) as fetch:
            self.assertEqual(recovery.download_receipt(5), {"schema_version": 1})
            self.assertEqual(fetch.call_args.args, (destination,))
            self.assertEqual(fetch.call_args.kwargs, {"timeout": 20})

    def test_untrusted_artifact_redirect_is_never_contacted(self):
        opener = Mock()
        opener.open.side_effect = urllib.error.HTTPError("https://api.github.com/fixture", 302, "Found", {"Location": "https://untrusted.example/receipt"}, None)
        with patch.object(recovery.urllib.request, "build_opener", return_value=opener), patch.object(recovery.urllib.request, "urlopen") as fetch:
            with self.assertRaises(recovery.RecoveryHold):
                recovery.download_receipt(5)
            fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
