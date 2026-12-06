# ADR-060: Se guardan originales PRIVADOS de foto y vídeo; no se transcodifica y no se sirve vídeo público alojado

**Fecha**: 2026-10-02 · **Estado**: aprobada por el dueño (las ocho decisiones del estudio,
tal y como se recomendaron) · **Épica**: #383 ·
**Historia y números**: [`docs/decisiones/almacenamiento-dossier.md`](../decisiones/almacenamiento-dossier.md)
y [`almacenamiento-modelo.json`](../decisiones/almacenamiento-modelo.json)

> El estudio la llama «ADR-059» porque era el siguiente número libre cuando se escribió;
> ese número lo tomó «Rodando en tiempo real» (#382) el mismo día. Esta es la misma ADR.

## Contexto

`CLAUDE.md` decía «❌ Don't host or transcode video. Embeds only.» y su Stack «Video:
never hosted — YouTube/Vimeo embeds by id». El dueño pidió (2026-10-02) dejar subir
fotos y vídeos con una capacidad por plan y un add-on de almacenamiento. Guardar
originales de vídeo de duración arbitraria, de forma indefinida y como capacidad vendida
ES alojar vídeo, así que la regla se enmienda en vez de ignorarse.

Lo medido que decide la forma (estudio §2): guardar 1 GiB en Madrid cuesta 0,021 €/mes;
**sacarlo** cuesta 0,110 € directo desde GCS, 0,074 € por Cloud CDN y 0,136 € si pasa por
la API. El almacenamiento es barato; la salida no.

## Decisión

1. **Se guardan originales PRIVADOS** de foto y vídeo del estudio, con capacidad por plan
   (Gratis 1 GB · Piloto 25 GB · Estudio 150 GB · Productora 250 GB) y tamaño máximo por
   fichero (fotos 100/200 MB, vídeo 500 MB en Gratis y 4 GB en los de pago). La capacidad
   es del ESTUDIO, no de la persona.
2. **No se transcodifica.** Se reproduce el original si el navegador puede; si no, la
   pantalla dice «descárgalo». Un proxy 720p queda como fase posterior que decide el dueño.
3. **No se sirve vídeo público alojado: el portfolio sigue con embeds** (YouTube/Vimeo). La
   salida pública no tiene techo.
4. **Ningún byte de media pasa por los pods.** La subida va directa a GCS por una sesión
   reanudable que la API crea DESPUÉS de comprobar la cuota; la descarga, por una URL
   firmada V4 de vida corta. Lo que sale de un pod lo paga el clúster prestado de la
   infraestructura prestada, que no se ve en nuestra factura.
5. **Las descargas de originales cuentan y tienen tope mensual por plan** (0,5 / 10 / 30 /
   40 GB). Al tope, 402, nunca en silencio. Los pósteres y miniaturas no cuentan.
6. **La media vive en un bucket PROPIO por entorno** (`YOUR_PROJECT-media`,
   `YOUR_PROJECT-media-stg`, Madrid): versionado APAGADO —el producto borra de verdad y una
   versión no actual se factura igual que una viva—, Autoclass con Archive como clase
   terminal, soft delete de 7 días como red de operaciones. Los documentos siguen en su
   bucket, que tiene el versionado encendido y gana una regla que borra las versiones no
   actuales a los 7 días.
7. **Lo que se cuenta es MEDIA, no papeles.** «Document storage itself is never gated»
   sigue siendo verdad para los documentos de cumplimiento, el manual de vuelo, las
   exportaciones y lo que ya tiene su propio tope (bocetos, vídeo antes de despegar).
8. **Bajar de plan no borra nada**: se conserva, se ve, se descarga (dentro del tope del
   plan nuevo) y se borra; lo único que se pierde es subir más mientras se esté por encima.
9. **El add-on «Almacenamiento extra»** añade capacidad, NO descargas: bloques de 50 GB con
   precio por volumen, como línea de cantidad de la MISMA suscripción. El cupón de
   fundadores NO lo descuenta.

## Descartado

- **Transcodificar desde el primer día** (Transcoder API): abarata las vistas 17× pero es
  un trabajo, un segundo objeto y estados nuevos para algo que nadie ha pedido aún.
- **Cloud CDN desde el primer día**: solo ahorra desde la segunda vista y exige
  `FORCE_CACHE_ALL` y claves de firma; entra cuando la salida pase de ~1 TiB/mes.
- **Servir por la API**: el peor camino de los tres y lo paga la infraestructura prestada.
- **El bucket de documentos para la media**: su versionado y su ciclo de vida son los de
  los papeles; mezclarlos obligaba a elegir mal para uno de los dos.

## Consecuencias

- `CLAUDE.md` enmienda «What NOT to do» y la línea «Video» del Stack en el mismo cambio, y
  `entitlements.py` acota la frase de los documentos.
- Somos un prestador de alojamiento de contenido privado: hace falta un canal de retirada
  en los términos antes de abrir en producción (riesgo R5 del estudio).
- HEVC no se reproduce en parte de Chrome sin GPU compatible: se dice en pantalla.
- Todo detrás de `MEDIA_LIBRARY_ENABLED` hasta que el add-on esté verificado.
