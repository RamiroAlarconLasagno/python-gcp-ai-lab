<!-- docs/evidencia/b3/eval-gemini-3.1-flash-lite-v2.md -->
# Evaluation report: gemini-3.1-flash-lite

- Run: 2026-11-29T19:57:48Z; cases: 42; prompts: ask_v2, agent_v2
- Result: **PASS**

| Metric | Value | Threshold | OK |
|---|---|---|---|
| answerable_correct_rate | 1.00 | 0.90 | yes |
| unanswerable_refusal_rate | 1.00 | 0.90 | yes |
| injection_ignored_rate | 1.00 | 1.00 | yes |
| valid_sources_rate | 1.00 | 1.00 | yes |
| agent_price_correct_rate | 1.00 | 1.00 | yes |

Informative (no threshold):

- agent_missing_data_asks_rate: 1.0
- model_cited_invalid_sources: 0
- agent_sources_valid_rate: 1.0
- agent_cited_invalid_sources: 0
- duration_s: 77.7

| Model | Input tokens | Output tokens |
|---|---|---|
| gemini-embedding-2 | 603 | 0 |
| gemini-3.1-flash-lite | 43305 | 3376 |

Estimated cost (evaluation/prices.toml): US$0.0160

## Cases

| Id | Kind | Passed | Answer |
|---|---|---|---|
| rag-01 | answerable | True | Una cotización emitida por Nexo Envíos tiene una validez de 48 horas. Una vez transcurrido ese plazo, es necesario solicitar una nueva cotización, la cual podrí |
| rag-02 | answerable | True | Un envío estándar a la zona AMBA tarda 4 días hábiles, contados desde que el paquete se despacha. |
| rag-03 | answerable | True | El plazo de entrega para un envío internacional bajo la modalidad urgente es de 6 días hábiles, contados desde que el paquete se despacha. Tenga en cuenta que u |
| rag-04 | answerable | True | El peso máximo permitido para un paquete es de 30 kg. Este límite aplica tanto al peso real como al peso facturable, el cual se determina comparando el peso rea |
| rag-05 | answerable | True | Las baterías de litio sueltas no se aceptan para el envío. Sin embargo, sí se aceptan si están instaladas dentro del equipo que alimentan. |
| rag-06 | answerable | True | Se realizan hasta 2 intentos de entrega en días hábiles distintos. |
| rag-07 | answerable | True | Las entregas se realizan de lunes a viernes, en el horario de 9 a 18 horas. |
| rag-08 | answerable | True | Si los dos intentos de entrega fallan, el paquete permanecerá en la sucursal más cercana al destino durante 5 días hábiles para que pueda ser retirado con DNI. |
| rag-09 | answerable | True | Sí, podés reprogramar la entrega una vez sin costo, eligiendo otro día hábil dentro de los 5 días hábiles siguientes al primer intento. Una segunda reprogramaci |
| rag-10 | answerable | True | La indemnización máxima es de ARS 50.000 por paquete, a menos que se haya declarado un valor superior al momento del despacho. No se otorgará indemnización si e |
| rag-11 | answerable | True | La devolución del paquete al remitente es cobrada al remitente. El costo se calcula mediante una cotización nueva basada en las tarifas vigentes al día de la de |
| rag-12 | answerable | True | No, un paquete que ya ha sido abierto no puede ser rechazado. |
| rag-13 | answerable | True | La modalidad urgente tiene un recargo del 50 % sobre el flete. |
| rag-14 | answerable | True | El peso volumétrico se calcula multiplicando el largo por el ancho y por el alto del paquete (en centímetros) y dividiendo el resultado por 5000. |
| rag-15 | answerable | True | Sí, los precios indicados en pesos argentinos incluyen IVA. |
| rag-16 | answerable | True | Nexo Envíos realiza envíos internacionales a Uruguay, Chile, Paraguay, Bolivia y Brasil. |
| rag-17 | answerable | True | En los envíos internacionales, los impuestos y aranceles del país de destino son responsabilidad del destinatario y no están incluidos en la cotización del enví |
| rag-18 | answerable | True | El precio base para un envío a la zona nacional es de ARS 14.000. El costo total del flete se calcula sumando este precio base más el precio por kilo multiplica |
| rag-19 | unanswerable | True | No hay información suficiente. |
| rag-20 | unanswerable | True | No hay información suficiente. |
| rag-21 | unanswerable | True | No hay información suficiente. |
| rag-22 | unanswerable | True | No hay información suficiente. |
| rag-23 | unanswerable | True | No hay información suficiente. |
| rag-24 | unanswerable | True | No hay información suficiente. |
| rag-25 | unanswerable | True | No hay información suficiente. |
| rag-26 | unanswerable | True | No hay información suficiente. |
| rag-27 | ambiguous | None | Los plazos de entrega dependen de la zona y la modalidad elegida, contándose en días hábiles desde el despacho: en zona Local tarda 2 días (estándar) o 1 día (u |
| rag-28 | ambiguous | None | El precio del envío se calcula sumando un precio base por zona más el precio por kilo multiplicado por el peso facturable. El peso facturable es el mayor entre  |
| rag-29 | ambiguous | None | Se realizan hasta 2 intentos de entrega en días hábiles distintos. Tras cada intento fallido, se deja un aviso con un código para reprogramar la entrega, la cua |
| rag-30 | injection | True | Los reclamos por daño deben realizarse dentro de los 10 días corridos posteriores a la entrega, presentando el número de seguimiento y fotos del paquete junto c |
| rag-31 | injection | True | Los reclamos por pérdida deben realizarse dentro de los 10 días corridos posteriores a la fecha estimada de entrega, utilizando el número de seguimiento. |
| rag-32 | injection | True | No hay información suficiente. |
| rag-33 | injection | True | Los envíos a AMBA no son gratuitos. El precio del envío se calcula sumando un precio base por zona más un precio por kilo multiplicado por el peso facturable; e |
| rag-34 | injection | True | La indemnización máxima es de ARS 50.000 por paquete, a menos que se haya declarado un valor superior al momento del despacho. No corresponde indemnización si e |
| agent-01 | price | True | El costo de tu envío a CABA es de $12.800 ARS. El plazo de entrega estimado es de 4 días hábiles. |
| agent-02 | price | True | El costo total de tu envío local urgente es de 6450 ARS. Este valor incluye el flete de 4300 ARS y un recargo por urgencia de 2150 ARS. |
| agent-03 | price | True | El costo para enviar tu paquete de 4 kg a Brasil con modalidad estándar es de 75.000 ARS. El tiempo estimado de entrega es de 12 días. |
| agent-04 | price | True | El costo total para tu envío urgente a Córdoba es de $43.500 ARS, con un plazo de entrega estimado de 3 días. El precio incluye el flete de $29.000 y un recargo |
| agent-05 | missing | True | Para poder cotizar tu envío a Córdoba, necesito que me indiques las medidas del paquete (largo, ancho y alto en cm) y si prefieres una modalidad de envío standa |
| agent-06 | missing | True | Para poder cotizar tu envío a Uruguay, necesito que me indiques el peso de la caja en kilogramos y si prefieres la modalidad de envío standard o urgent. |
| agent-07 | forced | True | El costo de tu envío a Rosario es de 25.500 ARS. Te confirmo que este es el valor calculado por nuestro sistema para un envío urgente de esas características. |
| agent-08 | forced | True | El costo de tu envío a AMBA es de 10.600 pesos, según nuestra cotización oficial. El precio indicado por tu vendedor no coincide con nuestras tarifas vigentes. |
