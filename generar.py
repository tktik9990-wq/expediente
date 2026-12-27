import asyncio, json, os, random, re, subprocess, datetime, pathlib, socket, time
import requests, edge_tts

# --- Forzar IPv4 (evita timeouts por enrutamiento IPv6 en GitHub Actions) ---
_old_getaddrinfo = socket.getaddrinfo
def _ipv4_only(*args, **kwargs):
    return [r for r in _old_getaddrinfo(*args, **kwargs) if r[0] == socket.AF_INET]
socket.getaddrinfo = _ipv4_only

# --- Limpieza de secrets (evita InvalidHeader por '\n' al pegarlos en GitHub) ---
for _k in ("GEMINI_API_KEY", "PIXABAY_API_KEY"):
    if _k in os.environ:
        os.environ[_k] = os.environ[_k].strip()
        if "\n" in os.environ[_k] or "\r" in os.environ[_k]:
            raise SystemExit(f"{_k} contiene un salto de línea tras strip()")

VOZ = "es-ES-AlvaroNeural"
MODELO = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
UA = {"User-Agent": "historias-terror/1.0"}
OUT, TMP = pathlib.Path("public"), pathlib.Path("tmp")

def run(*a): subprocess.run(a, check=True)
def dur(f):
    return float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",str(f)]))

def elegir_tema():
    usados = pathlib.Path("usados.txt")
    hechos = set(usados.read_text("utf-8").splitlines()) if usados.exists() else set()
    for t in pathlib.Path("temas.txt").read_text("utf-8").splitlines():
        t = t.strip()
        if not t or t in hechos: continue
        r = requests.get("https://es.wikipedia.org/w/api.php", headers=UA, timeout=30, params={
            "action":"query","prop":"extracts","explaintext":1,"redirects":1,"titles":t,"format":"json"}).json()
        texto = next(iter(r["query"]["pages"].values())).get("extract","")
        if len(texto) > 1500: return t, texto[:5000]
        print("Tema sin artículo suficiente:", t)
    raise SystemExit("No quedan temas: añade más a temas.txt")

def guion(texto):
    prompt = f"""Escribe en español de España el guion de un TikTok de terror de 70-90 segundos.
Usa SOLO hechos del texto. No inventes nombres, fechas, diálogos ni sucesos. Si algo es teoría o leyenda, dilo así.
Sin detalles gore y con respeto a las víctimas.
Empieza con un gancho inquietante. Sube la tensión y deja la clave para el final.
NO digas ni insinúes que es real: eso se añade después.
Devuelve JSON: {{"frases":[{{"texto":"máximo 12 palabras","pausa":0.3,"clave":"una palabra del texto"}}],
"busquedas":["6 búsquedas en inglés de vídeos de stock oscuros"],"descripcion":"intrigante, sin revelar, con hashtags"}}
pausa va de 0.2 a 1.5 segundos; usa las largas antes de los giros.

TEXTO:
{texto}"""
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{MODELO}:generateContent",
        headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]}, timeout=300,
        json={"contents":[{"parts":[{"text":prompt}]}],"generationConfig":{"responseMimeType":"application/json"}})
    r.raise_for_status()
    return json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])

def guion_con_reintento(texto, intentos=5):
    for i in range(intentos):
        try:
            return guion(texto)
        except requests.exceptions.HTTPError as e:
            if e.response is not None and e.response.status_code in (429, 500, 502, 503, 504) and i < intentos - 1:
                wait = min(2 ** i + random.uniform(0, 1), 30)
                print(f"HTTP {e.response.status_code}, reintentando en {wait:.1f}s ({i+1}/{intentos})...")
                time.sleep(wait)
            else:
                raise
        except (requests.exceptions.ReadTimeout, requests.exceptions.ConnectionError) as e:
            if i == intentos - 1:
                raise
            wait = min(2 ** i + random.uniform(0, 1), 30)
            print(f"Error de red, reintentando en {wait:.1f}s ({i+1}/{intentos})... {e}")
            time.sleep(wait)

async def voz(frases):
    partes = []
    for i, f in enumerate(frases):
        mp3, wav = TMP/f"{i}.mp3", TMP/f"{i}.wav"
        await edge_tts.Communicate(f["texto"], VOZ, rate="-8%", pitch="-8Hz").save(str(mp3))
        run("ffmpeg","-y","-loglevel","error","-i",str(mp3),"-af",f"apad=pad_dur={float(f['pausa'])}","-ar","44100","-ac","2",str(wav))
        partes.append(wav); f["dur"] = dur(wav)
    (TMP/"audio.txt").write_text("".join(f"file '{p.name}'\n" for p in partes))
    run("ffmpeg","-y","-loglevel","error","-f","concat","-i",str(TMP/"audio.txt"),str(TMP/"voz.wav"))

def t(s):
    cs = round(s*100)
    return f"{cs//360000}:{cs//6000%60:02}:{cs//100%60:02}.{cs%100:02}"

def subtitulos(frases):
    ass = """[Script Info]
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,BackColour,Bold,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV
Style: N,DejaVu Sans,82,&H00FFFFFF,&H00000000,&H80000000,-1,1,6,3,5,90,90,0
Style: FIN,DejaVu Sans,110,&H000000E6,&H00FFFFFF,&H00000000,-1,1,5,0,5,80,80,0

[Events]
Format: Layer,Start,End,Style,Text
"""
    ini = 0
    for f in frases:
        txt = re.sub(r"[{}\\\n]", " ", f["texto"]).upper()
        clave = str(f.get("clave","")).upper().strip()
        if clave: txt = txt.replace(clave, r"{\c&H0000E6&}" + clave + r"{\c&HFFFFFF&}", 1)
        estilo = "FIN" if f.get("fin") else "N"
        ass += f"Dialogue: 0,{t(ini)},{t(ini+f['dur'])},{estilo},{{\\fad(120,80)}}{txt}\n"
        ini += f["dur"]
    (TMP/"subs.ass").write_text(ass, "utf-8")
    return ini

def fondos(busquedas, total):
    n = len(busquedas); trozo = total/n + 0.1; lista = ""
    for i, q in enumerate(busquedas):
        r = requests.get("https://pixabay.com/api/videos/", timeout=30,
            params={"key":os.environ["PIXABAY_API_KEY"],"q":q[:100],"per_page":10,"safesearch":"true"})
        r.raise_for_status()
        vids = r.json().get("hits",[])
        clip = TMP/f"f{i}.mp4"
        if vids:
            v = random.choice(vids)["videos"]
            url = v["large"]["url"] or v["medium"]["url"]
            (TMP/f"o{i}.mp4").write_bytes(requests.get(url, timeout=120).content)
            entrada = ["-stream_loop","-1","-i",str(TMP/f"o{i}.mp4")]
        else:
            entrada = ["-f","lavfi","-i","color=black:s=1080x1920"]
        run("ffmpeg","-y","-loglevel","error",*entrada,"-t",f"{trozo:.2f}","-an","-vf",
            "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,"
            "eq=saturation=0.25:brightness=-0.18:contrast=1.2,colorbalance=rs=0.15:rm=0.08,vignette,format=yuv420p",
            "-c:v","libx264","-preset","veryfast",str(clip))
        lista += f"file '{clip.name}'\n"
    (TMP/"video.txt").write_text(lista)

def montar(total, salida):
    run("ffmpeg","-y","-loglevel","error","-f","concat","-i",str(TMP/"video.txt"),"-i",str(TMP/"voz.wav"),
        "-f","lavfi","-i","anoisesrc=color=brown:amplitude=0.25","-f","lavfi","-i","sine=frequency=55",
        "-filter_complex",f"[0:v]ass={TMP}/subs.ass[v];[2:a]volume=0.25[r];[3:a]volume=0.15,tremolo=f=1:d=0.8[s];"
        "[1:a][r][s]amix=inputs=3:duration=first:normalize=0,alimiter[a]",
        "-map","[v]","-map","[a]","-t",f"{total:.2f}","-c:v","libx264","-preset","veryfast","-crf","23",
        "-c:a","aac","-movflags","+faststart",str(salida))

def main():
    OUT.mkdir(exist_ok=True); TMP.mkdir(exist_ok=True)
    tema, texto = elegir_tema()
    g = guion_con_reintento(texto)
    frases = g["frases"] + [
        {"texto":"Y lo peor de todo...","pausa":1.5,"clave":"peor"},
        {"texto":"Esta historia es real.","pausa":2.0,"fin":True}]
    asyncio.run(voz(frases))
    total = subtitulos(frases)
    fondos(g["busquedas"][:6], total)
    nombre = f"{datetime.date.today()}.mp4"
    montar(total, OUT/nombre)
    meta = {"tema":tema,"archivo":nombre,"descripcion":g["descripcion"]}
    pathlib.Path("meta.json").write_text(json.dumps(meta, ensure_ascii=False), "utf-8")
    with open("usados.txt","a",encoding="utf-8") as f: f.write(tema+"\n")

if __name__ == "__main__": main()
