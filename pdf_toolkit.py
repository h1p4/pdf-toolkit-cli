#!/usr/bin/env python3
"""Une, divide y rota archivos PDF desde la terminal, sin modificar los originales."""

import argparse
import getpass
import logging
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

try:
    from pypdf import PdfReader, PdfWriter
except ImportError:
    sys.exit("Falta la dependencia pypdf. Instálala con: python -m pip install -r requirements.txt")

__version__ = "1.0.0"

PASSWORD_ENV = "PDF_PASSWORD"
POINTS_TO_MM = 25.4 / 72

RANGE_PART = re.compile(r"^(\d+)$|^(\d*)-(\d*)$")
INPUT_WITH_PAGES = re.compile(r"^(?P<path>.+):(?P<pages>[\d,\-\s]+)$")


class ToolkitError(Exception):
    """Error previsible que se muestra al usuario sin traza."""


# --- Rangos de páginas -------------------------------------------------------


def parse_pages(spec, total):
    """Convierte '1-3,5,8-' en índices desde 0, respetando el orden indicado.

    '8-' llega hasta el final, '-3' empieza en la primera y '5-1' va al revés.
    """
    indexes = []
    for part in spec.split(","):
        part = part.strip()
        match = RANGE_PART.match(part)
        if not match or part == "-":
            raise ToolkitError(f"rango de páginas no válido: '{part or spec}'")
        single, start, end = match.groups()
        if single:
            first = last = int(single)
        else:
            first = int(start) if start else 1
            last = int(end) if end else total
        for number in (first, last):
            if not 1 <= number <= total:
                raise ToolkitError(f"la página {number} no existe (el PDF tiene {total})")
        step = 1 if first <= last else -1
        indexes.extend(range(first - 1, last - 1 + step, step))
    return indexes


def split_input_spec(spec):
    """Separa 'archivo.pdf:1-3' en (ruta, páginas). Las páginas son opcionales."""
    if Path(spec).exists():
        return Path(spec), None
    match = INPUT_WITH_PAGES.match(spec)
    if match:
        return Path(match.group("path")), match.group("pages")
    return Path(spec), None


def natural_key(path):
    """Ordena 'cap2' antes que 'cap10'."""
    return [
        (0, int(chunk), "") if chunk.isdecimal() else (1, 0, chunk)
        for chunk in re.split(r"(\d+)", path.name.lower())
        if chunk
    ]


# --- Lectura y escritura -----------------------------------------------------


@contextmanager
def readable_errors(path):
    """Traduce los fallos de pypdf a un mensaje corto con el archivo afectado.

    Un PDF dañado puede provocar casi cualquier excepción dentro de pypdf, por
    eso se captura Exception y no una lista cerrada.
    """
    try:
        yield
    except ToolkitError as exc:
        raise ToolkitError(f"{path}: {exc}") from exc
    except Exception as exc:
        raise ToolkitError(f"{path}: no se pudo procesar ({exc or type(exc).__name__})") from exc


def open_pdf(path, password=None):
    if not path.is_file():
        raise ToolkitError(f"no existe el archivo: {path}")
    with readable_errors(path):
        reader = PdfReader(str(path))
        # Muchos PDFs solo restringen permisos y se abren con contraseña vacía.
        if reader.is_encrypted and not reader.decrypt(""):
            if not password:
                raise ToolkitError(
                    f"está protegido; usa --ask-password o la variable {PASSWORD_ENV}"
                )
            if not reader.decrypt(password):
                raise ToolkitError("contraseña incorrecta")
        len(reader.pages)  # Fuerza la lectura para detectar ya archivos dañados.
    return reader


def check_output(output, inputs, overwrite):
    """Evita pisar los originales o archivos existentes sin permiso."""
    if output.is_dir():
        raise ToolkitError(f"la salida es una carpeta, no un archivo: {output}")
    if output.exists():
        if any(output.samefile(source) for source in inputs):
            raise ToolkitError(f"la salida no puede ser uno de los originales: {output}")
        if not overwrite:
            raise ToolkitError(f"ya existe {output}; usa --overwrite para reemplazarlo")


def write_pdf(writer, output):
    """Escribe en un temporal y lo renombra: nunca deja un PDF a medias."""
    output.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(prefix=".pdf-toolkit-", suffix=".tmp", dir=str(output.parent))
    try:
        with os.fdopen(handle, "wb") as stream:
            writer.write(stream)
        if os.name == "posix":
            # mkstemp crea el archivo con 0600; se aplican los permisos habituales.
            umask = os.umask(0)
            os.umask(umask)
            os.chmod(temp_name, 0o666 & ~umask)
        os.replace(temp_name, str(output))
    except BaseException:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
        raise


# --- Operaciones -------------------------------------------------------------


def collect_inputs(specs, output):
    """Expande carpetas y devuelve una lista de (ruta, páginas)."""
    items = []
    for spec in specs:
        path, pages = split_input_spec(spec)
        if not path.is_dir():
            items.append((path, pages))
            continue
        if pages:
            raise ToolkitError(f"no se pueden indicar páginas para una carpeta: {spec}")
        found = [
            child
            for child in path.iterdir()
            if child.is_file()
            and child.suffix.lower() == ".pdf"
            # Al repetir el comando, el resultado anterior no es una entrada más.
            and not (output.exists() and child.samefile(output))
        ]
        if not found:
            raise ToolkitError(f"no hay archivos PDF en la carpeta: {path}")
        items.extend((child, None) for child in sorted(found, key=natural_key))
    return items


def merge_pdfs(specs, output, bookmarks=True, overwrite=False, password=None):
    """Une los PDFs en orden. Devuelve (número de archivos, número de páginas)."""
    items = collect_inputs(specs, output)
    if len(items) < 2:
        raise ToolkitError("hacen falta al menos dos PDFs para unir")
    for path, _ in items:
        if not path.is_file():
            raise ToolkitError(f"no existe el archivo: {path}")
    check_output(output, [path for path, _ in items], overwrite)

    writer = PdfWriter()
    for path, pages in items:
        reader = open_pdf(path, password)
        with readable_errors(path):
            total = len(reader.pages)
            if total == 0:
                raise ToolkitError("no tiene páginas")
            indexes = parse_pages(pages, total) if pages else list(range(total))
            writer.append(
                reader,
                outline_item=path.stem if bookmarks else None,
                pages=indexes,
                import_outline=bookmarks,
            )
    write_pdf(writer, output)
    return len(items), len(writer.pages)


def plan_split(stem, total, every=None, ranges=None):
    """Devuelve [(nombre de archivo, índices)] para la división pedida."""
    if ranges:
        width = max(2, len(str(len(ranges))))
        return [
            (f"{stem}_part{number:0{width}d}.pdf", parse_pages(spec, total))
            for number, spec in enumerate(ranges, start=1)
        ]
    size = every or 1
    width = max(3, len(str(total)))
    plan = []
    for start in range(0, total, size):
        end = min(start + size, total)
        label = f"p{start + 1:0{width}d}"
        if end - start > 1:
            label += f"-{end:0{width}d}"
        plan.append((f"{stem}_{label}.pdf", list(range(start, end))))
    return plan


def split_pdf(source, output_dir=None, every=None, ranges=None, overwrite=False, password=None):
    """Divide un PDF y devuelve [(ruta creada, número de páginas)]."""
    reader = open_pdf(source, password)
    if output_dir is None:
        output_dir = source.parent / f"{source.stem}_split"
    if output_dir.exists() and not output_dir.is_dir():
        raise ToolkitError(f"la salida no es una carpeta: {output_dir}")
    with readable_errors(source):
        plan = plan_split(source.stem, len(reader.pages), every, ranges)
        if not plan:
            raise ToolkitError("no tiene páginas")
    # Se comprueban todos los destinos antes de escribir el primero.
    for name, _ in plan:
        check_output(output_dir / name, [source], overwrite)

    created = []
    for name, indexes in plan:
        writer = PdfWriter()
        with readable_errors(source):
            writer.append(reader, pages=indexes, import_outline=False)
        write_pdf(writer, output_dir / name)
        created.append((output_dir / name, len(indexes)))
    return created


def rotate_pdf(source, output, angle, pages=None, overwrite=False, password=None):
    """Gira las páginas en sentido horario. Devuelve cuántas se han girado."""
    if angle % 90:
        raise ToolkitError("el ángulo debe ser múltiplo de 90")
    reader = open_pdf(source, password)
    check_output(output, [source], overwrite)
    with readable_errors(source):
        total = len(reader.pages)
        # set(): una página repetida en el rango se gira una sola vez.
        selected = set(parse_pages(pages, total)) if pages else set(range(total))
        writer = PdfWriter(clone_from=reader)
        for index in selected:
            writer.pages[index].rotate(angle)
    write_pdf(writer, output)
    return len(selected)


def describe_pdf(source, password=None):
    """Devuelve una lista de (etiqueta, valor) con los datos del PDF."""
    reader = open_pdf(source, password)
    with readable_errors(source):
        rows = [
            ("Archivo", source.name),
            ("Tamaño", f"{source.stat().st_size / 1024:.1f} KB"),
            ("Páginas", str(len(reader.pages))),
            ("Protegido", "sí" if reader.is_encrypted else "no"),
        ]
        metadata = reader.metadata
        if metadata:
            rows += [
                (label, str(value))
                for label, value in (("Título", metadata.title), ("Autor", metadata.author))
                if value
            ]
        sizes = {}
        for page in reader.pages:
            width, height = float(page.mediabox.width), float(page.mediabox.height)
            if page.rotation % 180:
                width, height = height, width
            key = f"{width * POINTS_TO_MM:.0f} x {height * POINTS_TO_MM:.0f} mm"
            sizes[key] = sizes.get(key, 0) + 1
        rows += [("Formato", f"{size} ({count} pág.)") for size, count in sizes.items()]
    return rows


# --- Línea de comandos -------------------------------------------------------


def positive_int(text):
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError(f"debe ser un entero mayor que 0: '{text}'")
    return value


def build_parser():
    parser = argparse.ArgumentParser(
        prog="pdf_toolkit.py",
        description="Une, divide y rota archivos PDF. Los originales nunca se modifican.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="COMANDO", required=True)

    reading = argparse.ArgumentParser(add_help=False)
    reading.add_argument(
        "--ask-password",
        action="store_true",
        help=f"pide la contraseña del PDF (o usa la variable {PASSWORD_ENV})",
    )
    writing = argparse.ArgumentParser(add_help=False)
    writing.add_argument(
        "--overwrite", action="store_true", help="reemplaza los archivos de salida que ya existan"
    )

    merge = commands.add_parser("merge", parents=[reading, writing], help="une varios PDFs en uno")
    merge.add_argument(
        "inputs",
        nargs="+",
        metavar="ENTRADA",
        help="PDF, carpeta o PDF con páginas (informe.pdf:1-3,5)",
    )
    merge.add_argument("-o", "--output", type=Path, required=True, metavar="PDF", help="PDF resultante")
    merge.add_argument("--no-bookmarks", action="store_true", help="no incluye marcadores")

    split = commands.add_parser("split", parents=[reading, writing], help="divide un PDF en varios")
    split.add_argument("input", type=Path, metavar="PDF")
    split.add_argument(
        "-o", "--output-dir", type=Path, metavar="CARPETA", help="por defecto, <nombre>_split junto al PDF"
    )
    mode = split.add_mutually_exclusive_group()
    mode.add_argument(
        "-e", "--every", type=positive_int, metavar="N", help="un archivo cada N páginas (por defecto, 1)"
    )
    mode.add_argument(
        "-r",
        "--range",
        dest="ranges",
        action="append",
        metavar="RANGO",
        help="un archivo con esas páginas (1-3,5); se puede repetir",
    )

    rotate = commands.add_parser("rotate", parents=[reading, writing], help="gira páginas de un PDF")
    rotate.add_argument("input", type=Path, metavar="PDF")
    rotate.add_argument("-o", "--output", type=Path, required=True, metavar="PDF", help="PDF resultante")
    rotate.add_argument(
        "-a",
        "--angle",
        type=int,
        choices=(90, 180, 270, -90),
        default=90,
        help="grados en sentido horario (por defecto, 90)",
    )
    rotate.add_argument("-p", "--pages", metavar="RANGO", help="páginas a girar (por defecto, todas)")

    info = commands.add_parser("info", parents=[reading], help="muestra los datos de un PDF")
    info.add_argument("input", type=Path, metavar="PDF")
    return parser


def run(args):
    password = getpass.getpass("Contraseña: ") if args.ask_password else os.environ.get(PASSWORD_ENV)
    if args.command == "merge":
        files, pages = merge_pdfs(
            args.inputs, args.output, not args.no_bookmarks, args.overwrite, password
        )
        print(f"{files} archivos unidos en {args.output} ({pages} páginas)")
    elif args.command == "split":
        created = split_pdf(
            args.input, args.output_dir, args.every, args.ranges, args.overwrite, password
        )
        for path, pages in created:
            print(f"{path} ({pages} pág.)")
        print(f"{len(created)} archivos creados")
    elif args.command == "rotate":
        count = rotate_pdf(
            args.input, args.output, args.angle, args.pages, args.overwrite, password
        )
        print(f"{count} páginas giradas {args.angle}° en {args.output}")
    else:
        for label, value in describe_pdf(args.input, password):
            print(f"{label + ':':<11}{value}")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    # pypdf avisa de cada pequeña irregularidad; aquí solo interesan los errores.
    logging.getLogger("pypdf").setLevel(logging.CRITICAL)
    args = build_parser().parse_args(argv)
    try:
        run(args)
    except (ToolkitError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Cancelado.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
