import json
import os

from agent.nodes.generate_images import _source_label_from_env


def test_source_label_uses_publisher_suffix_from_title() -> None:
    previous = os.environ.get("CRONISPHERE_SOURCE_ARTICLES_JSON")
    os.environ["CRONISPHERE_SOURCE_ARTICLES_JSON"] = json.dumps(
        [
            {
                "title": "Chip Makers Are Profiting Off AI at the Expense of Everyone Else - WSJ",
                "source": "Google News US AI",
            }
        ]
    )
    try:
        label = _source_label_from_env()
    finally:
        if previous is None:
            os.environ.pop("CRONISPHERE_SOURCE_ARTICLES_JSON", None)
        else:
            os.environ["CRONISPHERE_SOURCE_ARTICLES_JSON"] = previous

    assert label == 'Source: WSJ - "Chip Makers Are Profiting Off AI at the Expense of Everyone Else"'


if __name__ == "__main__":
    test_source_label_uses_publisher_suffix_from_title()
    print("source label tests passed")
