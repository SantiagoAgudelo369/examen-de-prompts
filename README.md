# examen-de-prompts

Le pone un examen con casos reales a un prompt y frena el cambio que lo empeora.

Uno arregla una frase del guion de un agente para que conteste mejor una pregunta y, sin darse cuenta, daña otras tres. Se entera cuando un cliente reclama. Esto corre las conversaciones que ya fallaron alguna vez cada vez que el guion cambia.

```bash
python3 examen.py ejemplo/casos.jsonl --prompt ejemplo/guion.md \
  --comando "claude -p --append-system-prompt-file {prompt}" --fijar
```

Sirve con cualquier programa que lea la entrada por stdin y conteste por stdout: Claude, Ollama o un script propio.

## Un caso

```json
{"id": "cancelar", "critico": true, "entrada": "ya no puedo ir mañana, qué hago",
 "espera": {"contiene": ["cancelar|mover|cambiar"], "no_contiene": ["no se puede cancelar"], "max_palabras": 60}}
```

| revisión | pasa si |
|---|---|
| `contiene` | aparece cada una (`a\|b` es una u otra), sin mirar tildes |
| `no_contiene` | no aparece ninguna |
| `json` | contestó un JSON con esos campos, aunque venga con texto alrededor |
| `regex`, `igual`, `max_palabras` | lo que dicen |

## Cuándo frena

Sale con código 1, y sirve como paso antes de publicar, si falla un caso marcado `critico`, si la nota baja de `--minimo` o si es peor que la última guardada con `--fijar`. Dice qué casos se rompieron y cuáles se arreglaron.

- `--vueltas 3` pregunta tres veces y vale la mayoría, porque un modelo no contesta igual dos veces.
- Las respuestas se guardan: repetir el examen sin cambios hace cero llamadas.
- Cada falla nueva que aparece con un cliente entra como una línea más.

Las revisiones son reglas fijas a propósito. Un modelo calificando a otro modelo agrega un segundo error difícil de ver.

## Pruebas

```bash
python3 -m unittest discover -s tests
```

Python 3.11 o más nuevo, sin instalar nada.

Lo escribo con Claude Code: yo defino qué tiene que pasar, lo pruebo y respondo por lo que publico. Licencia MIT.

*English: regression tests for prompts using real cases, provider-agnostic. Fails the build when a critical case breaks or the score drops below the pinned baseline.*
