import pytest

from m365_mailer.template import EmailTemplate, TemplateError, parse_front_matter


def test_front_matter_and_render(tmp_path, ada):
    p = tmp_path / "t.html"
    p.write_text(
        "---\nsubject: Hi {{ first_name }}\n---\n<p>Welcome {{ full_name }} to {{ program }}</p>\n"
    )
    t = EmailTemplate.from_file(p)
    out = t.render(ada.context())
    assert out.subject == "Hi Ada"
    assert out.body.strip() == "<p>Welcome Ada Lovelace to Data Foundations</p>"
    assert out.content_type == "HTML"
    assert t.placeholders() == {"first_name", "full_name", "program"}


def test_html_values_are_escaped(ada):
    ada.first_name = "<script>x</script>"
    t = EmailTemplate("Hi {{ first_name }}", "<p>{{ first_name }}</p>", is_html=True)
    assert "&lt;script&gt;" in t.render(ada.context()).body


def test_plain_text_not_escaped(ada):
    ada.last_name = "O'Brien & Sons"
    t = EmailTemplate("s", "{{ last_name }}", is_html=False)
    out = t.render(ada.context())
    assert out.body == "O'Brien & Sons"
    assert out.content_type == "Text"


def test_unknown_placeholder_fails(ada):
    t = EmailTemplate("s", "Hello {{ frist_name }}", is_html=False)
    with pytest.raises(TemplateError, match="frist_name"):
        t.render(ada.context())


def test_subject_is_single_line(ada):
    ada.first_name = "Ada\r\nBcc: someone@evil.test"
    out = EmailTemplate("Hi {{ first_name }}", "b", is_html=False).render(ada.context())
    assert "\n" not in out.subject and "\r" not in out.subject


def test_subject_override_and_missing_subject(tmp_path):
    p = tmp_path / "t.txt"
    p.write_text("no header here")
    with pytest.raises(TemplateError, match="no subject"):
        EmailTemplate.from_file(p)
    assert EmailTemplate.from_file(p, subject="Given").subject == "Given"


def test_unclosed_front_matter():
    with pytest.raises(TemplateError, match="never closed"):
        parse_front_matter("---\nsubject: x\n")
