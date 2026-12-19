#!/usr/bin/env python3
"""Construye la hemeroteca a partir de una carpeta de PDF de la BNE ordenada por temas.

Uso:  python3 herramientas/construir.py CARPETA_DEL_TEMA "Nombre del tema" [--salida .]

- Reconoce los nombres de archivo de la Hemeroteca Digital (El-Liberal-Madrid-1879-1-2-1901.pdf)
  y los nombres propios (El País 1 de febrero 1901 - 2.pdf = página 2).
- Agrupa por periódico y fecha: si hay número completo, lo usa; si solo hay páginas sueltas, las une.
- Extrae el texto OCR de la BNE, detecta las páginas que mencionan las palabras clave y crea miniaturas.
- Escribe documentos/, miniaturas/, textos/ y datos/coleccion.json (se fusiona con lo que ya hubiera).
"""
import json, os, re, subprocess, sys, unicodedata, tempfile, shutil, argparse
from collections import defaultdict

MESES = {m: i + 1 for i, m in enumerate('enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre'.split())}

# Nombre normalizado -> (cabecera, ciudad)
CABECERAS = {
    'el liberal': ('El Liberal', 'Madrid'), 'el globo': ('El Globo', 'Madrid'), 'el pais': ('El País', 'Madrid'),
    'el imparcial': ('El Imparcial', 'Madrid'), 'el dia': ('El Día', 'Madrid'), 'heraldo de madrid': ('Heraldo de Madrid', 'Madrid'),
    'el heraldo de madrid': ('Heraldo de Madrid', 'Madrid'), 'heraldo militar': ('El Heraldo Militar', 'Madrid'),
    'el heraldo militar': ('El Heraldo Militar', 'Madrid'), 'el correo militar': ('El Correo Militar', 'Madrid'),
    'la correspondencia militar': ('La Correspondencia Militar', 'Madrid'),
    'la correspondencia de espana': ('La Correspondencia de España', 'Madrid'), 'la epoca': ('La Época', 'Madrid'),
    'las noticias': ('Las Noticias', 'Barcelona'), 'la vanguardia': ('La Vanguardia', 'Barcelona'),
    'la dinastia': ('La Dinastía', 'Barcelona'), 'el siglo futuro': ('El Siglo Futuro', 'Madrid'),
    'el motin': ('El Motín', 'Madrid'), 'el nuevo regimen': ('El Nuevo Régimen', 'Madrid'),
    'la lectura dominical': ('La Lectura Dominical', 'Madrid'), 'semanario patriotico': ('Semanario Patriótico', 'Madrid'),
    'el progreso periodico democratico de la marina': ('El Progreso', ''),
}
CIUDADES = ('madrid', 'barcelona')

# Archivos cuyo nombre no corresponde a la cabecera real (comprobado en la mancheta).
CORRECCIONES = {
    'La correspondencia militar 31 de enero de 1901 - 2.pdf': 'el correo militar',
}

def sin_tildes(s):
    return ''.join(c for c in unicodedata.normalize('NFD', s) if unicodedata.category(c) != 'Mn')

def clave(s):
    s = sin_tildes(s).lower().replace('-', ' ')
    s = re.sub(r'\s+', ' ', s).strip()
    return s

def slug(s):
    return re.sub(r'[^a-z0-9]+', '-', clave(s)).strip('-')

def cabecera(texto):
    k = clave(texto)
    k = re.sub(r' \d{4}$', '', k)                       # año de fundación (El-Liberal-Madrid-1879)
    for c in CIUDADES:
        if k in CABECERAS:
            break
        k = re.sub(r' ' + c + r'$', '', k)
    k = re.sub(r' num \d+$', '', k)
    if k not in CABECERAS:
        raise ValueError('Cabecera desconocida: ' + texto)
    return CABECERAS[k]

def analizar_nombre(nombre):
    """Devuelve (cabecera, ciudad, fecha ISO, número, página destacada o None, nota)."""
    base = unicodedata.normalize('NFC', os.path.splitext(nombre)[0]).strip()
    m = re.match(r'^(?P<t>.+?)-(?P<d>\d{1,2})-(?P<m>\d{1,2})-(?P<y>\d{4})(?:-n-o-(?P<n>[\d-]+))?$', base)
    if m:                                               # nombre de la Hemeroteca Digital
        cab, ciudad = cabecera(m['t'])
        num = m['n'].replace('-', '.') if m['n'] else ''
        return cab, ciudad, f"{m['y']}-{int(m['m']):02d}-{int(m['d']):02d}", num, None, ''
    m = re.match(r'^(?P<t>.+?)-num-(?P<n>\d+)-(?P<d>\d{1,2})-de-(?P<mes>[a-z]+)-de-(?P<y>\d{4})-\d+$', base)
    if m:                                               # otro formato de la BNE
        cab, ciudad = cabecera(m['t'])
        return cab, ciudad, f"{m['y']}-{MESES[m['mes']]:02d}-{int(m['d']):02d}", m['n'], None, ''
    m = re.search(r'(?P<d>\d{1,2}) (?:de )?(?P<mes>' + '|'.join(MESES) + r')(?: (?:de )?(?P<y>\d{4}))?', base, re.I)
    if not m:
        raise ValueError('Fecha no reconocida: ' + nombre)
    titulo = re.sub(r'[\s\-\d]+$', '', base[:m.start()]).strip()
    resto = [p.strip() for p in base[m.end():].split(' - ') if p.strip()]
    pag, nota = None, ''
    if resto:
        p = re.match(r'^-?\s*(\d+)(?: de \d+)?$', resto[0])
        if p:
            pag = int(p.group(1)); resto = resto[1:]
        nota = ' · '.join(resto)
    cab, ciudad = cabecera(titulo)
    y = m['y'] or '1901'
    return cab, ciudad, f"{y}-{MESES[m['mes'].lower()]:02d}-{int(m['d']):02d}", '', pag, nota

def paginas_pdf(ruta):
    out = subprocess.run(['pdfinfo', ruta], capture_output=True, text=True).stdout
    return int(re.search(r'Pages:\s+(\d+)', out).group(1))

def texto_pagina(ruta, n):
    t = subprocess.run(['pdftotext', '-f', str(n), '-l', str(n), ruta, '-'], capture_output=True, text=True).stdout
    t = re.sub(r'-\n(\w)', r'\1', t)                     # palabras partidas a final de línea
    t = re.sub(r'\b(?:\w ){3,}\w\b', lambda x: x.group(0).replace(' ', ''), t)   # l e t r a s  s e p a r a d a s
    t = re.sub(r'[ \t]+', ' ', t)
    t = re.sub(r'\n{2,}', '\n', t)
    return t.strip()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('carpeta'); ap.add_argument('tema'); ap.add_argument('--salida', default='.')
    ap.add_argument('--claves', default='electra,galdos', help='palabras que marcan las páginas relevantes')
    ap.add_argument('--excluir', default='Revistas', help='subcarpetas que no se procesan, separadas por comas')
    a = ap.parse_args()
    claves = [clave(c) for c in a.claves.split(',')]
    excluir = {clave(x) for x in a.excluir.split(',') if x}
    S = a.salida
    for d in ('documentos', 'miniaturas', 'textos', 'datos'):
        os.makedirs(os.path.join(S, d), exist_ok=True)

    grupos, avisos = defaultdict(list), []
    for raiz, dirs, archivos in os.walk(a.carpeta):
        dirs[:] = [d for d in dirs if clave(d) not in excluir]
        sub = unicodedata.normalize('NFC', os.path.relpath(raiz, a.carpeta))
        for f in sorted(archivos):
            if not f.lower().endswith('.pdf'):
                continue
            ruta = os.path.join(raiz, f)
            try:
                cab, ciudad, fecha, num, pag, nota = analizar_nombre(f)
                fix = CORRECCIONES.get(unicodedata.normalize('NFC', f))
                if fix:
                    cab, ciudad = CABECERAS[fix]
            except ValueError as e:
                avisos.append(str(e)); continue
            grupos[(cab, fecha)].append(dict(ruta=ruta, nombre=unicodedata.normalize('NFC', f), ciudad=ciudad, num=num,
                                             pag=pag, nota=nota, sub='' if sub == '.' else sub, paginas=paginas_pdf(ruta)))

    ruta_json = os.path.join(S, 'datos', 'coleccion.json')
    previos = json.load(open(ruta_json)) if os.path.exists(ruta_json) else []
    for d in previos:                                   # borra lo generado antes para este tema
        if d['tema'] == a.tema:
            for k in ('pdf', 'texto', 'miniatura'):
                ruta = os.path.join(S, d[k])
                if os.path.exists(ruta):
                    os.remove(ruta)
    previos = [d for d in previos if d['tema'] != a.tema]
    nuevos = []
    for (cab, fecha), fs in sorted(grupos.items(), key=lambda x: (x[0][1], x[0][0])):
        # Número completo: más de una página. Página suelta: una sola página (con su número, si el nombre lo indica).
        completos = sorted([f for f in fs if f['paginas'] > 1], key=lambda f: -f['paginas'])
        sueltas = sorted([f for f in fs if f['paginas'] == 1], key=lambda f: f['pag'] or 0)
        id_ = f"{slug(cab)}-{fecha}"
        destino = os.path.join(S, 'documentos', id_ + '.pdf')
        if completos:
            fuente = completos[0]
            shutil.copyfile(fuente['ruta'], destino)
            numeros = list(range(1, fuente['paginas'] + 1))
            if len(completos) > 1:
                avisos.append(f"{cab}, {fecha}: hay {len(completos)} números completos; uso {fuente['nombre']}")
        else:
            subprocess.run(['pdfunite'] + [f['ruta'] for f in sueltas] + [destino], check=True) if len(sueltas) > 1 \
                else shutil.copyfile(sueltas[0]['ruta'], destino)
            numeros = [f['pag'] or i + 1 for i, f in enumerate(sueltas)]
        destacadas = sorted({f['pag'] for f in sueltas if f['pag']})
        textos, menciones = [], []
        for i, n in enumerate(numeros, 1):
            t = texto_pagina(destino, i)
            textos.append(f"[p. {n}]\n{t}")
            k = clave(t)
            if any(c in k for c in claves):
                menciones.append(n)
        open(os.path.join(S, 'textos', id_ + '.txt'), 'w').write(f"{cab}. {fecha}\n\n" + '\n\n'.join(textos) + '\n')
        portada = (destacadas or menciones or [numeros[0]])[0]
        idx = numeros.index(portada) + 1
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(['pdftoppm', '-f', str(idx), '-l', str(idx), '-scale-to', '560', '-jpeg', destino, os.path.join(tmp, 'm')], check=True)
            img = [x for x in os.listdir(tmp)][0]
            subprocess.run([sys.executable, '-I', '-c', 'import sys;from PIL import Image;Image.open(sys.argv[1]).convert("RGB").save(sys.argv[2],quality=72)',
                            os.path.join(tmp, img), os.path.join(S, 'miniaturas', id_ + '.webp')], check=True)
        notas = sorted({f['nota'] for f in fs if f['nota']})
        nuevos.append(dict(
            id=id_, tema=a.tema, cabecera=cab, ciudad=fs[0]['ciudad'], fecha=fecha,
            numero=next((f['num'] for f in fs if f['num']), ''), paginas=numeros, destacadas=destacadas,
            menciones=menciones, miniatura_pagina=portada, completo=bool(completos), notas=notas,
            grupo=sorted({f['sub'] for f in fs if f['sub']}), archivos=[f['nombre'] for f in fs],
            pdf=f"documentos/{id_}.pdf", texto=f"textos/{id_}.txt", miniatura=f"miniaturas/{id_}.webp"))
    todos = sorted(previos + nuevos, key=lambda d: (d['fecha'], d['cabecera']))
    json.dump(todos, open(ruta_json, 'w'), ensure_ascii=False, indent=1)
    # Metadatos en CSV, para descargarlos y reutilizarlos.
    import csv
    with open(os.path.join(S, 'datos', 'coleccion.csv'), 'w', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['id', 'tema', 'cabecera', 'ciudad', 'fecha', 'numero', 'paginas', 'completo', 'paginas_destacadas',
                    'paginas_con_menciones', 'notas', 'pdf', 'texto'])
        for d in todos:
            w.writerow([d['id'], d['tema'], d['cabecera'], d['ciudad'], d['fecha'], d['numero'],
                        ' '.join(map(str, d['paginas'])), 'sí' if d['completo'] else 'no', ' '.join(map(str, d['destacadas'])),
                        ' '.join(map(str, d['menciones'])), ' · '.join(d['notas']),
                        'https://miguelherranz.me/hemeroteca/' + d['pdf'], 'https://miguelherranz.me/hemeroteca/' + d['texto']])
    # Índice para la búsqueda en el texto completo (texto normalizado, sin tildes y en minúscula).
    indice = {}
    for d in todos:
        t = open(os.path.join(S, d['texto'])).read()
        indice[d['id']] = re.sub(r'\s+', ' ', t)
    json.dump(indice, open(os.path.join(S, 'datos', 'busqueda.json'), 'w'), ensure_ascii=False, separators=(',', ':'))
    print(f"{len(nuevos)} documentos del tema «{a.tema}» ({sum(len(g) for g in grupos.values())} PDF).")
    for x in avisos:
        print('AVISO:', x)

if __name__ == '__main__':
    main()
