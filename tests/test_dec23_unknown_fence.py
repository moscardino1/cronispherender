from datetime import timedelta
from hashlib import sha256
from datetime import datetime, timezone

import pytest

from tools import dec23_unknown_fence as fence


def test_dec23_fence_is_inactive_without_explicit_switch(monkeypatch):
    monkeypatch.delenv(fence.FLAG, raising=False)
    called = []
    assert fence.require_preflight(loader=lambda _: called.append(True)) is False
    assert called == []


def test_exact_dec23_binding_fences_all_sends_without_reconciling_or_sending():
    bundle = fence.fixture_bundle()
    assert fence.exact_binding(bundle)
    # The exact attempt is never retried; the missing last-send time also
    # prevents a distinct story from taking the shared cap/spacing slot.
    with pytest.raises(fence.FenceBlocked, match="outcome_unknown_never_retry"):
        fence.require_preflight(active=True, bundle=bundle)


def test_dec23_development_remains_duplicate_history_for_same_source_replay():
    from tools import story_claims

    old = fence.BINDING["intent"]["record"]
    prior = story_claims.development(urls=old["editorial_sources"], title=old["title"],
                                     narration="Chip stocks recovered on Wednesday after steep losses the day before")
    replay = story_claims.development(urls=[old["editorial_sources"][0]],
                                      title="Chip stocks recover after Tuesday losses",
                                      narration="Chip stocks recover after steep losses")
    unrelated = story_claims.development(urls=["https://www.example.com/new-story"],
                                         title="A different company launches a device", narration="New device launch")
    assert story_claims.same_development(prior, replay)
    assert not story_claims.same_development(prior, unrelated)


@pytest.mark.parametrize("mutate", [
    lambda bundle: bundle.pop("queue"),
    lambda bundle: bundle["intent"].update(git_blob_sha1="0" * 40),
    lambda bundle: bundle["cover"]["record"]["pending"].update(color="white"),
    lambda bundle: bundle["clock"]["record"].update(state="published"),
])
def test_partial_changed_and_concurrent_dec23_state_remains_blocked(mutate):
    bundle = fence.fixture_bundle()
    mutate(bundle)
    assert not fence.exact_binding(bundle)
    with pytest.raises(fence.FenceBlocked, match="binding_or_quiescence_unverified"):
        fence.require_preflight(active=True, bundle=bundle)


def test_active_fence_loads_state_only_when_enabled():
    bundle = fence.fixture_bundle()
    calls = []
    with pytest.raises(fence.FenceBlocked, match="outcome_unknown_never_retry"):
        fence.require_preflight(active="1", loader=lambda token: calls.append(token) or bundle, token="fixture")
    assert calls == ["fixture"]


def test_hot_context_and_live_receiver_stop_before_account_or_send(monkeypatch, tmp_path):
    from tools import one_button_hot as hot
    from tools import evening_publish
    from unittest.mock import Mock

    provider_path = Mock()
    monkeypatch.setattr(evening_publish, "publish", provider_path)
    require = fence.require_preflight
    def block(token=None):
        return require(token, active=True, bundle=fence.fixture_bundle())

    monkeypatch.setattr(fence, "require_preflight", block)
    with pytest.raises(fence.FenceBlocked, match="outcome_unknown_never_retry"):
        hot.context("fixture", datetime.now(timezone.utc))
    with pytest.raises(fence.FenceBlocked, match="outcome_unknown_never_retry"):
        hot.submit(tmp_path, {}, "fixture", "81", caller_check=lambda: None)
    provider_path.assert_not_called()


def test_exact_late_receipt_prepares_one_no_meta_merge_and_keeps_cover_binding(monkeypatch):
    caption = "[After the Close: 2026-12-23]\nChip stocks rebounded after Tuesday's steep losses.\nSource: CNBC"
    # The verified caption bytes were not provided. This unit case uses a
    # synthetic digest solely to exercise the pure merge planner.
    monkeypatch.setitem(fence.BINDING["intent"]["record"], "caption_digest",
                        sha256(caption.strip().encode()).hexdigest())
    bundle = fence.fixture_bundle()
    result = fence.prepared_receipt_merge(
        bundle, caption=caption, media_id="ig-media-fixture", permalink="https://www.instagram.com/reel/fixture/",
        published_at="2026-12-23T18:35:00-05:00", spacing=timedelta(hours=2))
    assert result == fence.prepared_receipt_merge(
        bundle, caption=caption, media_id="ig-media-fixture", permalink="https://www.instagram.com/reel/fixture/",
        published_at="2026-12-23T18:35:00-05:00", spacing=timedelta(hours=2))
    assert result["provider_write"] is False
    assert result["intent"]["state"] == result["queue"]["state"] == "published"
    assert result["cover"]["published"][0]["cover_sha256"] == bundle["cover"]["record"]["pending"]["cover_sha256"]
    assert result["clock"]["not_before"] == "2026-12-23T20:35:00-05:00"


def test_late_receipt_rejects_wrong_caption_identity_or_changed_cover_reservation():
    intent = fence.BINDING["intent"]["record"]
    assert not fence.late_receipt_matches(intent, caption="wrong caption", media_id="ig-media-fixture",
                                          permalink="https://www.instagram.com/reel/fixture/")
    bundle = fence.fixture_bundle()
    bundle["cover"]["record"]["pending"] = {"key": "another-run", "color": "white",
                                               "cover_sha256": "a" * 64}
    with pytest.raises(fence.FenceBlocked, match="binding_changed"):
        fence.prepared_receipt_merge(bundle, caption="wrong caption", media_id="x",
                                     permalink="https://www.instagram.com/reel/x/",
                                     published_at="2026-12-23T18:35:00-05:00", spacing=timedelta(hours=2))
