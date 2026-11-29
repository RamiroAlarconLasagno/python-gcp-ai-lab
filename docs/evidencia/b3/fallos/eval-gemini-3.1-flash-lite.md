<!-- docs/evidencia/b3/fallos/eval-gemini-3.1-flash-lite.md -->
# Fallos: eval-gemini-3.1-flash-lite

- Corrida: 2026-11-24T16:20:42Z; modelo: gemini-3.1-flash-lite.
- Recalculado sin red con las respuestas guardadas y el banco actual; el reporte original no cambia.

- Casos con algún fallo: 1 de 42.
- Resultado distinto al de la corrida: rag-09 (en la corrida: True; con el banco actual: False).
- Casos del banco actual que esta corrida no tiene: rag-35, agent-09, agent-10.

## rag-09 (answerable)

- Pregunta: ¿Puedo reprogramar la entrega sin pagar?
- Fragmentos recuperados:
  1. entregas-e-intentos / Horario y requisitos de entrega (similitud no registrada; orden alfabético)
  2. entregas-e-intentos / Intentos de entrega (similitud no registrada; orden alfabético)
  3. entregas-e-intentos / Paquete no entregado (similitud no registrada; orden alfabético)
  4. entregas-e-intentos / Reprogramación (similitud no registrada; orden alfabético)

Respuesta textual:

````
Sí, podés reprogramar la entrega una vez sin costo, eligiendo un día hábil dentro de los 5 días siguientes al primer intento. Cualquier reprogramación adicional se cobrará como un envío nuevo.
````

- Fuentes: entregas-e-intentos / Reprogramación

Contra qué se comparó:

- Documento esperado: `entregas-e-intentos`
- Grupos de must_contain: una vez / 1 vez / una sola / primera; habiles

Comprobaciones que fallaron:

- **grupo habiles**: falta el grupo habiles
