"""One content-admin decision reviews SVG drawings through an isolated SQLite catalog."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from io import BytesIO
from typing import Any, BinaryIO

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from sketch2life.application.ports.identity import VerifiedPrincipal
from sketch2life.application.ports.object_storage import StoredObject
from sketch2life.infrastructure.catalog.svg_assets import SqlSvgCatalogRepository
from sketch2life.infrastructure.persistence.be1_models import (
    AdultIdentityModel,
    OrganizationAssignmentModel,
    OrganizationModel,
)
from sketch2life.infrastructure.persistence.platform_models import PermissionGrantModel
from sketch2life.infrastructure.persistence.svg_catalog_tables import (
    CORE_ASSET_LINEAGE,
    SVG_CATALOG_ASSETS,
    SVG_CATALOG_GUIDE_REVISIONS,
    SVG_CATALOG_REVIEWS,
    SVG_CATALOG_SUBMISSIONS,
)
from sketch2life.interfaces.http.be1_runtime import get_db, get_verified_adult
from sketch2life.interfaces.http.routers.svg_catalog import router

ORG_ID = "review-org"
OTHER_ORG_ID = "other-org"
TEACHER = "teacher-reviewer"
AUTHOR = "teacher-author"
ADMIN = "platform-admin"
VIEWER_ADMIN = "viewer-admin"
CONTENT_ADMIN = "content-admin"
PARENT = "parent-user"
ISSUER = "test-issuer"
SOURCE_HASH = "a" * 64
GUIDE_HASH = "b" * 64


class _MemoryObjectStorage:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str, dict[str, str]]] = {}

    def put_object(
        self,
        key: str,
        body: BinaryIO,
        *,
        content_type: str,
        content_length: int,
        metadata: Mapping[str, str],
    ) -> None:
        content = body.read()
        if len(content) != content_length:
            raise ValueError("stored object length did not match")
        self.objects[key] = (content, content_type, dict(metadata))

    def get_object(self, key: str) -> StoredObject | None:
        value = self.objects.get(key)
        if value is None:
            return None
        content, content_type, metadata = value
        return StoredObject(BytesIO(content), len(content), content_type, metadata)

    def delete_object(self, key: str) -> None:
        self.objects.pop(key, None)

    def list_keys(self, prefix: str) -> tuple[str, ...]:
        return tuple(sorted(key for key in self.objects if key.startswith(prefix)))


@compiles(JSONB, "sqlite")
def _jsonb_as_json_on_sqlite(_type: Any, _compiler: Any, **_kw: Any) -> str:
    return "JSON"


def _create_svg_sqlite_tables(engine: Any) -> None:
    statements = (
        """
        CREATE TABLE core_asset_metadata (
            asset_ref VARCHAR(256) NOT NULL,
            asset_version INTEGER NOT NULL,
            organization_id VARCHAR(128),
            owner_scope_kind VARCHAR(32) NOT NULL,
            owner_scope_ref VARCHAR(128),
            content_sha256 VARCHAR(64) NOT NULL,
            media_type VARCHAR(128) NOT NULL,
            source_refs JSON NOT NULL,
            derived_from_ref VARCHAR(256),
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (asset_ref, asset_version),
            CHECK (asset_version > 0),
            CHECK (length(content_sha256) = 64),
            CHECK (
                (owner_scope_kind = 'PARENT_ACCOUNT' AND owner_scope_ref IS NOT NULL
                    AND length(owner_scope_ref) > 0 AND organization_id IS NULL) OR
                (owner_scope_kind = 'ORGANIZATION' AND organization_id IS NOT NULL AND
                    (owner_scope_ref IS NULL OR
                        (length(owner_scope_ref) > 0 AND owner_scope_ref = organization_id))) OR
                (owner_scope_kind = 'PLATFORM' AND organization_id IS NULL
                    AND owner_scope_ref IS NOT NULL AND owner_scope_ref = 'PLATFORM')
            )
        )
        """,
        """
        CREATE TABLE core_svg_catalog_assets (
            asset_ref TEXT NOT NULL,
            asset_version INTEGER NOT NULL,
            catalog_entry_id TEXT NOT NULL UNIQUE,
            visibility_scope TEXT NOT NULL,
            organization_id TEXT,
            canonical_asset_ref TEXT NOT NULL,
            canonical_asset_version INTEGER NOT NULL,
            topic_key TEXT NOT NULL,
            title_vi TEXT NOT NULL,
            alt_text_vi TEXT NOT NULL,
            source_uri TEXT NOT NULL,
            license_id TEXT NOT NULL,
            license_uri TEXT NOT NULL,
            source_sha256 TEXT NOT NULL,
            canonical_sha256 TEXT NOT NULL,
            sanitizer_version TEXT NOT NULL,
            readiness_class TEXT NOT NULL,
            structural_facts JSON NOT NULL,
            catalog_state TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TIMESTAMP NOT NULL,
            PRIMARY KEY (asset_ref, asset_version)
        )
        """,
        """
        CREATE TABLE core_svg_catalog_guide_revisions (
            guide_revision_id TEXT PRIMARY KEY,
            guide_ref TEXT NOT NULL,
            guide_revision INTEGER NOT NULL,
            asset_ref TEXT NOT NULL,
            asset_version INTEGER NOT NULL,
            visibility_scope TEXT NOT NULL,
            organization_id TEXT,
            source_sha256 TEXT NOT NULL,
            guide_sha256 TEXT NOT NULL,
            schema_version TEXT NOT NULL,
            guide_json JSON NOT NULL,
            authored_by TEXT NOT NULL,
            created_at TIMESTAMP NOT NULL
        )
        """,
        """
        CREATE TABLE core_svg_catalog_reviews (
            review_id TEXT PRIMARY KEY,
            asset_ref TEXT NOT NULL,
            asset_version INTEGER NOT NULL,
            guide_revision_id TEXT,
            review_subject_kind TEXT NOT NULL,
            review_kind TEXT NOT NULL,
            source_sha256 TEXT NOT NULL,
            guide_sha256 TEXT,
            reviewer_ref TEXT NOT NULL,
            decision TEXT NOT NULL,
            grouping_allowed BOOLEAN NOT NULL,
            reason TEXT,
            created_at TIMESTAMP NOT NULL
        )
        """,
    )
    with engine.begin() as connection:
        for statement in statements:
            connection.exec_driver_sql(statement)
    CORE_ASSET_LINEAGE.create(engine)
    SVG_CATALOG_SUBMISSIONS.create(engine)


def _asset_values(
    *, entry_id: str, asset_ref: str, scope: str, organization_id: str | None, author: str
) -> dict[str, Any]:
    return {
        "asset_ref": asset_ref,
        "asset_version": 1,
        "catalog_entry_id": entry_id,
        "visibility_scope": scope,
        "organization_id": organization_id,
        "canonical_asset_ref": f"canonical-{asset_ref}",
        "canonical_asset_version": 1,
        "topic_key": "shapes",
        "title_vi": "Shapes",
        "alt_text_vi": "A simple shape",
        "source_uri": "https://example.test/source.svg",
        "license_id": "CC0",
        "license_uri": "https://example.test/license",
        "source_sha256": SOURCE_HASH,
        "canonical_sha256": SOURCE_HASH,
        "sanitizer_version": "test-sanitizer",
        "readiness_class": "REQUIRES_MANUAL_AUTHORING",
        "structural_facts": {"filled_shape_count": 0},
        "catalog_state": "ACTIVE",
        "created_by": author,
        "created_at": datetime.now(UTC),
    }


@pytest.fixture
def svg_review_api():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _create_svg_sqlite_tables(engine)
    for model in (
        OrganizationModel,
        AdultIdentityModel,
        OrganizationAssignmentModel,
        PermissionGrantModel,
    ):
        model.__table__.create(engine)

    with Session(engine) as db:
        db.add_all(
            [
                OrganizationModel(organization_id=ORG_ID, display_name="Review School"),
                OrganizationModel(organization_id=OTHER_ORG_ID, display_name="Other School"),
                AdultIdentityModel(
                    subject=TEACHER,
                    account_id="teacher-account",
                    issuer=ISSUER,
                    state="active",
                    account_role="teacher",
                ),
                AdultIdentityModel(
                    subject=AUTHOR,
                    account_id="author-account",
                    issuer=ISSUER,
                    state="active",
                    account_role="teacher",
                ),
                AdultIdentityModel(
                    subject=ADMIN,
                    account_id="admin-account",
                    issuer=ISSUER,
                    state="active",
                    account_role="platform_admin",
                ),
                *(
                    AdultIdentityModel(
                        subject=subject,
                        account_id=f"{subject}-account",
                        issuer=ISSUER,
                        state="active",
                        account_role=role,
                    )
                    for subject, role in (
                        (VIEWER_ADMIN, "platform_admin"),
                        (CONTENT_ADMIN, "platform_admin"),
                        (PARENT, "parent"),
                    )
                ),
                *(
                    PermissionGrantModel(
                        subject=subject,
                        permission="content_admin",
                        active=active,
                        revision=1,
                        granted_by="system",
                    )
                    for subject, active in (
                        (ADMIN, True),
                        (CONTENT_ADMIN, True),
                        (VIEWER_ADMIN, False),
                    )
                ),
                OrganizationAssignmentModel(
                    assignment_id="reviewer-assignment",
                    organization_id=ORG_ID,
                    subject=TEACHER,
                    role="teacher",
                    active=True,
                ),
                OrganizationAssignmentModel(
                    assignment_id="reviewer-other-org-assignment",
                    organization_id=OTHER_ORG_ID,
                    subject=TEACHER,
                    role="teacher",
                    active=True,
                ),
                OrganizationAssignmentModel(
                    assignment_id="author-assignment",
                    organization_id=ORG_ID,
                    subject=AUTHOR,
                    role="teacher",
                    active=True,
                ),
            ]
        )
        for values in (
            _asset_values(
                entry_id="org-source-entry",
                asset_ref="org-source-asset",
                scope="ORGANIZATION",
                organization_id=ORG_ID,
                author=AUTHOR,
            ),
            _asset_values(
                entry_id="platform-source-entry",
                asset_ref="platform-source-asset",
                scope="PLATFORM",
                organization_id=None,
                author=AUTHOR,
            ),
            _asset_values(
                entry_id="org-guide-entry",
                asset_ref="org-guide-asset",
                scope="ORGANIZATION",
                organization_id=ORG_ID,
                author=AUTHOR,
            ),
            _asset_values(
                entry_id="platform-guide-entry",
                asset_ref="platform-guide-asset",
                scope="PLATFORM",
                organization_id=None,
                author=AUTHOR,
            ),
            _asset_values(
                entry_id="curation-entry",
                asset_ref="curation-asset",
                scope="PLATFORM",
                organization_id=None,
                author=AUTHOR,
            ),
        ):
            db.execute(insert(SVG_CATALOG_ASSETS).values(**values))
        for asset_ref, scope, organization_id, revision_id in (
            ("org-guide-asset", "ORGANIZATION", ORG_ID, "org-guide-revision"),
            (
                "platform-guide-asset",
                "PLATFORM",
                None,
                "platform-guide-revision",
            ),
        ):
            db.execute(
                insert(SVG_CATALOG_GUIDE_REVISIONS).values(
                    guide_revision_id=revision_id,
                    guide_ref=f"guide-{revision_id}",
                    guide_revision=1,
                    asset_ref=asset_ref,
                    asset_version=1,
                    visibility_scope=scope,
                    organization_id=organization_id,
                    source_sha256=SOURCE_HASH,
                    guide_sha256=GUIDE_HASH,
                    schema_version="SketchStrokeGuideV3",
                    guide_json={"schema_version": "SketchStrokeGuideV3", "stages": []},
                    authored_by=AUTHOR,
                    created_at=datetime.now(UTC),
                )
            )
        db.commit()

    current_principal = {"value": VerifiedPrincipal(TEACHER, ISSUER, frozenset())}
    app = FastAPI()
    app.state.lesson_library_storage = _MemoryObjectStorage()
    app.include_router(router)

    def database():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_verified_adult] = lambda: current_principal["value"]
    with TestClient(app) as client:
        yield client, engine, current_principal
    engine.dispose()


BASE = "/api/svg-catalog/v1"
FOUR_PATHS = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
    '<path id="path-a" d="M0 0 L10 10"/>'
    '<path id="path-b" d="M10 0 L20 10"/>'
    '<path id="path-c" d="M20 0 L30 10"/>'
    '<path id="path-d" d="M30 0 L40 10"/>'
    "</svg>"
)


def _as(principal: dict[str, Any], subject: str) -> None:
    principal["value"] = VerifiedPrincipal(subject, ISSUER, frozenset())


def _guide(asset: dict[str, Any], title: str = "Draw four paths") -> dict[str, Any]:
    path_ids = [path["path_id"] for path in asset["document"]["paths"]]
    return {
        "schema_version": "SketchStrokeGuideV3",
        "guide_id": "four-paths",
        "title_vi": title,
        "source_asset_ref": asset["source_asset_ref"],
        "source_asset_version": asset["source_asset_version"],
        "source_sha256": asset["source_sha256"],
        "parts": [
            {"part_id": "main-part", "label_vi": "Net ve", "path_ids": path_ids, "depends_on": []}
        ],
        "stages": [
            {
                "step_index": index,
                "instruction_vi": f"Ve net {index}",
                "part_ids": ["main-part"],
                "new_path_ids": [path_id],
                "animation_order": [path_id],
            }
            for index, path_id in enumerate(path_ids, start=1)
        ],
    }


def _scope_path(scope: str) -> str:
    return f"{BASE}/organizations/{ORG_ID}" if scope == "ORGANIZATION" else f"{BASE}/platform"


def _create(
    client: TestClient, principal: dict[str, Any], scope: str, *, guide: bool = True
) -> dict[str, Any]:
    _as(principal, AUTHOR if scope == "ORGANIZATION" else ADMIN)
    created = client.post(
        f"{_scope_path(scope)}/assets",
        json={
            "title_vi": "Four paths",
            "topic_key": "shapes",
            "alt_text_vi": "Four independent paths",
            "source_uri": "https://example.test/source.svg",
            "license_id": "CC0",
            "license_uri": "https://example.test/license",
            "source_svg": FOUR_PATHS,
        },
    )
    assert created.status_code == 201, created.text
    asset = created.json()
    if guide:
        asset = _add_guide(client, principal, scope, asset)
    return asset


def _add_guide(
    client: TestClient,
    principal: dict[str, Any],
    scope: str,
    asset: dict[str, Any],
    title: str = "Draw four paths",
) -> dict[str, Any]:
    _as(principal, AUTHOR if scope == "ORGANIZATION" else ADMIN)
    entry = asset["catalog_entry_id"]
    saved = client.post(
        f"{_scope_path(scope)}/assets/{entry}/guide-revisions",
        json={"guide": _guide(asset, title)},
    )
    assert saved.status_code == 201, saved.text
    return client.get(f"{_scope_path(scope)}/assets/{entry}").json()


def _hashes(asset: dict[str, Any]) -> dict[str, Any]:
    return {"source_sha256": asset["source_sha256"], "guide_sha256": asset["latest_guide_sha256"]}


def _decide(
    client: TestClient, asset: dict[str, Any], decision: str = "APPROVE", **extra: Any
):
    return client.post(
        f"{BASE}/platform/assets/{asset['catalog_entry_id']}/decision",
        json={**_hashes(asset), "decision": decision, **extra},
    )


def _submit(client: TestClient, principal: dict[str, Any], asset: dict[str, Any]):
    _as(principal, AUTHOR)
    return client.post(
        f"{BASE}/organizations/{ORG_ID}/assets/{asset['catalog_entry_id']}/submissions",
        json=_hashes(asset),
    )


def _parent_ids(client: TestClient, principal: dict[str, Any]) -> list[str]:
    _as(principal, PARENT)
    response = client.get(f"{BASE}/parent/guides")
    assert response.status_code == 200, response.text
    return [item["catalog_entry_id"] for item in response.json()["items"]]


def _admin_entries(client: TestClient, principal: dict[str, Any], **params: str) -> dict[str, Any]:
    _as(principal, CONTENT_ADMIN)
    response = client.get(f"{BASE}/platform/assets", params={"limit": 100, **params})
    assert response.status_code == 200, response.text
    return {item["catalog_entry_id"]: item for item in response.json()["items"]}


def _review_rows(engine: Any, asset: dict[str, Any]) -> list[Any]:
    with Session(engine) as db:
        return list(
            db.execute(
                select(SVG_CATALOG_REVIEWS).where(
                    SVG_CATALOG_REVIEWS.c.asset_ref == asset["source_asset_ref"]
                )
            ).mappings()
        )


def test_one_approval_covers_source_and_guide_and_serves_parents(svg_review_api: Any) -> None:
    client, engine, principal = svg_review_api
    asset = _create(client, principal, "PLATFORM")
    assert asset["review_state"] == "PENDING_REVIEW"
    assert asset["source_label"] == "Sketch2Life"
    assert asset["latest_guide"]["review_state"] == "PENDING"
    assert _parent_ids(client, principal) == []

    _as(principal, CONTENT_ADMIN)
    decided = _decide(client, asset)

    assert decided.status_code == 200, decided.text
    body = decided.json()
    assert (body["review_state"], body["readiness"]) == ("APPROVED", "STROKE_READY")
    assert body["latest_guide"]["review_state"] == "APPROVED"
    rows = _review_rows(engine, asset)
    assert sorted((r["review_subject_kind"], r["review_kind"]) for r in rows) == [
        ("GUIDE", "CURATOR"),
        ("SOURCE_ASSET", "CURATOR"),
    ]
    assert {r["reviewer_ref"] for r in rows} == {CONTENT_ADMIN}
    assert {r["source_sha256"] for r in rows} == {asset["source_sha256"]}
    assert {r["guide_sha256"] for r in rows} == {None, asset["latest_guide_sha256"]}
    assert _parent_ids(client, principal) == [asset["catalog_entry_id"]]


def test_rejection_needs_a_reason_and_hides_the_drawing(svg_review_api: Any) -> None:
    client, _engine, principal = svg_review_api
    asset = _create(client, principal, "PLATFORM")
    _as(principal, CONTENT_ADMIN)
    assert _decide(client, asset).status_code == 200
    assert _decide(client, asset, "REJECT").status_code == 422
    assert _decide(client, asset, "REJECT", reason="   ").status_code == 422

    rejected = _decide(client, asset, "REJECT", reason="Net ve sai")

    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["review_state"] == "REJECTED"
    assert rejected.json()["review_reason"] == "Net ve sai"
    assert _parent_ids(client, principal) == []
    assert list(_admin_entries(client, principal, review_state="REJECTED")) == [
        asset["catalog_entry_id"]
    ]
    _as(principal, TEACHER)
    path = f"{BASE}/organizations/{ORG_ID}/assets/{asset['catalog_entry_id']}"
    assert client.get(path).status_code == 404


@pytest.mark.parametrize("subject", [VIEWER_ADMIN, TEACHER, PARENT])
def test_only_an_admin_with_content_permission_decides(
    svg_review_api: Any, subject: str
) -> None:
    client, engine, principal = svg_review_api
    asset = _create(client, principal, "PLATFORM")
    _as(principal, subject)

    single = _decide(client, asset)
    bulk = client.post(
        f"{BASE}/platform/bulk-approvals",
        json={"items": [{"catalog_entry_id": asset["catalog_entry_id"], **_hashes(asset)}]},
    )

    assert single.status_code == bulk.status_code == 403
    assert _review_rows(engine, asset) == []


def test_an_admin_without_content_permission_can_still_browse(svg_review_api: Any) -> None:
    client, _engine, principal = svg_review_api
    asset = _create(client, principal, "PLATFORM")
    _as(principal, VIEWER_ADMIN)
    assert client.get(f"{BASE}/platform/assets").status_code == 200
    assert client.get(f"{BASE}/platform/assets/{asset['catalog_entry_id']}").status_code == 200
    refused = _decide(client, asset)
    assert refused.json()["detail"]["code"] == "CONTENT_PERMISSION_REQUIRED"


def test_the_author_never_approves_their_own_drawing(svg_review_api: Any) -> None:
    client, engine, principal = svg_review_api
    asset = _create(client, principal, "PLATFORM")
    _as(principal, ADMIN)

    refused = _decide(client, asset)

    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "INDEPENDENT_REVIEW_REQUIRED"
    assert _review_rows(engine, asset) == []


def test_a_decision_is_bound_to_the_hashes_the_admin_saw(svg_review_api: Any) -> None:
    client, engine, principal = svg_review_api
    first = _create(client, principal, "PLATFORM")
    second = _add_guide(client, principal, "PLATFORM", first, "Another guide")
    _as(principal, CONTENT_ADMIN)

    stale = _decide(client, first)

    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "SVG_REVIEW_GUIDE_STALE"
    assert _review_rows(engine, second) == []
    assert _decide(client, second).status_code == 200


def test_a_new_guide_waits_while_parents_keep_the_approved_one(svg_review_api: Any) -> None:
    client, _engine, principal = svg_review_api
    asset = _create(client, principal, "PLATFORM")
    _as(principal, CONTENT_ADMIN)
    assert _decide(client, asset).status_code == 200

    changed = _add_guide(client, principal, "PLATFORM", asset, "Another guide")

    assert changed["review_state"] == "PENDING_REVIEW"
    assert _parent_ids(client, principal) == [asset["catalog_entry_id"]]


def test_bulk_approval_reports_every_item(svg_review_api: Any) -> None:
    client, _engine, principal = svg_review_api
    good = _create(client, principal, "PLATFORM")
    done = _create(client, principal, "PLATFORM")
    _as(principal, CONTENT_ADMIN)
    assert _decide(client, done).status_code == 200
    stale = {"catalog_entry_id": "platform-source-entry", "source_sha256": "c" * 64}
    missing = {"catalog_entry_id": "no-such-entry", "source_sha256": SOURCE_HASH}

    response = client.post(
        f"{BASE}/platform/bulk-approvals",
        json={
            "items": [
                {"catalog_entry_id": good["catalog_entry_id"], **_hashes(good)},
                {"catalog_entry_id": done["catalog_entry_id"], **_hashes(done)},
                stale,
                missing,
            ]
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["approved"], body["failed"]) == (1, 3)
    assert [(item["outcome"], item["code"]) for item in body["results"]] == [
        ("APPROVED", None),
        ("FAILED", "SVG_ALREADY_APPROVED"),
        ("FAILED", "SVG_REVIEW_SOURCE_STALE"),
        ("FAILED", "SVG_CATALOG_ITEM_NOT_FOUND"),
    ]


@pytest.mark.parametrize("count", [0, 26])
def test_bulk_approval_is_bounded(svg_review_api: Any, count: int) -> None:
    client, _engine, principal = svg_review_api
    _as(principal, CONTENT_ADMIN)
    items = [
        {"catalog_entry_id": f"entry-{number}", "source_sha256": SOURCE_HASH}
        for number in range(count)
    ]
    response = client.post(f"{BASE}/platform/bulk-approvals", json={"items": items})
    assert response.status_code == 422


def test_only_submitted_school_drawings_reach_the_admin_queue(svg_review_api: Any) -> None:
    client, engine, principal = svg_review_api
    asset = _create(client, principal, "ORGANIZATION")
    entry = asset["catalog_entry_id"]
    assert asset["review_state"] == "NOT_SUBMITTED"
    assert asset["source_label"] == "Review School"
    assert entry not in _admin_entries(client, principal)
    _as(principal, CONTENT_ADMIN)
    assert client.get(f"{BASE}/platform/assets/{entry}").status_code == 404
    assert _decide(client, asset).status_code == 404

    submitted = _submit(client, principal, asset)
    again = _submit(client, principal, asset)

    assert submitted.status_code == again.status_code == 200, submitted.text
    assert submitted.json()["review_state"] == "PENDING_REVIEW"
    with Session(engine) as db:
        assert len(db.execute(select(SVG_CATALOG_SUBMISSIONS)).all()) == 1
    queue = _admin_entries(client, principal, review_state="PENDING_REVIEW", source="ORGANIZATION")
    assert list(queue) == [entry]
    assert queue[entry]["source_label"] == "Review School"
    assert queue[entry]["document"] is None and queue[entry]["latest_guide"] is None
    assert entry not in _admin_entries(client, principal, source="PLATFORM")

    _as(principal, CONTENT_ADMIN)
    approved = _decide(client, asset)
    assert approved.status_code == 200, approved.text
    assert approved.json()["review_state"] == "APPROVED"
    assert approved.json()["visibility_scope"] == "ORGANIZATION"
    assert _parent_ids(client, principal) == []
    assert _submit(client, principal, asset).json()["detail"]["code"] == "SVG_ALREADY_APPROVED"

    changed = _add_guide(client, principal, "ORGANIZATION", asset, "Another guide")
    assert changed["review_state"] == "NOT_SUBMITTED"
    assert entry not in _admin_entries(client, principal)


def test_submission_stays_inside_the_teachers_organization(svg_review_api: Any) -> None:
    client, engine, principal = svg_review_api
    asset = _create(client, principal, "ORGANIZATION")
    platform = _create(client, principal, "PLATFORM")
    _as(principal, TEACHER)
    outside = client.post(
        f"{BASE}/organizations/{OTHER_ORG_ID}/assets/{asset['catalog_entry_id']}/submissions",
        json=_hashes(asset),
    )
    shared = client.post(
        f"{BASE}/organizations/{ORG_ID}/assets/{platform['catalog_entry_id']}/submissions",
        json=_hashes(platform),
    )
    _as(principal, AUTHOR)
    unassigned = client.post(
        f"{BASE}/organizations/{OTHER_ORG_ID}/assets/{asset['catalog_entry_id']}/submissions",
        json=_hashes(asset),
    )

    assert outside.status_code == 404
    assert shared.json()["detail"]["code"] == "SVG_SUBMISSION_NOT_ALLOWED"
    assert unassigned.status_code in (403, 404)
    with Session(engine) as db:
        assert db.execute(select(SVG_CATALOG_SUBMISSIONS)).all() == []


def test_teacher_list_pages_without_reading_drawings(svg_review_api: Any) -> None:
    client, _engine, principal = svg_review_api
    asset = _create(client, principal, "ORGANIZATION", guide=False)
    _as(principal, TEACHER)
    client.app.state.lesson_library_storage.objects.clear()

    page = client.get(f"{BASE}/organizations/{ORG_ID}/assets", params={"limit": 2})
    rest = client.get(f"{BASE}/organizations/{ORG_ID}/assets", params={"limit": 100, "offset": 2})

    assert page.status_code == rest.status_code == 200, page.text
    assert len(page.json()["items"]) == 2
    assert page.json()["total"] == 2 + len(rest.json()["items"])
    assert all(item["document"] is None for item in page.json()["items"])
    assert asset["catalog_entry_id"] in [
        item["catalog_entry_id"] for item in page.json()["items"] + rest.json()["items"]
    ]
    assert all(
        item["visibility_scope"] == "ORGANIZATION" for item in page.json()["items"]
    )


@pytest.mark.parametrize(
    "path",
    [
        f"organizations/{ORG_ID}/assets/org-source-entry/source-reviews",
        "platform/assets/platform-source-entry/source-reviews",
        f"organizations/{ORG_ID}/assets/org-guide-entry/guide-revisions/"
        "org-guide-revision/educator-reviews",
        "platform/assets/platform-guide-entry/guide-revisions/"
        "platform-guide-revision/educator-reviews",
        "platform/assets/curation-entry/curation",
    ],
)
def test_retired_review_routes_record_nothing(svg_review_api: Any, path: str) -> None:
    client, engine, principal = svg_review_api
    _as(principal, ADMIN)
    body: dict[str, Any] = {"source_sha256": SOURCE_HASH, "decision": "APPROVE"}
    if path.endswith("educator-reviews"):
        body["guide_sha256"] = GUIDE_HASH

    response = client.post(f"{BASE}/{path}", json=body)

    assert response.status_code == 410, response.text
    assert response.json()["detail"]["code"] == "SVG_REVIEW_FLOW_RETIRED"
    with Session(engine) as db:
        assert db.execute(select(SVG_CATALOG_REVIEWS)).all() == []


def test_earlier_two_step_approvals_still_count(svg_review_api: Any) -> None:
    client, engine, principal = svg_review_api
    asset = _create(client, principal, "PLATFORM")
    with Session(engine) as db:
        for number, (subject, kind) in enumerate(
            (("SOURCE_ASSET", "EDUCATOR"), ("SOURCE_ASSET", "CURATOR"), ("GUIDE", "EDUCATOR"))
        ):
            guide = subject == "GUIDE"
            db.execute(
                insert(SVG_CATALOG_REVIEWS).values(
                    review_id=f"legacy-{number}",
                    asset_ref=asset["source_asset_ref"],
                    asset_version=asset["source_asset_version"],
                    guide_revision_id=asset["latest_guide_revision_id"] if guide else None,
                    review_subject_kind=subject,
                    review_kind=kind,
                    source_sha256=asset["source_sha256"],
                    guide_sha256=asset["latest_guide_sha256"] if guide else None,
                    reviewer_ref="earlier-reviewer",
                    decision="APPROVE",
                    grouping_allowed=kind == "CURATOR",
                    reason=None,
                    created_at=datetime.now(UTC),
                )
            )
        db.commit()
    with Session(engine) as db:
        repository = SqlSvgCatalogRepository(db, client.app.state.lesson_library_storage)
        found = repository.get_asset_for_platform(catalog_entry_id=asset["catalog_entry_id"])
    assert (found["review_state"], found["readiness"]) == ("APPROVED", "STROKE_READY")
    assert _parent_ids(client, principal) == [asset["catalog_entry_id"]]
