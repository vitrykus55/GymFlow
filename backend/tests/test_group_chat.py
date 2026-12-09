from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import event, select, text

from app.models import CoachingGroup, GroupMessage

if TYPE_CHECKING:
    from tests.group_helpers import GroupTestHarness

pytest_plugins = ("tests.group_helpers",)
pytestmark = pytest.mark.integration
GROUPS = "/api/v1/groups"


def test_chat_membership_privacy_and_archived_history(groups_api: GroupTestHarness) -> None:
    owner = groups_api.new_user(coach=True)
    removed = groups_api.new_user()
    leaving = groups_api.new_user()
    outsider = groups_api.new_user()
    code = groups_api.create(owner)["public_code"]
    group = f"{GROUPS}/{code}"
    messages = f"{group}/messages"

    assert groups_api.client.get(messages).status_code == 401
    assert groups_api.client.post(messages, json={"body": "Hello"}).status_code == 401
    assert groups_api.client.get(messages, headers=groups_api.auth(outsider)).status_code == 404
    assert (
        groups_api.client.post(
            messages, headers=groups_api.auth(outsider), json={"body": "Hello"}
        ).status_code
        == 404
    )

    assert groups_api.join(removed, code).status_code == 200
    assert groups_api.join(leaving, code).status_code == 200
    posted = groups_api.client.post(
        messages,
        headers=groups_api.auth(removed),
        json={"body": "  <strong>Form check</strong>\nThanks!  "},
    )
    assert posted.status_code == 201
    message = posted.json()
    assert set(message) == {"id", "created_at", "body", "author"}
    assert message["body"] == "<strong>Form check</strong>\nThanks!"
    assert message["author"] == {
        "public_code": removed.public_code,
        "first_name": removed.first_name,
        "last_name": removed.last_name,
    }

    assert (
        groups_api.client.delete(
            f"{group}/members/{removed.public_code}", headers=groups_api.auth(owner)
        ).status_code
        == 204
    )
    assert groups_api.client.get(messages, headers=groups_api.auth(removed)).status_code == 404
    assert (
        groups_api.client.post(
            messages, headers=groups_api.auth(removed), json={"body": "Hello"}
        ).status_code
        == 404
    )

    assert (
        groups_api.client.post(f"{group}/archive", headers=groups_api.auth(owner)).status_code
        == 200
    )
    remaining_headers = groups_api.auth(leaving)
    assert groups_api.client.get(messages, headers=remaining_headers).json()["items"] == [message]
    assert (
        groups_api.client.post(
            messages, headers=remaining_headers, json={"body": "Hello"}
        ).status_code
        == 409
    )
    assert groups_api.client.post(f"{group}/leave", headers=remaining_headers).status_code == 204
    assert groups_api.client.get(messages, headers=remaining_headers).status_code == 404
    assert (
        groups_api.client.post(
            messages, headers=remaining_headers, json={"body": "Hello"}
        ).status_code
        == 404
    )
    assert groups_api.client.get(messages, headers=groups_api.auth(owner)).json()["items"] == [
        message
    ]


def test_chat_paginates_backward_and_polls_forward_in_order(groups_api: GroupTestHarness) -> None:
    owner = groups_api.new_user(coach=True)
    headers = groups_api.auth(owner)
    code = groups_api.create(owner)["public_code"]
    other_code = groups_api.create(owner)["public_code"]
    messages = f"{GROUPS}/{code}/messages"
    posts = []
    for index in range(7):
        response = groups_api.client.post(messages, headers=headers, json={"body": f"Set {index}"})
        assert response.status_code == 201
        posts.append(response.json())
        if index == 2:
            other = groups_api.client.post(
                f"{GROUPS}/{other_code}/messages", headers=headers, json={"body": "Other group"}
            )
            assert other.status_code == 201

    recent = groups_api.client.get(messages, headers=headers, params={"limit": 2})
    assert recent.status_code == 200
    assert recent.json() == {"items": posts[-2:], "has_more": True, "limit": 2}
    expected_pages = [posts[3:5], posts[1:3], posts[:1], []]
    cursor = posts[-2]["id"]
    for index, expected in enumerate(expected_pages):
        older = groups_api.client.get(
            messages, headers=headers, params={"before_id": cursor, "limit": 2}
        )
        assert older.status_code == 200
        assert older.json() == {"items": expected, "has_more": index < 2, "limit": 2}
        if expected:
            cursor = expected[0]["id"]

    cursor = posts[0]["id"]
    for start in range(1, len(posts), 2):
        forward = groups_api.client.get(
            messages, headers=headers, params={"after_id": cursor, "limit": 2}
        )
        assert forward.status_code == 200
        expected = posts[start : start + 2]
        assert forward.json() == {"items": expected, "has_more": start + 2 < len(posts), "limit": 2}
        cursor = expected[-1]["id"]
    caught_up = groups_api.client.get(messages, headers=headers, params={"after_id": cursor})
    assert caught_up.json() == {"items": [], "has_more": False, "limit": 20}


def test_chat_polls_from_empty_initial_page(groups_api: GroupTestHarness) -> None:
    owner = groups_api.new_user(coach=True)
    headers = groups_api.auth(owner)
    code = groups_api.create(owner)["public_code"]
    messages = f"{GROUPS}/{code}/messages"

    initial = groups_api.client.get(messages, headers=headers, params={"limit": 2})
    assert initial.status_code == 200
    assert initial.json() == {"items": [], "has_more": False, "limit": 2}

    sent_ids = []
    for body in ("First", "Second", "Third"):
        posted = groups_api.client.post(messages, headers=headers, json={"body": body})
        assert posted.status_code == 201
        sent_ids.append(posted.json()["id"])

    cursor = 0
    for expected_ids, has_more in ((sent_ids[:2], True), (sent_ids[2:], False)):
        page = groups_api.client.get(
            messages, headers=headers, params={"limit": 2, "after_id": cursor}
        )
        assert page.status_code == 200
        payload = page.json()
        assert [item["id"] for item in payload["items"]] == expected_ids
        assert payload["has_more"] is has_more
        assert payload["limit"] == 2
        cursor = payload["items"][-1]["id"]

    caught_up = groups_api.client.get(
        messages, headers=headers, params={"limit": 2, "after_id": cursor}
    )
    assert caught_up.status_code == 200
    assert caught_up.json() == {"items": [], "has_more": False, "limit": 2}


def test_chat_rejects_invalid_bodies_and_cursors(groups_api: GroupTestHarness) -> None:
    owner = groups_api.new_user(coach=True)
    headers = groups_api.auth(owner)
    code = groups_api.create(owner)["public_code"]
    messages = f"{GROUPS}/{code}/messages"
    for payload in ({}, {"body": ""}, {"body": "  \t\n "}, {"body": "x" * 4001}, {"body": "x\x00"}):
        response = groups_api.client.post(messages, headers=headers, json=payload)
        assert response.status_code == 422
        assert all("input" not in error for error in response.json()["detail"])
    for params in (
        {"limit": 0},
        {"limit": 101},
        {"before_id": 0},
        {"before_id": 9_223_372_036_854_775_808},
        {"after_id": -1},
        {"after_id": 9_223_372_036_854_775_808},
        {"before_id": 1, "after_id": 2},
        {"before_id": 1, "after_id": 0},
    ):
        assert groups_api.client.get(messages, headers=headers, params=params).status_code == 422
    assert groups_api.client.get(messages, headers=headers).json()["items"] == []


def test_concurrent_chat_sends_commit_in_group_cursor_order(groups_api: GroupTestHarness) -> None:
    owner = groups_api.new_user(coach=True)
    member = groups_api.new_user()
    code = groups_api.create(owner)["public_code"]
    assert groups_api.join(member, code).status_code == 200
    messages = f"{GROUPS}/{code}/messages"
    owner_headers = groups_api.auth(owner)
    member_headers = groups_api.auth(member)
    seed = groups_api.client.post(messages, headers=owner_headers, json={"body": "Before both"})
    assert seed.status_code == 201
    previous_id = seed.json()["id"]

    engine = groups_api.sessions.kw["bind"]
    first_inserted = Event()
    second_attempting_lock = Event()
    release_first = Event()
    backend_pids = {}

    def hold_first_insert(connection, _cursor, statement, _parameters, _context, _executemany):
        if statement.startswith("INSERT INTO group_messages") and not first_inserted.is_set():
            backend_pids["first"] = connection.connection.driver_connection.info.backend_pid
            first_inserted.set()
            assert release_first.wait(20), "First sender was never released."

    def note_second_writer(connection, _cursor, statement, _parameters, _context, _executemany):
        if first_inserted.is_set() and "FOR UPDATE OF coaching_groups" in statement:
            backend_pids["second"] = connection.connection.driver_connection.info.backend_pid
            second_attempting_lock.set()

    event.listen(engine, "after_cursor_execute", hold_first_insert)
    event.listen(engine, "before_cursor_execute", note_second_writer)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(
                groups_api.client.post, messages, headers=owner_headers, json={"body": "First"}
            )
            try:
                assert first_inserted.wait(10), "First sender did not insert."
                second = pool.submit(
                    groups_api.client.post,
                    messages,
                    headers=member_headers,
                    json={"body": "Second"},
                )
                assert second_attempting_lock.wait(10), "Second sender did not reach the row lock."
                assert backend_pids["first"] != backend_pids["second"]
                with groups_api.sessions() as observer:
                    blocked = text("SELECT :first = ANY(pg_blocking_pids(:second))")
                    deadline = monotonic() + 5
                    while not observer.scalar(blocked, backend_pids):
                        assert monotonic() < deadline, (
                            "Second transaction did not wait for the first."
                        )
                        sleep(0.01)
                assert not first.done() and not second.done()
            finally:
                release_first.set()
            first_response, second_response = first.result(timeout=10), second.result(timeout=10)
    finally:
        event.remove(engine, "before_cursor_execute", note_second_writer)
        event.remove(engine, "after_cursor_execute", hold_first_insert)

    assert first_response.status_code == second_response.status_code == 201
    first_id, second_id = first_response.json()["id"], second_response.json()["id"]
    assert previous_id < first_id < second_id
    with groups_api.sessions() as fresh:
        committed = fresh.execute(
            select(GroupMessage.id, GroupMessage.body)
            .join(CoachingGroup, CoachingGroup.id == GroupMessage.group_id)
            .where(CoachingGroup.public_code == code)
            .order_by(GroupMessage.id)
        ).all()
        assert committed == [
            (previous_id, "Before both"),
            (first_id, "First"),
            (second_id, "Second"),
        ]

    forward = groups_api.client.get(
        messages, headers=member_headers, params={"after_id": previous_id, "limit": 1}
    )
    assert forward.json() == {"items": [first_response.json()], "has_more": True, "limit": 1}
    final_page = groups_api.client.get(
        messages, headers=member_headers, params={"after_id": first_id, "limit": 1}
    )
    assert final_page.json() == {"items": [second_response.json()], "has_more": False, "limit": 1}
