---
title: "La app móvil: dos pantallas, se enlaza con un código y todavía no está en ninguna tienda"
slug: la-app-movil-como-base
summary: "El libro de vuelo y la checklist del rodaje de hoy, en el móvil, sin usuario ni contraseña. Está construida y no distribuida, y lo que falta no es la app."
lede: "Lo que bloquea la app no es la app: es que la API todavía no da a internet."
date: 2026-11-17
feature: "App móvil · base"
issues: [261, 234]
categoria: oficio
severity: note
readingMinutes: 3
publicar: no
---

Hay una aplicación móvil. Está construida, funciona contra la API real, y **no está publicada en ninguna tienda**. Esta entrada existe para el día que lo esté; hoy lo honesto es decir qué hay y qué falta.

## Qué hay

Dos pantallas de verdad, que son las dos que se usan de pie en el campo:

- **El libro de vuelo**: la lista y la ficha de cada vuelo.
- **La checklist del rodaje de hoy**, que funciona sin cobertura: lo que marcas se encola y se envía cuando vuelve la red. Se apoya en que marcar una línea escribe un estado absoluto y no un interruptor, así que reintentar es inofensivo.

Más una de ajustes y la de enlazado.

## Cómo se enlaza

**Sin usuario y sin contraseña**, que es la regla de la casa. Se reutiliza la maquinaria de la extensión del navegador: desde el estudio se emite una credencial de dispositivo, la pantalla dibuja un **código QR** y la app lo lee con la cámara, o se pega el enlace a mano. No hizo falta tocar la API para esto.

El código lo dibuja el servidor, sin depender de ninguna librería, y se cruza contra una implementación de referencia —lo que cazó quince módulos de formato transpuestos—. El identificador viaja junto al token porque revocarlo lo necesita.

Cuando la credencial deja de valer, la app la borra y pide volver a enlazar. En un solo sitio.

## Por qué no está publicada

Tres razones, y ninguna es la app:

1. **Las cuentas de desarrollador de las tiendas son del dueño**, y publicar quedó fuera del encargo a propósito.
2. **No hay dirección de API de producción por defecto**, y no es un olvido: la API es interna, y exponerla es un trabajo por hacer. Un binario de tienda no puede salir antes que eso.
3. La versión es 0.1.0 en los dos sitios donde se declara.

## Qué no hace

**No importa registros de DJI desde el móvil.** El módulo está creado, con su interfaz y su test, y vacío: en iOS no hay carpeta compartida donde la aplicación de DJI deje sus ficheros, y en Android hace falta pasar por el marco de acceso a almacenamiento.

**No sube rutas GPX** todavía, por lo mismo.

**No tiene las tipografías de la marca**: los colores sí son los del estudio, derivados del mismo sitio y cruzados por un test, pero las fuentes se distribuyen en un formato que el móvil no carga.

**No recibe avisos push.** Eso es la oleada siguiente.

Y una medida que explica el resto: **la API no tiene CORS. Ninguno.** Es correcto —es una API interna—, así que para mirar la app en un navegador durante el desarrollo hay un proxy de cuarenta líneas en el bucle local, en vez de abrir la superficie desplegada por comodidad de un portátil.
