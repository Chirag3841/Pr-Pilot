import base64, difflib
import httpx
from backend.config import repo_root, settings

API = "https://api.github.com"

def describe(title: str, issue_text: str, patch: dict, result: dict) -> str:
    """A reviewer-friendly PR description built from what the agent already knows."""
    diff = "\n".join(list(difflib.unified_diff(
        patch["original_code"].splitlines(), patch["replacement_code"].splitlines(),
        "before", "after", lineterm=""))[:80])
    if result.get("status") == "PASSED":
        last = next((l.strip("= ") for l in reversed(result.get("pytest_output", "").splitlines()) if l.strip()), "")
        verified = f"Automated tests passed ({last})."
    else:
        verified = "Syntax check passed. This language has no test runner here, so no tests were run."
    tests = f"`{result['test_path']}`" if result.get("test_path") else "None"
    return f"""## Summary
{title}

## Problem
{issue_text[:1500]}

## Root cause
{patch['root_cause']}

## Fix
Changed `{patch['target_function']}` in `{patch['target_file']}`.

```diff
{diff}
```

## Testing
- **Regression test added:** {tests}
- **Result:** {verified}
- **Risk level:** {patch['risk_level'].lower()}
- **Test auto-repairs:** {len(patch.get('repairs', []))}

## Review checklist
- [ ] The change matches the problem described
- [ ] The regression test fails without the fix and passes with it
- [ ] No unrelated code was touched

---
Drafted by PR-Pilot (AI) and approved by a human before this PR was opened."""

async def open_pull_request(title: str, patch: dict, result: dict, issue_id,
                            repo: str = "", repo_id: str = "", issue_text: str = "") -> str:
    """Create a branch, commit the verified fix and its test, and open a PR."""
    target = repo or settings.github_repo
    if not (settings.github_token and target):
        raise RuntimeError("Set GITHUB_TOKEN and GITHUB_REPO in .env first.")
    headers = {"Authorization": f"Bearer {settings.github_token}",
               "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    base = f"{API}/repos/{target}"
    branch = f"prpilot/{str(issue_id)[:8]}"
    async with httpx.AsyncClient(headers=headers, timeout=30) as http:
        default = (await http.get(base)).raise_for_status().json()["default_branch"]
        head = (await http.get(f"{base}/git/ref/heads/{default}")).raise_for_status().json()
        (await http.post(f"{base}/git/refs", json={
            "ref": f"refs/heads/{branch}", "sha": head["object"]["sha"]})).raise_for_status()
        for rel in filter(None, (patch["target_file"], result.get("test_path"))):
            path = ("" if repo_id else settings.github_path_prefix) + rel
            body = {"message": f"fix: {title[:60]}", "branch": branch,
                    "content": base64.b64encode((repo_root(repo_id) / rel).read_bytes()).decode()}
            existing = await http.get(f"{base}/contents/{path}", params={"ref": branch})
            if existing.status_code == 200:
                body["sha"] = existing.json()["sha"]
            (await http.put(f"{base}/contents/{path}", json=body)).raise_for_status()
        pr = (await http.post(f"{base}/pulls", json={
            "title": f"Fix: {title[:80]}", "head": branch, "base": default,
            "body": describe(title, issue_text, patch, result)})).raise_for_status().json()
    return pr["html_url"]