"""Offline tests for topic tagging."""

from __future__ import annotations

import pytest

from src.scope_guard import load_scope_guard
from src.topics import UNCLASSIFIED, load_topic_tagger

TAGGER = load_topic_tagger()
GUARD = load_scope_guard("VoxaFlow", "वोक्साफ्लो")


@pytest.mark.parametrize(
    ("text", "topic"),
    [
        ("Hello", "greeting"),
        ("नमस्ते", "greeting"),
        ("We run a dental clinic and miss calls", "needs_discovery"),
        ("Tell me about the product features", "product_info"),
        ("मुझे आपके प्रोडक्ट के बारे में बताइए", "product_info"),
        ("Does it work with Google Calendar?", "integrations"),
        ("Can we have a meeting tomorrow at 4 pm?", "scheduling"),
        ("Who won the cricket match?", "off_topic"),
        ("Hmm interesting", UNCLASSIFIED),
    ],
)
def test_keyword_topics(text: str, topic: str) -> None:
    assert TAGGER.tag(text) == topic


@pytest.mark.parametrize(
    ("text", "topic"),
    [
        ("What is the price?", "pricing_request"),
        ("Is Exotel better than you?", "competitor"),
        ("Can you guarantee the go live date?", "timeline_request"),
        ("I want to talk to a real person", "escalation"),
        ("I want to buy it now", "sale_request"),
        ("When will you call me back?", "timeline_request"),  # a steer also tags itself
    ],
)
def test_scope_hits_tag_themselves(text: str, topic: str) -> None:
    assert TAGGER.tag(text, GUARD.fresh().check(text)) == topic


def test_names_cover_the_taxonomy() -> None:
    names = TAGGER.names
    for topic in ("greeting", "pricing_request", "escalation", "off_topic", UNCLASSIFIED):
        assert topic in names
