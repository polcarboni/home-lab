"""Same cases as the page's check (website repo: tools/translate/translate.js)."""

import pytest

from app.links import video_id_from

ID = "jNQXAC9IVRw"


@pytest.mark.parametrize(
    "text",
    [
        f"https://www.youtube.com/watch?v={ID}",
        f"https://youtube.com/watch?v={ID}&t=10s",
        f"https://m.youtube.com/watch?feature=share&v={ID}",
        f"https://youtu.be/{ID}?si=abc",
        f"youtu.be/{ID}",
        f"https://www.youtube.com/shorts/{ID}",
        f"https://music.youtube.com/watch?v={ID}",
        f"  {ID}  ",
    ],
)
def test_accepted(text):
    assert video_id_from(text) == ID


@pytest.mark.parametrize(
    "text",
    [
        "https://vimeo.com/123456789",
        "https://www.youtube.com/watch?v=short",
        f"https://evil.com/watch?v={ID}",
        f"https://youtube.com.evil.com/watch?v={ID}",
        "https://www.youtube.com/@channel",
        "not a link",
        f"javascript://youtube.com/watch?v={ID}",
        f"https://www.youtube.com/watch?v={ID}&v=dQw4w9WgXcQ",  # two ids: ambiguous
        "x" * 301,
    ],
)
def test_refused(text):
    assert video_id_from(text) is None
