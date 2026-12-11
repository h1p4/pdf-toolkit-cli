# pdf-toolkit-cli

Herramienta de terminal para **unir, dividir y rotar PDFs** sin subirlos a ninguna web. Todo se procesa en tu equipo y los archivos originales nunca se modifican.

## Características

- `merge`: une PDFs sueltos, carpetas enteras o solo algunas páginas de cada archivo, y añade un marcador por documento.
- `split`: crea un archivo por página, uno cada N páginas o uno por cada rango que indiques.
- `rotate`: gira todas las páginas o solo las que elijas.
- `info`: muestra páginas, tamaño, formato, título, autor y si está protegido.
- Abre PDFs protegidos si conoces la contraseña.
- No reemplaza archivos existentes salvo que uses `--overwrite`, y nunca deja un PDF a medio escribir.

## Instalación

Requiere Python 3.8 o superior y [pypdf](https://pypdf.readthedocs.io/).

```bash
git clone https://github.com/h1p4/pdf-toolkit-cli.git
cd pdf-toolkit-cli
python -m pip install -r requirements.txt
python pdf_toolkit.py --help
```

## Uso

Cada comando tiene su propia ayuda: `python pdf_toolkit.py merge --help`.

### Unir

```bash
python pdf_toolkit.py merge portada.pdf informe.pdf anexos.pdf -o completo.pdf
```

Para usar solo algunas páginas, añade `:RANGO` al nombre:

```bash
python pdf_toolkit.py merge portada.pdf "informe.pdf:1-3,7" -o resumen.pdf
```

Si indicas una carpeta, se unen todos sus PDFs en orden natural (`cap2` va antes que `cap10`), sin entrar en las subcarpetas:

```bash
python pdf_toolkit.py merge ./capitulos -o libro.pdf
```

Con `--no-bookmarks` el resultado no lleva marcadores.

### Dividir

```bash
python pdf_toolkit.py split libro.pdf
python pdf_toolkit.py split libro.pdf --every 10 -o ./partes
python pdf_toolkit.py split libro.pdf --range 1-5 --range 6-9,12
```

Si no indicas `-o`, los archivos se guardan en `libro_split`, junto al original. Se llaman `libro_p001.pdf`, `libro_p001-010.pdf` o `libro_part01.pdf`, según el modo.

### Rotar

```bash
python pdf_toolkit.py rotate escaneo.pdf -o derecho.pdf
python pdf_toolkit.py rotate escaneo.pdf --angle 180 --pages 2,4-6 -o derecho.pdf
```

El giro es en sentido horario y se suma al que ya tuviera la página. `--angle` acepta `90` (por defecto), `180`, `270` y `-90`.

### Ver los datos de un PDF

```bash
python pdf_toolkit.py info informe.pdf
```

### Rangos de páginas

| Rango | Páginas |
| --- | --- |
| `3` | Solo la 3 |
| `1-3,7` | 1, 2, 3 y 7 |
| `8-` | De la 8 al final |
| `-3` | De la 1 a la 3 |
| `5-1` | De la 5 a la 1, en orden inverso |

Si el rango empieza por guion y lleva comas, escríbelo con `=`: `--pages=-3,5`.

### PDFs protegidos

Usa `--ask-password` para escribir la contraseña sin que se vea ni quede en el historial de la terminal. En scripts puedes definir la variable de entorno `PDF_PASSWORD`. En `merge`, la misma contraseña se prueba con todos los archivos protegidos.

**El resultado se guarda sin contraseña.** Los PDFs con cifrado AES necesitan además `python -m pip install cryptography`.

### Códigos de salida

- `0`: todo correcto.
- `1`: no se pudo completar (archivo dañado, página inexistente, salida que ya existe...).
- `2`: argumentos no válidos.

## Limitaciones

- Las firmas digitales dejan de ser válidas en los archivos generados, porque su contenido cambia.
- Al unir PDFs con formularios, los campos con el mismo nombre pueden entrar en conflicto.
- Al dividir no se conservan los marcadores del original.

## Tests

Los tests generan sus propios PDFs en directorios temporales; no tocan tus carpetas ni la red:

```bash
python -m unittest discover -s tests -v
```

## Licencia

[MIT](LICENSE)
