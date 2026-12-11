"""Los PDFs se generan en directorios temporales: ni carpetas reales ni red."""

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pypdf import PdfReader, PdfWriter

import pdf_toolkit as tk


def make_pdf(path, widths, password=None, title=None):
    """Crea un PDF cuyas páginas se distinguen por su ancho."""
    writer = PdfWriter()
    for width in widths:
        writer.add_blank_page(width=width, height=500)
    if title:
        writer.add_metadata({"/Title": title})
    if password is not None:
        writer.encrypt(password, algorithm="RC4-128")
    with open(str(path), "wb") as stream:
        writer.write(stream)
    return path


def widths_of(path):
    return [int(page.mediabox.width) for page in PdfReader(str(path)).pages]


def run_cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = tk.main([str(arg) for arg in args])
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(tk.PASSWORD_ENV, None)


class ParsePagesTests(unittest.TestCase):
    def test_valid_specs(self):
        cases = {
            "2": [1],
            "1-3,5": [0, 1, 2, 4],
            "4-": [3, 4],
            "-2": [0, 1],
            "3-1": [2, 1, 0],
            " 1 , 1 ": [0, 0],
        }
        for spec, expected in cases.items():
            with self.subTest(spec=spec):
                self.assertEqual(tk.parse_pages(spec, 5), expected)

    def test_invalid_specs(self):
        for spec in ("", "-", "0", "6", "2-9", "7-", "a", "1,,2", "1-2-3"):
            with self.subTest(spec=spec), self.assertRaises(tk.ToolkitError):
                tk.parse_pages(spec, 5)


class InputSpecTests(TempDirTestCase):
    def test_windows_drive_is_not_a_page_range(self):
        self.assertEqual(tk.split_input_spec("X:/docs/a.pdf"), (Path("X:/docs/a.pdf"), None))
        self.assertEqual(tk.split_input_spec("X:/docs/a.pdf:1-2"), (Path("X:/docs/a.pdf"), "1-2"))

    def test_natural_order(self):
        names = [Path(name) for name in ("cap10.pdf", "Cap2.pdf", "1.pdf", "anexo.pdf")]
        ordered = [path.name for path in sorted(names, key=tk.natural_key)]
        self.assertEqual(ordered, ["1.pdf", "anexo.pdf", "Cap2.pdf", "cap10.pdf"])


class MergeTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.a = make_pdf(self.dir / "a.pdf", [101, 102, 103])
        self.b = make_pdf(self.dir / "b.pdf", [201, 202])
        self.out = self.dir / "new" / "out.pdf"

    def test_merges_in_given_order_with_bookmarks(self):
        self.assertEqual(tk.merge_pdfs([str(self.b), str(self.a)], self.out), (2, 5))
        self.assertEqual(widths_of(self.out), [201, 202, 101, 102, 103])
        reader = PdfReader(str(self.out))
        marks = [(item.title, reader.get_destination_page_number(item)) for item in reader.outline]
        self.assertEqual(marks, [("b", 0), ("a", 2)])

    def test_page_selection_keeps_order_and_repeats(self):
        tk.merge_pdfs([f"{self.a}:3,1,1", f"{self.b}:2"], self.out)
        self.assertEqual(widths_of(self.out), [103, 101, 101, 202])

    def test_same_file_twice(self):
        tk.merge_pdfs([f"{self.a}:1", str(self.b), f"{self.a}:2-"], self.out)
        self.assertEqual(widths_of(self.out), [101, 201, 202, 102, 103])

    def test_no_bookmarks(self):
        tk.merge_pdfs([str(self.a), str(self.b)], self.out, bookmarks=False)
        self.assertEqual(PdfReader(str(self.out)).outline, [])

    def test_folder_ignores_previous_result(self):
        (self.dir / "notas.txt").write_text("x", encoding="utf-8")
        out = self.dir / "all.pdf"
        for _ in range(2):
            tk.merge_pdfs([str(self.dir)], out, overwrite=True)
            self.assertEqual(widths_of(out), [101, 102, 103, 201, 202])

    def test_rejects_bad_requests(self):
        empty = self.dir / "empty"
        empty.mkdir()
        for specs in (
            [str(self.a)],
            [str(self.a), str(self.dir / "missing.pdf")],
            [str(self.a), f"{self.b}:9"],
            [str(self.a), str(empty)],
            [str(self.a), f"{self.dir}:1"],
        ):
            with self.subTest(specs=specs), self.assertRaises(tk.ToolkitError):
                tk.merge_pdfs(specs, self.out)
        self.assertFalse(self.out.exists())

    def test_never_overwrites_a_source(self):
        before = self.a.read_bytes()
        with self.assertRaises(tk.ToolkitError):
            tk.merge_pdfs([str(self.a), str(self.b)], self.a, overwrite=True)
        self.assertEqual(self.a.read_bytes(), before)


class SplitTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.src = make_pdf(self.dir / "doc.pdf", [101, 102, 103, 104, 105])

    def test_one_file_per_page_by_default(self):
        created = tk.split_pdf(self.src)
        self.assertEqual(created[0][0], self.dir / "doc_split" / "doc_p001.pdf")
        self.assertEqual([widths_of(path) for path, _ in created], [[101], [102], [103], [104], [105]])

    def test_every(self):
        created = tk.split_pdf(self.src, self.dir / "out", every=2)
        self.assertEqual(
            {path.name: widths_of(path) for path, _ in created},
            {
                "doc_p001-002.pdf": [101, 102],
                "doc_p003-004.pdf": [103, 104],
                "doc_p005.pdf": [105],
            },
        )

    def test_ranges(self):
        created = tk.split_pdf(self.src, self.dir / "out", ranges=["1-2,5", "4-"])
        self.assertEqual(
            {path.name: widths_of(path) for path, _ in created},
            {"doc_part01.pdf": [101, 102, 105], "doc_part02.pdf": [104, 105]},
        )

    def test_writes_nothing_if_one_target_exists(self):
        out = self.dir / "out"
        out.mkdir()
        (out / "doc_p003.pdf").write_bytes(b"keep")
        with self.assertRaises(tk.ToolkitError):
            tk.split_pdf(self.src, out)
        self.assertEqual([path.name for path in out.iterdir()], ["doc_p003.pdf"])
        self.assertEqual((out / "doc_p003.pdf").read_bytes(), b"keep")


class RotateTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.src = make_pdf(self.dir / "doc.pdf", [101, 102, 103], title="Demo")
        self.out = self.dir / "out.pdf"

    def rotations(self):
        return [page.rotation % 360 for page in PdfReader(str(self.out)).pages]

    def test_all_pages_and_metadata(self):
        before = self.src.read_bytes()
        self.assertEqual(tk.rotate_pdf(self.src, self.out, -90), 3)
        self.assertEqual(self.rotations(), [270, 270, 270])
        self.assertEqual(PdfReader(str(self.out)).metadata.title, "Demo")
        self.assertEqual(self.src.read_bytes(), before)

    def test_selected_pages_only_once(self):
        self.assertEqual(tk.rotate_pdf(self.src, self.out, 90, pages="2,2-3"), 2)
        self.assertEqual(self.rotations(), [0, 90, 90])

    def test_rotation_accumulates(self):
        tk.rotate_pdf(self.src, self.dir / "once.pdf", 270)
        tk.rotate_pdf(self.dir / "once.pdf", self.out, 180)
        self.assertEqual(self.rotations(), [90, 90, 90])

    def test_failed_write_leaves_no_files(self):
        with mock.patch.object(tk.PdfWriter, "write", side_effect=OSError("disco lleno")):
            with self.assertRaises(OSError):
                tk.rotate_pdf(self.src, self.out, 90)
        self.assertEqual([path.name for path in self.dir.iterdir()], ["doc.pdf"])


class EncryptedTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.src = make_pdf(self.dir / "locked.pdf", [101, 102], password="demo")
        self.out = self.dir / "out.pdf"

    def test_needs_the_right_password(self):
        for value in (None, "otra"):
            with self.subTest(value=value), self.assertRaises(tk.ToolkitError):
                tk.rotate_pdf(self.src, self.out, 90, password=value)
        self.assertFalse(self.out.exists())

    def test_all_commands_produce_an_unprotected_copy(self):
        plain = make_pdf(self.dir / "plain.pdf", [300])
        tk.rotate_pdf(self.src, self.out, 90, password="demo")
        merged = self.dir / "merged.pdf"
        tk.merge_pdfs([str(self.src), str(plain)], merged, password="demo")
        parts = tk.split_pdf(self.src, self.dir / "parts", password="demo")
        for path in (self.out, merged, parts[0][0]):
            with self.subTest(path=path.name):
                self.assertFalse(PdfReader(str(path)).is_encrypted)
                self.assertEqual(widths_of(path)[0], 101)

    def test_password_from_environment(self):
        os.environ[tk.PASSWORD_ENV] = "demo"
        code, out, _ = run_cli("info", self.src)
        self.assertEqual(code, 0)
        self.assertRegex(out, r"Protegido:\s+sí")


class CliTests(TempDirTestCase):
    def test_end_to_end(self):
        a = make_pdf(self.dir / "a.pdf", [101, 102])
        b = make_pdf(self.dir / "b.pdf", [201])
        out = self.dir / "out.pdf"
        self.assertEqual(run_cli("merge", f"{a}:2", b, "-o", out)[0], 0)
        self.assertEqual(widths_of(out), [102, 201])
        self.assertEqual(run_cli("merge", a, b, "-o", out)[0], 1)
        self.assertEqual(run_cli("merge", a, b, "-o", out, "--overwrite")[0], 0)
        self.assertEqual(run_cli("split", out, "-r", "1", "-r", "2-3")[0], 0)
        self.assertEqual(len(list((self.dir / "out_split").iterdir())), 2)
        self.assertEqual(run_cli("rotate", a, "-a", "-90", "-o", self.dir / "r.pdf")[0], 0)

    def test_info(self):
        src = make_pdf(self.dir / "a4.pdf", [595.28], title="Demo")
        code, out, _ = run_cli("info", src)
        self.assertEqual(code, 0)
        self.assertRegex(out, r"Páginas:\s+1")
        self.assertIn("Demo", out)
        self.assertIn("210 x 176 mm (1 pág.)", out)

    def test_damaged_and_missing_files(self):
        broken = self.dir / "broken.pdf"
        broken.write_bytes(b"esto no es un pdf")
        for path in (broken, self.dir / "missing.pdf"):
            with self.subTest(path=path.name):
                code, _, err = run_cli("info", path)
                self.assertEqual(code, 1)
                self.assertTrue(err.startswith("Error: "))

    def test_usage_errors(self):
        for args in ([], ["rotate", "a.pdf", "-o", "b.pdf", "-a", "45"],
                     ["split", "a.pdf", "-e", "0"], ["split", "a.pdf", "-e", "2", "-r", "1"]):
            with self.subTest(args=args):
                self.assertEqual(run_cli(*args)[0], 2)


if __name__ == "__main__":
    unittest.main()
