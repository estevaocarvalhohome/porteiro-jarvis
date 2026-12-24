"""
Add-on: Porteiro — Desafio Falado.
Painel (ingress) + API que e a FONTE UNICA DA VERDADE do cadastro de pessoas
(pergunta / respostas / frase de sucesso / voz) e do cadastro de rostos no
CodeProject.AI.

O daemon do Jarvis (porteiro-auto.py) consome GET /api/pessoas a cada desafio.
"""
import hashlib
import io
import json
import os
import re
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from fastapi import Body, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

# Pillow: aceita foto de celular (PNG/JPG/WEBP/HEIC) em vez de só JPEG.
# pillow-heif (opcional) habilita HEIC/HEIF do iPhone.
try:
    from PIL import Image
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except Exception:
        pass
except Exception:                                     # pragma: no cover
    Image = None

DATA = Path(os.environ.get("PORTEIRO_DATA", "/data"))
DATA.mkdir(parents=True, exist_ok=True)
PESSOAS_FILE = DATA / "pessoas.json"
CACHE = DATA / "cache"
CACHE.mkdir(parents=True, exist_ok=True)
ROSTOS = DATA / "rostos"
ROSTOS.mkdir(parents=True, exist_ok=True)
STATIC = Path(__file__).parent / "static"

DEFAULT = {
    "Henrique": {
        "pergunta": {"texto": "Volte a dizer os antigos juramentos!", "voz": "Charon"},
        "respostas": ["jornada antes do destino"],
        "limiar": 0.6,
        "sucesso": {"texto": "Estas palavras foram aceitas, entre.", "voz": "Charon"},
    }
}

app = FastAPI(title="Porteiro — Desafio Falado")


# ---------------------------------------------------------------- opcoes / HA
def opcoes() -> Dict[str, Any]:
    try:
        return json.loads((DATA / "options.json").read_text())
    except Exception:
        return {}


def token_supervisor() -> Optional[str]:
    # homeassistant_api: true -> o Supervisor injeta SUPERVISOR_TOKEN
    return os.environ.get("SUPERVISOR_TOKEN")


def ha_api(path: str) -> str:
    return "http://supervisor/core/api" + path


# Vozes que NAO sao do Google AI TTS (Gemini): moram na nuvem do HA (Nabu Casa / Azure).
# 'Brian' = en-US-BrianMultilingualNeural — a mesma voz que o Jarvis fala.
VOZES_NUVEM = {"Brian": "en-US-BrianMultilingualNeural"}


def destino_voz(voz: str, engine_padrao: str):
    """-> (engine_id, nome_da_voz). Voz de nuvem vai para tts.home_assistant_cloud."""
    v = (voz or "").strip()
    if v in VOZES_NUVEM:
        return "tts.home_assistant_cloud", VOZES_NUVEM[v]
    return engine_padrao, v


def tts_mp3(texto: str, voz: str = "", engine: str = "") -> bytes:
    """Sintetiza 'texto' no HA e devolve o MP3 (para previa no navegador)."""
    o = opcoes()
    engine = engine or o.get("tts_engine", "tts.google_ai_tts")
    engine, voz = destino_voz(voz, engine)
    tok = token_supervisor()
    if not tok:
        raise HTTPException(500, "SUPERVISOR_TOKEN ausente (homeassistant_api precisa estar ligado)")
    payload: Dict[str, Any] = {"engine_id": engine, "message": texto, "language": "pt-BR"}
    if voz:
        payload["options"] = {"voice": voz}
    r = requests.post(ha_api("/tts_get_url"), json=payload,
                      headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    if r.status_code >= 300:
        raise HTTPException(502, f"tts_get_url falhou: {r.status_code} {r.text[:200]}")
    url = r.json().get("url")
    if not url:
        raise HTTPException(502, "tts_get_url sem url")
    a = requests.get(url, timeout=30)
    if a.status_code >= 300:
        raise HTTPException(502, f"download do TTS falhou: {a.status_code}")
    return a.content


# ---------------------------------------------------------------- armazenamento
def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_") or "pessoa"


def carrega() -> Dict[str, Any]:
    if not PESSOAS_FILE.exists():
        PESSOAS_FILE.write_text(json.dumps(DEFAULT, ensure_ascii=False, indent=2))
    try:
        d = json.loads(PESSOAS_FILE.read_text())
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def salva(d: Dict[str, Any]) -> None:
    PESSOAS_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=2))


def pessoa_norm(nome: str) -> str:
    """Aceita o nome exatamente como o CodeProject.AI devolve (case-insensitive)."""
    d = carrega()
    for k in d:
        if k.lower() == nome.lower().strip():
            return k
    return nome.strip()


# ---------------------------------------------------------------- CodeProject.AI
def cp_url() -> str:
    return opcoes().get("codeproject_url", "http://192.168.15.5:32168").rstrip("/")


def cp_list() -> List[str]:
    try:
        r = requests.post(f"{cp_url()}/v1/vision/face/list", timeout=15)
        return r.json().get("faces", []) or []
    except Exception:
        return []


def cp_register(image_bytes: bytes, nome: str) -> Dict[str, Any]:
    try:
        r = requests.post(f"{cp_url()}/v1/vision/face/register",
                          files={"image": ("foto.jpg", image_bytes, "image/jpeg")},
                          data={"userid": nome}, timeout=60)
        return r.json()
    except Exception as e:
        return {"success": False, "error": str(e)}


def cp_delete(nome: str) -> Dict[str, Any]:
    try:
        r = requests.post(f"{cp_url()}/v1/vision/face/delete",
                          data={"userid": nome}, timeout=30)
        return r.json()
    except Exception as e:
        return {"success": False, "error": str(e)}


def _pasta_fotos(nome: str) -> Path:
    d = ROSTOS / slug(nome)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _para_jpeg(img: bytes):
    """Converte qualquer imagem que o Pillow entenda (JPG/PNG/WEBP/HEIC...) para JPEG.
    -> (bytes|None, erro|None)"""
    if not img:
        return None, "arquivo vazio"
    if img[:3] == b"\xff\xd8\xff":
        return img, None
    if Image is None:
        return None, "Pillow ausente no add-on"
    try:
        im = Image.open(io.BytesIO(img))
        im = im.convert("RGB")
        im.thumbnail((1600, 1600))                    # fotos de celular vêm gigantes
        out = io.BytesIO()
        im.save(out, "JPEG", quality=88)
        return out.getvalue(), None
    except Exception as e:
        return None, f"formato não suportado ({str(e)[:40]})"


def salva_foto(nome: str, img: bytes):
    """Guarda uma COPIA local (sempre JPEG) da foto cadastrada.
    -> (nome_arquivo|None, erro|None)"""
    jpg, erro = _para_jpeg(img)
    if jpg is None:
        return None, erro
    f = _pasta_fotos(nome) / f"{int(time.time() * 1000)}.jpg"
    f.write_bytes(jpg)
    return f.name, None


def snapshot_camera() -> bytes:
    """Foto AGORA do porteiro. Preferência: o daemon do Jarvis (não exige a senha aqui)."""
    o = opcoes()
    base = o.get("daemon_url", "http://192.168.15.5:9999").rstrip("/")
    try:
        r = requests.get(f"{base}/snapshot", timeout=20)
        if r.status_code == 200 and r.content[:3] == b"\xff\xd8\xff":
            return r.content
    except Exception:
        pass
    cbase = o.get("cam_url", "http://192.168.15.230").rstrip("/")
    r = requests.get(f"{cbase}/ISAPI/Streaming/channels/101/picture",
                     auth=requests.auth.HTTPDigestAuth(o.get("cam_user", "admin"), o.get("cam_pass", "")),
                     timeout=15)
    if r.status_code < 300 and r.content[:3] == b"\xff\xd8\xff":
        return r.content
    raise HTTPException(502, "sem snapshot (daemon e câmera falharam) — confira daemon_url / cam_pass")


# ---------------------------------------------------------------- UI + API
@app.get("/")
def home():
    return FileResponse(STATIC / "index.html")


@app.get("/api/saude")
def saude():
    return {"ok": True, "pessoas": list(carrega()), "rostos": cp_list(),
            "supervisor_token": bool(token_supervisor()),
            "with_contenv": any(os.path.exists(p) for p in ("/usr/bin/with-contenv", "/command/with-contenv", "/bin/with-contenv"))}


@app.get("/api/opcoes")
def get_opcoes():
    o = dict(opcoes())
    o.pop("cam_pass", None)          # nunca devolve a senha
    return o


@app.get("/api/pessoas")
def get_pessoas():
    """Fonte unica da verdade — consumida pelo daemon do Jarvis."""
    return JSONResponse(carrega())


@app.put("/api/pessoas/{nome}")
def put_pessoa(nome: str, corpo: Dict[str, Any] = Body(...)):
    d = carrega()
    chave = pessoa_norm(nome)
    d[chave] = corpo
    salva(d)
    return {"ok": True, "pessoa": chave}


@app.delete("/api/pessoas/{nome}")
def del_pessoa(nome: str):
    d = carrega()
    chave = pessoa_norm(nome)
    if chave not in d:
        raise HTTPException(404, "pessoa não encontrada")
    d.pop(chave)
    salva(d)
    return {"ok": True}


@app.get("/api/rostos")
def get_rostos():
    return {"rostos": cp_list()}


@app.post("/api/rostos/{nome}/snapshot")
def rosto_por_snapshot(nome: str):
    """Tira a foto AGORA do porteiro e cadastra o rosto (o jeito fácil)."""
    img = snapshot_camera()
    salva_foto(nome, img)
    return cp_register(img, nome)


@app.post("/api/rostos/{nome}/upload")
async def rosto_por_upload(nome: str, arquivo: UploadFile = File(...)):
    img = await arquivo.read()
    fn, erro = salva_foto(nome, img)
    res = cp_register(img, nome)
    if isinstance(res, dict):
        res["guardada"] = bool(fn)
        if erro:
            res["aviso"] = "foto NAO guardada na galeria: " + erro
    return res


@app.post("/api/rostos/{nome}/foto")
async def rosto_salva_foto(nome: str, arquivo: UploadFile = File(...)):
    """Guarda a foto capturada (o daemon manda aqui as 3 fotos de cada cadastro)."""
    img = await arquivo.read()
    fn, erro = salva_foto(nome, img)
    if not fn:
        raise HTTPException(400, erro or "imagem inválida")
    return {"ok": True, "arquivo": fn}


@app.get("/api/rostos/{nome}/fotos")
def rostos_fotos(nome: str):
    """Lista as fotos guardadas desta pessoa (mais novas primeiro)."""
    d = ROSTOS / slug(nome)
    if not d.exists():
        return {"nome": nome, "fotos": []}
    return {"nome": nome, "fotos": sorted((p.name for p in d.glob("*.jpg")), reverse=True)}


@app.get("/api/rostos/{nome}/fotos/{arquivo}")
def rostos_foto_ver(nome: str, arquivo: str):
    f = ROSTOS / slug(nome) / Path(arquivo).name           # .name evita path traversal
    if not f.exists():
        raise HTTPException(404, "foto não encontrada")
    return FileResponse(f, media_type="image/jpeg")


@app.delete("/api/rostos/{nome}/fotos/{arquivo}")
def rostos_foto_apagar(nome: str, arquivo: str):
    f = ROSTOS / slug(nome) / Path(arquivo).name
    if f.exists():
        f.unlink()
    return {"ok": True}


@app.delete("/api/rostos/{nome}")
def rosto_del(nome: str):
    return cp_delete(nome)


@app.post("/api/rostos/{nome}/testar")
def rosto_testar(nome: str):
    """Testa o reconhecimento com uma foto ao vivo (não cadastra)."""
    img = snapshot_camera()
    try:
        r = requests.post(f"{cp_url()}/v1/vision/face/recognize",
                          files={"image": ("foto.jpg", img, "image/jpeg")},
                          data={"min_confidence": 0.4}, timeout=30)
        return r.json()
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/api/previa")
def previa(corpo: Dict[str, Any] = Body(...)):
    """Devolve o MP3 da fala (pergunta ou sucesso) para ouvir no navegador."""
    texto = (corpo.get("texto") or "").strip()
    if not texto:
        raise HTTPException(400, "texto vazio")
    mp3 = tts_mp3(texto, voz=corpo.get("voz", ""))
    return Response(content=mp3, media_type="audio/mpeg")


@app.post("/api/teste")
def teste(corpo: Dict[str, Any] = Body(default={})):
    """Enfileira um teste; o daemon do Jarvis consome a fila (ele faz polling)."""
    pessoa = corpo.get("pessoa") or next(iter(carrega()), "Henrique")
    enfileira("teste", pessoa)
    return {"ok": True, "fila": len(fila())}


# ------------------------------------------------------- fila de comandos
# O daemon (no PC do Hermes) nao e alcancavel daqui, entao invertemos:
# o add-on ENFILEIRA e o daemon consome. Sem porta nova, sem senha da camera.
def fila() -> List[Dict[str, Any]]:
    try:
        return json.loads((DATA / "comandos.json").read_text())
    except Exception:
        return []


def enfileira(tipo: str, nome: str = "") -> None:
    f = fila()
    f.append({"tipo": tipo, "nome": nome, "ts": time.time()})
    (DATA / "comandos.json").write_text(json.dumps(f, ensure_ascii=False))


@app.post("/api/comandos")
def add_comando(corpo: Dict[str, Any] = Body(default={})):
    """Enfileira um comando solto para o daemon (ex.: {'tipo':'testar'})."""
    tipo = (corpo.get("tipo") or "").strip()
    if not tipo:
        raise HTTPException(400, "informe o tipo (ex.: testar, cadastrar_rosto, teste)")
    enfileira(tipo, corpo.get("nome") or "")
    return {"ok": True, "fila": len(fila())}


@app.get("/api/comandos")
def get_comandos():
    return fila()


@app.post("/api/comandos/consumir")
def consumir_comando():
    f = fila()
    if not f:
        return {}
    cmd = f.pop(0)
    (DATA / "comandos.json").write_text(json.dumps(f, ensure_ascii=False))
    return cmd


@app.post("/api/resultados")
def post_resultado(corpo: Dict[str, Any] = Body(...)):
    try:
        res = json.loads((DATA / "resultados.json").read_text())
    except Exception:
        res = []
    res.append({**corpo, "ts": time.time()})
    (DATA / "resultados.json").write_text(json.dumps(res[-50:], ensure_ascii=False))
    return {"ok": True}


@app.get("/api/resultados")
def get_resultados():
    try:
        return json.loads((DATA / "resultados.json").read_text())
    except Exception:
        return []


@app.post("/api/rostos/{nome}/cadastrar")
def rosto_por_comando(nome: str):
    """Enfileira o cadastro do rosto; o daemon tira as fotos e registra no CodeProject.AI."""
    enfileira("cadastrar_rosto", nome)
    return {"ok": True, "fila": len(fila()), "obs": "o daemon vai tirar 3 fotos e cadastrar; acompanhe os resultados"}


app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")
