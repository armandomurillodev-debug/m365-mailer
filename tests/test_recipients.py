import pytest

from m365_mailer.recipients import load_recipients


def write(tmp_path, text, name="r.csv", encoding="utf-8"):
    p = tmp_path / name
    p.write_text(text, encoding=encoding)
    return p


def test_reads_flexible_headers_and_extra_columns(tmp_path):
    p = write(
        tmp_path,
        "First Name,Last Name,E-mail,Company Name\n"
        "Ada,Lovelace,ada@example.com,Analytical Engines\n",
    )
    result = load_recipients(p)
    [r] = result.recipients
    assert (r.first_name, r.last_name, r.email) == ("Ada", "Lovelace", "ada@example.com")
    assert r.context()["company_name"] == "Analytical Engines"
    assert r.context()["full_name"] == "Ada Lovelace"
    assert r.row == 2


def test_handles_excel_bom(tmp_path):
    p = write(tmp_path, "email,first_name,last_name\nada@example.com,Ada,L\n", encoding="utf-8-sig")
    assert load_recipients(p).recipients[0].email == "ada@example.com"


def test_skips_invalid_duplicate_and_blank_rows(tmp_path):
    p = write(
        tmp_path,
        "email,first_name,last_name\n"
        "ada@example.com,Ada,Lovelace\n"
        "\n"
        "not-an-email,Bob,B\n"
        "ADA@example.com,Ada,Again\n"
        ",Nobody,N\n"
        "grace@example.com,,Hopper\n",
    )
    result = load_recipients(p)
    assert [r.email for r in result.recipients] == ["ada@example.com"]
    reasons = [p.reason for p in result.problems]
    assert any("invalid email" in r for r in reasons)
    assert any("duplicate" in r for r in reasons)
    assert any("missing email" in r for r in reasons)
    assert any("missing first name" in r for r in reasons)


def test_missing_required_column(tmp_path):
    p = write(tmp_path, "email,name\nada@example.com,Ada\n")
    with pytest.raises(ValueError, match="first_name"):
        load_recipients(p)
