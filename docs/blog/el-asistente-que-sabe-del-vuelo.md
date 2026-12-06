---
title: "El asistente ya sabe de tus vuelos: qué le llega del registro, y qué contesta cuando no consta"
slug: el-asistente-que-sabe-del-vuelo
summary: "Preguntar por un vuelo concreto y que la respuesta salga de cinco fuentes cruzadas: la fila, los sucesos, la telemetría, el inventario y el contexto guardado. La posición del piloto nunca viaja."
lede: "Lo que no se ensambla no se puede publicar por error."
date: 2026-11-05
feature: "Asistente · contexto de un vuelo"
issues: [249, 234]
categoria: oficio
severity: note
readingMinutes: 3
screens:
  - 67c-el-asistente-que-sabe-del-vuelo-01.png
---

El asistente del estudio ya respondía sobre la normativa, con sus citas. Ahora también responde sobre un vuelo concreto, y lo hace cruzando cinco fuentes que solo concuerdan a ese nivel: la fila del libro, los sucesos que anotó el registro, la telemetría, la ficha del inventario y el contexto guardado.

## Qué le llega de un vuelo

La cabecera —fecha, hora, lugar, piloto, actividad, aeronave, **los dos números de serie**, el del inventario y el que leyó el registro—; los máximos, siempre sobre el punto de despegue; la batería con sus ciclos, su capacidad real y de diseño, la peor desviación entre celdas y el recorrido de carga; y los sucesos con **el porcentaje de batería, la altura y la velocidad en ese instante**, que es lo que hace respondible una pregunta como «por qué se fue a casa».

Los sucesos se recortan a ochenta, y **por gravedad y nunca por tiempo**: los ochenta primeros esconderían el aterrizaje.

## Cómo se usa

1. Abre el asistente desde cualquier pantalla del estudio: es el mismo panel en todas, y la conversación sobrevive a las navegaciones.
2. Nombra el vuelo como lo dirías: «el de la playa», «el de ayer». No hace falta un identificador.
3. Lee la respuesta y, si cita normativa, la lista de **fuentes del corpus** que va debajo, con su título, su procedencia y su edición.

Una pregunta real, con la respuesta tal cual salió:

> **¿Cuánto duró el vuelo de Playa de Somo y qué sucesos anotó el registro?**
> Duración: 6 minutos (de 12:15 a 12:21 del 2026-03-09). Sucesos anotados: 0 sucesos registrados en el libro.

Y una de normativa, con sus citas:

> **¿Qué altura máxima permite la categoría abierta A2 y qué exige?**
> Altura máxima limitada a 120 m [1]. UAS con etiqueta de identificación de clase C2 [1]. MTOM inferior a 4 kg [1]. Estar en posesión del certificado de competencia de piloto a distancia (formación A2) [3]. Distancia horizontal de seguridad de 30 metros respecto a edificios o personas, reducible a 5 metros con el modo de baja velocidad activado [2].

Debajo salen las tres: el temario oficial A1/A3 de AESA en su edición 12, la guía de zonas geográficas edición 02 de noviembre de 2024, y la guía de operaciones transfronterizas. La coletilla que a veces escribe el modelo entre corchetes se descarta: la atribución que se enseña sale del corpus, no de lo que el modelo recuerda.

## Qué no hace

**La posición del piloto no viaja nunca.** Ese blob no aparece en ninguna consulta del módulo que compone el resumen.

**No juzga el vuelo ni a quien lo voló**, no se pronuncia sobre su legalidad ni sobre su autorización, y no habla de infracciones ni de errores de pilotaje. Lo que hace es describir lo que midió el registro.

**No rellena huecos con conocimiento propio**, ni siquiera una altura o una distancia: si no consta, lo dice. Y cuando una sección del contexto no se pudo consultar, repite el motivo tal cual.

Cuando le encajan varios vuelos, **pregunta cuál** en vez de elegir.

Y si de verdad no tiene con qué responder, la frase es literal: «No tengo información para responder a eso», y explica qué falta.

Las conversaciones son **privadas por defecto**. Solo las ve el resto del estudio si su autor las comparte, y compartir da de leer, nunca la pluma. Debajo del panel, siempre: no es asesoramiento legal, y el operador es responsable de verificar la normativa vigente.

Está en el botón **Asistente**, abajo a la derecha, en cualquier pantalla del estudio.
