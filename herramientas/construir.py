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

# Ciudad de las cabeceras que no son de Madrid (clave normalizada -> ciudad). El resto se da por madrileño.
CIUDAD = {
    'las noticias': 'Barcelona', 'la vanguardia': 'Barcelona', 'la dinastia': 'Barcelona', 'diario de barcelona': 'Barcelona',
    'el guardia nacional': 'Barcelona', 'el constitucional': 'Barcelona', 'la ilustracion iberica': 'Barcelona',
    'la ilustracion artistica': 'Barcelona', 'la revista blanca': 'Barcelona', 'la hormiga de oro': 'Barcelona',
    'la ilustracion hispano americana': 'Barcelona', 'caras y caretas': 'Buenos Aires', 'la moda': 'Buenos Aires',
    'el comercio de manila': 'Manila', 'diario del gobierno de la republica mexicana': 'México', 'hora de espana': 'Valencia',
    'el progreso': '',
}
# Nombres que no se deducen bien del archivo (clave normalizada -> nombre).
NOMBRES = {
    'diario de madrid': 'Diario de Madrid', 'diario de barcelona': 'Diario de Barcelona',
    'diario oficial de avisos de madrid': 'Diario Oficial de Avisos de Madrid', 'la dinastia': 'La Dinastía',
    'heraldo de madrid': 'Heraldo de Madrid', 'el heraldo de madrid': 'Heraldo de Madrid', 'heraldo militar': 'El Heraldo Militar',
    'el dia de madrid': 'El Día', 'ecos del comercio': 'Eco del Comercio', 'eco del comercio': 'Eco del Comercio',
    'el progreso periodico democratico de la marina': 'El Progreso', 'el reflejo revista literaria': 'El Reflejo',
    'la ilustracion hispano americana': 'La Ilustración Hispano-Americana', 'union ibero americana': 'Unión Ibero-Americana',
    'el album ibero americano': 'El Álbum Ibero-Americano', 'el anfion matritense': 'El Anfión Matritense',
    'las noticias diario de barcelona': 'Las Noticias', 'la dinastia de barcelona': 'La Dinastía', 'el imparcial barcelona': 'El Imparcial',
    'el constitucional de barcelona': 'El Constitucional', 'el guardia nacional barcelona': 'El Guardia Nacional',
    'caras y caretas buenos aires': 'Caras y Caretas', 'el matamoscas': 'El Matamoscas', 'gedeon': 'Gedeón',
    'las dominicales del libre pensamiento': 'Las Dominicales del Libre Pensamiento', 'la cosa publica': 'La Cosa Pública',
}
BARCELONA_EN_TITULO = {'el imparcial barcelona', 'el constitucional de barcelona', 'el guardia nacional barcelona', 'la dinastia de barcelona',
                       'las noticias diario de barcelona'}
TILDES = {'espana': 'España', 'espanola': 'Española', 'espanol': 'Español', 'ilustracion': 'Ilustración', 'publica': 'Pública',
          'catolica': 'Católica', 'discusion': 'Discusión', 'regeneracion': 'Regeneración', 'union': 'Unión', 'dia': 'Día',
          'pais': 'País', 'epoca': 'Época', 'album': 'Álbum', 'iberica': 'Ibérica', 'artistica': 'Artística', 'motin': 'Motín',
          'regimen': 'Régimen', 'republica': 'República', 'mexicana': 'Mexicana', 'gedeon': 'Gedeón', 'anfion': 'Anfión', 'dinastia': 'Dinastía'}
MENORES = {'de', 'del', 'la', 'las', 'el', 'los', 'y', 'e', 'a'}
CIUDADES = ('madrid', 'barcelona', 'valencia', 'buenos aires')

# Archivos cuyo nombre no basta (sin nombre, o con la cabecera equivocada): datos comprobados en la propia página.
CORRECCIONES = {
    'La correspondencia militar 31 de enero de 1901 - 2.pdf': dict(cab='El Correo Militar'),
    'pdf.pdf': dict(cab='La Cosa Pública', fecha='1869-06-22', num='172'),
    'pdf (1).pdf': dict(cab='La Independencia Española', fecha='1869-06-22'),
    'pdf (2).pdf': dict(cab='Los Lunes de El Imparcial', fecha='1874', num='2.663', nota='Fecha por confirmar'),
    'X La-Moda_04.pdf': dict(cab='La Moda', ciudad='Buenos Aires', fecha='1837-12-09', num='4'),
    'Sobre la muerte. El Heraldo de Madrid - 14 de julio de 1930 - 8.pdf': dict(nota='Sobre la muerte'),
    'Sobre la muerte. El Heraldo de Madrid - 14 de julio de 1930 - 9.pdf': dict(nota='Sobre la muerte'),
}

def sin_tildes(s):
    return ''.join(c for c in unicodedata.normalize('NFD', s) if unicodedata.category(c) != 'Mn')

def clave(s):
    s = sin_tildes(s).lower().replace('-', ' ').replace('_', ' ')
    s = re.sub(r'[()\.,]', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()

def slug(s):
    return re.sub(r'[^a-z0-9]+', '-', clave(s)).strip('-')

def cabecera(texto):
    """Nombre normalizado de la cabecera y su ciudad, a partir del título que trae el archivo."""
    k = clave(texto)
    k = re.sub(r'^sobre la muerte ', '', k)
    k = re.sub(r' \d{4}$', '', k)                       # año de fundación (El-Liberal-Madrid-1879)
    k = re.sub(r' num \d+$', '', k)
    if k not in NOMBRES:
        for c in CIUDADES:
            if k.endswith(' ' + c) and k != 'heraldo de madrid' and k not in BARCELONA_EN_TITULO:
                k = k[:-len(c) - 1]
    k = re.sub(r'^el heraldo de madrid$', 'heraldo de madrid', k)
    nombre = NOMBRES.get(k) or ' '.join(
        (TILDES.get(w) or (w if (i and w in MENORES) else w.capitalize())) for i, w in enumerate(k.split()))
    kn = clave(nombre)
    ciudad = 'Barcelona' if k in BARCELONA_EN_TITULO else CIUDAD.get(kn, CIUDAD.get(k, 'Madrid'))
    if k.endswith('buenos aires'):
        ciudad = 'Buenos Aires'
    return nombre, ciudad

def analizar_nombre(nombre, anio=None):
    """Devuelve (cabecera, ciudad, fecha ISO o parcial, número, página destacada o None, nota)."""
    nfc = unicodedata.normalize('NFC', nombre)
    fix = CORRECCIONES.get(nfc, {})
    if 'fecha' in fix:
        cab = fix['cab']; ciudad = fix.get('ciudad') or cabecera(cab)[1]
        return cab, ciudad, fix['fecha'], fix.get('num', ''), None, fix.get('nota', '')
    base = os.path.splitext(nfc)[0].strip()
    base = re.sub(r'^X ', '', base)                     # marca de lectura en los nombres propios
    nota_extra = []
    m = re.match(r'^(?P<t>.+?)-(?P<d>\d{1,2})-(?P<m>\d{1,2})-(?P<y>\d{4})(?:-n-o-(?P<n>[\d-]+))?(?P<r>\s.*)?$', base)
    if m:                                               # nombre de la Hemeroteca Digital
        cab, ciudad = cabecera(m['t'])
        num = m['n'].replace('-', '.') if m['n'] else ''
        if m['r']:
            nota_extra.append(m['r'].strip(' -'))
        res = [cab, ciudad, f"{m['y']}-{int(m['m']):02d}-{int(m['d']):02d}", num, None, ' · '.join(nota_extra)]
    else:
        m = re.match(r'^(?P<t>.+?)-(?P<m>\d{1,2})-(?P<y>\d{4})$', base)          # solo mes y año
        if m:
            cab, ciudad = cabecera(m['t'])
            if clave(m['t']).endswith('valencia'):
                ciudad = 'Valencia'
            res = [cab, ciudad, f"{m['y']}-{int(m['m']):02d}", '', None, '']
        else:
            m = re.match(r'^(?P<t>.+?)-num-(?P<n>\d+)-(?P<d>\d{1,2})-de-(?P<mes>[a-z]+)-de-(?P<y>\d{4})-\d+$', base)
            if m:
                cab, ciudad = cabecera(m['t'])
                res = [cab, ciudad, f"{m['y']}-{MESES[m['mes']]:02d}-{int(m['d']):02d}", m['n'], None, '']
            else:
                mm = '|'.join(MESES)
                m = re.search(r'(?P<d>\d{1,2}) (?:de )?(?P<mes>' + mm + r')\b(?: (?:de )?(?P<y>\d{4}))?', base, re.I)
                solo_mes = None
                if not m:
                    solo_mes = re.search(r'(?P<mes>' + mm + r') (?:de )?(?P<y>\d{4})', base, re.I)
                    if not solo_mes:
                        raise ValueError('Fecha no reconocida: ' + nombre)
                    m = solo_mes
                titulo = re.sub(r'[\s\-\d]+$', '', base[:m.start()]).strip()
                resto = [p.strip() for p in re.split(r'\s+-\s*|\s*-\s+|\.\s+', base[m.end():]) if p.strip(' .-')]
                pag, num, notas = None, '', []
                for p in resto:
                    p = p.strip(' .-')
                    if clave(p) in CIUDADES:
                        continue
                    mn = re.match(r'^N[úu]m\.?\s*(\d+)$', p, re.I)
                    if mn:
                        num = mn.group(1); continue
                    mp = re.match(r'^(\d+)(?:\s*de\s*\d+)?(?:-\s*(.*))?$', p)
                    if mp and pag is None:
                        pag = int(mp.group(1))
                        if mp.group(2):
                            notas.append(mp.group(2))
                        continue
                    notas.append(p[0].upper() + p[1:])
                cab, ciudad = cabecera(titulo)
                y = m['y'] or (str(anio) if anio else None)
                if not y:
                    raise ValueError('Año no reconocido: ' + nombre)
                fecha = f"{y}-{MESES[m['mes'].lower()]:02d}" + ('' if solo_mes else f"-{int(m['d']):02d}")
                res = [cab, ciudad, fecha, num, pag, ' · '.join(notas)]
    if fix.get('cab'):
        res[0] = fix['cab']; res[1] = fix.get('ciudad') or cabecera(fix['cab'])[1]
    if fix.get('nota'):
        res[5] = ' · '.join(x for x in (fix['nota'], res[5]) if x)
    return tuple(res)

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
    ap.add_argument('--anio', default=None, help='año para los archivos cuyo nombre no lo indica')
    ap.add_argument('--excluir', default='Revistas', help='subcarpetas que no se procesan, separadas por comas')
    a = ap.parse_args()
    a.tema = unicodedata.normalize("NFC", a.tema)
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
                anio_sub = re.search(r'\b(1[89]\d\d)\b', os.path.relpath(raiz, a.carpeta))
                cab, ciudad, fecha, num, pag, nota = analizar_nombre(f, anio_sub.group(1) if anio_sub else a.anio)
            except ValueError as e:
                avisos.append(str(e)); continue
            grupos[(cab, ciudad, fecha)].append(dict(ruta=ruta, nombre=unicodedata.normalize('NFC', f), ciudad=ciudad, num=num,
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
    ajenos = {d['id'] for d in previos}
    nuevos = []
    for (cab, ciudad_g, fecha), fs in sorted(grupos.items(), key=lambda x: (x[0][2], x[0][0])):
        # Número completo: más de una página. Página suelta: una sola página (con su número, si el nombre lo indica).
        completos = sorted([f for f in fs if f['paginas'] > 1], key=lambda f: -f['paginas'])
        sueltas = sorted([f for f in fs if f['paginas'] == 1], key=lambda f: f['pag'] or 0)
        id_ = f"{slug(cab)}-{fecha}" + (f"-{slug(ciudad_g)}" if ciudad_g not in ('Madrid', '') and slug(ciudad_g) not in slug(cab) and cab in ('El Imparcial',) else '')
        if id_ in ajenos:                               # el mismo número ya figura en otro tema
            id_ += '-' + slug(a.tema)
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
