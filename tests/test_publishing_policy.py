"""Paused still-image publishing must stop before any provider call."""
from unittest.mock import patch
import pytest


def test_direct_carousel_publish_is_blocked_before_uploads(monkeypatch):
    from tools.instagram_graph import publish_carousel, InstagramGraphError
    monkeypatch.setattr("tools.publishing_policy.carousels_enabled", lambda: False)
    with patch("tools.instagram_graph._ensure_jpeg") as convert:
        with pytest.raises(InstagramGraphError, match="paused"):
            publish_carousel(["not-read.png"], "caption", "/tmp")
    convert.assert_not_called()
