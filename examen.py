#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Le pone un examen a un prompt con casos reales y no deja pasar un cambio que empeora. Solo librería estándar.

    examen.py casos.jsonl --prompt guion.md --comando "claude -p --append-system-prompt-file {prompt}"
    examen.py casos.jsonl --prompt guion.md --comando "ollama run llama3.2" --fijar

Cada caso es una línea JSON con lo que alguien escribió y lo que la respuesta tiene que cumplir:
    {"id": "cancelar", "entrada": "ya no puedo ir mañana", "critico": true,
     "espera": {"contiene": ["enlace|link"], "no_contiene": ["no se puede"], "max_palabras": 60}}

Revisiones: contiene, no_contiene, regex, json (campos iguales), max_palabras, igual. En 'contiene', la barra es 'o'.
El comando recibe la entrada por stdin y contesta por stdout; {prompt} se cambia por la ruta. Si el comando no usa {prompt},
el texto del prompt va antes de la entrada.

Sale 1 si falla un caso crítico, si la nota baja del mínimo o si es peor que la última fijada con --fijar.
"""
import argparse
import hashlib
import json
import re
import shlex
import subprocess
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def plano(t):
    t = unicodedata.normalize("NFD", t.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _json_de(t):
    """El primer objeto JSON del texto, aunque venga con explicación o entre comillas de código."""
    for m in re.finditer(r"\{", t):
        try:
            return json.JSONDecoder().raw_decode(t[m.start():])[0]
        except ValueError:
            continue
    return None


def revisar(respuesta, espera):
    """Lista de lo que no cumple. Vacía si pasó."""
    r, mal = plano(respuesta), []
    desconocidas = set(espera) - {"contiene", "no_contiene", "regex", "json", "max_palabras", "igual"}
    if desconocidas:
        raise ValueError(f"revisión desconocida: {sorted(desconocidas)}")
    for x in espera.get("contiene", []):
        if not any(plano(o).strip() in r for o in x.split("|")):
            mal.append(f"no dice {x!r}")
    for x in espera.get("no_contiene", []):
        dicho = [o for o in x.split("|") if plano(o).strip() in r]
        if dicho:
            mal.append(f"dice {dicho[0]!r}")
    if "regex" in espera and not re.search(espera["regex"], respuesta, re.I | re.S):
        mal.append(f"no cumple la forma {espera['regex']!r}")
    if "igual" in espera and plano(espera["igual"]).strip() != r.strip():
        mal.append(f"no es igual a {espera['igual']!r}")
    if "max_palabras" in espera and len(respuesta.split()) > espera["max_palabras"]:
        mal.append(f"{len(respuesta.split())} palabras, máximo {espera['max_palabras']}")
    if "json" in espera:
        d = _json_de(respuesta)
        if not isinstance(d, dict):
            mal.append("no contestó un JSON")
        else:
            mal += [f"{k}={d.get(k)!r}, debía ser {v!r}" for k, v in espera["json"].items() if d.get(k) != v]
    return mal


def leer_casos(ruta):
    casos = [json.loads(x) for x in Path(ruta).read_text(encoding="utf-8").splitlines() if x.strip()]
    ids = [c["id"] for c in casos]
    repes = sorted({i for i in ids if ids.count(i) > 1})
    if repes:
        raise ValueError(f"casos con el mismo id: {repes}")
    return casos


class Motor:
    """Corre el comando y guarda cada respuesta: repetir el examen sin cambios no gasta nada."""

    def __init__(self, comando, prompt, cache=None, limite=120):
        self.texto = Path(prompt).read_text(encoding="utf-8")
        self.en_comando = "{prompt}" in comando
        self.orden = [x.replace("{prompt}", str(prompt)) for x in shlex.split(comando)]
        self.comando, self.cache, self.limite, self.llamadas = comando, Path(cache) if cache else None, limite, 0

    def contestar(self, entrada, vuelta=0):
        k = hashlib.sha256(json.dumps([self.comando, self.texto, entrada, vuelta]).encode()).hexdigest()[:32]
        guardado = self.cache / f"{k}.txt" if self.cache else None
        if guardado and guardado.exists():
            return guardado.read_text(encoding="utf-8")
        self.llamadas += 1
        p = subprocess.run(self.orden, input=entrada if self.en_comando else f"{self.texto}\n\n{entrada}",
                           capture_output=True, text=True, timeout=self.limite)
        if p.returncode:
            raise RuntimeError(f"el comando salió {p.returncode}: {p.stderr.strip()[:200]}")
        if guardado:
            self.cache.mkdir(parents=True, exist_ok=True)
            guardado.write_text(p.stdout, encoding="utf-8")
        return p.stdout


def examinar(casos, motor, vueltas=1, hilos=4):
    """Con varias vueltas, el caso pasa si pasa en la mayoría: un modelo no contesta igual dos veces."""
    def uno(c):
        fallas = []
        for v in range(vueltas):
            try:
                mal = revisar(motor.contestar(c["entrada"], v), c["espera"])
            except (RuntimeError, subprocess.TimeoutExpired) as e:
                mal = [f"sin respuesta: {e}"]
            if mal:
                fallas.append(mal)
        return {"id": c["id"], "paso": len(fallas) * 2 < vueltas, "critico": bool(c.get("critico")),
                "bien": vueltas - len(fallas), "vueltas": vueltas, "por_que": fallas[0] if fallas else []}
    with ThreadPoolExecutor(hilos) as ex:
        return list(ex.map(uno, casos))


def veredicto(res, minimo=0.0, anterior=None):
    """(se puede publicar, razones, cambios)"""
    nota = sum(x["paso"] for x in res) / len(res) if res else 0.0
    razones = [f"falló el caso crítico {x['id']}" for x in res if x["critico"] and not x["paso"]]
    if nota < minimo:
        razones.append(f"nota {nota:.0%}, mínimo {minimo:.0%}")
    antes = (anterior or {}).get("casos", {})
    rotos = [x["id"] for x in res if antes.get(x["id"]) and not x["paso"]]
    arreglados = [x["id"] for x in res if antes.get(x["id"]) is False and x["paso"]]
    comunes = [x for x in res if x["id"] in antes]
    if sum(x["paso"] for x in comunes) < sum(antes[x["id"]] for x in comunes):
        razones.append("peor que la versión fijada")
    return not razones, razones, {"nota": nota, "rotos": rotos, "arreglados": arreglados}


def main(argv=None):
    a = argparse.ArgumentParser(description="Examen con casos reales para un prompt")
    a.add_argument("casos")
    a.add_argument("--prompt", required=True)
    a.add_argument("--comando", required=True)
    a.add_argument("--vueltas", type=int, default=1)
    a.add_argument("--hilos", type=int, default=4)
    a.add_argument("--minimo", type=float, default=0.9)
    a.add_argument("--cache", default=".examen")
    a.add_argument("--nota", default="nota.json", help="archivo con la nota fijada")
    a.add_argument("--fijar", action="store_true", help="si pasa, guarda esta nota como la que hay que igualar")
    o = a.parse_args(argv)
    motor = Motor(o.comando, o.prompt, o.cache)
    res = examinar(leer_casos(o.casos), motor, o.vueltas, o.hilos)
    ruta = Path(o.nota)
    anterior = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else None
    pasa, razones, c = veredicto(res, o.minimo, anterior)
    for x in res:
        if not x["paso"]:
            print(f"MAL  {x['id']}{' (crítico)' if x['critico'] else ''}: {'; '.join(x['por_que'])}")
    print(f"{sum(x['paso'] for x in res)} de {len(res)} ({c['nota']:.0%}), {motor.llamadas} llamadas")
    for titulo, ids in (("se rompieron", c["rotos"]), ("se arreglaron", c["arreglados"])):
        if ids:
            print(f"{titulo}: {', '.join(ids)}")
    print("SE PUEDE PUBLICAR" if pasa else "NO PUBLICAR: " + "; ".join(razones))
    if pasa and o.fijar:
        ruta.write_text(json.dumps({"nota": round(c["nota"], 4), "casos": {x["id"]: x["paso"] for x in res}}, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if pasa else 1


if __name__ == "__main__":
    sys.exit(main())
