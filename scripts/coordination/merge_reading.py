"""#3860 — the coordinator's merge reading, in ONE pooled GraphQL read.

The coordinator's Phase 2 spends two REST calls per open PR (view, then
diff) plus the queue, and the REST bucket is a shared, finite thing (the
``jsboigeEpita`` bucket was exhausted once during R1261 and read 4 994 of
5 000 at the start of R1265). This module is the "fewer reads" half of
CoursIA's answer: one paginated GraphQL query that returns, per open PR,
what the merge reading needs —

* the body;
* the head and base oids;
* ``mergeable`` and ``mergeStateStatus``;
* the comments;
* the reviews, with their state;
* the review threads, with ``isResolved`` and their comments;
* the check runs, with their conclusion;
* the commits' author emails.

Two readings that no REST tool gives today: whether an inline thread is
**resolved**, and which review **state** governs. ``gh pr view --json
reviews`` returns neither, so the "no unresolved inline comment" criterion
had no instrument at all.

**A truncated read is SAID.** Every connection announces a ``totalCount``;
when it exceeds the nodes the page returned — more comments, reviews,
review threads, inline thread comments, commits or check runs than asked
for — the PR's ``blocking`` list names it ("N of M review threads read") and
the PR is not reported mergeable to read. An absent ``totalCount`` is not a
zero: it is a control that could not run, and it is never read as whole.

**The points it spent** are read from the response's OWN ``rateLimit { cost
remaining }`` — never ``gh api rate_limit``, which CoursIA measured
returning 5 000/5 000 at the very moment a refusal happened.

**The page size is the point cost.** GitHub's GraphQL cost is read on the
page REQUESTED, not on the rows returned. Measured on this repository (5
open PRs): a page of 50 cost **28 points** and returned those 5 PRs; a page
of 10 cost **6 points** and returned the same 5. The page is therefore 10
by default, and a 5xx is retried at 5, then 2.

**Model, read and not vendored:** CoursIA's ``scripts/ci/pool_review_verdicts.py``
and ``scripts/coordination/gh_bulk.py``. What is borrowed: the ``run_gh``
seam (one place the tests replace), the degraded page sizes on a 5xx
(50 → 25 → 12), and the rule that a truncated read is SAID, never silently
accepted. What is written here: the merge reading's own fields, the
per-PR verdict and the summary line.

The diff is NOT here: it stays ``git fetch origin pull/<N>/head``, which
costs no API point.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

DEFAULT_REPO = "jsboigeEpita/2025-Epita-Intelligence-Symbolique"

#: The pages' size, and the smaller sizes a 5xx is retried with (CoursIA's
#: ``gh_bulk``: a page that answers 502/504 is read again smaller, because
#: the payload — bodies, comments, threads — is what made it fail).
#:
#: The size drives the POINTS, not the number of PRs: GitHub's GraphQL cost
#: is read on the page REQUESTED. Measured on this repository, the same
#: query asked for 50 PRs and answered with the 5 open ones — and cost 28
#: points. A page of 10 costs a fraction of that and answers the same 5.
DEFAULT_PAGE_SIZE = 10
PAGE_SIZES: Tuple[int, ...] = (DEFAULT_PAGE_SIZE, 5, 2)

#: How many pages at most before the read is declared incomplete. A pool of
#: 2 000 open PRs is already a wrong world; the bound is a guard, not a plan.
MAX_PAGES = 40

#: The timeout of ONE call, in seconds. The payload is heavy (a PR body,
#: its comments, its threads): the ceiling is the wide one.
CALL_TIMEOUT_S = 90

#: A call that fails is retried once, smaller, before the read is declared
#: incomplete. An incomplete read is SAID, never presented as a whole pool.
_TRANSIENT = ("502", "504", "5xx", "Bad Gateway", "Gateway Time")


def run_gh(args: Sequence[str], timeout: int = CALL_TIMEOUT_S) -> str:
    """Run ``gh`` and return its stdout. The one seam the tests replace."""
    proc = subprocess.run(
        ["gh", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            (proc.stderr or proc.stdout or "").strip()[:400]
            or f"gh {' '.join(args[:3])} exited {proc.returncode}"
        )
    return proc.stdout


#: The pooled query. One page of open PRs, each with everything the merge
#: reading reads. ``rateLimit`` rides the SAME response: the points spent
#: are read where they are measured.
QUERY_WITH_CURSOR = """
query($owner:String!,$name:String!,$n:Int!,$after:String){
  repository(owner:$owner,name:$name){
    pullRequests(first:$n, states:OPEN, after:$after,
                 orderBy:{field:CREATED_AT,direction:ASC}){
      pageInfo{hasNextPage endCursor}
      nodes{
        number title body url createdAt
        headRefOid baseRefOid
        mergeable mergeStateStatus isDraft
        comments(last:50){ totalCount nodes{ author{login} body createdAt } }
        reviews(last:50){ totalCount nodes{ author{login} state body submittedAt } }
        reviewThreads(first:50){ totalCount nodes{
          isResolved isOutdated path line
          comments(first:10){ totalCount nodes{ author{login} body createdAt path line } }
        } }
        commits(last:20){ totalCount nodes{ commit{ oid author{ email name } } } }
        statusCheckRollup{ contexts(first:50){ totalCount nodes{
          __typename
          ... on CheckRun { name status conclusion }
          ... on StatusContext { context state }
        } } }
      }
    }
  }
  rateLimit{ cost remaining resetAt }
}
"""

#: The same query for the first page: no cursor, so no ``after`` variable to
#: send (an empty cursor is not a cursor).
QUERY_FIRST = QUERY_WITH_CURSOR.replace(
    "query($owner:String!,$name:String!,$n:Int!,$after:String){",
    "query($owner:String!,$name:String!,$n:Int!){",
).replace("after:$after,", "")


#: The verdicts a check run may carry, and how each is read.
_GREEN = {"SUCCESS", "NEUTRAL", "SKIPPED"}
_RED = {
    "FAILURE",
    "ERROR",
    "CANCELLED",
    "TIMED_OUT",
    "ACTION_REQUIRED",
    "STARTUP_FAILURE",
}
_RUNNING = {"IN_PROGRESS", "QUEUED", "PENDING", "EXPECTED", "WAITING", "REQUESTED"}


def _classify_check(node: Dict[str, Any]) -> Dict[str, Any]:
    """One check run: its name, its state, and whether it is green.

    A ``CheckRun`` carries ``status`` (running) and ``conclusion``
    (terminal); a ``StatusContext`` carries a single ``state``. A check that
    is still running is **not** green — the reading must not report a PR as
    green while its checks move.
    """
    name = str(node.get("name") or node.get("context") or "?").strip()
    if node.get("__typename") == "StatusContext":
        state = str(node.get("state") or "").upper()
        conclusion = state if state in _GREEN | _RED else ""
    else:
        state = str(node.get("status") or "").upper()
        conclusion = str(node.get("conclusion") or "").upper()
    if conclusion in _GREEN:
        colour = "green"
    elif conclusion in _RED:
        colour = "red"
    elif state in _RUNNING or state in _GREEN | _RED:
        colour = "running"
    else:
        colour = "unknown"
    return {"name": name, "status": state, "conclusion": conclusion, "colour": colour}


#: Every connection whose announced ``totalCount`` is compared with the nodes
#: it returned, and the label a truncation is SAID with. The order is the
#: order the ``blocking`` list speaks in. GitHub already announces the total:
#: not comparing it was the defect, not a missing field.
COUNTED_CONNECTIONS: Tuple[Tuple[str, str], ...] = (
    ("comments", "comments"),
    ("reviews", "reviews"),
    ("threads", "review threads"),
    ("thread_comments", "inline thread comments"),
    ("commits", "commits"),
    ("checks", "check runs"),
)


def _count(connection: Any, read: int) -> Dict[str, Any]:
    """How many nodes a connection returned, against the total it announced.

    ``total`` stays ``None`` when the response did not send ``totalCount``
    (or sent a non-integer): an absent total is not a zero, and a zero would
    read as "nothing truncated". A boolean is an ``int`` in Python, so it is
    refused explicitly — the same tri-state rule the rest of the module keeps.
    """
    total: Optional[int] = None
    if isinstance(connection, dict):
        raw = connection.get("totalCount")
        if isinstance(raw, int) and not isinstance(raw, bool):
            total = raw
    return {"read": read, "total": total}


def summarize_pr(node: Dict[str, Any]) -> Dict[str, Any]:
    """What the merge reading needs of one PR, read from one node.

    Pure: a recorded response goes through it, with no network. A field the
    API did not send is an empty list or ``None`` — never a guess. The
    ``counts`` map keeps each connection's ``read`` and ``total`` so the
    verdict can say a truncation instead of silently trusting a clipped page.
    """
    counts: Dict[str, Any] = {}
    comments_connection = node.get("comments") or {}
    reviews_connection = node.get("reviews") or {}
    threads_connection = node.get("reviewThreads") or {}
    commits_connection = node.get("commits") or {}
    contexts_connection = (node.get("statusCheckRollup") or {}).get("contexts") or {}
    reviews = []
    for review in reviews_connection.get("nodes") or []:
        if not isinstance(review, dict):
            continue
        reviews.append(
            {
                "author": (review.get("author") or {}).get("login"),
                "state": str(review.get("state") or "").upper() or None,
                "body": review.get("body") or "",
                "submitted_at": review.get("submittedAt"),
            }
        )
    threads = []
    thread_comments_read = 0
    for thread in threads_connection.get("nodes") or []:
        if not isinstance(thread, dict):
            continue
        comments = []
        for comment in (thread.get("comments") or {}).get("nodes") or []:
            if not isinstance(comment, dict):
                continue
            comments.append(
                {
                    "author": (comment.get("author") or {}).get("login"),
                    "body": comment.get("body") or "",
                    "created_at": comment.get("createdAt"),
                    "path": comment.get("path"),
                    "line": comment.get("line"),
                }
            )
        thread_comments_read += len(comments)
        threads.append(
            {
                "is_resolved": bool(thread.get("isResolved")),
                "is_outdated": bool(thread.get("isOutdated")),
                "path": thread.get("path"),
                "line": thread.get("line"),
                "comments": comments,
            }
        )
    comments = []
    for comment in comments_connection.get("nodes") or []:
        if not isinstance(comment, dict):
            continue
        comments.append(
            {
                "author": (comment.get("author") or {}).get("login"),
                "body": comment.get("body") or "",
                "created_at": comment.get("createdAt"),
            }
        )
    checks = []
    contexts = contexts_connection.get("nodes")
    for item in contexts or []:
        if isinstance(item, dict):
            checks.append(_classify_check(item))
    authors = []
    for commit in commits_connection.get("nodes") or []:
        if not isinstance(commit, dict):
            continue
        inner = commit.get("commit") or {}
        author = inner.get("author") or {}
        authors.append(
            {
                "oid": inner.get("oid"),
                "email": author.get("email"),
                "name": author.get("name"),
            }
        )
    counts["comments"] = _count(comments_connection, len(comments))
    counts["reviews"] = _count(reviews_connection, len(reviews))
    counts["threads"] = _count(threads_connection, len(threads))
    thread_comments_total = 0
    thread_comments_known = True
    for thread in threads_connection.get("nodes") or []:
        if not isinstance(thread, dict):
            continue
        raw_thread_total = (thread.get("comments") or {}).get("totalCount")
        if isinstance(raw_thread_total, int) and not isinstance(raw_thread_total, bool):
            thread_comments_total += raw_thread_total
        else:
            thread_comments_known = False
    counts["thread_comments"] = {
        "read": thread_comments_read,
        "total": thread_comments_total if thread_comments_known else None,
    }
    counts["commits"] = _count(commits_connection, len(authors))
    counts["checks"] = _count(contexts_connection, len(checks))
    return {
        "number": node.get("number"),
        "title": node.get("title"),
        "body": node.get("body") or "",
        "url": node.get("url"),
        "created_at": node.get("createdAt"),
        "head_oid": node.get("headRefOid"),
        "base_oid": node.get("baseRefOid"),
        "is_draft": node.get("isDraft"),
        "mergeable": node.get("mergeable"),
        "merge_state_status": node.get("mergeStateStatus"),
        "comments": comments,
        "reviews": reviews,
        "threads": threads,
        "checks": checks,
        "commit_authors": authors,
        "counts": counts,
    }


def merge_verdict(pr: Dict[str, Any]) -> Dict[str, Any]:
    """The merge reading's verdict on one PR: what blocks it, and what does not.

    Four facts, each read from the record and never inferred:

    * a ``CHANGES_REQUESTED`` review governs — the review state, not a body;
    * an **unresolved** inline thread is an open comment;
    * the checks are green only if there is at least one and every one of
      them is green — a running check is not green, and no check at all is
      not green either;
    * ``mergeable`` and ``mergeStateStatus`` are reported as the API says.

    And one said, never silent: a connection whose ``totalCount`` exceeds the
    nodes it returned ("N of M review threads read") blocks the reading — a
    clipped page is not a whole one, and the unread rows are exactly where an
    unresolved thread would hide.

    ``blocking`` lists the reasons, so a reader sees WHY, not a boolean.
    """
    reviews = pr.get("reviews") or []
    changes_requested = [r for r in reviews if r.get("state") == "CHANGES_REQUESTED"]
    approved = [r for r in reviews if r.get("state") == "APPROVED"]
    threads = pr.get("threads") or []
    unresolved = [t for t in threads if not t.get("is_resolved")]
    checks = pr.get("checks") or []
    colours = {c.get("colour") for c in checks}
    checks_green = bool(checks) and colours == {"green"}
    blocking: List[str] = []
    if pr.get("is_draft") is True:
        blocking.append("draft PR")
    if changes_requested:
        blocking.append(f"{len(changes_requested)} review(s) CHANGES_REQUESTED")
    if unresolved:
        blocking.append(f"{len(unresolved)} unresolved inline thread(s)")
    if not checks:
        blocking.append("no check run to read")
    elif not checks_green:
        pending = sum(1 for c in checks if c.get("colour") == "running")
        failed = sum(1 for c in checks if c.get("colour") == "red")
        unknown = sum(1 for c in checks if c.get("colour") == "unknown")
        blocking.append(
            f"checks not green ({failed} red, {pending} running, {unknown} unknown)"
        )
    if str(pr.get("mergeable") or "").upper() == "CONFLICTING":
        blocking.append("mergeable=CONFLICTING")
    counts = pr.get("counts") or {}
    truncated: List[str] = []
    for key, label in COUNTED_CONNECTIONS:
        entry = counts.get(key) or {}
        read = entry.get("read")
        total = entry.get("total")
        if total is None:
            blocking.append(f"totalCount absent on {label}")
        if (
            isinstance(read, int)
            and not isinstance(read, bool)
            and isinstance(total, int)
            and not isinstance(total, bool)
            and total > read
        ):
            truncated.append(key)
            blocking.append(f"{read} of {total} {label} read")
    return {
        "number": pr.get("number"),
        "mergeable": pr.get("mergeable"),
        "merge_state_status": pr.get("merge_state_status"),
        "changes_requested": len(changes_requested),
        "approved": len(approved),
        "reviews": len(reviews),
        "threads": len(threads),
        "unresolved_threads": len(unresolved),
        "checks": len(checks),
        "checks_green": checks_green,
        "blocking": blocking,
        "truncated": truncated,
        "mergeable_to_read": not blocking,
    }


def summary_line(pr: Dict[str, Any], verdict: Dict[str, Any]) -> str:
    """One line per PR: the reading, in the order a reader needs it."""
    head = str(pr.get("head_oid") or "?")[:8]
    base = str(pr.get("base_oid") or "?")[:8]
    blocking = "; ".join(verdict.get("blocking") or []) or "nothing blocks it"
    return (
        f"PR #{pr.get('number')} | {pr.get('mergeable')}/{pr.get('merge_state_status')} "
        f"| reviews {verdict.get('reviews')} "
        f"(CHANGES_REQUESTED {verdict.get('changes_requested')}, "
        f"APPROVED {verdict.get('approved')}) "
        f"| inline threads {verdict.get('threads')} "
        f"(unresolved {verdict.get('unresolved_threads')}) "
        f"| checks {verdict.get('checks')} "
        f"(green {verdict.get('checks_green')}) "
        f"| base {base}..head {head} "
        f"| {blocking}"
    )


def fetch_pool(
    repo: str,
    runner: Callable[[Sequence[str]], str] = run_gh,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Every open PR of the repository, read page by page.

    Returns the PR summaries and the points: the cost is the sum of what
    each page's own ``rateLimit.cost`` said, and the remaining points are
    the last page's own ``remaining``. A page that fails on every size ends
    the read as **incomplete** — the caller is told, and the partial pool is
    not presented as the whole.
    """
    owner, name = repo.split("/", 1)
    prs: List[Dict[str, Any]] = []
    cursor: Optional[str] = None
    cost = 0
    remaining: Optional[int] = None
    pages = 0
    while pages < MAX_PAGES:
        pages += 1
        data, error = _fetch_page(owner, name, cursor, runner)
        if data is None:
            raise IncompleteRead(
                f"the pool read stopped on page {pages}: {error}",
                prs,
                {
                    "cost": cost,
                    "remaining": remaining,
                    "pages": pages,
                    "complete": False,
                },
            )
        # ``rateLimit`` is a field of the GraphQL QUERY, so it comes back
        # inside ``data`` — next to ``repository``, not at the root of the
        # response. (Measured: the first live run read the root and found
        # nothing, printing « points spent 0 ».)
        rate = (data.get("data") or {}).get("rateLimit") or {}
        if isinstance(rate.get("cost"), int):
            cost += rate["cost"]
        if isinstance(rate.get("remaining"), int):
            remaining = rate["remaining"]
        pulls = ((data.get("data") or {}).get("repository") or {}).get(
            "pullRequests"
        ) or {}
        nodes = pulls.get("nodes") or []
        for node in nodes:
            if isinstance(node, dict):
                prs.append(summarize_pr(node))
        page_info = pulls.get("pageInfo") or {}
        if not page_info.get("hasNextPage"):
            return prs, {
                "cost": cost,
                "remaining": remaining,
                "pages": pages,
                "complete": True,
            }
        cursor = page_info.get("endCursor")
        if not cursor:
            return prs, {
                "cost": cost,
                "remaining": remaining,
                "pages": pages,
                "complete": True,
            }
    raise IncompleteRead(
        f"the pool read stopped after {pages} pages",
        prs,
        {"cost": cost, "remaining": remaining, "pages": pages, "complete": False},
    )


def _fetch_page(
    owner: str,
    name: str,
    cursor: Optional[str],
    runner: Callable[[Sequence[str]], str],
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """One page, retried on a smaller page when the API answers a 5xx."""
    last_error = "unknown error"
    for size in PAGE_SIZES:
        query = QUERY_FIRST if not cursor else QUERY_WITH_CURSOR
        fields: Dict[str, Any] = {"owner": owner, "name": name, "n": size}
        if cursor:
            fields["after"] = cursor
        try:
            raw = runner(
                ["api", "graphql", "-f", "query=" + query]
                + [
                    arg
                    for key, value in fields.items()
                    for arg in ("-F", f"{key}={value}")
                ]
            )
            data = json.loads(raw)
            if isinstance(data, dict) and data.get("errors"):
                last_error = f"GraphQL errors: {json.dumps(data['errors'])[:200]}"
                continue
            return data, None
        except Exception as exc:  # noqa: BLE001 - a 5xx is retried, not raised
            last_error = str(exc)
            if not any(marker in last_error for marker in _TRANSIENT):
                break
    return None, last_error


class IncompleteRead(RuntimeError):
    """A read that stopped before the pool was whole."""

    def __init__(self, message: str, prs: List[Dict[str, Any]], points: Dict[str, Any]):
        super().__init__(message)
        self.prs = prs
        self.points = points


def dir_is_gitignored(path: Path, repo_root: Optional[Path] = None) -> Optional[bool]:
    """Whether ``path`` is ignored by git. ``None`` when git cannot answer.

    The per-PR files hold bodies and comments: they are written under an
    ignored directory, never under a tracked one. A git that cannot answer
    is not a yes — the caller decides what to do with ``None``.
    """
    root = repo_root or Path(__file__).resolve().parents[2]
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "check-ignore", "-q", str(path)],
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode == 0:
        return True
    if proc.returncode == 1:
        return False
    return None


def write_reading(
    prs: Iterable[Dict[str, Any]],
    out_dir: Path,
    points: Dict[str, Any],
) -> List[Path]:
    """One JSON file per PR, plus the points that were spent."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written: List[Path] = []
    for pr in prs:
        number = pr.get("number")
        target = out_dir / f"pr-{number}.json"
        target.write_text(
            json.dumps(pr, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        written.append(target)
    (out_dir / "points.json").write_text(
        json.dumps(points, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    written.append(out_dir / "points.json")
    return written


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument(
        "--out-dir",
        default=".tmp/coordination/merge_reading",
        help="where the per-PR JSON files are written (must be git-ignored)",
    )
    parser.add_argument(
        "--allow-untracked-dir",
        action="store_true",
        help="write under a directory git does not ignore (the files hold bodies)",
    )
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir).resolve()
    ignored = dir_is_gitignored(out_dir)
    if ignored is False and not args.allow_untracked_dir:
        print(
            f"[!] {out_dir} is not git-ignored and the per-PR files hold bodies "
            "and comments. Choose another --out-dir, or pass "
            "--allow-untracked-dir knowingly.",
            file=sys.stderr,
        )
        return 2

    try:
        prs, points = fetch_pool(args.repo)
    except IncompleteRead as exc:
        print(f"[!] {exc}", file=sys.stderr)
        write_reading(exc.prs, out_dir, exc.points)
        print(f"points read from the response itself: {exc.points}", file=sys.stderr)
        return 2

    write_reading(prs, out_dir, points)
    for pr in prs:
        print(summary_line(pr, merge_verdict(pr)))
    print(
        f"points spent {points.get('cost')} | remaining {points.get('remaining')} "
        f"| pages {points.get('pages')} | PRs {len(prs)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
