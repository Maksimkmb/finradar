from finradar.diffing import content_hash, diff_texts, normalize


def test_normalize_drops_dates_cookies_and_whitespace():
    text = "Тариф   Платинум\nОновлено 23.11.2026 о 10:15\nМи використовуємо файли cookie\n"
    assert normalize(text) == "Тариф Платинум\nОновлено о"


def test_hash_stable_across_volatile_changes():
    a = "Комісія 1%\nОновлено 01.11.2026"
    b = "Комісія 1%\nОновлено 22.11.2026"
    assert content_hash(a) == content_hash(b)


def test_hash_changes_when_price_changes():
    assert content_hash("Комісія 1%") != content_hash("Комісія 0.5%")


def test_diff_reports_added_and_removed_lines():
    old = "Premium £7.99/month\nMetal £14.99/month\nStandard free"
    new = "Premium £8.99/month\nMetal £14.99/month\nStandard free"
    d = diff_texts(old, new)
    assert d.removed == ["Premium £7.99/month"]
    assert d.added == ["Premium £8.99/month"]
    assert d.is_meaningful(min_chars=10)
    assert "+ Premium £8.99/month" in d.render()


def test_tiny_diff_is_not_meaningful():
    d = diff_texts("Привіт", "Привіт!")
    assert not d.is_meaningful()
