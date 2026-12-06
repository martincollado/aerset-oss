---
title: "Exportar: cuatro formatos por vuelo, y el libro entero en un archivo que caduca a los siete días"
slug: exportar-un-vuelo-y-el-libro-entero
summary: "CSV, GPX, KML y GeoJSON llevan lo mismo: traza, sucesos y fotos. El histórico completo sale en ZIP o en PDF, con filtros, como un trabajo que avisa cuando está. Sin escalón de plan."
lede: "Quien exporta un vuelo dos veces en dos formatos y encuentra que a uno le falta el aviso por el que lo exportó ha recibido una mentira por omisión."
date: 2026-10-22
feature: "Caja negra · exportación por vuelo y del histórico"
issues: [248, 234]
categoria: oficio
severity: note
readingMinutes: 4
screens:
  - 67c-exportar-un-vuelo-y-el-libro-entero-01.png
  - 67c-exportar-un-vuelo-y-el-libro-entero-02.png
---

Tus datos son tuyos, y eso no tiene escalón de plan delante. Un vuelo importado sale en cuatro formatos, y el libro entero en un archivo.

## Los cuatro formatos llevan lo mismo

CSV, GPX, KML y GeoJSON. Y los cuatro llevan **traza, sucesos y fotos**, no solo la línea. Quien exporta un vuelo en dos formatos y encuentra que a uno le falta el aviso por el que lo exportó ha recibido algo peor que un fichero incompleto.

El CSV tiene **treinta y nueve columnas fijas**, en inglés y siempre las mismas, traiga o no ese registro cada una. Una columna que la aeronave no midió sale como celda vacía y nunca como cero. Las coordenadas van a siete decimales, que es lo que guarda el blob, ni un dígito más.

La altitud es la decisión que unifica los otros tres: el CSV lleva las dos —la altura sobre el despegue y la barométrica—, y GPX, KML y GeoJSON solo tienen una ranura. Ahí va la altura sobre el despegue **sumada a la elevación del terreno bajo el punto de despegue**, cuando el contexto del vuelo la tiene guardada; cuando no la tiene, va la altura sola y el fichero lo dice. Esa elevación se lee y jamás se calcula: llamar a un proveedor de pago detrás de un botón que promete «tus datos son tuyos» sería otra cosa.
El nombre lleva la fecha delante, para que la carpeta de descargas se ordene sola: `2026-05-14-vuelo-019f8ec6.gpx`.

## El libro entero

Es un **trabajo**, no una descarga: se encola, el archivo se compone y llega un aviso a la campana cuando está.

Se puede acotar por fechas, por piloto y por aeronave, y elegir **ZIP o PDF**. El ZIP lleva `libro-de-vuelo.csv` en la raíz, una carpeta `vuelos/` con un GPX y un GeoJSON por cada vuelo con telemetría, y un `LEEME.txt`. Son dos formatos y no cuatro por tamaño: quien lee KML lee GPX, y el CSV por muestra dominaría el archivo.

Un filtro que no case con nada **se rechaza en vez de componer un archivo vacío**, y con una frase distinta según sea «tu libro está vacío» o «esos filtros no dejan ningún vuelo». Y lo que se pidió y lo que el archivo cubre son dos datos separados, para que la pantalla no imprima «desde 2020» sobre un archivo cuyo primer vuelo es de 2023.

## Cómo se usa

1. En la reproducción de un vuelo, pulsa **Exportar** y elige formato.
2. Para el histórico, **Vuelos → Exportar el histórico**: pon los filtros y elige ZIP o PDF.
3. Espera el aviso de la campana y descarga. El enlace apunta al trabajo, no a los bytes.

## Qué no hace

**La posición del piloto no está en ninguno de los cuatro formatos, para nadie, ni para el dueño del estudio.** No es un filtro que alguien tenga que acordarse de aplicar: el objeto que compone la exportación se niega a construirse con esa serie dentro. Tampoco está el nombre del piloto, porque estos son los ficheros que un estudio entrega a un cliente.

**Nada va firmado.** Se comprueba la sesión antes de mover un byte, porque una URL firmada sigue funcionando para quien la tenga mientras dure.

**El archivo del histórico caduca**, y a los siete días. Es un techo y no un plazo exacto: el barrido corre una vez al día, así que vive entre siete y ocho días.

Está en **Operación → Vuelos**.
