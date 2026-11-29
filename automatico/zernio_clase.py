"""MaesTrials — automatización "clase" de Zernio en cada trial reel recién publicado (decisión de Jose, 29-nov).

Flujo (el mismo que crea la skill automatizacion-zernio-clase en los posts de Zernio):
  comentan la palabra del trial → espera 1 min → ¿sigue la cuenta?
    sí → "Aquí te dejo tu entrada…" [QUIERO MI ENTRADA]
    no se sabe → "¡Hola! Vi tu comentario 👀 ¿Te mando el acceso…?" [¡Sí, mándamelo!]
    no → "vi que no me sigues…" [¡Sí, mándamelo!] → al pulsar vuelve a comprobar
Los trials salen por la API de Meta, no por Zernio: la automatización se ata al id de Instagram
(platformPostId), así que solo se puede crear justo después de publicar. Probado el 29-nov en el trial
18135880147889978 de Cristian: Zernio ve el comentario y manda el DM.
OJO: Instagram solo deja UN DM de respuesta por comentario. Si otra plataforma contesta antes, Zernio falla
("A private reply has already been sent to this comment").

La clave sale de ZERNIO_API_KEY_<CUENTA> (secreto de GitHub o .env) y nunca se imprime.
Uso a mano (trials ya publicados sin automatización):
  MT_CUENTA=cristian python automatico/zernio_clase.py --pendientes [--desde AAAA-MM-DD] [--prueba]
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cuenta  # noqa: E402

API = "https://zernio.com/api/v1"
# Ids de Zernio de cada cuenta (no son secretos; salen del zernio.py de su calendario).
# Una cuenta que no está aquí no lleva automatización.
CUENTAS_ZERNIO = {
    "cristian": {"perfil": "6ade76aa370babb00ccc3f67", "cuenta_ig": "6ade7951a2a0208146d5cca9"},  # @cristianews.ai
}
ESPERA_SEGUNDOS = 60
LINK_CLASE = "https://clase.codigomaestria.com/registro-org"
TEXTO_PREGUNTA = ("¡Hola! Vi tu comentario 👀 ¿Te mando el acceso privado a la clase en vivo "
                  "para crear tu agencia AI y vender servicios AI a empresas en USA?")
BOTON_PREGUNTA = "¡Sí, mándamelo!"
TEXTO_ENTRADA = "Aquí te dejo tu entrada a la clase en vivo!\nHaz click en QUIERO MI ENTRADA"
BOTON_ENTRADA = "QUIERO MI ENTRADA"
TEXTO_NO_SIGUE = "vi que no me sigues, sígueme para que el sistema pueda enviarte tu entrada!"
REINTENTOS_429 = 4
ESPERA_429 = 40   # Zernio permite unas 60 llamadas por minuto


def activa() -> bool:
    return cuenta.NOMBRE in CUENTAS_ZERNIO


def variantes(palabra: str) -> list[str]:
    sin_tilde = palabra.translate(str.maketrans("ÁÉÍÓÚáéíóú", "AEIOUaeiou"))
    return sorted({palabra, palabra.lower(), palabra.upper(), palabra.capitalize(),
                   sin_tilde, sin_tilde.lower(), sin_tilde.upper(), sin_tilde.capitalize()})


def grafo() -> dict:
    """Forma fija de Zernio para "comment to DM" (la comprobación de seguidor va antes del primer mensaje)."""
    regla_no_sigue = [{"id": "not_following", "variable": "contact.isFollower",
                       "operator": "not_equals", "value": "true"}]
    nodos = [
        {"id": "delay", "type": "delay", "config": {"delaySeconds": ESPERA_SEGUNDOS}},
        {"id": "audience", "type": "condition", "config": {"rules": regla_no_sigue}},
        {"id": "gate", "type": "messages.send", "config": {
            "via": "trigger", "unlock": "follow", "text": TEXTO_PREGUNTA, "confirmLabel": BOTON_PREGUNTA}},
        {"id": "decline", "type": "messages.send", "config": {
            "via": "trigger", "text": TEXTO_NO_SIGUE, "confirmLabel": BOTON_PREGUNTA}},
        {"id": "gate_wait", "type": "wait_for_event", "config": {"event": "button_tap"}},
        {"id": "gate_check", "type": "condition", "config": {"rules": regla_no_sigue, "fresh": True}},
        {"id": "nudge", "type": "messages.send", "config": {
            "via": "trigger", "text": TEXTO_NO_SIGUE, "confirmLabel": BOTON_PREGUNTA}},
        {"id": "dm", "type": "messages.send", "config": {
            "via": "trigger", "text": TEXTO_ENTRADA, "linkTracking": True,
            "buttons": [{"type": "url", "title": BOTON_ENTRADA, "url": LINK_CLASE}]}},
    ]
    aristas = [
        ("delay", None, "audience"),
        ("audience", "default", "dm"), ("audience", "unknown", "gate"), ("audience", "not_following", "decline"),
        ("gate", "sent", "gate_wait"), ("decline", "sent", "gate_wait"), ("gate_wait", "tapped", "gate_check"),
        ("gate_check", "default", "dm"), ("gate_check", "unknown", "dm"),
        ("gate_check", "not_following", "nudge"), ("nudge", None, "gate_wait"),
    ]
    edges = [{"id": f"{s}:{h or 'next'}:{t}", "source": s, "target": t, "sourceHandle": h} for s, h, t in aristas]
    return {"nodes": nodos, "edges": edges}


def cuerpo(media_id: str, palabra: str, fecha: str) -> dict:
    ids = CUENTAS_ZERNIO[cuenta.NOMBRE]
    return {
        "name": f"CLASE TRIAL {fecha[8:10]}/{fecha[5:7]} {palabra}",
        "trigger": {
            "type": "comment.keyword", "profileId": ids["perfil"], "accountId": ids["cuenta_ig"],
            "platformPostId": media_id, "postTitle": f"Trial {palabra}",
            "filter": {"left": {"var": "comment.text"}, "op": "matches_text",
                       "right": {"keywords": variantes(palabra), "mode": "word", "typoTolerance": True}},
            "entry": ["delay"],
        },
        "graph": grafo(),
        "limits": {"repeat": {"mode": "once"}},
    }


def _clave() -> str:
    nombre = f"ZERNIO_API_KEY_{cuenta.NOMBRE.upper()}"
    valor = os.environ.get(nombre) or cuenta._leer_dot_env().get(nombre)
    if not valor:
        raise SystemExit(f"Falta {nombre} (secreto de GitHub o .env)")
    return valor


def _llamar(metodo: str, ruta: str, body: dict | None = None) -> dict:
    datos = json.dumps(body).encode() if body is not None else None
    for intento in range(REINTENTOS_429):
        req = urllib.request.Request(API + ruta, data=datos, method=metodo,
                                     headers={"Authorization": f"Bearer {_clave()}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            if e.code == 429 and intento < REINTENTOS_429 - 1:
                print(f"  Zernio pide esperar: {ESPERA_429} s", flush=True)
                time.sleep(ESPERA_429)
                continue
            raise SystemExit(f"Zernio {e.code} en {metodo} {ruta}: {e.read().decode()[:300]}") from None
        except urllib.error.URLError as e:
            raise SystemExit(f"Zernio no responde en {metodo} {ruta}: {e.reason}") from None
    raise SystemExit("Zernio sigue pidiendo esperar")


def crear(media_id: str, palabra: str, fecha: str) -> str:
    """Crea la automatización del trial y devuelve su id. Si algo falla, SystemExit con el motivo."""
    respuesta = _llamar("POST", "/automations", cuerpo(media_id, palabra, fecha))
    auto = respuesta.get("automation", respuesta)
    if not auto.get("id") or auto.get("status") != "active":
        raise SystemExit(f"Zernio no la dejó activa: {json.dumps(auto, ensure_ascii=False)[:300]}")
    return auto["id"]


def pendientes(desde: str, prueba: bool) -> int:
    """Crea la automatización de los trials publicados desde `desde` que aún no la tienen."""
    sys.path.insert(0, str(cuenta.RAIZ / "fase3"))
    import variar  # noqa: E402 — solo aquí: variar importa este módulo
    palabras = {f["archivo"]: f.get("palabra") for f in variar.todas_las_fichas()}
    registro = variar.leer_registro()
    hechas = 0
    for i, p in enumerate(registro):
        if p["publicado_en"][:10] < desde or p.get("zernio_automatizacion"):
            continue
        palabra = palabras.get(p["archivo"])
        if not palabra:
            print(f"SALTO {p['publicacion']}: su ficha no tiene palabra")
            continue
        if prueba:
            print(f"Crearía: {p['publicado_en'][:16]} {p['publicacion']} {palabra}")
            continue
        registro[i] = {**p, "zernio_automatizacion": crear(p["publicacion"], palabra, p["publicado_en"])}
        variar.REGISTRO.write_text(json.dumps(registro, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{p['publicado_en'][:16]} {palabra} → {registro[i]['zernio_automatizacion']}")
        hechas += 1
        time.sleep(1.5)
    print(f"Creadas: {hechas}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    if "--pendientes" not in args or not activa():
        raise SystemExit(f"Uso: MT_CUENTA=<{'|'.join(CUENTAS_ZERNIO)}> python automatico/zernio_clase.py "
                         "--pendientes [--desde AAAA-MM-DD] [--prueba]")
    desde_arg = args[args.index("--desde") + 1] if "--desde" in args else "0000-00-00"
    sys.exit(pendientes(desde_arg, "--prueba" in args))
