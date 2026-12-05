"""#3860 — the pooled merge reading: a recorded response, no network.

The coordinator's merge reading needs facts no REST tool gives today:
whether an inline thread is **resolved**, which review **state** governs,
and what the checks concluded. These witnesses feed a RECORDED GraphQL
response through the reader and read the verdict it produces:

* an unresolved thread is reported unresolved;
* a ``CHANGES_REQUESTED`` review is reported;
* a PR whose checks are still running is NOT reported green;
* the points spent are read from the response's own ``rateLimit`` — the
  reader never calls ``rate_limit``;
* a read that fails on every page size is declared incomplete, not partial.

Nothing here reaches the network: the ``run_gh`` seam is replaced.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from scripts.coordination.merge_reading import (
    IncompleteRead,
    dir_is_gitignored,
    fetch_pool,
    merge_verdict,
    summarize_pr,
    summary_line,
    write_reading,
)

#: A recorded response: one open PR with an unresolved inline thread, a
#: CHANGES_REQUESTED review, one green check and one still running.
RECORDED: Dict[str, Any] = {
    "data": {
        # ``rateLimit`` is a field of the GraphQL QUERY: it comes back inside
        # ``data``, next to ``repository``. The first live run read it at the
        # root of the response, found nothing, and printed « points spent 0 ».
        "rateLimit": {
            "cost": 42,
            "remaining": 4958,
            "resetAt": "2026-12-05T02:00:00Z",
        },
        "repository": {
            "pullRequests": {
                "pageInfo": {"hasNextPage": False, "endCursor": None},
                "nodes": [
                    {
                        "number": 3861,
                        "title": "feat(act3): a recorded reading",
                        "body": "A body, read once.",
                        "url": "https://example.test/pr/3861",
                        "createdAt": "2026-12-05T00:00:00Z",
                        "headRefOid": "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef",
                        "baseRefOid": "cafebabecafebabecafebabecafebabecafebabe",
                        "mergeable": "MERGEABLE",
                        "mergeStateStatus": "BLOCKED",
                        "comments": {
                            "totalCount": 1,
                            "nodes": [
                                {
                                    "author": {"login": "jsboigeEpita"},
                                    "body": "A comment, read once.",
                                    "createdAt": "2026-12-05T00:10:00Z",
                                }
                            ],
                        },
                        "reviews": {
                            "totalCount": 1,
                            "nodes": [
                                {
                                    "author": {"login": "jsboigeEpita"},
                                    "state": "CHANGES_REQUESTED",
                                    "body": "A reserve, asked.",
                                    "submittedAt": "2026-12-05T00:20:00Z",
                                }
                            ],
                        },
                        "reviewThreads": {
                            "totalCount": 2,
                            "nodes": [
                                {
                                    "isResolved": False,
                                    "isOutdated": False,
                                    "path": "a.py",
                                    "line": 12,
                                    "comments": {
                                        "totalCount": 1,
                                        "nodes": [
                                            {
                                                "author": {"login": "jsboigeEpita"},
                                                "body": "An inline comment.",
                                                "createdAt": "2026-12-05T00:15:00Z",
                                                "path": "a.py",
                                                "line": 12,
                                            }
                                        ],
                                    },
                                },
                                {
                                    "isResolved": True,
                                    "isOutdated": False,
                                    "path": "b.py",
                                    "line": 3,
                                    "comments": {
                                        "totalCount": 1,
                                        "nodes": [
                                            {
                                                "author": {"login": "jsboigeEpita"},
                                                "body": "An answered comment.",
                                                "createdAt": "2026-12-05T00:16:00Z",
                                                "path": "b.py",
                                                "line": 3,
                                            }
                                        ],
                                    },
                                },
                            ],
                        },
                        "commits": {
                            "totalCount": 1,
                            "nodes": [
                                {
                                    "commit": {
                                        "oid": "deadbeef",
                                        "author": {
                                            "email": "lane@example.test",
                                            "name": "A lane",
                                        },
                                    }
                                }
                            ],
                        },
                        "statusCheckRollup": {
                            "contexts": {
                                "nodes": [
                                    {
                                        "__typename": "CheckRun",
                                        "name": "automated-tests",
                                        "status": "COMPLETED",
                                        "conclusion": "SUCCESS",
                                    },
                                    {
                                        "__typename": "CheckRun",
                                        "name": "lint-and-format",
                                        "status": "IN_PROGRESS",
                                        "conclusion": "",
                                    },
                                ]
                            }
                        },
                    }
                ],
            }
        }
    },
}


def _runner(payload: Dict[str, Any]):
    calls: List[List[str]] = []

    def runner(args):
        calls.append(list(args))
        return json.dumps(payload)

    return runner, calls


class TestTheReadingOfARecordedResponse:
    def test_an_unresolved_thread_is_reported_unresolved(self):
        pr = summarize_pr(RECORDED["data"]["repository"]["pullRequests"]["nodes"][0])
        assert pr["threads"][0]["is_resolved"] is False
        assert pr["threads"][1]["is_resolved"] is True
        verdict = merge_verdict(pr)
        assert verdict["unresolved_threads"] == 1
        assert any("unresolved" in reason for reason in verdict["blocking"])

    def test_a_changes_requested_review_is_reported(self):
        pr = summarize_pr(RECORDED["data"]["repository"]["pullRequests"]["nodes"][0])
        assert [r["state"] for r in pr["reviews"]] == ["CHANGES_REQUESTED"]
        verdict = merge_verdict(pr)
        assert verdict["changes_requested"] == 1
        assert any("CHANGES_REQUESTED" in reason for reason in verdict["blocking"])

    def test_a_running_check_is_not_green(self):
        pr = summarize_pr(RECORDED["data"]["repository"]["pullRequests"]["nodes"][0])
        assert [c["colour"] for c in pr["checks"]] == ["green", "running"]
        verdict = merge_verdict(pr)
        assert verdict["checks_green"] is False
        assert verdict["mergeable_to_read"] is False

    def test_the_body_the_oids_and_the_authors_are_read(self):
        pr = summarize_pr(RECORDED["data"]["repository"]["pullRequests"]["nodes"][0])
        assert pr["body"] == "A body, read once."
        assert pr["head_oid"].startswith("deadbeef")
        assert pr["base_oid"].startswith("cafebabe")
        assert pr["mergeable"] == "MERGEABLE"
        assert pr["merge_state_status"] == "BLOCKED"
        assert pr["commit_authors"][0]["email"] == "lane@example.test"

    def test_the_summary_line_names_the_blockers(self):
        pr = summarize_pr(RECORDED["data"]["repository"]["pullRequests"]["nodes"][0])
        line = summary_line(pr, merge_verdict(pr))
        assert "PR #3861" in line
        assert "unresolved 1" in line
        assert "CHANGES_REQUESTED 1" in line


class TestThePointsComeFromTheResponse:
    def test_the_cost_and_remaining_are_the_response_own(self):
        runner, calls = _runner(RECORDED)
        prs, points = fetch_pool("owner/repo", runner=runner)
        assert len(prs) == 1
        assert points["cost"] == 42
        assert points["remaining"] == 4958
        assert points["complete"] is True
        # The reader never asks the quota endpoint.
        assert all("rate_limit" not in " ".join(call) for call in calls)

    def test_the_page_asked_for_is_the_bounded_one(self):
        """The points are read on the page REQUESTED: the reader asks for a
        bounded page, not for the whole pool at once (measured: a page of
        50 cost 28 points for 5 open PRs; a page of 10 cost 6)."""
        runner, calls = _runner(RECORDED)
        fetch_pool("owner/repo", runner=runner)
        assert len(calls) == 1
        assert "n=10" in calls[0]

    def test_a_failing_read_is_declared_incomplete(self):
        def runner(args):
            raise RuntimeError("502 Bad Gateway")

        try:
            fetch_pool("owner/repo", runner=runner)
        except IncompleteRead as exc:
            assert exc.points["complete"] is False
            assert "stopped" in str(exc)
        else:  # pragma: no cover - the read must not succeed
            raise AssertionError("a failing read must be declared incomplete")


class TestTheFilesAreWrittenUnderAnIgnoredDirectory:
    def test_one_file_per_pr_plus_the_points(self, tmp_path: Path):
        pr = summarize_pr(RECORDED["data"]["repository"]["pullRequests"]["nodes"][0])
        out = tmp_path / "merge_reading"
        written = write_reading([pr], out, {"cost": 42, "remaining": 4958})
        assert (out / "pr-3861.json").exists()
        assert (out / "points.json").exists()
        assert len(written) == 2
        payload = json.loads((out / "pr-3861.json").read_text(encoding="utf-8"))
        assert payload["number"] == 3861

    def test_the_repository_ignores_the_scratch_directory(self):
        answer = dir_is_gitignored(Path(".tmp/coordination/merge_reading"))
        if answer is None:
            # git could not answer on this seat: the check is not a yes.
            return
        assert answer is True
