# ADR-061: Una respuesta de «Preguntar» es de quien pregunta, y se comparte a propósito

**Fecha**: 2026-10-02 · **Estado**: en el árbol · **Rama**: `feat/compartir-respuesta-tripulacion` ·
**Migración**: 0160 · **Contrato**: 1.33.0

## Contexto

En «Rodando», «Preguntar» contesta con el asistente del estudio y el turno se guarda —como
cualquier turno— en la conversación PRIVADA de quien pregunta (#197, migración 0076). El audio
de la respuesta no se guarda en ningún sitio (`voice_clips` cachea frases del locutor, nunca
respuestas). La tripulación de la misma sesión no ve nada de eso. El dueño pidió que quien
pregunta pueda llevar una respuesta a la torre de la tripulación con un gesto explícito.

## Decisión

1. **Privada por defecto, compartida por un acto de quien preguntó.** El botón
   «Compartir con la tripulación» solo aparece en la tarjeta de quien preguntó, con una sesión
   abierta. No hay compartir automático ni compartir en nombre de otro.
2. **Se comparte por ID, nunca por texto.** `POST /v1/shoots/{id}/sessions/{sid}/shared-answers`
   recibe `{message_id}` (`AskOut.message_id`) y la API lee la pregunta y la respuesta de la
   conversación del que llama. Un cliente no puede poner palabras en boca del asistente
   delante de la tripulación, ni compartir la respuesta de otra persona.
3. **La copia es un mensaje de la torre** (`shoot_session_messages`, clase `ask`), así que
   viaja por el abanico de ADR-059 (timbre en la transacción, socket que relee bajo RLS) y por
   el respaldo de siempre, y vive lo que vive el registro de la sesión.
4. **Se guarda lo mínimo que hace legible la respuesta**: la pregunta sin el contexto en vivo,
   la respuesta en texto plano, cuándo contestó el asistente y los NOMBRES de las herramientas
   que consultó. Nada del audio, del resto de la conversación ni de los argumentos o
   resultados de las herramientas.
5. **Asesora, no autoriza (#223)**: la fila se pinta con la regla del asistente debajo, en las
   dos pantallas y en la línea de reserva para los binarios viejos del teléfono. Nunca se dice
   en voz alta: no es un aviso y no entra en la cola.
6. **Idempotente**: compartir la misma respuesta dos veces es la misma fila (índice único
   parcial `(session_id, ask_message_id)`), y la segunda pulsación no gasta el límite de ritmo.

## Descartado

- **Que el cliente mande la pregunta y la respuesta**: más simple y abre la puerta a frases
  atribuidas al asistente que el asistente no dijo.
- **Un recibo firmado (HMAC) emitido con cada respuesta**: no hacía falta; el turno ya está
  guardado en la conversación del autor y la RLS de 0076 es la frontera.
- **Un evento de `shoot_session_events`**: es el registro técnico de la sesión (marcas,
  avisos dichos) y ninguna pantalla lo pinta como conversación; la torre sí.
- **Clave foránea a `agent_messages`**: ataría el registro del estudio a la conversación
  privada de una persona; borrarla no puede reescribir lo que la tripulación ya leyó (la misma
  decisión de #184 para las trazas del trabajo del estudio).

## Consecuencias

- Migración 0160: clase `ask` y cinco columnas `ask_*`, `CHECK` de forma y de longitudes,
  privilegios de la app sin cambios (sin `UPDATE` sobre las nuevas), leídos de vuelta.
- Límite `SHARED_ANSWERS_PER_USER` (10/min, sin medir).
- `/legal/privacidad` describe «La torre de Rodando» sin mencionar las respuestas
  compartidas: la frase nueva la decide y la fecha quien firma la página (borrador en el
  informe del carril, no aplicado).
- El teléfono necesita una build nueva para el botón; las builds publicadas ven la respuesta
  compartida como una línea de chat con la regla del asistente.
