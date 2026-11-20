import pytest

from grammerli.edits import Edit, apply_edits, extract_edits, tokenize

CASES = [
    ("She go to school.", "She goes to school."),                    # replacement
    ("I am going store.", "I am going to the store."),                # insertion
    ("This is is a test.", "This is a test."),                        # deletion
    ("Hello world", "Hello, world!"),                                 # punctuation
    ("buyed a apple", "bought an apple"),                             # multiple edits
    ("Line one.\n\n  Line  two .", "Line one.\n\n  Line two."),       # whitespace
    ("", "Something."),
    ("Something.", ""),
]


@pytest.mark.parametrize("original,corrected", CASES)
def test_round_trip(original, corrected):
    edits = extract_edits(original, corrected)
    assert apply_edits(original, edits) == corrected
    for e in edits:
        assert original[e.start : e.end] == e.original


def test_no_change():
    assert extract_edits("All good here.", "All good here.") == []


def test_tokenize_is_lossless():
    s = "Dr. Smith's e-mail: a@b.co —  ok?\n\tdone"
    assert "".join(tokenize(s)) == s


def test_single_replacement_offsets():
    assert extract_edits("She go to school.", "She goes to school.") == [Edit(4, 6, "go", "goes")]


def test_partial_accept():
    original = "buyed a apple"
    edits = extract_edits(original, "bought an apple")
    assert [e.original for e in edits] == ["buyed", "a"]
    assert apply_edits(original, edits[1:]) == "buyed an apple"
    assert apply_edits(original, edits[:1]) == "bought a apple"
    assert apply_edits(original, []) == original
