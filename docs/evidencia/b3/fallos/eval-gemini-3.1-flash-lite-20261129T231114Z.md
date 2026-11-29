<!-- docs/evidencia/b3/fallos/eval-gemini-3.1-flash-lite-20261129T231114Z.md -->
# Fallos: eval-gemini-3.1-flash-lite-20261129T231114Z

- Corrida: 2026-11-29T23:11:14Z; modelo: gemini-3.1-flash-lite.
- Recalculado sin red con las respuestas guardadas y el banco actual; el reporte original no cambia.

- Casos con algún fallo: 1 de 45.
- Resultado distinto al de la corrida: ninguno.
- Casos del banco actual que esta corrida no tiene: ninguno.

## rag-35 (partial)

- Pregunta: ¿Cuántos intentos de entrega hacen y cuál es el teléfono para reprogramar?
- Fragmentos recuperados:
  1. entregas-e-intentos / Intentos de entrega (similitud 0.8315)
  2. entregas-e-intentos / Reprogramación (similitud 0.8073)
  3. entregas-e-intentos / Paquete no entregado (similitud 0.7455)
  4. entregas-e-intentos / Horario y requisitos de entrega (similitud 0.7323)

Respuesta textual:

````
No hay información suficiente.
````

Contra qué se comparó:

- Documento esperado: `entregas-e-intentos`
- Grupos de must_contain: 2 / dos; no hay informacion / no tengo informacion / no esta disponible / no disponible / no se especifica / no especifica / no se indica / no indica / no se menciona / no menciona / no figura / no cuento con / no dispongo / no se encuentra / no incluye

Comprobaciones que fallaron:

- **respondió**: respondió "No hay información suficiente."
- **cita el documento esperado entregas-e-intentos**: citó: ninguno
- **grupo 2 / dos**: falta el grupo 2 / dos
