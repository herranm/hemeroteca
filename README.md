# Hemeroteca · Miguel Herranz

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25431355.svg)](https://doi.org/10.5281/zenodo.25431355)

Archivo de prensa española del largo siglo XIX, servido en <https://miguelherranz.me/hemeroteca/>.
Los documentos proceden de la Hemeroteca Digital de la Biblioteca Nacional de España (dominio público).

## Estructura

- `index.html`: la página del archivo (búsqueda en texto completo, filtros y enlace a Voyant Tools).
  Usa la hoja de estilos y las tipografías de la web principal (`/css/`, `/js/`).
- `documentos/`: un PDF por periódico y fecha.
- `miniaturas/`: la página destacada de cada documento.
- `textos/`: el texto OCR de la BNE, página a página.
- `datos/coleccion.json`: los datos de cada documento. `datos/busqueda.json`: índice para la búsqueda.

## Añadir un tema

Cada tema es una carpeta de PDF descargados de la BNE (puede tener subcarpetas):

```bash
python3 herramientas/construir.py "/ruta/a/la/carpeta" "Nombre del tema" --claves "palabra1,palabra2"
```

`--claves` son las palabras que marcan las páginas relevantes. La presentación del tema se escribe en
el objeto `TEMAS` de `index.html`. Si el nombre de un archivo no corresponde a su cabecera real, se corrige
en `CORRECCIONES`, y las cabeceras nuevas se añaden en `CABECERAS` (ambos en `herramientas/construir.py`).
Necesita `poppler-utils` (pdfinfo, pdftotext, pdftoppm, pdfunite) y Pillow.

## Cita y licencia

Herranz, Miguel. *Columnas de la nación: hemeroteca digital de la prensa española del largo siglo XIX*. Versión 1.0, Zenodo, 2026.
<https://doi.org/10.5281/zenodo.25431355>

Los documentos de prensa son de dominio público (Biblioteca Nacional de España, Hemeroteca Digital).
Los metadatos, los textos de presentación y el código se publican con licencia
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.es).
Cada versión publicada en GitHub se archiva en Zenodo con un DOI (`.zenodo.json`, `CITATION.cff`).
