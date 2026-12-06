---
title: "Localizaciones como zona: dibuja el área y te decimos qué parte cae en cada zona"
slug: localizaciones-como-zona-de-actuacion
summary: "Una localización deja de ser un punto y pasa a ser una o varias áreas. Cada una se cruza con las zonas UAS de ENAIRE y los espacios protegidos de MITECO, con la fracción que cubre cada una."
lede: "Una operación un tercio de la cual está dentro de un CTR es una operación dentro de un CTR."
date: 2026-11-03
feature: "Localizaciones · áreas y evaluación por región"
issues: [260, 234]
categoria: normativa
severity: note
readingMinutes: 4
screens:
  - 67c-localizaciones-como-zona-de-actuacion-01.png
  - 67c-localizaciones-como-zona-de-actuacion-02.png
---

Un rodaje no ocurre en un punto. Ocurre sobre una playa, un tramo de carretera o una campa, y las zonas que hay debajo no son las mismas en toda esa superficie. Una localización puede tener ahora hasta doce **áreas**, y la evaluación se hace sobre ellas.

## Qué es un área

Un círculo o un polígono, y nada más. El círculo se guarda además como polígono de sesenta y cuatro lados: con treinta y dos se pierde un 0,64 % de superficie y con sesenta y cuatro un 0,16 %, que sobre un círculo de trescientos metros son 1.800 m² frente a 450.

El contorno se calcula **sobre la esfera** y no dividiendo metros entre 111.320: a la latitud de Santander la aproximación plana daría un círculo de trescientos metros de norte a sur y cuatrocientos catorce de este a oeste.

Un polígono que se cruza consigo mismo se rechaza aquí, porque la base de datos no lo rechaza: lo guarda y devuelve la diferencia de sus dos lóbulos.

## Qué se cruza, y con qué cuidado

Dos fuentes y solo dos: las **zonas UAS que publica ENAIRE** y los **espacios protegidos de MITECO**.

De cada zona que toca el área sale su nombre, sus límites publicados, y la **fracción del área que cubre**, medida en metros cuadrados y no en grados cuadrados. Se lee en tres bandas: toca el borde, parte del área, el área entera. Una cobertura de cero **se conserva**, porque significa que el borde de la zona atraviesa el área.

Y el **peor caso** de toda la localización: el techo más bajo que publique alguna zona, o el general de la categoría abierta si ninguna publica uno por debajo.

Las tres casillas que alimenta el motor de permisos —CTR, aeródromo, espacio protegido— dejan de marcarse a mano y se **derivan de la medida**. Cualquier área marca la casilla de toda la localización: promediar coberturas sería inventar un umbral que nadie ha publicado. Se puede contradecir a la medida, pero solo escribiendo el motivo: la base de datos no la acepta sin él.

## Cómo se usa

1. **Operación → Localizaciones**, y en la fila, **Zona**.
2. **Nueva área**: círculo (clic en el centro y un radio) o polígono (clic a clic, cerrando en el primer vértice). Funciona igual con el dedo.
3. Lee la evaluación debajo: zonas atravesadas con su cobertura, espacios protegidos con su gestor, y el peor caso.

## Qué no hace

**No hay veredicto y no lo va a haber.** El producto nombra la zona y publica su límite; no dice que se pueda hacer nada.

Cuando ENAIRE no contesta, la frase es «no hemos podido consultar las zonas; esto no quiere decir que no haya ninguna». Cuando contesta vacío, «en nuestra consulta a ENAIRE no consta ninguna zona sobre estas áreas; compruébalo en su visor antes de volar». Y siempre, en toda evaluación: ENAIRE **no publica vigencia por zona**, así que estas son las zonas de hoy y no las de una fecha concreta.

**No hay NOTAM, ni obstáculos, ni terreno, ni meteorología** en esta pantalla.

**No se importa un área de un fichero**: se dibuja. Ni GPX, ni KML, ni GeoJSON.

**Una zona que no reconocemos no marca ninguna casilla**, y eso no esconde nada: toda zona atravesada se lista al lado con su nombre y su límite.

Y guardar un área **funciona aunque ENAIRE esté caído**: un apagón ajeno no puede ser un muro delante de los datos propios del operador.

Está en **Operación → Localizaciones → Zona**.
