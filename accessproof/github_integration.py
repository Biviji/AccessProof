from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from accessproof.llm import LLM

EVIDENCE_BRANCH = "accessproof-evidence"
LABEL_COLORS = {
    "bug": ("d73a4a", "Something is not working"),
    "accessibility": ("1d76db", "Accessibility problem found by AccessProof"),
    "priority-high": ("b60205", "Blocks users, fix before release"),
    "priority-medium": ("fbca04", "Fix soon"),
    "priority-low": ("c2e0c6", "Fix when possible"),
}
PRIORITY = {"critical": "priority-high", "serious": "priority-high", "moderate": "priority-medium", "minor": "priority-low"}

ISSUE_SYSTEM = """You write GitHub issues for accessibility regressions found by an automated keyboard and screen reader test agent.
Write for the developer who has to reproduce and fix the bug: short, concrete, no filler.
Title format: [A11y] <element> <what is broken>, for example: [A11y] "Sign in" button is not reachable with the keyboard.
Steps to reproduce must be numbered actions a person can repeat with only a keyboard, including how many times to press Tab.
Expected and actual behaviour are one or two sentences each. Impact names who is blocked (keyboard users, screen reader users, switch users).
The suggested fix is the smallest code change that fixes it, as HTML or code."""


class Finding(BaseModel):
    scenario: str
    url: str
    element: str
    element_html: str = ""
    severity: Literal["critical", "serious", "moderate", "minor"] = "critical"
    summary: str
    steps_to_reproduce: list[str] = Field(default_factory=list)
    expected: str
    actual: str
    impact: str = ""
    suggested_fix: str = ""
    details: list[str] = Field(default_factory=list)
    title_hint: str = ""


class IssueContent(BaseModel):
    title: str
    summary: str
    steps_to_reproduce: list[str]
    expected: str
    actual: str
    impact: str
    suggested_fix: str


class IssueDraft(BaseModel):
    title: str
    body: str
    labels: list[str]
    method: str = "template"


class IssueResult(BaseModel):
    created: bool
    dry_run: bool
    draft: IssueDraft
    url: str = ""
    number: int | None = None
    uploaded: dict[str, str] = Field(default_factory=dict)
    error: str = ""


def labels_for(severity: str) -> list[str]:
    return ["bug", "accessibility", PRIORITY.get(severity, "priority-medium")]


def template_content(finding: Finding) -> IssueContent:
    return IssueContent(
        title=finding.title_hint or f"[A11y] {finding.element}: {finding.summary}",
        summary=finding.summary,
        steps_to_reproduce=finding.steps_to_reproduce,
        expected=finding.expected,
        actual=finding.actual,
        impact=finding.impact or "Keyboard and screen reader users cannot complete this flow.",
        suggested_fix=finding.suggested_fix,
    )


def render_body(content: IssueContent, finding: Finding, evidence: dict[str, str]) -> str:
    lines = [content.summary, "", "## Steps to reproduce", ""]
    lines += [f"{i}. {step}" for i, step in enumerate(content.steps_to_reproduce, 1)]
    lines += ["", "## Expected behaviour", "", content.expected, "", "## Actual behaviour", "", content.actual, ""]
    if content.impact:
        lines += ["## Impact", "", content.impact, ""]
    lines += ["## Evidence", ""]
    if evidence.get("failure"):
        lines += [f"![Moment focus should have reached the element]({evidence['failure']})", ""]
    if evidence.get("gif"):
        lines += [f"![Tab focus walking through the page]({evidence['gif']})", ""]
    if evidence.get("video"):
        lines += [f"Video of the keyboard run: [{Path(evidence['video'].split('?')[0]).name}]({evidence['video']})", ""]
    if evidence.get("report"):
        lines += [f"Full run report: [result.json]({evidence['report']})", ""]
    if finding.element_html:
        lines += ["Element:", "", "```html", finding.element_html, "```", ""]
    if content.suggested_fix:
        lines += ["## Suggested fix", "", content.suggested_fix.strip(), ""]
    if finding.details:
        lines += ["## Also found in this run", ""] + [f"- {item}" for item in finding.details] + [""]
    lines += ["---", f"Found by AccessProof: scenario `{finding.scenario}` on {finding.url}"]
    return "\n".join(lines)


class IssueWriter:
    def __init__(self, llm: LLM):
        self.llm = llm

    def draft(self, finding: Finding, evidence: dict[str, str]) -> IssueDraft:
        content = None
        if self.llm.enabled:
            content = self.llm.parse(
                IssueContent,
                system=ISSUE_SYSTEM,
                effort="medium",
                content="Finding:\n" + json.dumps(finding.model_dump(), ensure_ascii=False, indent=2),
            )
        method = "llm" if content is not None else "template"
        content = content or template_content(finding)
        return IssueDraft(title=content.title, body=render_body(content, finding, evidence), labels=labels_for(finding.severity), method=method)


class GitHubError(RuntimeError):
    pass


class GitHubClient:
    def __init__(self, token: str, repo: str, transport: httpx.BaseTransport | None = None):
        if "/" not in repo:
            raise ValueError("GITHUB_REPO must look like owner/name")
        self.repo = repo
        self.http = httpx.Client(
            base_url="https://api.github.com",
            transport=transport,
            timeout=30,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "accessproof",
            },
        )

    def _check(self, response: httpx.Response, action: str) -> dict:
        if response.status_code >= 400:
            try:
                message = response.json().get("message", response.text)
            except ValueError:
                message = response.text
            raise GitHubError(f"GitHub {action} failed ({response.status_code}): {message}")
        return response.json() if response.content else {}

    def ensure_labels(self, labels: list[str]) -> None:
        for name in labels:
            if self.http.get(f"/repos/{self.repo}/labels/{name}").status_code == 200:
                continue
            color, description = LABEL_COLORS.get(name, ("ededed", ""))
            response = self.http.post(f"/repos/{self.repo}/labels", json={"name": name, "color": color, "description": description})
            if response.status_code != 422:
                self._check(response, f"label {name}")

    def ensure_branch(self, branch: str = EVIDENCE_BRANCH) -> None:
        if self.http.get(f"/repos/{self.repo}/git/ref/heads/{branch}").status_code == 200:
            return
        default = self._check(self.http.get(f"/repos/{self.repo}"), "read repository")["default_branch"]
        head = self._check(self.http.get(f"/repos/{self.repo}/git/ref/heads/{default}"), "read default branch")
        self._check(
            self.http.post(f"/repos/{self.repo}/git/refs", json={"ref": f"refs/heads/{branch}", "sha": head["object"]["sha"]}),
            "create evidence branch",
        )

    def upload(self, local: Path, repo_path: str, branch: str = EVIDENCE_BRANCH) -> str:
        payload = {
            "message": f"chore(evidence): add {repo_path}",
            "content": base64.b64encode(Path(local).read_bytes()).decode("ascii"),
            "branch": branch,
        }
        existing = self.http.get(f"/repos/{self.repo}/contents/{repo_path}", params={"ref": branch})
        if existing.status_code == 200:
            payload["sha"] = existing.json()["sha"]
        self._check(self.http.put(f"/repos/{self.repo}/contents/{repo_path}", json=payload), f"upload {repo_path}")
        return f"https://github.com/{self.repo}/blob/{branch}/{repo_path}?raw=true"

    def create_issue(self, draft: IssueDraft) -> tuple[str, int]:
        data = self._check(
            self.http.post(f"/repos/{self.repo}/issues", json={"title": draft.title, "body": draft.body, "labels": draft.labels}),
            "create issue",
        )
        return data["html_url"], data["number"]


def publish_issue(
    finding: Finding,
    writer: IssueWriter,
    evidence_files: dict[str, Path],
    run_id: str,
    client: GitHubClient | None,
    local_links: dict[str, str],
    dry_run: bool = False,
) -> IssueResult:
    if client is None or dry_run:
        return IssueResult(created=False, dry_run=True, draft=writer.draft(finding, local_links))
    uploaded: dict[str, str] = {}
    try:
        client.ensure_branch()
        for key, path in evidence_files.items():
            if path and Path(path).exists():
                uploaded[key] = client.upload(Path(path), f"accessproof/{run_id}/{Path(path).name}")
        draft = writer.draft(finding, uploaded)
        client.ensure_labels(draft.labels)
        url, number = client.create_issue(draft)
    except (GitHubError, httpx.HTTPError) as exc:
        return IssueResult(created=False, dry_run=False, draft=writer.draft(finding, uploaded or local_links), uploaded=uploaded, error=str(exc))
    return IssueResult(created=True, dry_run=False, draft=draft, url=url, number=number, uploaded=uploaded)
