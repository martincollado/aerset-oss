// SPDX-License-Identifier: AGPL-3.0-or-later
// Aerset — MIR communication autofill.
//
// Injects a branded panel into the Ministry of the Interior drones form
// (drones.ses.mir.es) and fills it from a Aerset shoot — read live from the
// platform with the user's own session (via the background worker). No copy and
// paste. It reads the government form's OWN fields (never FlyForm's code).
//
// The form is a JSF/PrimeFaces app whose component ids are deterministic
// (prefix `formCampos:pestanas:`), so we fill by EXACT id.

(() => {
  'use strict';

  // Meridian dark palette (rediseño 2026-08-03): on the fixed-dark panel the
  // brand primary is WHITE — the old lime died with mc-theme.
  const ACCENT = '#fafafa';
  const BG = '#0f0f0f';
  const FG = '#fafafa';
  const LINE = 'rgba(255,255,255,.12)';
  const MUTE = '#a3a3a3';
  // Ámbar para lo que falta. NO rojo: el rojo es «esto ha fallado», y aquí no ha
  // fallado nada — el formulario está a medias, que es su estado normal.
  const AVISO = '#f0b45f';
  const MONO = "'JetBrains Mono', ui-monospace, monospace";
  const F = 'formCampos:pestanas:';

  // The last payload we filled, so we can re-apply it when PrimeFaces re-renders
  // a panel from the server (e.g. switching tabs) and wipes our client-set values.
  let lastPayload = null;

  // ── Fill helpers ────────────────────────────────────────────────────────────

  // JSF/PrimeFaces reads input values on submit (POST); it does NOT need
  // input/change events. Firing `change` triggers PrimeFaces AJAX that
  // re-renders the panel and wipes fields filled right after — so we set the
  // value WITHOUT any events. Nothing re-renders, nothing is lost.
  function setText(id, value) {
    if (value == null || value === '') return false;
    const el = document.getElementById(id);
    if (!el) return false;
    el.value = String(value);
    return true;
  }

  // PrimeFaces inputNumber (MTOM, autonomía): the submitted value lives in the
  // hidden `_hinput`; `_input` is only the display. Set both.
  function setNumber(baseId, value) {
    if (value == null || value === '') return false;
    const shown = setText(`${baseId}_input`, value);
    setText(`${baseId}_hinput`, value);
    return shown;
  }

  /**
   * Select a PrimeFaces <select> option WITHOUT firing `change`.
   *
   * A PrimeFaces `change` triggers a server AJAX that re-renders the whole
   * panel and wipes the text fields we just filled. Instead we set the native
   * select's value (that is what gets submitted) and update the visible label
   * span, so nothing re-renders and nothing is lost.
   */
  function setSelectByText(id, text) {
    if (!text) return false;
    const el = document.getElementById(id);
    if (!el || el.tagName !== 'SELECT') return false;
    const want = String(text).trim().toLowerCase();
    const opts = Array.from(el.options);
    // Exact match first, then a tolerant contains match ("Rotor" vs "Rotor (…)").
    const opt =
      opts.find((o) => o.textContent.trim().toLowerCase() === want) ||
      opts.find((o) => o.textContent.trim().toLowerCase().includes(want));
    if (!opt) return false;
    el.value = opt.value;
    // PrimeFaces selectOneMenu: `<div id=X><label id=X_label>…</label>
    // <select id=X_input>…</select></div>`. Update the visible label; fall back
    // to the widget container's label span if the `_label` id differs.
    const widgetId = id.replace(/_input$/, '');
    const label =
      document.getElementById(`${widgetId}_label`) ||
      el.closest('.ui-selectonemenu')?.querySelector('.ui-selectonemenu-label');
    if (label) label.textContent = opt.textContent.trim();
    return true;
  }

  // Two adjacent PrimeFaces selects (hour + minute), both 2-digit padded.
  function setTimeSelects(hourId, minuteId, hhmm) {
    if (!hhmm) return false;
    const [h, m] = String(hhmm).split(':');
    if (h == null || m == null) return false;
    const ok1 = setSelectByText(hourId, h.padStart(2, '0'));
    const ok2 = setSelectByText(minuteId, m.padStart(2, '0'));
    return ok1 || ok2;
  }

  // "CC.AA. afectadas" is a multi-select; add the matching option to the current
  // selection (best-effort — the operator confirms). No change event fired.
  function setMultiSelectByText(id, text) {
    if (!text) return false;
    const el = document.getElementById(id);
    if (!el || el.tagName !== 'SELECT') return false;
    const want = String(text).trim().toLowerCase();
    const opts = Array.from(el.options);
    const opt =
      opts.find((o) => o.textContent.trim().toLowerCase() === want) ||
      opts.find((o) => o.textContent.trim().toLowerCase().includes(want));
    if (!opt) return false;
    opt.selected = true;
    pintarSeleccion(el, opt);
    return true;
  }

  /**
   * Pintar la selección en la LISTA VISIBLE de un PrimeFaces SelectManyMenu.
   *
   * Lo que se envía y lo que se ve son dos cosas distintas aquí, y esto arregla
   * la segunda. El `<select multiple>` de verdad vive dentro de un
   * `div.ui-helper-hidden-accessible` —oculto por CSS, NO deshabilitado— y
   * conserva su `name`, así que se serializa en el POST como cualquier control:
   * marcar `opt.selected` basta para que el dato viaje. Comprobado sobre el
   * formulario en vivo (2026-08-10).
   *
   * Lo que NO ocurre es que PrimeFaces repinte su lista, porque su widget lleva
   * su propio estado y nuestra escritura silenciosa lo esquiva. Resultado
   * medido: el select decía «Cantabria» y a la vista no había ni una casilla
   * marcada. Para el operador eso es indistinguible de un fallo — y lo lógico
   * es que la marque a mano, que es justo lo peligroso (ver abajo).
   *
   * Se toca SOLO la apariencia: clases y nada más. Sin eventos, sin `click`,
   * sin tocar el widget de PrimeFaces. Si algún día cambian el marcado, no se
   * pinta nada y volvemos a como estaba hoy; nunca se rompe el envío, que ya
   * está resuelto arriba.
   */
  function pintarSeleccion(select, opt) {
    const caja = select.closest('.ui-selectmanymenu');
    if (!caja) return;
    const etiqueta = opt.textContent.trim();
    // El `<li>` de la lista visible cuyo texto es el de la opción. Se compara
    // el texto y no un `data-item-value`, porque el value de estas opciones es
    // un entero con signo (`Aragón` → `-860429548`) que el marcado visible no
    // tiene por qué repetir.
    const fila = Array.from(caja.querySelectorAll('li')).find(
      (li) => li.textContent.trim() === etiqueta,
    );
    if (!fila) return;
    fila.classList.add('ui-state-highlight');
    // Con `showCheckbox` hay además una casilla dibujada: un div para el marco
    // y un span para el icono. Si no existe, la fila resaltada ya se ve.
    const marco = fila.querySelector('.ui-chkbox-box');
    if (marco) {
      marco.classList.add('ui-state-active');
      const icono = marco.querySelector('span');
      if (icono) icono.className = 'ui-chkbox-icon ui-icon ui-icon-check ui-c';
    }
  }

  /**
   * Esperar a que un `<select>` se llene, MIRÁNDOLO en vez de cronometrando.
   *
   * `MutationObserver` sobre sus hijos: la respuesta llega cuando llega, y un
   * `setTimeout` a ojo o se queda corto en una conexión lenta o hace esperar de
   * más siempre. El tope existe para no quedarse colgado si el servidor no
   * contesta; que se acabe el tiempo NO es un error, es «no se pudo».
   */
  function esperarOpciones(select, minimo, tope = 6000) {
    return new Promise((resolve) => {
      if (!select) return resolve(false);
      if (select.options.length > minimo) return resolve(true);
      let hecho = false;
      const acabar = (ok) => {
        if (hecho) return;
        hecho = true;
        obs.disconnect();
        clearTimeout(reloj);
        resolve(ok);
      };
      const obs = new MutationObserver(() => {
        if (select.options.length > minimo) acabar(true);
      });
      obs.observe(select, { childList: true });
      const reloj = setTimeout(() => acabar(false), tope);
    });
  }

  /**
   * Provincia y localidad: la ÚNICA parte donde se dispara un evento a posta.
   *
   * ## Por qué hay que dispararlo
   *
   * La localidad llega con una sola opción y no se puebla hasta que el servidor
   * responde. Escribir la provincia en silencio —como se escribe todo lo demás—
   * la deja marcada en pantalla y **la localidad bloqueada**: el desplegable se
   * abre vacío y no hay forma de elegir. Eso es peor que no rellenarla, porque
   * parece puesta. Se detectó usándola de verdad, no leyendo el código.
   *
   * ## Por qué es seguro, que era la duda
   *
   * El `onchange` de la provincia dice esto, palabra por palabra:
   *
   *     PrimeFaces.ab({s:"…provinciaoper", e:"change", f:"formCampos",
   *                    p:"…provinciaoper", onco:function(…){provSeloper();}})
   *
   * `p` está acotado a la propia provincia —el resto del formulario no se
   * procesa— y **no hay `u`**, así que esa llamada NO repinta nada: quien llena
   * la localidad es `provSeloper()`, en el cliente. No se pierde ni un campo.
   *
   * La que sí sería destructiva es la localidad, cuyo `u` incluye
   * `@(.direccionoper)` — repintaría el bloque de dirección con lo que ya
   * hemos escrito dentro. Por eso la localidad se escribe SIN evento.
   *
   * ## Y por eso va al final y aparte de `applyPayload`
   *
   * `applyPayload` se vuelve a ejecutar sola cada vez que PrimeFaces repinta
   * (ver `installRefill`). Si el disparo viviera ahí dentro, cada repintado
   * lanzaría otra ida y vuelta al servidor, y un clic en una pestaña acabaría
   * en una cascada de peticiones.
   */
  async function resolverCascadas(payload) {
    const oper = payload.operador || {};
    const pil = payload.piloto || {};
    const casos = [
      [`${F}provinciaoper_input`, `${F}localidadoper_input`, oper.provincia, oper.localidad],
      [`${F}provinciaPilact1_input`, `${F}localidadPilact1_input`, pil.provincia, null],
    ];
    for (const [idProv, idLoc, provincia, localidad] of casos) {
      if (!provincia) continue;
      const prov = document.getElementById(idProv);
      const loc = document.getElementById(idLoc);
      if (!prov || prov.selectedIndex <= 0) continue; // no casó: nada que despertar
      const antes = loc ? loc.options.length : 0;
      // `bubbles` porque el manejador puede estar en un ancestro; el atributo
      // `onchange` en línea se dispara igual con un evento sintético.
      prov.dispatchEvent(new Event('change', { bubbles: true }));
      const lleno = await esperarOpciones(loc, antes);
      // La localidad, en silencio. Su propio AJAX repintaría la dirección.
      if (lleno && localidad) setSelectByText(idLoc, localidad);
    }
  }

  function toDdMmYyyy(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || '');
    return m ? `${m[3]}/${m[2]}/${m[1]}` : iso;
  }

  function applyPayload(payload) {
    let filled = 0;
    // Lo que Aerset sí tenía y el formulario no aceptó — hoy siempre un
    // desplegable cuyo texto no casó con ninguna opción. Se DEVUELVE para que el
    // panel lo diga: un valor que se descarta en silencio es un campo que el
    // operador da por rellenado y firma vacío.
    const rechazados = [];
    const text = (id, value) => {
      if (value != null && value !== '' && setText(id, value)) filled += 1;
    };
    /** Un desplegable, contando el acierto y delatando el fallo. */
    const opcion = (id, value, etiqueta) => {
      if (value == null || value === '') return;
      if (setSelectByText(id, value)) filled += 1;
      else rechazados.push(`${etiqueta}: «${value}»`);
    };
    const oper = payload.operador || {};
    const op = payload.operacion || {};
    const uas = payload.uas || {};
    const pil = payload.piloto || {};

    // `opcion` y no `setSelectByText` a secas: estos dos rellenaban de verdad
    // pero NO sumaban al contador, así que «Rellenados N campos» iba por debajo
    // de lo que había hecho.
    opcion(`${F}tipoDocoper_input`, oper.doc_type, 'Tipo de documento del operador');
    text(`${F}documentooper`, oper.doc_number);
    text(`${F}nombreRazonoper`, oper.nombre_razon);
    text(`${F}apellido1oper`, oper.apellido1);
    text(`${F}apellido2oper`, oper.apellido2);
    text(`${F}viaoper`, oper.direccion);
    // La provincia SE RELLENA y la localidad NO, y no es un olvido.
    //
    // `localidadoper_input` llega con UNA sola opción —`--Seleccionar--`— y no se
    // puebla hasta que PrimeFaces recibe un `change` en la provincia y responde
    // por AJAX. Medido en el formulario en vivo (2026-08-10): 53 opciones en
    // provincia, 1 en localidad. Y ese `change` es justo lo que esta extensión
    // evita en todas partes, porque el repintado del servidor BORRA los campos
    // que se acaban de escribir sin eventos.
    //
    // Ninguno de los dos lleva asterisco en el MIR. Pagar el riesgo de vaciar
    // veintitantos campos por uno opcional no sale a cuenta; la localidad la
    // pone el operador y el panel se lo recuerda.
    opcion(`${F}provinciaoper_input`, oper.provincia, 'Provincia del operador');
    // La localidad, en silencio y SIN contar ni delatar.
    //
    // En la primera pasada su desplegable está vacío y esto no hace nada: quien
    // lo despierta es `resolverCascadas`, después. Está aquí por las pasadas
    // SIGUIENTES — un cambio de pestaña repinta desde el modelo del servidor, y
    // el servidor no conoce esta localidad porque se escribió sin evento a
    // posta (su AJAX repintaría el bloque de dirección). Sin esta línea se
    // perdería en el primer clic en «Operador».
    //
    // No pasa por `opcion` porque fallar aquí es lo NORMAL la primera vez, y
    // reportarlo como «sin casar» sería un aviso falso en cada relleno.
    setSelectByText(`${F}localidadoper_input`, oper.localidad);
    text(`${F}codPostaloper`, oper.cp);
    text(`${F}telefono1oper`, oper.telefono);
    text(`${F}emailoper`, oper.email);
    text(`${F}codigoOp`, oper.n_registro);

    text(`${F}tipo_act1`, op.tipo);
    text(`${F}fecha_act1_input`, toDdMmYyyy(op.fecha));
    if (setTimeSelects(`${F}horaInicio_act1_input`, `${F}minutosInicio_act1_input`, op.hora_inicio))
      filled += 1;
    if (setTimeSelects(`${F}horaFin_act1_input`, `${F}minutosFin_act1_input`, op.hora_fin))
      filled += 1;
    // "Lugar de protección/recuperación" are the take-off / landing points and
    // the MIR expects coordinates, not a place name. Use decimal lat, lon; fall
    // back to the place name only if the shoot has no coordinates yet.
    const punto =
      op.lat != null && op.lon != null ? `${op.lat}, ${op.lon}` : op.lugar;
    text(`${F}lugarProteccion_act1`, punto);
    text(`${F}lugarRecuperacionRem_act1`, punto);
    text(`${F}alturaRem_act1_input`, op.altura_m);
    if (op.ccaa && setMultiSelectByText(`${F}ccAas_act1_input`, op.ccaa)) filled += 1;

    opcion(`${F}tipoDocPilact1_input`, pil.doc_type, 'Tipo de documento del piloto');
    text(`${F}documentoPilact1`, pil.doc_number);
    text(`${F}nombreRazonPilact1`, pil.nombre);
    text(`${F}apellido1Pilact1`, pil.apellido1);
    text(`${F}apellido2Pilact1`, pil.apellido2);
    // Misma cascada que en el operador: provincia sí, localidad a mano.
    opcion(`${F}provinciaPilact1_input`, pil.provincia, 'Provincia del piloto');
    text(`${F}telefono1Pilact1`, pil.telefono);
    text(`${F}emailPilact1`, pil.email);
    text(`${F}desCertCompetPilPilact1`, pil.cert_competencia);
    text(`${F}desCertFormacionPilPilact1`, pil.cert_formacion);
    text(`${F}desCertSeguroPilPilact1`, pil.poliza_seguro);
    text(`${F}entidadCertSeguroPilPilact1`, pil.entidad_seguro);
    text(`${F}fechaVigCertSeguroPilPilact1_input`, toDdMmYyyy(pil.validez_seguro));

    text(`${F}nomFabricanteRpa_act1`, uas.fabricante);
    text(`${F}codModeloRpa_act1`, uas.modelo);
    text(`${F}desModeloRpa_act1`, uas.modelo);
    text(`${F}numSerieRpa_act1`, uas.numero_serie);
    if (uas.mtom_gramos != null && setNumber(`${F}mtomRpa_act1`, uas.mtom_gramos)) filled += 1;
    text(`${F}matriculaRpa_act1`, uas.matricula);
    if (uas.autonomia_min != null && setNumber(`${F}autonomiaRpa_act1`, uas.autonomia_min))
      filled += 1;
    text(`${F}autopilotoRpa_act1`, uas.autopiloto);
    text(`${F}bandaRpa_act1`, uas.banda);
    text(`${F}colorRpa_act1`, uas.color);
    text(`${F}lucesRpa_act1`, uas.luces);
    text(`${F}cargaRpa_act1`, uas.carga);
    text(`${F}vhfRpa_act1`, uas.vhf);
    text(`${F}modoSRpa_act1`, uas.modo_s);
    text(`${F}eqEmergenciaRpa_act1`, uas.eq_emergencia);
    text(`${F}visionRpa_act1`, uas.vision_adelante);
    // "Clase" is the airframe type (Ala fija / Híbrido / Rotor), not EASA class.
    if (uas.fabricante && setSelectByText(`${F}codClaseRpa_act1_input`, 'Rotor')) filled += 1;

    return { filled, rechazados };
  }

  /**
   * Los campos que el MIR marca con (*), por bloque.
   *
   * Se comprueban LEYENDO EL FORMULARIO después de rellenar, no deduciendo del
   * payload: lo que importa no es lo que creemos haber escrito, es lo que va a
   * viajar cuando el operador firme.
   */
  const OBLIGATORIOS = [
    [
      'Operador',
      [
        [`${F}emailoper`, 'correo'],
        [`${F}codigoOp`, 'nº de registro'],
      ],
    ],
    [
      'Operación',
      [
        [`${F}tipo_act1`, 'tipo'],
        [`${F}fecha_act1_input`, 'fecha'],
        [`${F}lugarProteccion_act1`, 'lugar de protección'],
        [`${F}lugarRecuperacionRem_act1`, 'lugar de recuperación'],
        [`${F}alturaRem_act1_input`, 'altura'],
        [`${F}ccAas_act1_input`, 'CC.AA.'],
      ],
    ],
    [
      'Piloto',
      [
        [`${F}documentoPilact1`, 'documento'],
        [`${F}nombreRazonPilact1`, 'nombre'],
        [`${F}desCertCompetPilPilact1`, 'certificado de competencia'],
        [`${F}desCertFormacionPilPilact1`, 'acreditación de formación'],
      ],
    ],
    [
      'UAS',
      [
        [`${F}nomFabricanteRpa_act1`, 'fabricante'],
        [`${F}codModeloRpa_act1`, 'código de modelo'],
        [`${F}desModeloRpa_act1`, 'descripción de modelo'],
        [`${F}numSerieRpa_act1`, 'nº de serie'],
        [`${F}codClaseRpa_act1_input`, 'clase'],
        [`${F}matriculaRpa_act1`, 'matrícula'],
        [`${F}mtomRpa_act1_input`, 'MTOM'],
        [`${F}autonomiaRpa_act1_input`, 'autonomía'],
        [`${F}autopilotoRpa_act1`, 'autopiloto'],
        [`${F}bandaRpa_act1`, 'banda'],
        [`${F}colorRpa_act1`, 'color'],
        [`${F}lucesRpa_act1`, 'luces'],
        [`${F}cargaRpa_act1`, 'carga'],
        [`${F}vhfRpa_act1`, 'VHF'],
        [`${F}modoSRpa_act1`, 'modo S'],
        [`${F}eqEmergenciaRpa_act1`, 'equipo de emergencia'],
        [`${F}visionRpa_act1`, 'visión adelante'],
      ],
    ],
  ];

  /** ¿Está vacío este control? Un `<select>` en su opción cero también lo está. */
  function vacio(el) {
    if (!el) return false; // no existe: no es un hueco nuestro, es otro formulario
    if (el.tagName === 'SELECT') {
      return el.multiple ? el.selectedOptions.length === 0 : !el.value || el.selectedIndex <= 0;
    }
    return !el.value || !String(el.value).trim();
  }

  /**
   * Qué queda sin rellenar, agrupado y con la causa cuando se sabe.
   *
   * Sustituye al «Rellenados N campos», que era un número con cara de éxito
   * mientras medio formulario seguía en blanco: un rodaje sin dron dejaba las
   * diecisiete casillas del UAS vacías y el panel felicitaba igual.
   */
  function loQueFalta(payload) {
    const lineas = [];
    for (const [bloque, campos] of OBLIGATORIOS) {
      const huecos = campos.filter(([id]) => vacio(document.getElementById(id)));
      if (!huecos.length) continue;
      // Bloque entero vacío y sin dato de origen: la causa es esa, no el formulario.
      if (bloque === 'UAS' && !payload.uas) {
        lineas.push('UAS: el rodaje no tiene dron asignado.');
        continue;
      }
      const nombres = huecos.map(([, n]) => n);
      // Como mucho tres por bloque: el panel mide 290px y una lista de diecisiete
      // deja de leerse. El número dice el resto.
      const muestra = nombres.slice(0, 3).join(', ');
      lineas.push({
        bloque,
        detalle: muestra + (nombres.length > 3 ? ` y ${nombres.length - 3} más` : ''),
      });
    }
    return lineas;
  }

  /**
   * El resumen de lo que ha pasado, con jerarquía.
   *
   * Antes era UNA cadena de texto pegada en un `div`: cuatro frases seguidas en
   * rojo, a 10px y en monoespaciada, dentro de un panel de 290px. Decía lo
   * correcto y no se leía — «se ve horrible» fue el diagnóstico, y era cierto.
   *
   * Ahora cada hueco es su propia línea con el bloque destacado y el detalle en
   * tono apagado, que es lo que permite encontrar «UAS» de un vistazo sin leer
   * el párrafo entero. El recuento baja al final y separado: es información de
   * consuelo, no la que decide si esto se puede firmar.
   */
  function pintarResumen(caja, { faltan, rechazados, filled }) {
    caja.replaceChildren();
    const linea = (texto, css) => {
      const n = el('div', css, texto);
      caja.appendChild(n);
      return n;
    };
    const rotulo = (texto, color) =>
      linea(
        texto,
        `margin-top:8px;font-size:9px;letter-spacing:.14em;text-transform:uppercase;color:${color}`,
      );

    if (faltan.length) {
      rotulo('Falta', AVISO).style.marginTop = '0';
      for (const { bloque, detalle } of faltan) {
        linea(bloque, `margin-top:5px;color:${AVISO};font-size:10px`);
        linea(detalle, `color:${MUTE};font-size:10px;line-height:1.4;padding-left:8px`);
      }
    }

    if (rechazados.length) {
      // Un valor que Aerset tenía y el desplegable no aceptó. Casi siempre una
      // provincia escrita de otra forma: se casa por el TEXTO de la opción, así
      // que «Santander» no encuentra «Cantabria». Antes se perdía en silencio.
      rotulo('Sin casar', AVISO);
      for (const r of rechazados) {
        linea(r, `color:${MUTE};font-size:10px;line-height:1.4;padding-left:8px`);
      }
    }

    // La zona de vuelo se dibuja sobre un mapa dentro del formulario: no hay
    // campo que rellenar, es obligatoria, y no hay forma de comprobarla desde
    // aquí. Se recuerda siempre.
    rotulo('A mano', MUTE);
    linea(
      'Dibuja la zona de vuelo en el mapa.',
      `color:${MUTE};font-size:10px;line-height:1.4;padding-left:8px`,
    );

    linea(
      `${filled} campos rellenados`,
      `margin-top:9px;padding-top:7px;border-top:1px solid ${LINE};` +
        `color:${MUTE};font-size:10px`,
    );
  }

  // ── Aerset API (via the background worker, with the user's cookies) ─────────

  function llSend(msg) {
    return new Promise((resolve) => {
      if (!chrome.runtime?.id) {
        resolve({ ok: false, error: 'reload' });
        return;
      }
      try {
        chrome.runtime.sendMessage(msg, (r) => {
          if (chrome.runtime.lastError) {
            resolve({ ok: false, error: 'reload' });
            return;
          }
          resolve(r || { ok: false });
        });
      } catch {
        resolve({ ok: false, error: 'reload' });
      }
    });
  }

  function llGet(path) {
    return new Promise((resolve) => {
      // After the extension is reloaded/updated, this content script is orphaned
      // ("Extension context invalidated") until the page reloads. Fail softly and
      // tell the user to refresh, instead of throwing an uncaught promise error.
      if (!chrome.runtime?.id) {
        resolve({ ok: false, error: 'reload' });
        return;
      }
      try {
        chrome.runtime.sendMessage({ type: 'll-get', path }, (r) => {
          if (chrome.runtime.lastError) {
            resolve({ ok: false, error: 'reload' });
            return;
          }
          resolve(r || { ok: false });
        });
      } catch {
        resolve({ ok: false, error: 'reload' });
      }
    });
  }

  // ── Panel UI ────────────────────────────────────────────────────────────────

  function el(tag, style, text) {
    const n = document.createElement(tag);
    n.style.cssText = style;
    if (text != null) n.textContent = text;
    return n;
  }

  const clamp = (v, min, max) => Math.max(min, Math.min(max, v));

  /**
   * The shoot picker: an IN-FLOW scrollable list, not a dropdown overlay.
   *
   * It used to be a styled button whose option list was `position:absolute`, and
   * that list is what covered "Rellenar formulario" as soon as there was more
   * than a couple of shoots. An overlay is also incompatible with a panel the
   * user can resize: CSS `resize` only applies when `overflow` is not `visible`,
   * and any non-visible overflow clips an absolutely-positioned child. In flow
   * the list simply takes the height the panel gives it and scrolls inside.
   *
   * Inline styles only (the MIR page's CSP blocks an injected <style>), set
   * `!important` so the page's own form reset cannot override them. The API is
   * unchanged: `.value` + `setItems` + `setPlaceholder`.
   */
  function shootList() {
    const wrap = el('div', '');
    const wrapCss = {
      'box-sizing': 'border-box',
      flex: '1 1 auto',
      'min-height': '54px',
      'margin-top': '6px',
      'overflow-y': 'auto',
      'background-color': '#171717',
      border: `1px solid ${LINE}`,
      'border-radius': '8px',
    };
    for (const [k, v] of Object.entries(wrapCss)) wrap.style.setProperty(k, v, 'important');

    let value = '';
    let rows = [];

    function paint() {
      for (const r of rows) {
        const on = r.value === value;
        r.node.style.setProperty('background-color', on ? '#1e1e1e' : 'transparent', 'important');
        r.node.style.setProperty('color', on ? ACCENT : FG, 'important');
        r.node.style.setProperty('border-left-color', on ? ACCENT : 'transparent', 'important');
      }
    }

    return {
      wrap,
      get value() {
        return value;
      },
      setPlaceholder(text) {
        value = '';
        rows = [];
        const note = el('div', '');
        const noteCss = {
          padding: '10px 8px',
          'font-family': MONO,
          'font-size': '11px',
          color: MUTE,
        };
        for (const [k, v] of Object.entries(noteCss)) note.style.setProperty(k, v, 'important');
        note.textContent = text;
        wrap.replaceChildren(note);
      },
      setItems(items) {
        // Keep the chosen shoot if it survived the refresh. Falling back to the
        // first row on every reload would silently re-aim "Rellenar formulario"
        // at another shoot while the operator was looking elsewhere.
        value = items.some((i) => i.value === value) ? value : items[0]?.value || '';
        rows = [];
        wrap.replaceChildren();
        for (const it of items) {
          const node = el('div', '');
          const rowCss = {
            padding: '7px 8px',
            'border-left': '2px solid transparent',
            'border-bottom': '1px solid rgba(255,255,255,.06)',
            'font-family': MONO,
            'font-size': '11px',
            'line-height': '1.35',
            'word-break': 'break-word',
            cursor: 'pointer',
          };
          for (const [k, v] of Object.entries(rowCss)) node.style.setProperty(k, v, 'important');
          node.textContent = it.label;
          node.addEventListener('mouseenter', () => {
            if (it.value !== value) node.style.setProperty('background-color', '#1a1a1a', 'important');
          });
          node.addEventListener('mouseleave', paint);
          node.addEventListener('click', () => {
            value = it.value;
            paint();
          });
          rows.push({ value: it.value, node });
          wrap.appendChild(node);
        }
        paint();
      },
    };
  }

  // Move the panel by its header; remember where the user leaves it.
  function makeDraggable(panel, handle) {
    let sx = 0;
    let sy = 0;
    let ox = 0;
    let oy = 0;
    let dragging = false;
    handle.style.cursor = 'move';
    handle.style.touchAction = 'none';
    handle.addEventListener('pointerdown', (e) => {
      dragging = true;
      const r = panel.getBoundingClientRect();
      panel.style.left = `${r.left}px`;
      panel.style.top = `${r.top}px`;
      panel.style.right = 'auto';
      sx = e.clientX;
      sy = e.clientY;
      ox = r.left;
      oy = r.top;
      try {
        handle.setPointerCapture(e.pointerId);
      } catch {
        /* not capturable */
      }
      e.preventDefault();
    });
    handle.addEventListener('pointermove', (e) => {
      if (!dragging) return;
      panel.style.left = `${clamp(ox + e.clientX - sx, 0, innerWidth - panel.offsetWidth)}px`;
      panel.style.top = `${clamp(oy + e.clientY - sy, 0, innerHeight - 30)}px`;
    });
    const end = async () => {
      if (!dragging) return;
      dragging = false;
      try {
        await chrome.storage.sync.set({
          panelPos: { left: parseInt(panel.style.left, 10), top: parseInt(panel.style.top, 10) },
        });
      } catch {
        /* orphaned context — position just isn't remembered */
      }
    };
    handle.addEventListener('pointerup', end);
    handle.addEventListener('pointercancel', end);
  }

  /**
   * Volver a rellenar después de cada ida y vuelta al servidor de PrimeFaces.
   *
   * Cualquier AJAX de PrimeFaces repinta su panel desde el estado del modelo y
   * **borra lo que hemos escrito sin eventos** — que es como escribimos todo, a
   * propósito. Los valores solo tienen que estar en el DOM cuando la persona
   * firme, así que se vuelven a poner cuando el repintado ha terminado.
   *
   * Dos cosas lo disparan, y la segunda no es obvia:
   *
   * 1. **Cambiar de pestaña** (Operador ↔ Actividad).
   * 2. **Marcar una CC.AA. a mano.** Ese campo lleva la llamada colgada del
   *    `change` en su propio HTML:
   *
   *        onchange="PrimeFaces.ab({s:'…ccAas_act1', e:'change', f:'formCampos', …})"
   *
   *    Es decir: alguien que rellena con nosotros y luego añade una comunidad
   *    —lo más natural del mundo— provoca un repintado que se lleva los otros
   *    veintitantos campos. Sin esto, el fallo aparece justo cuando la persona
   *    está a punto de firmar, y en un formulario cuya sesión va con certificado
   *    digital recargar no es gratis.
   *
   * NOSOTROS no disparamos ese `change` en ningún momento: escribimos el
   * `<select>` en silencio y pintamos la casilla a mano (ver `pintarSeleccion`).
   * Esto es para cuando lo dispara el operador.
   */
  function installRefill() {
    if (window.__llRefill) return;
    window.__llRefill = true;
    document.addEventListener(
      'click',
      (e) => {
        if (!lastPayload || !e.target.closest) return;
        const disparador = e.target.closest(
          '.ui-tabs-header, .ui-tabs-nav a, [role="tab"], .ui-selectmanymenu',
        );
        if (!disparador) return;
        // Varias veces: el AJAX termina en un momento que no conocemos. Es una
        // apuesta y está anotada como tal en el FIELD-MAP — lo determinista
        // sería observar el DOM, no cronometrar.
        for (const ms of [300, 700, 1200, 1800, 2600]) {
          setTimeout(() => {
            if (lastPayload) applyPayload(lastPayload);
          }, ms);
        }
      },
      true,
    );
  }

  const MIN_H = 190;
  const DEFAULT_H = 300;

  // Restore the saved position and height, clamped to the current viewport.
  async function restoreGeometry(panel) {
    let saved;
    try {
      saved = await chrome.storage.sync.get(['panelPos', 'panelHeight']);
    } catch {
      return;
    }
    if (typeof saved.panelHeight === 'number') {
      panel.style.height = `${clamp(saved.panelHeight, MIN_H, innerHeight - 40)}px`;
    }
    const pos = saved.panelPos;
    if (!pos || typeof pos.left !== 'number') return;
    panel.style.left = `${clamp(pos.left, 0, innerWidth - panel.offsetWidth)}px`;
    panel.style.top = `${clamp(pos.top, 0, innerHeight - 30)}px`;
    panel.style.right = 'auto';
  }

  // The panel is resized with the native CSS grip, which fires no event of its
  // own — a ResizeObserver is the only way to hear it. Debounced, because a
  // slow drag would otherwise burn through `storage.sync`'s write quota.
  function rememberHeight(panel) {
    if (typeof ResizeObserver !== 'function') return;
    let timer = null;
    new ResizeObserver(() => {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        try {
          await chrome.storage.sync.set({ panelHeight: panel.offsetHeight });
        } catch {
          /* orphaned context — the height just isn't remembered */
        }
      }, 500);
    }).observe(panel);
  }

  async function injectPanel() {
    if (document.getElementById('aerset-mir-panel')) return;

    // A flex COLUMN with a fixed height, so the shoot list is the only part
    // that grows: that is what makes the resize grip mean something. `resize`
    // needs a non-visible `overflow`, hence `overflow:hidden` here and the
    // scrolling living inside the list.
    const panel = el(
      'div',
      `position:fixed;top:80px;right:16px;z-index:2147483647;width:290px;box-sizing:border-box;` +
        `height:${DEFAULT_H}px;min-height:${MIN_H}px;max-height:90vh;resize:vertical;overflow:hidden;` +
        `display:flex;flex-direction:column;` +
        `background:${BG};color:${FG};border:1px solid ${LINE};border-radius:10px;padding:14px;` +
        `font-family:${MONO};font-size:12px;box-shadow:0 8px 24px rgba(0,0,0,.4)`,
    );
    panel.id = 'aerset-mir-panel';

    // Header doubles as the drag handle.
    const title = el(
      'div',
      'flex:0 0 auto;display:flex;align-items:center;justify-content:space-between;user-select:none;' +
        'font-weight:700;letter-spacing:.05em',
    );
    const brand = el('span', '', 'Aerset');
    brand.appendChild(el('span', `color:${ACCENT}`, ' ▍'));
    const grip = el('span', `color:${MUTE};font-size:14px;line-height:1;letter-spacing:-2px`, '⠿⠿');
    grip.title = 'Arrastra para mover';
    title.append(brand, grip);

    // ABOVE the list on purpose. Below it, the list — which is the part that
    // grows with the number of shoots — pushed the button out of sight.
    const btn = el(
      'button',
      `flex:0 0 auto;margin-top:10px;width:100%;background:${ACCENT};color:#0d0d0d;border:0;border-radius:8px;` +
        `padding:9px;font-family:${MONO};font-size:12px;font-weight:700;text-transform:uppercase;` +
        `letter-spacing:.08em;cursor:pointer`,
      'Rellenar formulario',
    );

    const listHead = el(
      'div',
      'flex:0 0 auto;display:flex;align-items:center;justify-content:space-between;margin-top:12px',
    );
    const label = el(
      'div',
      `color:${MUTE};text-transform:uppercase;letter-spacing:.1em;font-size:10px`,
      'Rodaje',
    );
    // The list also reloads on its own when this tab regains focus; the button
    // is for the case where the studio is open in another window that never
    // took the focus away from this one.
    const refreshBtn = el(
      'button',
      `background:transparent;color:${MUTE};border:1px solid ${LINE};border-radius:6px;` +
        `padding:2px 7px;font-family:${MONO};font-size:11px;line-height:1.2;cursor:pointer`,
      '↻',
    );
    refreshBtn.type = 'button';
    refreshBtn.title = 'Recargar rodajes';
    listHead.append(label, refreshBtn);

    const dropdown = shootList();

    // `max-height` con scroll propio: el aviso de lo que falta puede tener cuatro
    // líneas, y sin techo empujaría la lista de rodajes fuera del panel — que es
    // el mismo fallo por el que el botón de rellenar se subió arriba.
    const status = el(
      'div',
      `flex:0 0 auto;margin-top:8px;max-height:96px;overflow-y:auto;` +
        `font-size:10px;line-height:1.5;color:${MUTE}`,
    );

    // Shown only when there is no token. One click, no copy and paste: the user
    // authenticates on our own page and the token comes back to the extension.
    const connectBtn = el(
      'button',
      `display:none;flex:0 0 auto;margin-top:8px;width:100%;background:transparent;color:${FG};` +
        `border:1px solid rgba(255,255,255,.35);border-radius:8px;padding:8px;font-family:${MONO};font-size:11px;` +
        `text-transform:uppercase;letter-spacing:.08em;cursor:pointer`,
      'Conectar con Aerset',
    );
    connectBtn.addEventListener('click', async () => {
      status.style.color = MUTE;
      status.textContent = 'Abriendo Aerset…';
      // The answer only says whether the tab opened. What repaints this panel is
      // `chrome.storage.onChanged` further down, so however long the person
      // takes to authorize — and whether or not they come back to this tab —
      // the panel catches up on its own.
      const r = await llSend({ type: 'll-connect' });
      if (r.ok) {
        status.textContent = 'Autoriza en la pestaña que se ha abierto. Esto se actualiza solo.';
        return;
      }
      // Show what actually failed. "Inténtalo de nuevo" is useless when the
      // cause is a fixed one — a blocked auth URL, a missing permission — and
      // retrying will never help.
      status.style.color = '#f0705f';
      status.textContent =
        r.error === 'reload'
          ? 'Extensión actualizada: recarga esta página (F5).'
          : `No se pudo abrir Aerset: ${r.error ?? 'sin detalle'}`;
    });

    // Settings: the Aerset base URL. DEBUG BUILDS ONLY — in the Chrome Web
    // Store copy this field is never created, so the extension can only ever
    // talk to app.aerset.com. What decides is the browser
    // (`chrome.management.getSelf().installType`), not a preference a user
    // could switch on; see `esDepuracion()` in background.js.
    const mode = await llSend({ type: 'll-mode' });
    const details = document.createElement('details');
    if (mode.debug) {
      const gear = el(
        'summary',
        `margin-top:8px;color:${MUTE};font-size:10px;text-transform:uppercase;cursor:pointer;` +
          'list-style:none',
        'URL de Aerset (depuración)',
      );
      details.style.cssText = 'flex:0 0 auto;margin-top:4px';
      const baseInput = el(
        'input',
        `margin-top:6px;width:100%;background:#171717;color:${FG};border:1px solid ${LINE};` +
          `border-radius:6px;padding:6px;font-family:${MONO};font-size:11px`,
      );
      // Empty means production, and the placeholder says so instead of
      // leaving it to be guessed.
      baseInput.placeholder = mode.base || 'https://app.aerset.com';
      // chrome.storage throws if this script was orphaned by an extension reload.
      // `aersetBase`, the key `background.js` reads (`BASE_KEY` there, which
      // also moves it from its name before the 2026-10-02 rename).
      let aersetBase;
      try {
        ({ aersetBase } = await chrome.storage.sync.get('aersetBase'));
      } catch {
        aersetBase = null;
      }
      baseInput.value = aersetBase || '';
      baseInput.addEventListener('change', async () => {
        try {
          await chrome.storage.sync.set({ aersetBase: baseInput.value.trim() });
        } catch {
          /* orphaned context — the page needs a reload */
        }
        // No reload call here: writing to storage already fires `onChanged`,
        // which is the single place this panel repaints from.
      });
      details.append(gear, baseInput);
    }

    panel.append(title, btn, listHead, dropdown.wrap, status, connectBtn);
    if (mode.debug) panel.append(details);
    document.body.appendChild(panel);
    makeDraggable(panel, title);
    restoreGeometry(panel);
    rememberHeight(panel);
    installRefill();

    // Every repaint is numbered. Two causes in a row — the token arrives while
    // the URL changes — start two loads, and without this the one that happens
    // to finish first could paint over the good one.
    let generation = 0;
    // The list as it was last painted, to tell a refresh that changed something
    // from one that did not.
    let painted = null;
    let loading = false;
    let lastLoadAt = 0;

    function setBusy(on) {
      loading = on;
      refreshBtn.disabled = on;
      refreshBtn.style.setProperty('opacity', on ? '0.4' : '1');
    }

    /**
     * Read the shoots again.
     *
     * `silent` is for the automatic reloads (this tab regaining focus): it must
     * not blank the list the operator is looking at, and it must not overwrite
     * the status line — "Rellenados 23 campos" is the answer to the last thing
     * they did — unless the answer actually changed or failed.
     */
    async function loadShoots(opts) {
      const silent = opts?.silent === true;
      // Focus and visibility fire together when a tab comes back; one reload is
      // enough, and a burst of tab switching must not become a burst of
      // requests.
      if (silent && (loading || Date.now() - lastLoadAt < 1500)) return;
      lastLoadAt = Date.now();
      const mine = ++generation;
      setBusy(true);
      if (!silent) {
        status.style.color = MUTE;
        status.textContent = 'Cargando rodajes…';
        // Only when there is nothing to keep. `setPlaceholder` empties the list,
        // and emptying it FORGETS THE CHOSEN SHOOT: pressing ↻ moved the fill
        // button's target back to the first row. Measured, not imagined.
        if (painted === null) dropdown.setPlaceholder('Cargando…');
      }
      const r = await llGet('/studio/api/mir/shoots');
      if (mine !== generation) return; // a newer repaint is already under way
      setBusy(false);
      // THIS function owns the connect button, in both directions. It only
      // knew how to show it; hiding it was the job of the "connect" reply, so a
      // token arriving by any other route left the button sitting on top of an
      // already valid session.
      connectBtn.style.display = 'none';
      if (r.error === 'noauth') {
        // Not connected yet: offer the one-click grant instead of an error.
        painted = null;
        status.style.color = MUTE;
        status.textContent = 'Conecta la extensión con tu cuenta de Aerset.';
        dropdown.setPlaceholder('Sin conectar');
        connectBtn.style.display = 'block';
        return;
      }
      if (r.error === 'reload') {
        status.style.color = '#f0705f';
        status.textContent = 'Extensión actualizada: recarga esta página (F5).';
        return;
      }
      if (!r.ok) {
        // With no URL field to check, nobody is told to check it: in the store
        // copy that sentence pointed at a setting that does not exist.
        const revisa = mode.debug ? ' Revisa la URL abajo.' : '';
        status.style.color = '#f0705f';
        // Aerset's own words when it sent any: it knows whether this is a
        // dead credential or an account outside the closed beta, and only one
        // of those is fixed by connecting again.
        status.textContent =
          r.detalle ||
          (r.error === 'auth'
            ? `La credencial ya no vale: vuelve a conectar.${revisa}`
            : `No se pudo conectar con Aerset.${revisa}`);
        connectBtn.style.display = 'block';
        if (mode.debug) details.open = true;
        return;
      }
      const items = r.data.map((s) => ({ value: s.id, label: s.label }));
      const signature = JSON.stringify(items);
      const changed = signature !== painted;
      painted = signature;
      if (!changed && silent) return; // nothing moved: leave the panel alone
      status.style.color = MUTE;
      if (!items.length) {
        dropdown.setPlaceholder('Sin rodajes');
        status.textContent = 'No tienes rodajes en Aerset.';
        return;
      }
      if (changed) dropdown.setItems(items);
      status.textContent = silent
        ? `Lista actualizada: ${items.length} rodajes.`
        : `${items.length} rodajes. Elige uno y rellena.`;
    }

    refreshBtn.addEventListener('click', () => loadShoots());

    btn.addEventListener('click', async () => {
      const id = dropdown.value;
      if (!id) return;
      status.style.color = MUTE;
      status.textContent = 'Rellenando…';
      const r = await llGet(`/studio/api/mir/payload?shoot=${encodeURIComponent(id)}`);
      if (r.error === 'reload') {
        status.style.color = '#f0705f';
        status.textContent = 'Extensión actualizada: recarga esta página (F5).';
        return;
      }
      if (!r.ok) {
        status.style.color = '#f0705f';
        status.textContent = 'No se pudo leer el rodaje.';
        return;
      }
      lastPayload = r.data;
      const { filled, rechazados } = applyPayload(r.data);
      // Después de todo lo demás: despierta la localidad, que llega vacía hasta
      // que el servidor responde. Tarda lo que tarde la red, así que el panel lo
      // dice en vez de parecer colgado.
      status.textContent = 'Rellenando… (esperando las localidades)';
      await resolverCascadas(r.data);
      // El resumen se calcula AHORA, leyendo el formulario ya completo: antes de
      // la cascada la localidad estaría vacía y el aviso mentiría.
      pintarResumen(status, {
        faltan: loQueFalta(r.data),
        rechazados,
        filled,
      });
    });

    // ── The panel renders from `chrome.storage`, never from a mount snapshot ──
    //
    // This panel lives for as long as the MIR form stays open, and the
    // authorization happens in ANOTHER tab. Reading the state once at startup
    // was the bug: the credential was saved, Aerset said "Extensión
    // conectada", and here it still read "Sin conectar" until the page was
    // reloaded. It happened whenever the token did not arrive as the reply to
    // this one button — authorizing from the studio menu, taking longer than
    // the reply allowed, or having more than one form tab open.
    //
    // `chrome.storage.onChanged` reaches EVERY tab where the panel is alive, so
    // the stored state and the painted state cannot drift apart. It works in
    // reverse too: if the credential disappears, the panel offers to connect
    // again without anyone reloading anything.
    try {
      chrome.storage.onChanged.addListener((changes, area) => {
        if (area === 'local' && 'token' in changes) loadShoots();
        else if (area === 'sync' && 'aersetBase' in changes) loadShoots();
      });
    } catch {
      /* orphaned context — the page needs a reload anyway */
    }

    // ── And the shoots are read again, not once ──────────────────────────────
    //
    // The list used to be fetched exactly once, when the panel was injected, and
    // after that only when the credential changed. So a shoot created in the
    // studio — the normal way to use this: prepare the shoot, then go and file
    // it — did not exist for a form tab that was already open, and the only way
    // out was reloading the whole MIR page. That is a page whose session comes
    // from a digital certificate, so reloading it is not free.
    //
    // The studio is another tab, so coming back to this one is exactly the
    // moment the data may have changed: that is what these two listeners are.
    // The ↻ button covers the rest (a second window, a change made from the
    // phone) without anyone having to guess when the list last refreshed.
    const onBack = () => {
      if (document.visibilityState === 'visible') loadShoots({ silent: true });
    };
    document.addEventListener('visibilitychange', onBack);
    window.addEventListener('focus', onBack);

    loadShoots();
  }

  if (document.body) injectPanel();
  else document.addEventListener('DOMContentLoaded', injectPanel);
})();
