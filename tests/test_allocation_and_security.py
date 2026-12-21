import io

import pytest
from werkzeug.datastructures import FileStorage

from allocation import calculate_eligible_bags, get_total_eligible
from security import RateLimiter, UploadError, clean_text, escape_like, parse_float, save_image_upload


def test_rounding_is_half_up_not_bankers():
    # Python's round(2.5) == 2; farmers must get 3.
    assert calculate_eligible_bags(0.5, "Cotton", "DAP") == 1  # 0.5 -> 1 (also the minimum)
    assert calculate_eligible_bags(2.5, "Rice", "DAP") == 3
    assert get_total_eligible(0.5, "Rice") == 3  # 2.5 -> 3


def test_decimal_arithmetic_has_no_float_drift():
    assert calculate_eligible_bags(1.1, "Rice", "Urea") == 3  # 3.3 -> 3
    assert get_total_eligible(1.1, "Rice") == 6  # 5.5 -> 6


def test_minimum_one_bag_and_unknown_crop_uses_other():
    assert calculate_eligible_bags(0.1, "Rice", "MOP") == 1
    assert get_total_eligible(2, "Dragonfruit") == get_total_eligible(2, "Other")


def test_unknown_fertilizer_is_rejected_not_guessed():
    with pytest.raises(ValueError):
        calculate_eligible_bags(2, "Rice", "Mystery")


@pytest.mark.parametrize("bad", ["nan", "inf", "-1", "abc", "5000", "", None])
def test_parse_float_rejects_bad_input(bad):
    with pytest.raises(ValueError):
        parse_float(bad, 0.1, 1000)


def test_parse_float_accepts_valid():
    assert parse_float(" 2.5 ", 0.1, 1000) == 2.5


def test_clean_text_strips_control_characters_and_caps_length():
    assert clean_text("  Ab\x00c\n d  ", 100) == "Abc d"
    assert len(clean_text("x" * 500, 50)) == 50


def test_escape_like_neutralises_wildcards():
    assert escape_like("50%_x") == "50\\%\\_x"


def test_rate_limiter_blocks_after_limit_and_clears():
    rl = RateLimiter()
    assert all(rl.allow("k", 3, 60) for _ in range(3))
    assert not rl.allow("k", 3, 60)
    rl.clear("k")
    assert rl.allow("k", 3, 60)


def _upload(name, data):
    return FileStorage(stream=io.BytesIO(data), filename=name)


def test_upload_accepts_real_png_and_randomises_name(tmp_path):
    name = save_image_upload(_upload("../../evil.png", b"\x89PNG\r\n\x1a\n" + b"0" * 10), str(tmp_path), "9000000001")
    assert name.startswith("9000000001_") and name.endswith(".png") and "/" not in name and ".." not in name
    assert (tmp_path / name).exists()


@pytest.mark.parametrize("filename,data", [
    ("shell.php", b"<?php system($_GET[0]); ?>"),
    ("fake.png", b"<html>not a png</html>"),
    ("noext", b"\x89PNG\r\n\x1a\n"),
    ("a.b/../../x.png/../y", b"\x89PNG\r\n\x1a\n"),
    ("fake.webp", b"RIFF1234AVI "),
])
def test_upload_rejects_non_images_and_odd_names(tmp_path, filename, data):
    with pytest.raises(UploadError):
        save_image_upload(_upload(filename, data), str(tmp_path), "x")
    assert list(tmp_path.iterdir()) == []
