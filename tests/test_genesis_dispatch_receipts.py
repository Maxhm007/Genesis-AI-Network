import pytest

from scripts import genesis_teammate as team


def row(i, state=None, run="r1", *, bot=True):
    return {
        "id": i,
        "body": f"<!-- genesis-team-dispatch-receipt:v1:{state}:42:{run} -->" if state else "entry",
        "user": {"login": "github-actions[bot]" if bot else "other", "type": "Bot" if bot else "User"},
    }


@pytest.mark.parametrize("entries, held", [
    ([row(2, "pending")], True),
    ([row(1, "confirmed"), row(2, "pending")], True),
    ([row(2, "pending"), row(3, "confirmed", bot=False)], True),
    ([row(2, "pending"), row(3, "confirmed", run="wrong")], True),
    ([row(2, "pending", bot=False)], False),
    ([row(3, "confirmed"), row(2, "pending")], False),
])
def test_receipt_requires_later_trusted_confirmation(monkeypatch, entries, held):
    monkeypatch.setattr(team, "request", lambda method, path: entries)
    assert team._pending_autonomous_dispatch(1284) is held


def test_receipt_on_page_four_is_seen(monkeypatch):
    entries = [row(i) for i in range(1, 301)] + [row(301, "pending")]

    def request(method, path):
        page = int(path.rsplit("=", 1)[1])
        return entries[(page - 1) * 100:page * 100]

    monkeypatch.setattr(team, "request", request)
    assert team._pending_autonomous_dispatch(1284)


def test_repeated_page_fails_closed(monkeypatch):
    monkeypatch.setattr(team, "request", lambda method, path: [row(i) for i in range(1, 101)])
    with pytest.raises(RuntimeError, match="pagination is incomplete"):
        team._pending_autonomous_dispatch(1284)
