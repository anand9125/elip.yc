from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.companies.models import Organization
from app.contracts import (
    PreferenceData,
    ProfileData,
    ProfileSearchFilters,
    ProfileVisibility,
    Seniority,
)
from app.core.auth_models import User
from app.core.errors import ConflictError, NotFoundError
from app.people import privacy, profiles, service
from app.people.models import Preference, Profile
from tests.people.helpers import SLUGS, expected

CONTACT_FIELDS = {"contact", "full_name", "email", "contact_email", "phone", "links"}


async def make_profile(
    session: AsyncSession, slug: str = "asha-rao", *, embed: bool = True
) -> Profile:
    user = User(email=f"{slug}-{uuid.uuid4().hex[:6]}@example.com", role="candidate")
    session.add(user)
    await session.flush()
    row = await profiles.get_or_create_for_user(session, user.id)
    await profiles.write_data(session, row, expected(slug))
    if embed:
        await profiles.embed_profile(session, row)
    await session.commit()
    return row


async def make_org(session: AsyncSession, domain: str | None = "acme.com") -> uuid.UUID:
    org = Organization(name="Acme", domain=domain)
    session.add(org)
    await session.commit()
    return org.id


# --- profiles --------------------------------------------------------------------


async def test_profile_round_trips_and_belongs_to_its_user(db: AsyncSession) -> None:
    row = await make_profile(db)
    record = await service.get_profile(db, row.id)
    assert ProfileData.model_validate(record.model_dump(include=set(ProfileData.model_fields))) == (
        expected("asha-rao")
    )
    assert (await service.get_profile_for_user(db, row.user_id)) == record
    assert await service.get_profile_for_user(db, uuid.uuid4()) is None
    with pytest.raises(NotFoundError):
        await service.get_profile(db, uuid.uuid4())


async def test_content_hash_moves_with_matching_fields_not_contact(db: AsyncSession) -> None:
    row = await make_profile(db)
    first = row.content_hash
    data = expected("asha-rao")

    contact_only = data.model_copy(
        update={"contact": data.contact.model_copy(update={"phone": "1"})}
    )
    assert await profiles.write_data(db, row, contact_only) is False
    assert row.content_hash == first

    for change in (
        {"headline": "Different"},
        {"skills": data.skills[:-1]},
        {"experiences": data.experiences[:1]},
        {"seniority": Seniority.STAFF},
        {"location": "Pune, India"},
    ):
        assert await profiles.write_data(db, row, data.model_copy(update=change)) is True
        assert row.content_hash != first
        assert await profiles.write_data(db, row, data) is True
        assert row.content_hash == first


async def test_embedding_is_made_only_when_the_text_changes(db: AsyncSession) -> None:
    row = await make_profile(db, embed=False)
    assert await profiles.embed_profile(db, row) is True
    assert row.embedding_model == llm.embedding_spec().model
    assert row.embedding_dim == 768
    assert await profiles.embed_profile(db, row) is False  # nothing changed
    data = expected("asha-rao")
    await profiles.write_data(db, row, data.model_copy(update={"headline": "Go engineer"}))
    assert await profiles.embed_profile(db, row) is True
    # A changed contact detail is not in the embedded text.
    await profiles.write_data(
        db,
        row,
        data.model_copy(
            update={
                "headline": "Go engineer",
                "contact": data.contact.model_copy(update={"phone": "2"}),
            }
        ),
    )
    assert await profiles.embed_profile(db, row) is False


async def test_empty_profile_is_not_embedded(db: AsyncSession) -> None:
    user = User(email="empty@example.com", role="candidate")
    db.add(user)
    await db.flush()
    row = await profiles.get_or_create_for_user(db, user.id)
    assert await profiles.embed_profile(db, row) is False
    assert row.embedding is None


# --- preferences -----------------------------------------------------------------

REMOTE = PreferenceData(
    kind="preference",
    dimension="work_mode",
    operator="in",
    value=["remote"],
    weight=0.6,
    statement="Remote, ideally.",
)
NO_CRYPTO = PreferenceData(
    kind="dealbreaker",
    dimension="industry",
    operator="not_in",
    value=["crypto"],
    weight=0.3,
    statement="Never crypto.",
)


async def test_changing_a_preference_closes_and_links_the_old_row(db: AsyncSession) -> None:
    row = await make_profile(db)
    old = await service.create_preference(db, row.id, REMOTE)
    new_data = REMOTE.model_copy(
        update={"value": ["remote", "hybrid"], "statement": "Hybrid is ok"}
    )
    new = await service.replace_preference(db, row.id, old.id, new_data)
    await db.commit()

    stored_old = await db.get(Preference, old.id)
    assert stored_old is not None
    await db.refresh(stored_old)
    assert stored_old.active is False
    assert stored_old.closed_at is not None
    assert stored_old.superseded_by == new.id
    assert stored_old.value == ["remote"]  # not overwritten
    assert stored_old.statement == "Remote, ideally."
    assert new.active and new.value == ["remote", "hybrid"]
    assert [p.id for p in await service.list_active_preferences(db, row.id)] == [new.id]

    with pytest.raises(ConflictError):
        await service.replace_preference(db, row.id, old.id, REMOTE)
    with pytest.raises(ConflictError):
        await service.close_preference(db, row.id, old.id)


async def test_close_list_order_and_dealbreaker_weight(db: AsyncSession) -> None:
    row = await make_profile(db)
    pref = await service.create_preference(db, row.id, REMOTE)
    deal = await service.create_preference(db, row.id, NO_CRYPTO)
    assert deal.weight == 1.0  # a dealbreaker is a hard rule
    assert [p.id for p in await service.list_active_preferences(db, row.id)] == [deal.id, pref.id]
    closed = await service.close_preference(db, row.id, pref.id)
    assert closed.active is False and closed.superseded_by is None
    assert [p.id for p in await service.list_active_preferences(db, row.id)] == [deal.id]


async def test_another_profiles_preference_is_not_found(db: AsyncSession) -> None:
    mine = await make_profile(db, "asha-rao")
    theirs = await make_profile(db, "wei-tan")
    pref = await service.create_preference(db, theirs.id, REMOTE)
    with pytest.raises(NotFoundError):
        await service.close_preference(db, mine.id, pref.id)
    with pytest.raises(NotFoundError):
        await service.replace_preference(db, mine.id, pref.id, REMOTE)


@pytest.mark.parametrize("slug", SLUGS)
async def test_every_fixture_preference_set_is_stored(db: AsyncSession, slug: str) -> None:
    import json

    from tests.people.helpers import FIXTURES, entry

    row = await make_profile(db, slug, embed=False)
    prefs = json.loads((FIXTURES / entry(slug)["preferences_file"]).read_text())
    for raw in prefs:
        await service.create_preference(db, row.id, PreferenceData.model_validate(raw))
    stored = await service.list_active_preferences(db, row.id)
    assert len(stored) == len(prefs)


# --- privacy ---------------------------------------------------------------------


async def test_company_view_has_no_contact_details(db: AsyncSession) -> None:
    row = await make_profile(db)
    org = await make_org(db)
    view = await service.get_profile_for_company(db, row.id, org)
    assert view is not None
    dumped = view.model_dump()
    assert not CONTACT_FIELDS & set(dumped)
    text = view.model_dump_json()
    data = expected("asha-rao")
    for secret in (data.contact.email, data.contact.phone, *data.contact.links):
        assert secret and secret not in text


async def test_hidden_profile_is_refused_and_not_searched(db: AsyncSession) -> None:
    row = await make_profile(db)
    other = await make_profile(db, "wei-tan")
    org = await make_org(db)
    await privacy.set_visibility(db, row.id, ProfileVisibility.HIDDEN)
    await db.commit()
    assert await service.get_profile_for_company(db, row.id, org) is None
    ids = {h.profile.id for h in await service.search_profiles(db, organization_id=org)}
    assert ids == {other.id}
    ids = {
        h.profile.id
        for h in await service.search_profiles(db, organization_id=org, query="backend engineer")
    }
    assert row.id not in ids and other.id in ids


@pytest.mark.parametrize("org_domain", ["acme.com", "eu.acme.com", "ACME.com"])
async def test_blocked_employer_is_refused_and_not_searched(
    db: AsyncSession, org_domain: str
) -> None:
    row = await make_profile(db)
    org = await make_org(db, org_domain)
    other_org = await make_org(db, "globex.com")
    await privacy.add_block(db, row.id, "https://www.Acme.com/careers")
    await db.commit()
    assert await service.list_blocked_domains(db, row.id) == ["acme.com"]

    assert await service.get_profile_for_company(db, row.id, org) is None
    assert await service.search_profiles(db, organization_id=org) == []
    assert await service.search_profiles(db, organization_id=org, query="payments") == []
    vector = llm.fake_embedding("payments backend")
    assert await service.search_profiles(db, organization_id=org, embedding=vector) == []

    # Another company still sees the profile.
    assert await service.get_profile_for_company(db, row.id, other_org) is not None
    assert len(await service.search_profiles(db, organization_id=other_org)) == 1


async def test_block_does_not_leak_to_lookalike_domains(db: AsyncSession) -> None:
    row = await make_profile(db)
    lookalike = await make_org(db, "notacme.com")
    await privacy.add_block(db, row.id, "acme.com")
    await db.commit()
    assert await service.get_profile_for_company(db, row.id, lookalike) is not None


async def test_unknown_org_or_profile_sees_nothing(db: AsyncSession) -> None:
    row = await make_profile(db)
    assert await service.get_profile_for_company(db, row.id, uuid.uuid4()) is None
    assert await service.search_profiles(db, organization_id=uuid.uuid4()) == []
    org = await make_org(db)
    assert await service.get_profile_for_company(db, uuid.uuid4(), org) is None


async def test_search_filters_and_vector_model_filter(db: AsyncSession) -> None:
    asha = await make_profile(db, "asha-rao")
    wei = await make_profile(db, "wei-tan")
    org = await make_org(db)
    want = expected("wei-tan")

    hits = await service.search_profiles(
        db, organization_id=org, filters=ProfileSearchFilters(countries=[want.country])
    )
    assert {h.profile.id for h in hits} == {wei.id}
    hits = await service.search_profiles(
        db,
        organization_id=org,
        filters=ProfileSearchFilters(min_years_experience=100),
    )
    assert hits == []
    hits = await service.search_profiles(
        db, organization_id=org, filters=ProfileSearchFilters(exclude_profile_ids=[asha.id])
    )
    assert {h.profile.id for h in hits} == {wei.id}

    # A vector from another model is never compared (B12).
    stored = await db.scalar(select(Profile).where(Profile.id == asha.id))
    assert stored is not None
    stored.embedding_model = "some/other-model"
    await db.commit()
    hits = await service.search_profiles(db, organization_id=org, query="engineer")
    assert asha.id not in {h.profile.id for h in hits}
    assert all(h.vector_score is not None for h in hits)


async def test_search_ranks_by_similarity(db: AsyncSession) -> None:
    asha = await make_profile(db, "asha-rao")
    await make_profile(db, "chidi-okafor")
    org = await make_org(db)
    hits = await service.search_profiles(
        db, organization_id=org, query="Go PostgreSQL payment ledger backend engineer"
    )
    assert hits[0].profile.id == asha.id
    assert hits[0].score >= hits[-1].score


async def test_bad_domains_are_refused(db: AsyncSession) -> None:
    row = await make_profile(db, embed=False)
    from app.core.errors import BadRequestError

    for bad in ("", "acme", "not a domain", "http://"):
        with pytest.raises(BadRequestError):
            await privacy.add_block(db, row.id, bad)
