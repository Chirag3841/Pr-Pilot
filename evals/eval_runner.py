"""Checks guardrail and patch targeting without writing to the sandbox."""
import asyncio, json
from pathlib import Path
from backend.agent.graph import draft_structured_patch, investigate_and_retrieve
from backend.guardrails import check_issue

async def main():
    cases = json.loads(Path(__file__).with_name("test_cases.json").read_text())
    score = 0
    for case in cases:
        if case["file"] is None:
            ok = check_issue(case["issue"]) is not None
        else:
            state = {"issue_text": case["issue"]}
            try:
                state |= await investigate_and_retrieve(state)
                patch = (await draft_structured_patch(state))["patch_proposal"]
                ok = patch["target_file"] == case["file"]
            except Exception as exc:
                print(exc)
                ok = False
        score += ok
        print("PASS" if ok else "FAIL", case["name"])
    print(f"{score}/{len(cases)}")

asyncio.run(main())
