from tools.instagram_tags import select_hashtags, prepare_instagram_caption


def test_no_padding_or_duplicate_brand():
    assert select_hashtags(["#OpenAI", "#openai", "#cronisphere"] * 10) == ["#OpenAI", "#Cronisphere"]


def test_five_tag_cap_and_no_promotional_tags():
    assert select_hashtags(["#viral", "#like4like", "#OpenAI", "#AI", "#Compute", "#Chips", "#More"]) == ["#OpenAI", "#AI", "#Compute", "#Chips", "#Cronisphere"]


def test_no_tags_is_not_padded_with_repetition():
    assert select_hashtags([]) == ["#Cronisphere"]


def test_existing_caption_is_filtered_at_publish_boundary():
    text = "Compute costs are rising. Which constraint matters more?"
    result = prepare_instagram_caption(text + "\n\n#OpenAI #openai #viral #AI #Chips #Compute #Extra #Cronisphere")
    assert result == text + "\n\n#OpenAI #AI #Chips #Compute #Cronisphere"
    assert prepare_instagram_caption(result) == result


def test_ordinary_text_and_csharp_are_preserved():
    text = "C# tooling costs $100.\nSource: https://example.com/report#section"
    assert prepare_instagram_caption(text) == text
