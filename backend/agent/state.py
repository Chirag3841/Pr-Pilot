from typing import Any, Optional, TypedDict

class AgentState(TypedDict):
    issue_text: str
    thread_id: str
    repo_id: str
    retrieved_context: list[dict[str, Any]]
    patch_proposal: Optional[dict[str, Any]]
    approval_status: str
    test_result: Optional[dict[str, Any]]
    step_count: int
    error_message: Optional[str]
