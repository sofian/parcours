from parcours.core.punctuation import collapse_doubled_periods


def test_drops_a_period_right_after_a_title_that_ends_with_one():
    assert collapse_doubled_periods("Glass Choir.. Installation.") == "Glass Choir. Installation."


def test_looks_through_bold_italic_and_closing_quotes():
    assert collapse_doubled_periods("**Glass Choir.**. Next") == "**Glass Choir.** Next"
    assert collapse_doubled_periods("*Why?!*.") == "*Why?!*"
    assert collapse_doubled_periods("“Why?”.") == "“Why?”"


def test_leaves_ellipses_and_single_periods_alone():
    assert collapse_doubled_periods("Wait... then.") == "Wait... then."
    assert collapse_doubled_periods("**Wait...**.") == "**Wait...**"
    assert collapse_doubled_periods("A. B. C.") == "A. B. C."
