---
title: "La flota que aprende del registro: la batería por número de serie, y los umbrales que dicen de dónde salen"
slug: la-flota-que-aprende-del-registro
summary: "Cada registro importado deja ciclos, capacidad, desviación entre celdas y temperatura del pack, y las horas reales que mueven la próxima revisión. Dos umbrales medidos, uno escrito a mano que lo confiesa."
lede: "Un porcentaje al que le falta el denominador es un nulo que se lee como un cero, y «0 % de salud» manda a comprar una batería que está bien."
date: 2026-10-20
feature: "Flota · salud de batería, horas y avisos"
issues: [247, 234]
categoria: oficio
severity: note
readingMinutes: 4
screens:
  - 67c-la-flota-que-aprende-del-registro-01.png
  - 67c-la-flota-que-aprende-del-registro-02.png
---

El registro de un vuelo trae más que la traza. Trae lo que la batería dijo de sí misma unas ochocientas cincuenta veces, y eso, guardado vuelo tras vuelo, es un historial de la flota que nadie ha tenido que teclear.

## Qué se queda de cada registro

La batería se cruza **por número de serie** contra el inventario. Son dos columnas y no una: el número de serie es la medición, el enlace con la ficha es la afirmación, y esa se puede corregir, deshacer o llegar meses tarde cuando alguien por fin da de alta el pack.

De cada vuelo se guardan cinco cifras: ciclos, capacidad de diseño, capacidad real, la **peor desviación entre celdas** del vuelo entero y la temperatura máxima. La salud en porcentaje **no se guarda**: se divide al leer, en un solo sitio, para que el panel y el resumen no puedan discrepar; y cuando falta el denominador el resultado es un hueco, nunca un cero.

Los umbrales salen de treinta y cinco registros reales, cinco packs, tres años y medio:

- **0,090 V de desviación entre celdas.** La peor de las treinta y cinco fue 0,070; el umbral es esa más un rango intercuartílico.
- **80 % de salud.** Lo medido va de 84,4 % a 99,8 %; los dos packs más viejos siguen volando a 84 %, así que un suelo en el 85 % saltaría el primer día sobre material en servicio.
- **200 ciclos**, y esta es la que hay que decir en voz alta: **no sale de nuestras mediciones**. Los packs leídos no pasan de ocho ciclos y el catálogo no guarda la vida útil que publique cada fabricante. Es una cota conservadora escrita a mano, y el aviso lo dice.

Las **horas** que suman los vuelos —tecleados e importados por igual— son las que mueven la fecha de la próxima revisión, y al lado va el firmware que declaró el controlador de vuelo en cada registro, con desde cuándo y hasta cuándo se vio.

Las **etiquetas** automáticas son exactamente dos, `high_speed` y `rth_battery`, y una manual no puede tomar un nombre automático.

## Cómo se usa

1. Importa registros. Todo lo anterior sale de ahí.
2. Abre **Operación → Equipo** y mira la ficha de un pack: ciclos, capacidad, salud, desviación y temperatura, con la línea del umbral pintada.
3. Deja los avisos encendidos. Cada mañana se revisa la flota y cada noticia llega con el motivo.

Hay tres avisos de flota: dos aeronaves del mismo modelo con firmware distinto en su último registro; un pack por encima de los 200 ciclos; y cuarenta y cinco días con tres vuelos o más tecleados a mano desde el último importado. Y dos de batería: desviación entre celdas y salud.

## Qué no hace

**No dictamina sobre la aeronavegabilidad de nada.** Ninguno de los avisos es crítico, porque ninguno deja una aeronave en tierra, y un cartel rojo en todo hace que el rojo no signifique nada.

**No sabe qué firmware pide el fabricante**: lo que consta es que dos aparatos no coinciden.

**No publica la «vida» declarada del pack**: viene a cero en treinta y cuatro de treinta y cuatro registros que la traen.

**No avisa de material retirado**, a propósito.

Y la vigencia del piloto **cuenta y no juzga**: son minutos según los vuelos anotados aquí. Alguien que vuela cuatro días por semana para otro estudio tiene cero minutos en este libro.

Está en **Operación → Equipo**, y las horas por piloto en **Cumplimiento → Formación**.
