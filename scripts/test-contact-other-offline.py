"""Offline regression for the native Other contact method. No endpoint is loaded."""
from html.parser import HTMLParser
from pathlib import Path
import json
import os
import shutil
import subprocess
import unittest


class ContactMarkup(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.fallback = False
        self.in_page_root = False
        self.under_page_root = False
        self.controls = []
        self.labels = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "main" and attrs.get("id") == "pageRoot":
            self.in_page_root = True
        if tag == "form" and attrs.get("action") == "api/submit.php":
            self.fallback = True
            self.under_page_root = self.in_page_root
        if not self.fallback:
            return
        if tag == "input" and attrs.get("name") == "contactMethodOther":
            self.controls.append(attrs)
        if tag == "label":
            self.labels.append(attrs.get("for"))

    def handle_endtag(self, tag):
        if tag == "form":
            self.fallback = False
        if tag == "main":
            self.in_page_root = False


class NativeOther(unittest.TestCase):
    def test_native_other_and_state_preservation(self):
        root = Path(os.environ.get("SITE_FIXTURE_ROOT", Path(__file__).resolve().parents[1]))
        page = ContactMarkup((root / "public/contact.html").read_text(encoding="utf-8"))
        self.assertTrue(page.under_page_root)
        self.assertEqual(len(page.controls), 1)
        field = page.controls[0]
        self.assertEqual((field.get("id"), field.get("type"), field.get("maxlength")),
                         ("fallbackMethodOther", "text", "80"))
        self.assertIn(field["id"], page.labels)
        self.assertFalse({"required", "disabled", "hidden"} & field.keys())

        js = (root / "public/app.js").read_text(encoding="utf-8")
        self.assertIn('pageRoot.innerHTML = renderer(currentContent);', js)
        self.assertIn('id="contactMethodOther"', js)
        self.assertNotIn('id="fallbackMethodOther"', js)

        php = shutil.which("php")
        self.assertIsNotNone(php)
        source = (root / "public/api/submit.php").read_text(encoding="utf-8")
        start = source.index("$isOtherMethod = in_array(")
        stop = source.index("if ($contactValue === '' && $contact === '')", start)
        # Run only the exact pure selection/validation fragment. Never include
        # submit.php, load its environment, or reach any delivery branch.
        fragment = source[start:stop]
        expect = """$isOtherMethod = in_array(mb_strtolower($contactMethod), ['other', 'другое'], true);
$resolvedMethod = $isOtherMethod && $contactMethodOther !== '' ? $contactMethodOther : $contactMethod;

if ($contact === '' && $resolvedMethod !== '' && $contactValue !== '') {
    $contact = $resolvedMethod . ': ' . $contactValue;
}

$validationErrors = [];

if ($name === '') {
    $validationErrors['name'] = 'Пожалуйста, введите имя.';
}
if ($resolvedMethod === '') {
    $validationErrors['contactMethod'] = 'Пожалуйста, выберите способ связи.';
}
if ($isOtherMethod && $contactMethodOther === '') {
    $validationErrors['contactMethodOther'] = 'Пожалуйста, уточните способ связи.';
}
"""
        self.assertEqual(fragment, expect)
        prefix = """[$contactMethod, $contactMethodOther, $contact] =
    json_decode(stream_get_contents(STDIN), true, 8, JSON_THROW_ON_ERROR);
$name = 'QA fixture';
$contactValue = 'fixture-contact';
"""
        suffix = "echo json_encode([$resolvedMethod, $contact, array_keys($validationErrors)], JSON_THROW_ON_ERROR);"
        cases = [
            ("native other", ["Другое", "Matrix", ""], ["Matrix", "Matrix: fixture-contact", []]),
            ("native other missing", ["Другое", "", ""], ["Другое", "Другое: fixture-contact", ["contactMethodOther"]]),
            ("ordinary with stale text", ["Почта", "Matrix", ""], ["Почта", "Почта: fixture-contact", []]),
            ("enhanced form already normalized", ["Matrix", "Matrix", "Matrix: fixture-contact"],
             ["Matrix", "Matrix: fixture-contact", []]),
        ]
        for label, selection, expected in cases:
            with self.subTest(label=label):
                run = subprocess.run(
                    [php, "-d", "auto_prepend_file=none", "-d", "auto_append_file=none", "-r", prefix + fragment + suffix],
                    input=json.dumps(selection), capture_output=True, check=True, timeout=8, text=True,
                )
                self.assertEqual(json.loads(run.stdout), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
