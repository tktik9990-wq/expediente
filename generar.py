import datetime, json, os, pathlib, shutil, socket, subprocess, sys, time
import requests

# IPv4 solo (evita timeouts en GitHub Actions)
_old = socket.getaddrinfo
socket.getaddrinfo = lambda *a, **k: [r for r in _old(*a, **k) if r[0] == socket.AF_INET]

MODELO = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
UA = {"User-Agent": "expediente-abierto/1.0"}
CANAL, OUT = pathlib.Path(os.getenv("CANAL", "canal")), pathlib.Path("public")
LUGARES = ["nevado", "montana", "bosque", "oceano", "isla", "playa", "desierto", "rio", "selva",
           "ciudad", "calle", "barrio", "cueva", "mina", "biblioteca", "museo", "templo", "rancho",
           "sala", "oficina-ejecutiva", "casa-abuela-pasillo", "casa-abuela-recamara", "casa-abuela-fachada"]
CLIMAS = ["lluvia", "nieve", "tormenta", "niebla", "viento"]


def lineas(nombre):
    p = pathlib.Path(nombre)
    return [l.strip() for l in p.read_text("utf-8-sig").splitlines() if l.strip()] if p.exists() else []


def elegir_tema():
    hechos = set(lineas("usados.txt"))
    for tema in lineas("temas.txt"):
        if tema in hechos:
            continue
        r = requests.get("https://es.wikipedia.org/w/api.php", headers=UA, timeout=30, params={
            "action": "query", "prop": "extracts", "explaintext": 1,
            "redirects": 1, "titles": tema, "format": "json"})
        r.raise_for_status()
        texto = next(iter(r.json()["query"]["pages"].values())).get("extract", "")
        if len(texto) > 1500:
            return tema, texto[:12000]
        print("Sin artículo suficiente:", tema)
    sys.exit("No quedan temas: añade más a temas.txt")


def pedir_guion(texto, numero):
    prompt = f"""Eres El Archivero, narrador de la cuenta de TikTok "Expediente Abierto".
Hablas en español de España, seco y concreto, con ironía fría. Tuteas al espectador.
Prohibidas las frases hechas ("prepárate", "no vas a creer").
Escribe el expediente número {numero}: 12 a 16 frases, 45 a 60 segundos. Cada frase, máximo 12 palabras.
Usa SOLO hechos del texto. No inventes nombres, fechas ni diálogos. Si algo es teoría o leyenda, dilo.
Solo sucesos reales documentados. Si el tema es ficción o una leyenda sin hecho real, pon "real": false.
Sin gore y con respeto a las víctimas. La primera frase dura menos de 10 palabras y es el detalle
más impactante y concreto: tiene que frenar a quien está pasando vídeos. Cuéntalo como el tráiler
de una película: presente, frases cortas y tensión creciente.
Estructura de suspense:
1. Gancho: una contradicción imposible pero cierta. Nada de presentaciones ni fechas.
2. Cada 3 o 4 frases abre una incógnita nueva antes de cerrar la anterior.
3. Alterna frases muy cortas. Usa "pero" y "hasta que" para girar la historia.
4. A mitad, una pregunta directa al espectador que le obligue a elegir una teoría.
5. La penúltima frase es el dato más perturbador; la última deja una duda que sigue abierta de verdad.
No prometas nada que el texto no cumpla.
En 3 frases clave pon un "rotulo" de 1 a 3 palabras en mayúsculas; en el resto, vacío.

En "personas" indica quién se ve en esa frase: casi todas deben tener "protagonista" o "varias".
Para cada frase elige el lugar 3D que mejor la ilustre, solo de esta lista: {", ".join(LUGARES)}.
No cambies de lugar en cada frase: repítelo mientras la historia siga allí.
Devuelve solo JSON:
{{"frases": [{{"texto": "máximo 14 palabras", "lugar": "uno de la lista",
"clima": "uno de {CLIMAS} o vacío",
"personas": "ninguna, protagonista o varias", "rotulo": ""}}], "real": true,
"descripcion": "intrigante, sin desvelar el final, con hashtags"}}

TEXTO:
{texto}"""
    g = gemini(prompt)
    if not g.get("real"):
        return g
    revision = gemini(f"""Comprueba este guion frase a frase contra el TEXTO.
Corrige o elimina todo dato que el TEXTO no respalde o que exagere. Una teoría debe sonar a teoría.
No añadas datos nuevos. Conserva el formato JSON y el resto de campos.

GUION:
{json.dumps(g, ensure_ascii=False)}

TEXTO:
{texto}""")
    if len(revision["frases"]) < 8 or not all(f.get("texto") for f in revision["frases"]) or not revision["descripcion"]:
        raise ValueError("Guion incompleto")
    revision["real"] = True
    return revision


def gemini(prompt):
    r = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODELO}:generateContent",
        headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"].strip()}, timeout=300,
        json={"contents": [{"parts": [{"text": prompt}]}],
              "generationConfig": {"responseMimeType": "application/json"}})
    if not r.ok:
        raise RuntimeError(f"Gemini HTTP {r.status_code}: {r.text[:500]}")
    return json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])


def guion(texto, numero):
    for intento in range(5):
        try:
            return pedir_guion(texto, numero)
        except Exception as e:
            print(f"Fallo del guion ({intento + 1}/5): {e}")
            time.sleep(15 * (intento + 1))
    sys.exit("No se pudo generar el guion")


def escribir(g, numero, estilo):
    escenas, lugar = [], "bosque"
    for f in g["frases"]:
        if f.get("lugar") in LUGARES:
            lugar = f["lugar"]
        quien = f.get("personas")
        amb = {"nombre": lugar, "hora": "noche", "publico": "normal" if quien == "varias" else "vacio"}
        if f.get("clima") in CLIMAS:
            amb["clima"] = f["clima"]
        if quien in ("protagonista", "varias"):
            amb["persona"] = True
        plano = "persona" if quien == "protagonista" else "general"
        escena = {"say": f["texto"], "ambiente": amb, "plano": plano}
        if f.get("rotulo"):
            escena["rotulo"] = f["rotulo"]
        escenas.append(escena)
    escenas.append({"type": "cta", "pide": "comenta", "palabra": "TEORIA",
                    "say": f"Expediente {numero}, abierto. Comenta tu teoría."})
    video = {"estilo": estilo, "voice": "em_alex", "music": "ballad", "scenes": escenas}
    (CANAL / "guiones" / "expediente.mjs").write_text(
        "export default " + json.dumps(video, ensure_ascii=False, indent=2) + ";\n", "utf-8")


def renderizar():
    return subprocess.run([shutil.which("npx"), "morfeo", "render", "expediente"], cwd=CANAL).returncode == 0


def main():
    while True:
        tema, texto = elegir_tema()
        numero = len(lineas("usados.txt")) + 1
        print("Tema:", tema)
        g = guion(texto, numero)
        if g.get("real"):
            break
        print("No es un suceso real, lo salto:", tema)
        pathlib.Path("usados.txt").write_text("\n".join(lineas("usados.txt") + [tema]) + "\n", "utf-8")

    escribir(g, numero, "terror")
    if not renderizar():
        print("Falló con el estilo terror, pruebo con historia")
        escribir(g, numero, "historia")
        if not renderizar():
            sys.exit("Morfeo no pudo renderizar: mira el error de arriba")

    videos = sorted((CANAL / "salida").glob("*.mp4"), key=lambda p: p.stat().st_mtime)
    if not videos:
        sys.exit("No hay ningún mp4 en canal/salida")
    OUT.mkdir(exist_ok=True)
    nombre = f"{datetime.datetime.now():%Y-%m-%d-%H%M}.mp4"
    shutil.copy(videos[-1], OUT / nombre)
    meta = {"tema": tema, "archivo": nombre, "descripcion": g["descripcion"]}
    pathlib.Path("meta.json").write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
    pathlib.Path("usados.txt").write_text("\n".join(lineas("usados.txt") + [tema]) + "\n", "utf-8")


if __name__ == "__main__":
    main()
