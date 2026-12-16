import pytest

from minikwe.agent import MODEL, Router


class Scripted(Router):
    """Deterministic transport, like upstream's DeterministicToolcallModel. Records every payload."""

    def __init__(self, replies: list[tuple[dict, str]]):
        super().__init__()
        self.replies, self.sent = list(replies), []

    def post(self, payload: dict) -> tuple[dict, int]:
        self.sent.append(payload)
        message, finish = self.replies.pop(0)
        usage = dict(prompt_tokens=1, completion_tokens=1, total_tokens=2, cost=0.001)
        return dict(choices=[dict(message=message, finish_reason=finish)], usage=usage, model=MODEL), 1


@pytest.fixture
def scripted() -> type[Scripted]:
    return Scripted
