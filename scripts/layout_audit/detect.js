// SPDX-License-Identifier: AGPL-3.0-or-later
// The layout detector of ADR-058. It runs INSIDE the page (Runtime.evaluate) and
// returns plain findings; it imports nothing and touches nothing.
//
// Written as one function expression so `audit.mjs` can send its source over CDP.
// Each rule answers one question from the ADR, and each one has an escape hatch
// that a person writes on purpose, with the reason next to it in the markup:
//
//   data-allow-truncate      «…» is right here (an identifier, a hash, a file name)
//   data-intrinsic-width     this block keeps its own width (a chip, an inline action)
//   data-reading-width       a justified reading width (prose, a sign-in card)
//   data-allow-partial-row   this grid's cell count is decided by the data
//   data-allow-scroll        this region scrolls on purpose on a fixed-size screen
//   data-layout-ignore       a third party's DOM (a map, a chart canvas)
//
(options) => {
  const VW = document.documentElement.clientWidth;
  const VH = window.innerHeight;
  const MOBILE = VW < 640;
  const out = [];
  const seen = new Set();

  const IGNORE =
    '[data-layout-ignore],.maplibregl-map,.maplibregl-canvas-container,svg,canvas,video,iframe,' +
    'astro-dev-toolbar,vite-error-overlay,[aria-hidden="true"],.sr-only,template,noscript';

  const style = (el) => getComputedStyle(el);
  const rectOf = (el) => el.getBoundingClientRect();
  const doc = (r) => ({
    x: Math.round(r.left + window.scrollX),
    y: Math.round(r.top + window.scrollY),
    w: Math.round(r.width),
    h: Math.round(r.height),
  });

  function visible(el) {
    if (!(el instanceof Element)) return false;
    const cs = style(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || cs.visibility === 'collapse') return false;
    if (Number(cs.opacity) === 0) return false;
    // Content of a closed <details> keeps a layout box in Chrome (it is skipped
    // by content-visibility, not removed), and nobody sees it.
    if (typeof el.checkVisibility === 'function' && !el.checkVisibility({ contentVisibilityAuto: true })) return false;
    const closed = el.closest('details:not([open])');
    if (closed && !el.closest('summary') && el !== closed) return false;
    const r = rectOf(el);
    return r.width > 0 && r.height > 0;
  }

  const ignored = (el) => Boolean(el.closest(IGNORE));
  const allowed = (el, attr) => Boolean(el.closest(`[${attr}]`));
  const inFlow = (el) => {
    const p = style(el).position;
    return p !== 'absolute' && p !== 'fixed';
  };

  function contentBox(el) {
    const cs = style(el);
    const r = rectOf(el);
    const pl = parseFloat(cs.paddingLeft) + parseFloat(cs.borderLeftWidth);
    const pr = parseFloat(cs.paddingRight) + parseFloat(cs.borderRightWidth);
    return { left: r.left + pl, right: r.right - pr, width: r.width - pl - pr };
  }

  function alpha(color) {
    const m = color.match(/rgba?\(([^)]+)\)/);
    if (!m) return color === 'transparent' ? 0 : 1;
    const parts = m[1].split(/[ ,/]+/).filter(Boolean);
    return parts.length > 3 ? parseFloat(parts[3]) : 1;
  }

  // A block that reads as a BOX: a card, a panel, a form frame, a table frame.
  // Those are the ones whose width the eye compares; a paragraph is not.
  function boxed(el) {
    const cs = style(el);
    // A 2 px progress bar or a rule is not a box anyone compares widths of.
    const size = rectOf(el);
    if (size.height < 24 || size.width < 40) return false;
    const sides = ['Top', 'Right', 'Bottom', 'Left'].filter(
      (s) => parseFloat(cs[`border${s}Width`]) > 0 && cs[`border${s}Style`] !== 'none' && alpha(cs[`border${s}Color`]) > 0.05,
    ).length;
    if (sides >= 3) return true;
    if (cs.boxShadow && cs.boxShadow !== 'none') return true;
    if (alpha(cs.backgroundColor) > 0.05) {
      const parent = el.parentElement;
      if (parent && style(parent).backgroundColor !== cs.backgroundColor) return true;
    }
    return ['TABLE', 'FORM', 'FIELDSET'].includes(el.tagName);
  }

  const INTRINSIC_TAGS = new Set([
    'A', 'BUTTON', 'INPUT', 'SELECT', 'TEXTAREA', 'LABEL', 'SUMMARY', 'IMG', 'PICTURE',
    'SVG', 'CANVAS', 'VIDEO', 'IFRAME', 'BR', 'HR', 'OPTION', 'SPAN', 'CODE', 'KBD', 'TIME', 'ABBR',
  ]);
  function intrinsic(el) {
    if (INTRINSIC_TAGS.has(el.tagName)) return true;
    if (el.getAttribute('role') === 'button') return true;
    const d = style(el).display;
    return d.startsWith('inline') || d === 'contents' || d === 'table-cell';
  }

  function selector(el) {
    const parts = [];
    let node = el;
    for (let depth = 0; node && node.nodeType === 1 && depth < 5; depth++) {
      let part = node.tagName.toLowerCase();
      if (node.id) {
        parts.unshift(`${part}#${CSS.escape(node.id)}`);
        break;
      }
      const slot = node.getAttribute('data-slot') || node.getAttribute('data-sidebar');
      if (slot) part += `[data-${node.hasAttribute('data-slot') ? 'slot' : 'sidebar'}="${slot}"]`;
      const classes = [...node.classList].filter((c) => /^[a-z0-9-]+$/i.test(c)).slice(0, 2);
      if (classes.length) part += `.${classes.join('.')}`;
      parts.unshift(part);
      node = node.parentElement;
    }
    return parts.join(' > ');
  }

  function source(el) {
    const owner = el.closest('[data-astro-source-file]');
    if (!owner) return null;
    const file = owner.getAttribute('data-astro-source-file') || '';
    const at = file.indexOf('/apps/');
    const loc = owner.getAttribute('data-astro-source-loc');
    return `${at >= 0 ? file.slice(at + 1) : file}${loc ? `:${loc.split(':')[0]}` : ''}`;
  }

  function snippet(el) {
    return (el.innerText || el.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  }

  function report(kind, el, detail, cropEl) {
    const key = `${kind}|${selector(el)}|${Math.round(rectOf(el).left)}|${Math.round(rectOf(el).top)}`;
    if (seen.has(key)) return;
    seen.add(key);
    // Tagged so the capture can find them again after scrolling (sticky and
    // scroll-driven layouts move once the page scrolls).
    const n = out.length;
    el.setAttribute('data-layout-finding', String(n));
    (cropEl || el).setAttribute(`data-layout-context-${n}`, '');
    out.push({
      id: n,
      kind,
      selector: selector(el),
      source: source(el),
      text: snippet(el),
      detail,
      rect: doc(rectOf(el)),
      crop: doc(rectOf(cropEl || el)),
    });
  }

  const all = [...document.body.querySelectorAll('*')].filter((el) => !ignored(el) && visible(el));

  // (a) the PAGE scrolls sideways. Name the outermost element that pokes out,
  // never the hundred descendants that ride along with it.
  const scrollW = document.documentElement.scrollWidth;
  if (scrollW > VW + 1) {
    const clipped = (el) => {
      for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
        const ox = style(p).overflowX;
        if (ox !== 'visible') return true;
        if (style(p).position === 'fixed') return true;
      }
      return false;
    };
    const culprits = all.filter((el) => {
      if (!inFlow(el) && style(el).position === 'fixed') return false;
      const r = rectOf(el);
      return (r.right > VW + 1 || r.left < -1) && !clipped(el);
    });
    const outer = culprits.filter((el) => !culprits.includes(el.parentElement));
    for (const el of outer.slice(0, 6)) {
      report('page-scroll', el, `la página mide ${scrollW} px en un ancho de ${VW}: este elemento llega a ${Math.round(rectOf(el).right)} px`);
    }
    if (!outer.length) report('page-scroll', document.body, `la página mide ${scrollW} px en un ancho de ${VW}`);
  }

  for (const el of all) {
    const cs = style(el);
    const ownText = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());

    // (b) text cut with «…» or clipped. Identifiers say so with data-allow-truncate.
    if (!allowed(el, 'data-allow-truncate') && !['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName)) {
      const wide = el.scrollWidth > el.clientWidth + 1;
      const tall = el.scrollHeight > el.clientHeight + 1;
      if (cs.textOverflow === 'ellipsis' && wide) {
        report('truncated', el, `texto cortado con «…»: ${el.scrollWidth} px de texto en ${el.clientWidth} px`);
      } else if (cs.webkitLineClamp && cs.webkitLineClamp !== 'none' && tall) {
        report('truncated', el, `texto cortado a ${cs.webkitLineClamp} líneas (line-clamp)`);
      } else if (ownText && wide && (cs.overflowX === 'hidden' || cs.overflowX === 'clip') && cs.whiteSpace.startsWith('nowrap')) {
        report('truncated', el, `texto recortado sin aviso: ${el.scrollWidth} px en ${el.clientWidth} px`);
      }
    }

    // (d) content that leaves its box. Only boxes with overflow visible; the
    // culprit is the in-flow descendant that crosses the right edge.
    if (boxed(el) && cs.overflowX === 'visible' && el.scrollWidth > el.clientWidth + 2 && !allowed(el, 'data-allow-bleed')) {
      const right = rectOf(el).right;
      // What the eye sees leave the box: a visible box, or the text itself. An
      // invisible padding box poking out (a ghost button's ring) is not a spill.
      const inkRight = (c) => {
        if (boxed(c)) return rectOf(c).right;
        const range = document.createRange();
        range.selectNodeContents(c);
        const r = range.getBoundingClientRect();
        return r.width > 0 ? r.right : -Infinity;
      };
      const spill = [...el.querySelectorAll('*')].find(
        (c) => visible(c) && inFlow(c) && !ignored(c) && rectOf(c).right > right + 2 && inkRight(c) > right + 2,
      );
      if (spill) {
        report('overflow', spill, `se sale ${Math.round(rectOf(spill).right - right)} px por la derecha de su caja`, el);
      } else if (ownText) {
        report('overflow', el, `su texto se sale ${el.scrollWidth - el.clientWidth} px de la caja`);
      }
    }
  }

  // (c) ORPHANS in a vertical stack: a boxed block narrower than its siblings,
  // or a boxed block floating in a wide column with air on its right.
  const stacks = new Set(all.map((el) => el.parentElement).filter(Boolean));
  for (const parent of stacks) {
    if (ignored(parent) || !visible(parent)) continue;
    const cs = style(parent);
    const flexColumn = cs.display.includes('flex') && cs.flexDirection.startsWith('column');
    const block = cs.display === 'block' || cs.display === 'flow-root' || cs.display === 'list-item';
    const tracks = cs.display.includes('grid') ? cs.gridTemplateColumns.replace(/\[[^\]]*\]/g, ' ').trim().split(/\s+/).filter(Boolean) : [];
    const oneColumnGrid = cs.display.includes('grid') && tracks.length === 1;
    if (!(flexColumn || block || oneColumnGrid)) continue;
    const box = contentBox(parent);
    if (box.width < 240) continue;
    const children = [...parent.children].filter((c) => visible(c) && inFlow(c) && !ignored(c) && !intrinsic(c));
    if (children.length === 0) continue;
    const fills = (c) => rectOf(c).width >= box.width * 0.98;
    const filled = children.some(fills);
    for (const child of children) {
      if (!boxed(child) || fills(child)) continue;
      if (allowed(child, 'data-intrinsic-width') || allowed(child, 'data-reading-width')) continue;
      if (child.closest('[data-sidebar],[data-slot="sidebar"]')) continue;
      const r = rectOf(child);
      const ratio = r.width / box.width;
      const leftGap = r.left - box.left;
      const rightGap = box.right - r.right;
      if (filled && ratio < 0.9) {
        report('orphan-width', child, `ocupa el ${Math.round(ratio * 100)} % de su columna (${Math.round(r.width)} de ${Math.round(box.width)} px) mientras sus hermanos la llenan`, parent);
      } else if (!filled && box.width >= 600 && ratio < 0.75 && rightGap > 120 && leftGap < 32) {
        report('orphan-floating', child, `flota con ${Math.round(rightGap)} px de aire a la derecha: ocupa el ${Math.round(ratio * 100)} % de una columna de ${Math.round(box.width)} px`, parent);
      }
    }
  }

  // (c') ORPHANS in a grid: a lone card in a row, or a last row left hanging.
  for (const grid of all) {
    const cs = style(grid);
    if (!cs.display.includes('grid')) continue;
    // `auto-fit` reports its collapsed (empty) tracks as `0px`: they are not
    // columns anybody sees, and counting them would accuse the very fix.
    const tracks = cs.gridTemplateColumns
      .replace(/\[[^\]]*\]/g, ' ')
      .trim()
      .split(/\s+/)
      .filter((t) => t && parseFloat(t) > 0);
    // 2 to 12 tracks: more than twelve is a chart drawn with a grid (a year of
    // days), not a layout.
    if (tracks.length < 2 || tracks.length > 12) continue;
    if (allowed(grid, 'data-allow-partial-row')) continue;
    // Occupancy counts what is LAID OUT, visible or not: a half that is still
    // fading in occupies its cell.
    const laidOut = (c) => style(c).display !== 'none' && rectOf(c).width > 0 && rectOf(c).height > 0;
    const items = [...grid.children].filter((c) => laidOut(c) && inFlow(c) && !ignored(c));
    if (items.length === 0) continue;
    // Only a grid of BOXES leaves a visible hole: link columns, a definition
    // list or a row of words read as text and their last row is not «a card».
    if (!items.some((i) => boxed(i))) continue;
    const box = contentBox(grid);
    const gap = parseFloat(cs.columnGap) || 0;
    const widths = tracks.map((t) => parseFloat(t)).filter((n) => Number.isFinite(n));
    const track = widths.length ? widths.reduce((a, b) => a + b, 0) / widths.length : box.width / tracks.length;
    // ROWS by vertical overlap, not by equal tops: with `items-center` a short
    // column starts lower than its tall neighbour and is still beside it.
    const rows = [];
    for (const item of [...items].sort((x, y) => rectOf(x).top - rectOf(y).top)) {
      const r = rectOf(item);
      const row = rows.find((g) => r.top < g.bottom - 2 && r.bottom > g.top + 2);
      if (row) {
        row.items.push(item);
        row.top = Math.min(row.top, r.top);
        row.bottom = Math.max(row.bottom, r.bottom);
      } else rows.push({ items: [item], top: r.top, bottom: r.bottom });
    }
    if (rows.length > 2) continue; // a long gallery: the last row is the data's, not the layout's
    for (const [index, row] of rows.entries()) {
      const band = row.items;
      const used = band.reduce((sum, i) => sum + rectOf(i).width, 0) + gap * Math.max(0, band.length - 1);
      const empty = Math.round((box.width - used) / (track + gap));
      if (empty < 1) continue;
      const lone = band.length === 1;
      if (lone && !boxed(band[0])) continue;
      if (!lone && used / box.width >= 0.5) continue;
      const last = index === rows.length - 1 && rows.length > 1;
      const what = lone
        ? last
          ? 'la última fila deja una tarjeta descolgada'
          : 'una tarjeta sola en una fila'
        : 'una fila a medio llenar';
      report('orphan-grid', lone ? band[0] : grid, `${what}: rejilla de ${tracks.length} columnas con ${empty} hueco${empty > 1 ? 's' : ''} vacío${empty > 1 ? 's' : ''} a su lado`, grid);
    }
  }

  // Forms on a phone: inputs and the submit button fill the form.
  if (MOBILE) {
    for (const form of all.filter((el) => el.tagName === 'FORM')) {
      const box = contentBox(form);
      if (box.width < 200) continue;
      // A form with nothing to WRITE is a row's action (mark, delete, assign
      // with hidden fields): it keeps its width, as the house CSS rule does.
      const writes = [...form.querySelectorAll('input, select, textarea')].some(
        (c) => !['hidden', 'submit', 'button', 'image'].includes(c.type) && (visible(c) || c.tagName === 'SELECT'),
      );
      if (!writes) continue;
      const controls = [...form.querySelectorAll('input, select, textarea, button[type="submit"], button:not([type])')].filter(
        (c) => visible(c) && !ignored(c) && !['checkbox', 'radio', 'hidden', 'range', 'color', 'file'].includes(c.type),
      );
      for (const c of controls) {
        if (allowed(c, 'data-intrinsic-width')) continue;
        const r = rectOf(c);
        // A native control drawn 1 px wide is one an enhancer replaced (the
        // house's custom select): the visible control is its sibling.
        if (r.width < 24) continue;
        if (r.width >= box.width * 0.85) continue;
        const sharesRow = controls.some((o) => o !== c && Math.abs(rectOf(o).top - r.top) < 8);
        const sibling = [...(c.parentElement?.children || [])].some((o) => o !== c && visible(o) && Math.abs(rectOf(o).top - r.top) < 8 && rectOf(o).width > 24);
        if (sharesRow || sibling) continue;
        report('form-narrow', c, `en móvil ocupa ${Math.round(r.width)} de ${Math.round(box.width)} px del formulario`, form);
      }
      // The opposite failure, and the one form-narrow is blind to: a text field
      // sharing its row with an action that took the row. The studio assistant
      // on a phone, 2026-10-31: the submit stretched to 100 % by the house rule
      // and the question field left one letter wide.
      for (const c of controls) {
        if (c.tagName !== 'TEXTAREA' && !['text', 'search', 'email', 'url', ''].includes(c.type)) continue;
        if (allowed(c, 'data-intrinsic-width')) continue;
        const r = rectOf(c);
        if (r.width >= box.width * 0.4) continue;
        const crowder = controls.find((o) => o !== c && o.tagName !== 'INPUT' && o.tagName !== 'TEXTAREA' && rectOf(o).top < r.bottom && rectOf(o).bottom > r.top && rectOf(o).width > r.width);
        if (!crowder) continue;
        report('field-squeezed', c, `en móvil el campo ocupa ${Math.round(r.width)} de ${Math.round(box.width)} px: su fila se la lleva ${crowder.tagName.toLowerCase()} (${Math.round(rectOf(crowder).width)} px)`, form);
      }
    }
  }

  // (e) fixed-size screens: everything fits without scrolling.
  if (options && options.fixed) {
    const scrollH = document.documentElement.scrollHeight;
    if (scrollH > VH + 1) {
      report('fixed-overflow', document.body, `pantalla de tamaño fijo: el documento mide ${scrollH} px de alto en ${VH}`);
    }
    for (const el of all) {
      const cs = style(el);
      if (!['auto', 'scroll'].includes(cs.overflowY) || allowed(el, 'data-allow-scroll')) continue;
      if (el.scrollHeight > el.clientHeight + 1) {
        report('fixed-overflow', el, `obliga a desplazarse: ${el.scrollHeight} px de contenido en ${el.clientHeight} px`);
      }
    }
  }

  return { viewport: { width: VW, height: VH }, scrollWidth: scrollW, findings: out };
}
