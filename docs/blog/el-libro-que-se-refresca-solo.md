---
title: "El libro que se refresca solo: doce vuelos importados, una sola relectura, y el cursor donde estaba"
slug: el-libro-que-se-refresca-solo
summary: "Al terminar una importación la tabla del libro se vuelve a leer sola, con el mismo filtro y el mismo orden, sin navegar, sin perder el scroll y sin tirar el foco de quien estaba escribiendo."
lede: "Una tabla que se reconstruye en el navegador y otra que la pinta el servidor son dos tablas, y se separan en silencio."
date: 2026-11-12
feature: "Libro de vuelo · refresco en vivo"
issues: [257, 234]
categoria: oficio
severity: note
readingMinutes: 3
screens:
  - 67c-el-libro-que-se-refresca-solo-01.png
---

El fallo era pequeño y se notaba mucho: importabas un registro, lo confirmabas, y la tabla de abajo seguía enseñando lo de antes. La costura estaba en que el importador y el libro son dos cosas —el libro lo pinta el servidor— y confirmar solo avisaba a una de ellas.

## Qué hace ahora

Al crearse un vuelo, o al terminar un trabajo de importación, la pantalla **vuelve a pedir la tabla y la cambia en el sitio**. Sin navegar: el scroll se queda donde estaba, el panel de arriba sigue abierto con lo que llevabas tecleado, y los ficheros que acabas de soltar siguen ahí.

La tabla que llega es **la misma que pintó el servidor**, no una versión reconstruida en el navegador. Es una sola pieza montada por la página y por la relectura, porque dos renderizados de una tabla son exactamente cómo nacen dos tablas: una fila lleva el nombre y el color que le dio el registro, la etiqueta de telemetría, la batería que puede estar o no en el inventario, dos tipos de chip, un enlace a la reproducción que solo algunas filas se ganan y un formulario de borrado con confirmación. Todo eso, escrito dos veces, se separa sin que nadie lo note.

Y llega **con la misma consulta de la pantalla**: mismo filtro y mismo orden. Si no, guardar un vuelo parecería haber borrado el filtro que tenías puesto.

## Cómo se usa

1. Suelta uno o varios registros en **Vuelos**.
2. Dale a guardar. Puedes guardarlos todos de una vez.
3. No hagas nada más. La tabla se actualiza sola y las filas nuevas quedan marcadas un par de segundos.

## Los detalles que se notan al usarlo

Guardar doce vuelos confirma doce veces, y eso serían doce relecturas: se agrupan en **una sola**, con una espera de ciento veinte milisegundos. Y solo hay una relectura en curso a la vez; un evento que llega mientras tanto rearma el temporizador en vez de competir, porque dos respuestas insertadas en orden desconocido pueden dejar la tabla enseñando la vieja.

**El foco se rescata.** Si estabas editando las etiquetas de una fila cuando termina un import, cambiar el interior de la tabla tiraría el cursor al principio del documento; se vuelve a localizar el mismo campo de la misma fila. Y si esa fila ya no está, el foco va a la región de la tabla y no al principio de la página.

Hay una zona que anuncia el cambio en voz alta para quien navega con lector de pantalla: «Vuelo añadido al libro», «Se han añadido N vuelos al libro», «Libro actualizado».

## Qué no hace

**No sondea el servidor.** No hay ningún temporizador preguntando cada pocos segundos: se relee cuando ha pasado algo.

**No toca la tabla si la relectura falla.** El servidor contesta con el cuerpo vacío y la pantalla comprueba el estado antes de cambiar nada, así que lo que ya estaba en pantalla se queda. El aviso es honesto: el vuelo se ha guardado, pero no hemos podido releer el libro.

**No refresca ninguna otra pantalla.** Es el libro y solo el libro.

Está en **Operación → Vuelos**.
