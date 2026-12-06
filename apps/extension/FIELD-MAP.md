# Mapa de campos del formulario del MIR

Formulario JSF/PrimeFaces en `drones.ses.mir.es/drones-web`. Los ids son
deterministas (prefijo `formCampos:pestanas:`), así que la extensión rellena por
`document.getElementById(id)`. Referencia derivada del formulario en vivo.

## Operador (pestaña "Operador")

| Campo | id (`formCampos:pestanas:` +) | Tipo |
|---|---|---|
| Tipo doc. | `tipoDocoper_input` | select (DNI/NIE/NIF/PAS/OTRO) |
| Documento | `documentooper` | text |
| Nombre / Razón social | `nombreRazonoper` | text |
| Primer apellido | `apellido1oper` | text |
| Segundo apellido | `apellido2oper` | text |
| Dirección | `viaoper` | text |
| País | `paisoper_input` | select |
| Provincia | `provinciaoper_input` | select, 53 opciones — **se rellena** |
| Localidad | `localidadoper_input` | select **en cascada** — ver abajo |
| Código postal | `codPostaloper` | text |
| Teléfono | `telefono1oper` | text |
| Teléfono adicional | `telefono2oper` | text |
| Correo electrónico* | `emailoper` | text |
| Nº de registro de operador* | `codigoOp` | text |
| Medio pref. notificaciones | `medioPrefOp:0` (email) / `:1` (postal) | radio |

## Operación (pestaña "Actividad N", sufijo `_act1`)

| Campo | id | Tipo |
|---|---|---|
| Tipo* | `tipo_act1` | text |
| Fecha* | `fecha_act1_input` | text (dd/mm/yyyy) |
| Hora inicio* | `horaInicio_act1_input` / `minutosInicio_act1_input` | select |
| Hora fin* | `horaFin_act1_input` / `minutosFin_act1_input` | select |
| Lugar protección* | `lugarProteccion_act1` | text |
| Lugar recuperación* | `lugarRecuperacionRem_act1` | text |
| Altura (metros)* | `alturaRem_act1_input` | text |
| CC.AA. afectadas* | `ccAas_act1_input` | **select-multiple de verdad**, 19 opciones — ver abajo |
| Zona de vuelo (mapa) | `zona_act1:mapa_value` | hidden (polígono) |

## Piloto (sufijo `Pilact1`)

| Campo | id | Tipo |
|---|---|---|
| Tipo doc.* | `tipoDocPilact1_input` | select |
| Documento* | `documentoPilact1` | text |
| Nombre* | `nombreRazonPilact1` | text |
| Primer/Segundo apellido | `apellido1Pilact1` / `apellido2Pilact1` | text |
| Dirección/País | `viaPilact1` / `paisPilact1_input` | text / select |
| Provincia | `provinciaPilact1_input` | select, 53 opciones — **se rellena** |
| Localidad | `localidadPilact1_input` | select **en cascada** — ver abajo |
| CP/Tel/Tel2/Email | `codPostalPilact1` / `telefono1Pilact1` / `telefono2Pilact1` / `emailPilact1` | text |
| Certificado de competencia* | `desCertCompetPilPilact1` | text |
| Acreditación formación autopráctica* | `desCertFormacionPilPilact1` | text |
| Póliza de seguros | `desCertSeguroPilPilact1` | text |
| Entidad aseguradora | `entidadCertSeguroPilPilact1` | text |
| Fecha de validez | `fechaVigCertSeguroPilPilact1_input` | text |

## UAS (sufijo `Rpa_act1`)

| Campo | id | Tipo |
|---|---|---|
| Nombre fabricante* | `nomFabricanteRpa_act1` | text |
| Código modelo* | `codModeloRpa_act1` | text |
| Descripción modelo* | `desModeloRpa_act1` | text |
| Número de serie* | `numSerieRpa_act1` | text |
| Clase* (airframe: Ala fija/Híbrido/**Rotor**) | `codClaseRpa_act1_input` | select |
| Matrícula* | `matriculaRpa_act1` | text |
| MTOM (gramos)* | `mtomRpa_act1_input` | text |
| Autonomía (minutos)* | `autonomiaRpa_act1_input` | text |
| Autopiloto* | `autopilotoRpa_act1` | text |
| Banda* | `bandaRpa_act1` | text |
| Color* | `colorRpa_act1` | text |
| Luces* | `lucesRpa_act1` | text |
| Carga* | `cargaRpa_act1` | text |
| VHF* | `vhfRpa_act1` | text |
| Respondedor modo S* | `modoSRpa_act1` | text |
| Equipo de emergencia* | `eqEmergenciaRpa_act1` | text |
| Dispositivo de visión hacia adelante* | `visionRpa_act1` | text |

> **Ojo:** "Clase" del UAS es el **tipo de fuselaje** (Ala fija / Híbrido /
> Rotor), NO la clase EASA (C0/C1/C2). Los multirrotores = "Rotor".


## Dos controles que no son lo que parecen

Comprobado sobre el formulario en vivo el **2026-08-10**, ejecutando en la consola
`document.getElementById(id)` para cada uno. Antes de esto, esta parte del
documento era una suposición, y una de las dos era falsa.

### Provincia → Localidad es una CASCADA

`provinciaoper_input` y `provinciaPilact1_input` traen **53 opciones**;
`localidadoper_input` y `localidadPilact1_input` traen **1** —el `--Seleccionar--`—
hasta que PrimeFaces recibe un `change` en la provincia y las puebla por AJAX.

**Y hay que disparar ese `change`, aunque el resto del código lo evite.** Sin él,
la provincia queda marcada en pantalla y la localidad BLOQUEADA: su desplegable
se abre vacío y no hay forma de elegir. Eso es peor que no rellenarla, porque
parece puesta. Se detectó usándola, no leyéndola.

Comprobado que es seguro, mirando su `onchange` (2026-08-10):

```
provincia: PrimeFaces.ab({s:"…provinciaoper", e:"change", f:"formCampos",
                          p:"…provinciaoper", onco:function(…){provSeloper();}})
localidad: PrimeFaces.ab({… u:"…localidadFilaoper @(.direccionoper)"})
```

En la provincia, `p` está acotado a ella misma y **no hay `u`**: esa llamada no
repinta nada, y quien llena la localidad es `provSeloper()` en el cliente. No se
pierde un solo campo.

La **localidad** es la peligrosa: su `u` incluye `@(.direccionoper)`, así que
repintaría el bloque de dirección con lo que ya hemos escrito dentro. Por eso la
localidad se escribe SIN evento — y por eso hay que volver a ponerla en cada
`applyPayload`: el servidor nunca se entera de ella.

El `value` de una opción de provincia es un volcado del objeto Java:

```
texto:  Almería
value:  [ccAa: [codigo: 01], [nombre: Andalucía], [activo: true], [resaltar: false]], [codigo: 04]
```

Por eso se casa **por el texto** y se copia el `value` tal cual. Construirlo a mano
sería atarse a la serialización interna de su backend.

### CC.AA. SÍ es un `<select multiple>`

Se ve como una lista de casillas y eso engaña: la piel la pinta PrimeFaces, pero
`ccAas_act1_input` es un `<select>` con `multiple` y **19 opciones** cuyos valores
son enteros con signo (`Aragón` → `-860429548`). El texto sí es estable, y
`SPAIN_REGIONS` en `apps/web/src/lib/forms.ts` usa la forma larga del INE
justamente para casar con él.

**Cuidado con confundirlo con Provincia:** 19 comunidades autónomas frente a 53
provincias. Son dos vocabularios distintos y solo uno está en el repositorio.

**Comprobado el 2026-08-10, y son dos cosas separadas:**

**Sí se envía.** El `<select multiple>` vive dentro de un
`div.ui-helper-hidden-accessible` —oculto por CSS, NO deshabilitado— y conserva
su atributo `name`, así que el navegador lo serializa en el POST como cualquier
otro control. Marcar `opt.selected` basta para que el dato viaje.

**Pero no se ve.** PrimeFaces pinta su propia lista (`ui-selectmanymenu`) con su
propio estado, y una escritura silenciosa no la repinta. Medido: el select decía
`["Cantabria"]` y a la vista había **cero** casillas marcadas. Y no son
`<input type=checkbox>` — son divs (`ui-chkbox-box`) con un span de icono. Por
eso `pintarSeleccion()` añade `ui-state-highlight` al `<li>` y marca el icono, sin
disparar nada.

### ⚠ Y este campo tiene un AJAX colgado del `change`

En su propio HTML:

```
onchange="PrimeFaces.ab({s:'…ccAas_act1', e:'change', f:'formCampos', …})"
```

Nosotros NO lo disparamos. Pero **el operador sí**, en cuanto marca una comunidad
a mano: eso provoca un repintado del servidor que **borra los otros veintitantos
campos**. Es lo más natural que puede hacer alguien después de rellenar, así que
`installRefill()` escucha también los clics en `.ui-selectmanymenu` y vuelve a
aplicar el payload, igual que hace al cambiar de pestaña.

### Y hay una actividad 2 ya en el DOM

`ccAas_act2_input` existe aunque la pestaña «Actividad 2» no se haya creado. Los
ids siguen el mismo patrón cambiando el sufijo `_act1` → `_act2`, así que rellenar
varias actividades es viable; hoy la extensión solo toca la primera.
