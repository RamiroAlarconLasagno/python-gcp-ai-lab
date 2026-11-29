<!-- docs/evidencia/b3/fallos/judge-pilot.md -->
# Fallos: judge-pilot

- Corrida: 2026-11-28T23:55:23Z; juez: gemini-4-hydrogen; rúbrica: judge_v1.
- Un fallo es una métrica con puntaje 0. Los errores del juez van aparte: no son puntajes.

## Métricas en 0 (1)

### rag-09 cand_a (gemini-3.1-flash-lite)

- Pregunta: ¿Puedo reprogramar la entrega sin pagar?

Respuesta evaluada:

````
Sí, podés reprogramar la entrega una vez sin costo, eligiendo un día hábil dentro de los 5 días siguientes al primer intento. Cualquier reprogramación adicional se cobrará como un envío nuevo.
````

- **completeness = 0**: Se omitió que los 5 días siguientes al primer intento son días hábiles; Se generalizó 'una segunda reprogramación' a 'cualquier reprogramación adicional'; Se omitió que el cobro como envío nuevo corresponde a 'zona local'. La respuesta omite los calificadores de plazo y alcance del contexto ('días hábiles' y 'de zona local') y generaliza el límite de la segunda reprogramación.

## Errores del juez (0; sin puntaje)


## Salteados (0)
