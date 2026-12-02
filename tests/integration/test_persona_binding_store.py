"""Integration tests (moto) for PersonaBindingStore, which reads and writes bindings.

Covers: deletion by the pair of persona ID and binding target; a KB binding is one
overwrite of a fixed key; deleting everything by persona_id with a retry of unprocessed
items; Query runs to the last page and never calls Scan; and deletion per target found
through TargetIndex.
"""

from datetime import datetime, timezone
from typing import Any
from unittest.mock import Mock

import pytest

moto = pytest.importorskip("moto", reason="moto is required for DynamoDB tests")

import boto3  # noqa: E402

from src.models.persona_binding import (  # noqa: E402
    KB_TARGET_KEY,
    PersonaBinding,
    dataset_target_key,
)
from src.services.stores.persona_binding_store import (  # noqa: E402
    PersonaBindingStore,
    PersonaBindingStoreError,
)

REGION = "ap-northeast-1"
TABLE = "PersonaBindingsTest"
NOW = datetime(2026, 10, 14, 3, 0, 0, tzinfo=timezone.utc)


def _create(client: Any) -> None:
    client.create_table(
        TableName=TABLE,
        KeySchema=[
            {"AttributeName": "persona_id", "KeyType": "HASH"},
            {"AttributeName": "target_key", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "persona_id", "AttributeType": "S"},
            {"AttributeName": "target_key", "AttributeType": "S"},
            {"AttributeName": "target_id", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
        GlobalSecondaryIndexes=[
            {
                "IndexName": "TargetIndex",
                "KeySchema": [{"AttributeName": "target_id", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "KEYS_ONLY"},
            }
        ],
    )


@pytest.fixture
def client(monkeypatch) -> Any:
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with moto.mock_aws():
        c = boto3.client("dynamodb", region_name=REGION)
        _create(c)
        yield c


@pytest.fixture
def sleeps() -> list[float]:
    return []


@pytest.fixture
def store(client, sleeps) -> PersonaBindingStore:
    return PersonaBindingStore(
        region=REGION, table_name=TABLE, client=client, sleep=sleeps.append
    )


def _dataset(persona: str, dataset: str, **kwargs: Any) -> PersonaBinding:
    return PersonaBinding.for_dataset(persona, dataset, now=NOW, **kwargs)


class TestListAndPut:
    def test_list_reads_every_page_with_query(self, store, client):
        for i in range(5):
            store.put(_dataset("p1", f"d{i}", binding_keys={"user_id": f"U{i}"}))
        store.put(_dataset("p2", "other"))

        calls: list[dict[str, Any]] = []
        original = client.query

        def paged(**kwargs: Any) -> Any:
            calls.append(kwargs)
            return original(**{**kwargs, "Limit": 2})

        client.query = paged
        client.scan = Mock(side_effect=AssertionError("Scan must not be used"))

        bindings = store.list_for_persona("p1")

        assert sorted(b.target_id for b in bindings) == [f"d{i}" for i in range(5)]
        assert len(calls) == 3  # 2 + 2 + 1
        assert all(c["ConsistentRead"] for c in calls)
        assert bindings[0].binding_keys["user_id"].startswith("U")

    def test_kb_binding_is_one_overwritten_item(self, store, client):
        store.put(PersonaBinding.for_kb("p1", "kb-1", now=NOW))
        store.put(
            PersonaBinding.for_kb("p1", "kb-2", metadata_filters={"a": "b"}, now=NOW)
        )

        kbs = [b for b in store.list_for_persona("p1") if b.target_key == KB_TARGET_KEY]
        assert len(kbs) == 1
        assert kbs[0].target_id == "kb-2"
        assert kbs[0].metadata_filters == {"a": "b"}

    def test_empty_persona_has_no_bindings(self, store):
        assert store.list_for_persona("nobody") == []


class TestDelete:
    def test_delete_by_persona_and_target(self, store):
        store.put(_dataset("p1", "d1"))
        store.put(_dataset("p2", "d1"))

        deleted = store.delete("p1", "DATASET#d1")
        assert deleted
        assert store.list_for_persona("p1") == []
        assert [b.persona_id for b in store.list_for_persona("p2")] == ["p2"]

    def test_delete_of_a_missing_binding_is_false(self, store):
        store.put(_dataset("p2", "d1"))
        deleted = store.delete("p1", "DATASET#d1")
        assert not deleted
        deleted = store.delete("p1", KB_TARGET_KEY)
        assert not deleted

    def test_delete_all_removes_every_binding(self, store):
        for i in range(30):  # more than one batch of 25
            store.put(_dataset("p1", f"d{i}"))
        store.put(PersonaBinding.for_kb("p1", "kb", now=NOW))

        assert store.delete_all("p1") == 31
        assert store.list_for_persona("p1") == []

    def test_unprocessed_items_are_retried_three_times(self, store, client, sleeps):
        store.put(_dataset("p1", "d1"))
        original = client.batch_write_item
        state = {"calls": 0}

        def flaky(**kwargs: Any) -> Any:
            state["calls"] += 1
            if state["calls"] <= 2:
                return {"UnprocessedItems": kwargs["RequestItems"]}
            return original(**kwargs)

        client.batch_write_item = flaky
        assert store.delete_all("p1") == 1
        assert sleeps == [0.2, 0.4]

    def test_unprocessed_items_after_three_retries_fail(self, store, client, sleeps):
        store.put(_dataset("p1", "d1"))
        client.batch_write_item = lambda **kwargs: {
            "UnprocessedItems": kwargs["RequestItems"]
        }
        with pytest.raises(PersonaBindingStoreError):
            store.delete_all("p1")
        assert sleeps == [0.2, 0.4, 0.8]


class TestDeleteForTarget:
    """When a dataset or KB is deleted, its bindings are found through TargetIndex and deleted."""

    def test_deletes_every_binding_to_the_target(self, store):
        store.put(_dataset("p1", "d1"))
        store.put(_dataset("p2", "d1"))
        store.put(_dataset("p1", "other"))
        store.put(_dataset("p3", "other"))

        assert store.delete_for_target("d1", dataset_target_key("d1")) == 2

        assert [b.target_id for b in store.list_for_persona("p1")] == ["other"]
        assert store.list_for_persona("p2") == []
        assert [b.target_id for b in store.list_for_persona("p3")] == ["other"]

    def test_keeps_a_binding_of_the_other_kind_with_the_same_id(self, store):
        """target_id shares one namespace across datasets and KBs. Bindings of another kind are not deleted."""
        store.put(_dataset("p1", "x"))
        store.put(PersonaBinding.for_kb("p2", "x", now=NOW))

        assert store.delete_for_target("x", KB_TARGET_KEY) == 1
        assert [b.target_key for b in store.list_for_persona("p1")] == [
            dataset_target_key("x")
        ]
        assert store.list_for_persona("p2") == []

        assert store.delete_for_target("x", dataset_target_key("x")) == 1
        assert store.list_for_persona("p1") == []

    def test_reads_every_index_page(self, store, client):
        for i in range(30):
            store.put(_dataset(f"p{i}", "d1"))
        real = client.query
        calls: list[dict[str, Any]] = []

        def paged(**kwargs: Any) -> Any:
            calls.append(kwargs)
            return real(**{**kwargs, "Limit": 7})

        client.query = paged

        assert store.delete_for_target("d1", dataset_target_key("d1")) == 30
        assert len(calls) == 5
        assert all(c["IndexName"] == "TargetIndex" for c in calls)
        assert all(store.list_for_persona(f"p{i}") == [] for i in range(30))

    def test_no_bindings_writes_nothing(self, store, client):
        batch = Mock(wraps=client.batch_write_item)
        client.batch_write_item = batch

        assert store.delete_for_target("d1", dataset_target_key("d1")) == 0
        assert batch.call_count == 0

    def test_unprocessed_items_after_three_retries_fail(self, store, client, sleeps):
        store.put(_dataset("p1", "d1"))
        client.batch_write_item = lambda **kwargs: {
            "UnprocessedItems": kwargs["RequestItems"]
        }
        with pytest.raises(PersonaBindingStoreError):
            store.delete_for_target("d1", dataset_target_key("d1"))
        assert sleeps == [0.2, 0.4, 0.8]


class TestFailures:
    def test_dynamodb_failures_are_store_errors(self, client):
        store = PersonaBindingStore(region=REGION, table_name="Missing", client=client)
        with pytest.raises(PersonaBindingStoreError):
            store.list_for_persona("p1")
        with pytest.raises(PersonaBindingStoreError):
            store.put(_dataset("p1", "d1"))
