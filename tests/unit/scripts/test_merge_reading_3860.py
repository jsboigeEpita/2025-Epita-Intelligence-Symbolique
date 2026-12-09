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

import copy
import json
from pathlib import Path
from typing import Any, Callable, Dict, List

import pytest

from scripts.coordination.merge_reading import (
    QUERY_WITH_CURSOR,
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
                                "totalCount": 2,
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
                                ],
                            }
                        },
                    }
                ],
            }
        },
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


def _recorded_with(mutate: Callable[[Dict[str, Any]], None]) -> Dict[str, Any]:
    """The recorded PR, copied and mutated — never the shared ``RECORDED``."""
    node = copy.deepcopy(RECORDED["data"]["repository"]["pullRequests"]["nodes"][0])
    mutate(node)
    return node


def _truncate_comments(node: Dict[str, Any]) -> None:
    node["comments"]["totalCount"] = 7


def _truncate_reviews(node: Dict[str, Any]) -> None:
    node["reviews"]["totalCount"] = 7


def _truncate_threads(node: Dict[str, Any]) -> None:
    node["reviewThreads"]["totalCount"] = 7


def _truncate_thread_comments(node: Dict[str, Any]) -> None:
    node["reviewThreads"]["nodes"][0]["comments"]["totalCount"] = 9


def _truncate_commits(node: Dict[str, Any]) -> None:
    node["commits"]["totalCount"] = 7


def _truncate_checks(node: Dict[str, Any]) -> None:
    node["statusCheckRollup"]["contexts"]["totalCount"] = 7


class TestATruncatedConnectionIsSaid:
    """#3860 item 110 — a connection whose ``totalCount`` exceeds the nodes it
    returned is named in ``blocking`` ("N of M <label> read"), and the PR is
    not reported mergeable to read. One witness per connection, on a recorded
    response: the silent truncation was the defect, not a missing field."""

    @pytest.mark.parametrize(
        "mutate,expected",
        [
            (_truncate_comments, "1 of 7 comments read"),
            (_truncate_reviews, "1 of 7 reviews read"),
            (_truncate_threads, "2 of 7 review threads read"),
            (_truncate_thread_comments, "2 of 10 inline thread comments read"),
            (_truncate_commits, "1 of 7 commits read"),
            (_truncate_checks, "2 of 7 check runs read"),
        ],
        ids=[
            "comments",
            "reviews",
            "review-threads",
            "thread-comments",
            "commits",
            "check-runs",
        ],
    )
    def test_each_connection_names_its_truncation(self, mutate, expected):
        pr = summarize_pr(_recorded_with(mutate))
        verdict = merge_verdict(pr)
        assert any(expected in reason for reason in verdict["blocking"]), verdict[
            "blocking"
        ]
        assert verdict["mergeable_to_read"] is False

    def test_complete_counts_never_block(self):
        pr = summarize_pr(_recorded_with(lambda node: None))
        verdict = merge_verdict(pr)
        assert not any(" read" in reason for reason in verdict["blocking"])
        assert verdict["truncated"] == []

    def test_an_absent_total_is_not_a_truncation(self):
        """``None`` is not ``0``: a response that did not send ``totalCount``
        cannot be said to be whole, and must not be said to be truncated."""
        pr = summarize_pr(
            _recorded_with(lambda node: node["comments"].pop("totalCount"))
        )
        assert pr["counts"]["comments"] == {"read": 1, "total": None}
        assert not any(
            "comments read" in reason for reason in merge_verdict(pr)["blocking"]
        )

    def test_missing_total_blocks_the_reading(self):
        pr = summarize_pr(
            _recorded_with(lambda node: node["comments"].pop("totalCount"))
        )
        verdict = merge_verdict(pr)
        assert "totalCount absent on comments" in verdict["blocking"]
        assert not verdict["mergeable_to_read"]
        assert "comments" not in verdict["truncated"]

    def test_the_pool_reading_says_the_truncation_too(self):
        """End to end: ``fetch_pool`` -> ``merge_verdict`` keeps the counts."""
        payload = copy.deepcopy(RECORDED)
        payload["data"]["repository"]["pullRequests"]["nodes"][0]["reviews"][
            "totalCount"
        ] = 4
        runner, _calls = _runner(payload)
        prs, _points = fetch_pool("owner/repo", runner=runner)
        verdict = merge_verdict(prs[0])
        assert any("1 of 4 reviews read" in reason for reason in verdict["blocking"])


class TestDraftReading:
    def test_query_selects_draft(self):
        assert "isDraft" in QUERY_WITH_CURSOR.split()

    @pytest.mark.parametrize("draft", [True, False])
    def test_draft_is_a_blocker_only_when_true(self, draft):
        node = _recorded_with(lambda n: n.update(isDraft=draft))
        node["reviews"]["nodes"][0]["state"] = "APPROVED"
        node["reviewThreads"]["nodes"][0]["isResolved"] = True
        node["statusCheckRollup"]["contexts"]["nodes"][1].update(
            status="COMPLETED", conclusion="SUCCESS"
        )
        pr = summarize_pr(node)
        verdict = merge_verdict(pr)
        assert pr["is_draft"] is draft
        assert ("draft PR" in verdict["blocking"]) is draft
        assert verdict["mergeable_to_read"] is (not draft)
        assert ("draft PR" in summary_line(pr, verdict)) is draft


class TestTheQueryAsksForWhatItCompares:
    """A comparison whose ``totalCount`` the query stopped selecting would go
    silent again. Each counted connection must still select it."""

    @pytest.mark.parametrize(
        "fragment",
        [
            "comments(last:50){ totalCount",
            "reviews(last:50){ totalCount",
            "reviewThreads(first:50){ totalCount",
            "comments(first:10){ totalCount",
            "commits(last:20){ totalCount",
            "contexts(first:50){ totalCount",
        ],
        ids=[
            "comments",
            "reviews",
            "review-threads",
            "thread-comments",
            "commits",
            "check-runs",
        ],
    )
    def test_each_counted_connection_selects_total_count(self, fragment):
        assert fragment in " ".join(QUERY_WITH_CURSOR.split())
