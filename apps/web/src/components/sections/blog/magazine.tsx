// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

/**
 * El blog, con la maqueta de revista del template Meridian.
 *
 * Es el bloque del template TAL CUAL —portada, destacado, archivo agrupado por
 * mes y polaroid por artículo— con tres únicas diferencias, y ninguna es
 * estética:
 *
 * 1. Los artículos ENTRAN POR PROPS. El template los llevaba escritos en un
 *    array dentro del propio componente; aquí vienen de Sanity, así que
 *    publicar no toca código.
 * 2. Hay filtro por categoría. Se compone con las mismas clases de meta que ya
 *    usa el archivo, para que no se note que no venía de fábrica.
 * 3. El archivo está PAGINADO en el servidor, y tanto la página como la
 *    categoría son enlaces con dirección propia.
 *
 * ## Por qué la paginación sustituye al «ver más», y no convive con él
 *
 * El template revelaba de golpe el resto de un array que ya estaba entero en el
 * navegador. Ahora cada página es una consulta distinta, así que un «ver más»
 * solo podría estirar la página actual —doce artículos— mientras al lado los
 * enlaces de página hablan del archivo completo: dos controles diciendo dos
 * cosas distintas sobre cuántos artículos hay. Y el que se queda es el enlace,
 * no el botón: tiene URL que compartir, la indexa un buscador y funciona sin
 * JavaScript, tres cosas que el «ver más» no hacía ninguna.
 *
 * Por lo mismo el índice de categorías son enlaces: filtrar en el cliente sobre
 * las doce filas de esta página enseñaría «dos artículos de Normativa» habiendo
 * cuarenta, que es la misma mentira silenciosa que el tope de cincuenta.
 *
 * Sigue siendo isla de React por la animación de entrada, el hover que mueve la
 * fila y la pila de retratos. Todo lo que no lo necesita se queda en Astro.
 */

import { motion, type Variants } from 'motion/react';
import { useState } from 'react';

import { DottedBackdrop } from '@/components/layout/dotted-backdrop';
import BlogCover from '@/components/mockups/blog-cover';
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar';
import { Button } from '@/components/ui/button';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { sizedImage, sizedImageSet } from '@/lib/cdn-image';
// Importación de TIPO: se borra al compilar, así que traerse el nombre de
// `lib/sanity` no arrastra el cliente de Sanity al paquete del navegador.
import type { ArchiveCategory } from '@/lib/sanity';
import type { BlogEntry } from '@/lib/types';
import { cn } from '@/lib/utils';

const EASE = [0.16, 1, 0.3, 1] as const;

const container: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.07, delayChildren: 0.05 } },
};

const fadeUp: Variants = {
  hidden: { opacity: 0, y: 24 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.85, ease: EASE } },
};

const fadeUpAfterPortraits: Variants = {
  hidden: { opacity: 0, y: 16 },
  visible: {
    opacity: 1,
    y: 0,
    transition: { duration: 0.4, ease: EASE, delay: 0.55 },
  },
};

// El template llevaba los cuatro meses de su demo escritos a mano. Con
// artículos reales el mes se saca de la fecha, o el archivo empezaría a
// enseñar «2026.09» en crudo el día que se publique en septiembre.
const MONTHS = [
  'enero',
  'febrero',
  'marzo',
  'abril',
  'mayo',
  'junio',
  'julio',
  'agosto',
  'septiembre',
  'octubre',
  'noviembre',
  'diciembre',
] as const;

const monthLabel = (monthKey: string) => {
  const [anio, month] = monthKey.split('.');
  const name = MONTHS[Number(month) - 1];
  return name ? `${name} · ${anio}` : monthKey;
};

const groupByMonth = (entries: readonly BlogEntry[]) => {
  const map = new Map<string, BlogEntry[]>();
  for (const e of entries) {
    const grupo = map.get(e.monthKey) ?? [];
    grupo.push(e);
    map.set(e.monthKey, grupo);
  }
  return Array.from(map.entries());
};

/**
 * La forma de la dirección del archivo, escrita en un solo sitio.
 *
 * La usan el índice de categorías, la paginación y la propia página —para
 * mandar a la canónica—, así que vive aquí y se importa, en vez de componerse
 * a mano en tres sitios que acabarían discrepando en un parámetro.
 */
export const hrefDeArchivo = (pagina: number, categoria: string | null): string => {
  const qs = new URLSearchParams();
  if (categoria) qs.set('categoria', categoria);
  // La primera página es `/blog` a secas: `/blog?pagina=1` sería exactamente la
  // misma portada en otra dirección, y dos direcciones con el mismo contenido
  // es lo que un buscador cuenta como duplicado.
  if (pagina > 1) qs.set('pagina', String(pagina));
  const qs2 = qs.toString();
  return qs2 ? `/blog?${qs2}` : '/blog';
};

export interface BlogMagazineProps {
  /** Los artículos de ESTA página, ya numerados contra el archivo entero. */
  entries: readonly BlogEntry[];
  pagina: number;
  paginas: number;
  /** Artículos de la selección actual: del archivo, o de la categoría. */
  total: number;
  /** Artículos del archivo entero, filtre lo que filtre la página. */
  totalArchivo: number;
  firmas: number;
  categorias: readonly ArchiveCategory[];
  categoria: string | null;
}

const BlogMagazine = ({
  entries,
  pagina,
  paginas,
  total,
  totalArchivo,
  firmas,
  categorias,
  categoria,
}: BlogMagazineProps) => {
  /**
   * La portada del número es la portada, y solo hay una.
   *
   * Cabecera grande y artículo destacado únicamente en `/blog`. A partir de la
   * página 2, o con una categoría marcada, lo que se está mirando es el
   * archivo: repetir ahí la portada dejaría las cinco páginas del blog
   * idénticas y, peor, haría que el destacado cambiase según el filtro — que es
   * justo lo que un destacado no hace.
   */
  const esPortada = pagina === 1 && !categoria;
  const featured = esPortada ? entries[0] : undefined;
  // El destacado sale del archivo, no se duplica dentro de él.
  const archive = featured ? entries.slice(1) : entries;
  const activeCategory = categorias.find((c) => c.slug === categoria);

  // Sin artículos no hay portada que enseñar. Pasa el día antes del primer post
  // y cada vez que el CMS no conteste, así que es un estado de verdad y no una
  // defensa de más.
  if (total === 0) return <Empty />;

  return (
    <>
      {featured ? (
        <>
          <Hero total={totalArchivo} firmas={firmas} featured={featured} entries={entries} />
          <Featured entry={featured} />
        </>
      ) : (
        <ArchiveHeader pagina={pagina} paginas={paginas} total={total} categoria={activeCategory} />
      )}
      <Archive
        grouped={groupByMonth(archive)}
        esPortada={esPortada}
        pagina={pagina}
        paginas={paginas}
        total={total}
        categorias={categorias}
        categoria={categoria}
        activeCategory={activeCategory}
      />
    </>
  );
};

const Empty = () => (
  <section className="hero-padding relative">
    <DottedBackdrop />
    <div className="relative container">
      <div className="text-meta text-muted-foreground flex items-baseline gap-x-4 border-b pb-3">
        <span className="text-foreground flex items-center gap-2">
          <span className="bg-foreground size-1.5 rounded-full" />§ Blog
        </span>
        <span className="ml-auto">Vol. 01</span>
      </div>
      <h1
        className="font-display mt-10 tracking-tighter md:mt-14"
        style={{ fontSize: 'clamp(4rem, 12vw, 11rem)', lineHeight: 0.85 }}
      >
        Blog <em className="text-muted-foreground">pronto.</em>
      </h1>
      <p className="text-muted-foreground mt-8 max-w-xl text-base leading-relaxed md:text-lg">
        Estamos preparando los primeros artículos: normativa que cambia, cómo se tramita de verdad
        un vuelo y el oficio que hay detrás de cada plano.
      </p>
    </div>
  </section>
);

/**
 * La cabecera de una página que no es la portada.
 *
 * Compacta a propósito: quien llega a `/blog?pagina=3` viene a leer el índice,
 * no a que le vuelvan a vender el blog. Lleva `hero-padding` porque la barra de
 * navegación es fija y sin ese hueco se come el titular.
 *
 * Tiene su `<h1>` propio y distinto en cada página. Un archivo paginado en el
 * que todas las páginas se titulan igual es, para un buscador, la misma página
 * repetida.
 */
const ArchiveHeader = ({
  pagina,
  paginas,
  total,
  categoria,
}: {
  pagina: number;
  paginas: number;
  total: number;
  categoria?: ArchiveCategory;
}) => (
  <section className="hero-padding relative pb-10 md:pb-14">
    <DottedBackdrop />
    <div className="relative container">
      <div className="text-meta text-muted-foreground flex flex-wrap items-baseline gap-x-4 gap-y-1 border-b pb-3">
        <a href={hrefDeArchivo(1, null)} className="text-foreground flex items-center gap-2">
          <span className="bg-foreground size-1.5 rounded-full" />§ Blog
        </a>
        <span>Vol. 01</span>
        <span className="ml-auto">
          página {pagina} de {paginas}
        </span>
      </div>
      <h1
        className="font-display mt-8 tracking-tighter md:mt-10"
        style={{ fontSize: 'clamp(3rem, 8vw, 6rem)', lineHeight: 0.9 }}
      >
        {categoria ? categoria.title : 'Archivo'}
        <em className="text-muted-foreground">.</em>
      </h1>
      <p className="text-meta text-muted-foreground mt-6">
        {total} {total === 1 ? 'artículo' : 'artículos'}
        {categoria ? ' en esta categoría' : ' en el archivo'}
      </p>
    </div>
  </section>
);

const Hero = ({
  total,
  firmas,
  featured,
  entries,
}: {
  /** El archivo entero. La cabecera grande solo se pinta sin filtrar. */
  total: number;
  /** Cuánta gente firma el archivo, contado por Sanity. Contar las firmas de
   *  los artículos de esta página diría «01» habiendo tres. */
  firmas: number;
  featured: BlogEntry;
  entries: readonly BlogEntry[];
}) => (
  <motion.section
    variants={container}
    initial="hidden"
    animate="visible"
    className="hero-padding relative overflow-hidden pb-5 md:pb-7 lg:pb-8"
  >
    <AmbientMesh />

    <DottedBackdrop />

    <Grain />

    <div className="relative container">
      <motion.div
        variants={fadeUp}
        className="text-meta text-muted-foreground flex flex-wrap items-baseline gap-x-4 gap-y-1 border-b pb-3"
      >
        <span className="text-foreground flex items-center gap-2">
          <span className="bg-foreground size-1.5 animate-pulse rounded-full" />§ Blog
        </span>
        <span>Vol. 01 · № {total.toString().padStart(3, '0')}</span>
        <span className="hidden md:inline">· Normativa, técnica y oficio</span>
        <span className="ml-auto">{total} publicados</span>
      </motion.div>

      <motion.h1
        variants={fadeUp}
        className="font-display mt-10 flex flex-wrap items-baseline gap-x-4 tracking-tighter md:mt-14 md:flex-nowrap md:gap-x-10 lg:mt-20"
        style={{ fontSize: 'clamp(5rem, 14vw, 14rem)', lineHeight: 0.85 }}
      >
        <span>Blog</span>
        <span aria-hidden className="relative -mb-2 inline-flex shrink-0 items-center">
          <PortraitStack entries={entries} />
        </span>
        <motion.em variants={fadeUpAfterPortraits} className="text-muted-foreground">
          notas.
        </motion.em>
      </motion.h1>

      <div className="mt-10 grid gap-10 md:mt-14 md:grid-cols-[1.1fr_0.9fr] md:gap-16 lg:mt-20 lg:gap-24">
        <motion.p
          variants={fadeUp}
          className="text-foreground max-w-xl text-base leading-relaxed md:text-lg lg:text-xl"
        >
          Lo que aprendemos operando: cómo se tramita de verdad un vuelo, qué cambia cuando cambia
          la norma y el trabajo que hay detrás de cada plano. Divulgación firmada y fechada, sin
          vender producto.
        </motion.p>

        <motion.dl
          variants={fadeUp}
          className="text-meta text-muted-foreground grid grid-cols-3 gap-4 self-end border-t pt-4"
        >
          <div>
            <dt>Publicados</dt>
            <dd className="font-display text-foreground mt-2 text-2xl leading-none tracking-tight md:text-3xl">
              {total}
            </dd>
          </div>
          <div>
            <dt>Firmas</dt>
            <dd className="font-display text-foreground mt-2 text-2xl leading-none tracking-tight md:text-3xl">
              {firmas.toString().padStart(2, '0')}
            </dd>
          </div>
          <div>
            <dt>Desde</dt>
            <dd className="font-display text-foreground mt-2 text-2xl leading-none tracking-tight md:text-3xl">
              2026
            </dd>
          </div>
        </motion.dl>
      </div>

      <motion.div
        variants={fadeUp}
        className="text-meta text-muted-foreground mt-16 flex items-baseline border-t pt-3 md:mt-24"
      >
        <span className="text-foreground flex flex-1 items-center gap-2">
          <span className="bg-foreground size-1.5 rounded-full" />§ En portada · № {featured.num}
        </span>
        <span className="hidden md:inline">{featured.category}</span>
        <span className="flex-1 text-end">{featured.date}</span>
      </motion.div>
    </div>
  </motion.section>
);

const Featured = ({ entry }: { entry: BlogEntry }) => (
  <motion.section
    variants={container}
    initial="hidden"
    whileInView="visible"
    viewport={{ once: true, margin: '-100px' }}
    className="relative pt-12 pb-16 md:pt-16 md:pb-20 lg:pt-20 lg:pb-28"
  >
    <div className="container">
      <div className="grid gap-10 md:grid-cols-[1.1fr_0.9fr] md:gap-16 lg:gap-24">
        <motion.div variants={container} className="flex flex-col">
          {entry.borrador && (
            <motion.div variants={fadeUp} className="mb-4">
              <DraftStamp />
            </motion.div>
          )}
          <motion.h2
            variants={fadeUp}
            className="font-display text-5xl leading-[0.95] tracking-tighter text-balance md:text-6xl lg:text-7xl"
          >
            {entry.title}.
          </motion.h2>
          <motion.p
            variants={fadeUp}
            className="font-display text-muted-foreground mt-6 max-w-xl text-2xl leading-tight tracking-tight md:text-3xl"
          >
            {entry.dek}
          </motion.p>

          {entry.featuredLede && (
            <motion.div variants={fadeUp} className="relative mt-10 max-w-xl pl-5">
              <span aria-hidden className="bg-foreground/40 absolute top-1 left-0 h-full w-px" />
              <p className="text-foreground text-base leading-relaxed md:text-lg">
                {entry.featuredLede}
              </p>
            </motion.div>
          )}

          <motion.div
            variants={fadeUp}
            className="mt-10 flex items-center gap-4 border-t pt-6 md:mt-12"
          >
            <Avatar className="ring-foreground/15 size-11 shrink-0 ring-1">
              {/* Drawn at 44 px (`size-11`); 96 covers 2x. */}
              <AvatarImage
                src={sizedImage(entry.authorImage, 96)}
                alt={`Portrait of ${entry.author}`}
              />
              <AvatarFallback>
                {entry.author.replace('@', '')[0]?.toUpperCase() ?? 'M'}
              </AvatarFallback>
            </Avatar>
            <div className="flex-1">
              <div className="font-display text-lg leading-none tracking-tight">{entry.author}</div>
              <div className="text-meta-xs text-muted-foreground mt-1.5">{entry.authorRole}</div>
            </div>
            <span className="text-meta-xs text-muted-foreground hidden sm:inline">
              {entry.readMin} min de lectura
            </span>
          </motion.div>

          <motion.div variants={fadeUp} className="mt-8">
            <Button asChild size="lg">
              <a href={`/blog/${entry.slug}`}>Leer el artículo</a>
            </Button>
          </motion.div>
        </motion.div>

        <motion.div variants={fadeUp} className="md:h-full">
          <BlogCover entry={entry} />
        </motion.div>
      </div>
    </div>
  </motion.section>
);

const AmbientMesh = () => (
  <div
    aria-hidden
    className="pointer-events-none absolute inset-0 -z-20 hidden overflow-hidden md:block"
  >
    <motion.div
      className="absolute h-[55vw] w-[55vw] rounded-full will-change-transform"
      style={{
        top: '5%',
        left: '-15%',
        background: 'radial-gradient(circle, oklch(0 0 0 / 0.07), transparent 78%)',
      }}
      animate={{ x: ['0%', '8%', '0%'], y: ['0%', '-5%', '0%'] }}
      transition={{ duration: 32, repeat: Infinity, ease: 'easeInOut' }}
    />
    <motion.div
      className="absolute h-[45vw] w-[45vw] rounded-full will-change-transform"
      style={{
        top: '20%',
        right: '-10%',
        background: 'radial-gradient(circle, oklch(0 0 0 / 0.05), transparent 78%)',
      }}
      animate={{ x: ['0%', '-6%', '0%'], y: ['0%', '5%', '0%'] }}
      transition={{ duration: 38, repeat: Infinity, ease: 'easeInOut' }}
    />
  </div>
);

const Grain = () => (
  <svg
    aria-hidden="true"
    className="pointer-events-none absolute inset-0 -z-10 hidden h-full w-full opacity-[0.12] md:block"
    xmlns="http://www.w3.org/2000/svg"
  >
    <filter id="blog-grain">
      <feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed="3" />
      <feColorMatrix type="matrix" values="0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0.55 0" />
    </filter>
    <rect width="100%" height="100%" filter="url(#blog-grain)" />
  </svg>
);

const Archive = ({
  grouped,
  esPortada,
  pagina,
  paginas,
  total,
  categorias,
  categoria,
  activeCategory,
}: {
  grouped: [string, BlogEntry[]][];
  esPortada: boolean;
  pagina: number;
  paginas: number;
  total: number;
  categorias: readonly ArchiveCategory[];
  categoria: string | null;
  activeCategory?: ArchiveCategory;
}) => (
  <section className="relative pt-4 pb-32 md:pb-40">
    <div className="container">
      <Filters categorias={categorias} categoria={categoria} />

      <div>
        {grouped.map(([month, entries], i) => (
          <MonthGroup key={month} month={month} entries={entries} esPrimerGrupo={i === 0} />
        ))}
      </div>

      {/* En la portada de un blog con un solo artículo el archivo se queda
          vacío porque ese artículo ES el destacado, y ahí no falta nada que
          anunciar. Fuera de la portada, una página vacía sí es algo raro que
          contar — aunque la propia página ya devuelve 404 antes de llegar. */}
      {grouped.length === 0 && !esPortada && (
        <p className="text-muted-foreground border-t py-16 text-center text-base">
          No hay artículos en esta página.
        </p>
      )}

      <div className="mt-14 flex flex-col items-center gap-6 md:mt-20">
        {paginas > 1 && <Paginacion pagina={pagina} paginas={paginas} categoria={categoria} />}
        {pagina === paginas && <ArchiveEnd total={total} categoria={activeCategory} />}
      </div>
    </div>
  </section>
);

/**
 * Qué páginas se enseñan: las de los extremos y las vecinas de la actual.
 *
 * Con cuarenta páginas, pintarlas todas es una fila de números que nadie lee y
 * que en un móvil ocupa media pantalla. El primero y el último siempre están,
 * porque «ir al principio» y «ver lo más antiguo» son los dos saltos que se
 * piden de verdad. Los huecos llevan clave propia y no el índice del array: son
 * posiciones, y renumerarlas al cambiar de página remontaría los enlaces.
 */
type Pagination = { clave: string; pagina: number | null };

const pageWindow = (pagina: number, paginas: number): Pagination[] => {
  const cerca = [...new Set([1, pagina - 1, pagina, pagina + 1, paginas])]
    .filter((n) => n >= 1 && n <= paginas)
    .sort((a, b) => a - b);

  const out: Pagination[] = [];
  let previa = 0;
  for (const n of cerca) {
    if (previa && n - previa > 1) out.push({ clave: `hueco-${previa}`, pagina: null });
    out.push({ clave: `pagina-${n}`, pagina: n });
    previa = n;
  }
  return out;
};

/**
 * La paginación del archivo.
 *
 * Enlaces de verdad, no botones: cada página tiene dirección, se comparte, se
 * indexa y sobrevive a una recarga. Las flechas de anterior y siguiente solo
 * aparecen cuando llevan a algún sitio — una flecha apagada es una puerta
 * cerrada pintada como puerta.
 */
const Paginacion = ({
  pagina,
  paginas,
  categoria,
}: {
  pagina: number;
  paginas: number;
  categoria: string | null;
}) => (
  <nav aria-label="Páginas del archivo" className="flex w-full flex-col items-center gap-3">
    <div className="text-meta text-muted-foreground flex flex-wrap items-baseline justify-center gap-x-5 gap-y-2">
      {pagina > 1 && (
        <a
          href={hrefDeArchivo(pagina - 1, categoria)}
          rel="prev"
          className="hover:text-foreground transition-colors"
        >
          ← Anteriores
        </a>
      )}
      <span className="flex items-baseline gap-x-3">
        {pageWindow(pagina, paginas).map(({ clave, pagina: n }) =>
          n === null ? (
            <span key={clave} aria-hidden className="opacity-50">
              ···
            </span>
          ) : (
            <a
              key={clave}
              href={hrefDeArchivo(n, categoria)}
              aria-label={`Página ${n}`}
              aria-current={n === pagina ? 'page' : undefined}
              className={cn(
                'tabular-nums underline-offset-4 transition-colors hover:text-foreground',
                n === pagina && 'text-foreground underline',
              )}
            >
              {n.toString().padStart(2, '0')}
            </a>
          ),
        )}
      </span>
      {pagina < paginas && (
        <a
          href={hrefDeArchivo(pagina + 1, categoria)}
          rel="next"
          className="hover:text-foreground transition-colors"
        >
          Siguientes →
        </a>
      )}
    </div>
    <span className="text-meta-xs text-muted-foreground tracking-widest uppercase">
      página {pagina} de {paginas}
    </span>
  </nav>
);

/** El remate del template, que ahora solo se gana la última página. */
const ArchiveEnd = ({ total, categoria }: { total: number; categoria?: ArchiveCategory }) => (
  <motion.div
    initial={{ opacity: 0, y: 12 }}
    whileInView={{ opacity: 1, y: 0 }}
    viewport={{ once: true, margin: '-100px' }}
    transition={{ duration: 0.6, ease: EASE }}
    className="flex w-full max-w-md flex-col items-center gap-3"
  >
    <div className="flex w-full items-baseline gap-4">
      <span aria-hidden className="border-foreground/30 grow border-b border-dotted" />
      <span className="font-display text-base leading-none tracking-tight md:text-lg">
        § Fin del archivo
      </span>
      <span aria-hidden className="border-foreground/30 grow border-b border-dotted" />
    </div>
    {/* Con una categoría marcada el total es el de ESA categoría, así que
        decirlo a secas contaría el archivo entero de menos. */}
    <span className="text-meta-xs text-muted-foreground tracking-widest uppercase">
      {categoria ? `${total} artículos en ${categoria.title}` : `${total} artículos publicados`}
    </span>
  </motion.div>
);

/**
 * El índice por categoría.
 *
 * Una fila de meta como las que ya separan los meses, no una barra de píldoras:
 * el archivo del template se lee como un sumario impreso y una botonera de
 * colores rompería justo eso. El activo se marca subrayado, que es como el
 * template marca lo activo en el resto del sitio.
 *
 * Son ENLACES desde que el archivo se pagina en el servidor: la categoría es
 * parte de la consulta, así que tiene que ir en la dirección. Filtrar en el
 * cliente solo podría filtrar las doce filas que hay cargadas.
 *
 * Cada categoría entra por la página 1 de su propio archivo — quedarse en la
 * página 4 al cambiar de categoría es caer en una página que probablemente no
 * existe.
 */
const Filters = ({
  categorias,
  categoria,
}: {
  categorias: readonly ArchiveCategory[];
  categoria: string | null;
}) => {
  // Con una sola categoría el filtro no filtra nada: sobra en pantalla. Si hay
  // una marcada sí se pinta, o no habría por dónde volver a «Todas».
  if (categorias.length <= 1 && !categoria) return null;
  return (
    <div className="text-meta text-muted-foreground mb-10 flex flex-wrap items-baseline gap-x-6 gap-y-2 border-b pb-3 md:mb-14">
      <span className="text-foreground flex items-center gap-2">
        <span className="bg-foreground size-1.5 rounded-full" />§ Índice
      </span>
      <a
        href={hrefDeArchivo(1, null)}
        aria-current={categoria === null ? 'page' : undefined}
        className={cn(
          'underline-offset-4 transition-colors hover:text-foreground',
          categoria === null && 'text-foreground underline',
        )}
      >
        Todas
      </a>
      {categorias.map((c) => (
        <a
          key={c.slug}
          href={hrefDeArchivo(1, c.slug)}
          aria-current={c.slug === categoria ? 'page' : undefined}
          className={cn(
            'underline-offset-4 transition-colors hover:text-foreground',
            c.slug === categoria && 'text-foreground underline',
          )}
        >
          {c.title}
        </a>
      ))}
    </div>
  );
};

const HOVER_SPRING = {
  type: 'spring' as const,
  stiffness: 260,
  damping: 22,
  mass: 0.9,
};

const RowMeta = ({
  entry,
  variant = 'stack',
  isHovered = false,
}: {
  entry: BlogEntry;
  variant?: 'stack' | 'inline';
  isHovered?: boolean;
}) =>
  variant === 'stack' ? (
    <motion.div
      animate={{ x: isHovered ? -10 : 0 }}
      transition={HOVER_SPRING}
      className="text-meta text-muted-foreground hidden flex-col items-end gap-1 md:flex"
    >
      <span className="tabular-nums">{entry.date}</span>
      <span>
        {entry.author} · {entry.readMin} min
      </span>
      <span className="text-meta-xs tracking-widest uppercase opacity-70">{entry.category}</span>
    </motion.div>
  ) : (
    <div className="text-meta-xs text-muted-foreground flex flex-wrap items-baseline gap-x-3 gap-y-1">
      <span>{entry.date}</span>
      <span>·</span>
      <span>{entry.author}</span>
      <span>·</span>
      <span>{entry.readMin} min</span>
      <span>·</span>
      <span className="tracking-widest uppercase">{entry.category}</span>
    </div>
  );

/**
 * El sello de borrador.
 *
 * En rojo destructivo y no en un gris discreto A PROPÓSITO: esto solo existe en
 * local y en stg, y su único trabajo es impedir que alguien revise un texto
 * creyendo que ya está publicado. Un aviso que no se ve no avisa.
 */
const DraftStamp = ({ className = '' }: { className?: string }) => (
  <span
    className={`text-meta-xs border-destructive text-destructive inline-flex items-center gap-1.5 border px-2 py-0.5 tracking-widest uppercase ${className}`}
  >
    <span className="bg-destructive size-1.5 rounded-full" />
    Borrador
  </span>
);

const RowText = ({ entry }: { entry: BlogEntry }) => (
  <div className="min-w-0">
    {entry.borrador && <DraftStamp className="mb-2" />}
    <h3 className="font-display text-2xl leading-tight tracking-tight text-balance md:text-3xl lg:text-4xl">
      {entry.title}
    </h3>
    <p className="text-meta text-muted-foreground mt-2">{entry.dek}</p>
    <div className="mt-3 md:hidden">
      <RowMeta entry={entry} variant="inline" />
    </div>
  </div>
);

const MonthGroup = ({
  month,
  entries,
  esPrimerGrupo,
}: {
  month: string;
  entries: BlogEntry[];
  /** El template marcaba «último» en la primera fila de CADA mes, así que con
   *  varios meses en pantalla salían tres «últimos». Solo lo es el primero. */
  esPrimerGrupo: boolean;
}) => {
  const [activeIdx, setActiveIdx] = useState(0);
  return (
    <section className="mt-12 first:mt-0">
      <div className="text-meta text-muted-foreground mb-2 flex items-baseline gap-4">
        <span className="font-display text-foreground text-base leading-none tracking-tight md:text-lg">
          {monthLabel(month)}
        </span>
        <span aria-hidden className="border-foreground/30 grow border-b border-dotted" />
        <span>
          {entries.length} {entries.length === 1 ? 'artículo' : 'artículos'}
        </span>
      </div>

      <ul onMouseLeave={() => setActiveIdx(0)}>
        {entries.map((e, idx) => (
          <motion.li
            // Por slug y no por №: el № sale de la posición en el archivo y dos
            // artículos con la misma fecha exacta empatan, así que ya no es
            // único garantizado. El slug lo es por definición — es su URL.
            key={e.slug}
            initial={{ opacity: 0, y: 16 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, margin: '-50px' }}
            transition={{ duration: 0.55, ease: EASE, delay: idx * 0.04 }}
            className="border-b last:border-b-0"
          >
            <PolaroidRow
              entry={e}
              isLead={esPrimerGrupo && idx === 0}
              isActive={activeIdx === idx}
              onActivate={() => setActiveIdx(idx)}
              layoutId={`archive-hover-${month}`}
            />
          </motion.li>
        ))}
      </ul>
    </section>
  );
};

const PolaroidRow = ({
  entry,
  isLead,
  isActive,
  onActivate,
  layoutId,
}: {
  entry: BlogEntry;
  isLead: boolean;
  isActive: boolean;
  onActivate: () => void;
  layoutId: string;
}) => {
  return (
    <a
      href={`/blog/${entry.slug}`}
      onMouseEnter={onActivate}
      onFocus={onActivate}
      className="relative my-1 grid grid-cols-[96px_1fr] items-center gap-5 py-6 md:grid-cols-[140px_5rem_1fr_auto] md:items-baseline md:gap-10 md:py-7"
    >
      {isActive && (
        <motion.span
          layoutId={layoutId}
          className="bg-foreground/[0.05] pointer-events-none absolute inset-0"
          transition={{
            layout: { duration: 0.3, ease: [0.32, 0.72, 0, 1] },
          }}
        />
      )}
      <figure className="border-foreground/15 relative w-full self-center overflow-hidden border">
        <div className="bg-muted relative aspect-[4/5] w-full overflow-hidden">
          {/* 96 px wide on a phone, 140 px from `md` up — so the asset is
              asked for at 320, which covers both at 2x, and `srcset` lets a 1x
              screen take the 160. Before wave 84c this was `asset->url` with a
              `sizes` and no `srcset`, i.e. a 1376x768 original (209.836 B for
              the largest) painted in a 140 px column: `sizes` alone selects
              nothing, it only tells the browser how to READ candidates it does
              not have. `loading="lazy"`: every one of these is below the fold,
              the plate above is the cover. */}
          <img
            src={sizedImage(entry.coverImage, 320)}
            srcSet={sizedImageSet(entry.coverImage, [160, 320])}
            alt={entry.title}
            sizes="(max-width: 768px) 96px, 140px"
            loading="lazy"
            decoding="async"
            className="absolute inset-0 size-full object-cover"
          />
        </div>
        <figcaption className="text-meta-xs border-foreground/10 bg-card text-muted-foreground border-t px-2 py-1.5 text-center tracking-widest uppercase">
          № {entry.num}
        </figcaption>
      </figure>
      <div className="text-meta text-muted-foreground hidden md:block">
        <span className="tabular-nums">{entry.date}</span>
        {isLead && (
          <span className="text-meta-xs text-foreground mt-2 flex items-center gap-1.5 tracking-widest uppercase">
            <span className="bg-foreground size-1.5 animate-pulse rounded-full" />
            Último
          </span>
        )}
      </div>
      <RowText entry={entry} />
      <RowMeta entry={entry} isHovered={isActive} />
    </a>
  );
};

/**
 * Los retratos de la cabecera salen de quien firma de verdad.
 *
 * El template traía tres ficheros fijos en `public/`. Aquí son los autores de
 * los artículos, sin repetir y como mucho tres —que es lo que aguanta la pila
 * antes de convertirse en una fila de caras—; si alguno no tiene foto, el
 * `AvatarFallback` pone su inicial y la pila sigue cuadrando.
 */
const retratosDe = (entries: readonly BlogEntry[]) => {
  const vistos = new Map<string, string>();
  for (const e of entries) {
    if (!vistos.has(e.author)) vistos.set(e.author, e.authorImage);
  }
  return Array.from(vistos, ([label, src]) => ({ label, src })).slice(0, 3);
};

const PORTRAIT_SPRING = {
  type: 'spring' as const,
  stiffness: 260,
  damping: 30,
  mass: 0.9,
};

const stackVariants: Variants = {
  hidden: {},
  visible: { transition: { staggerChildren: 0.07, delayChildren: 0.35 } },
};

const portraitVariants: Variants = {
  hidden: { opacity: 0, scale: 0.85, y: 12, x: 0, rotate: 0 },
  visible: {
    opacity: 1,
    scale: 1,
    y: 0,
    x: 0,
    rotate: 0,
    transition: PORTRAIT_SPRING,
  },
  spread: (i: number) => ({
    x: `${(i - 1) * 30}%`,
    rotate: (i - 1) * 5,
    scale: 1.1,
    transition: PORTRAIT_SPRING,
  }),
};

const PortraitStack = ({ entries }: { entries: readonly BlogEntry[] }) => (
  <TooltipProvider delayDuration={150} skipDelayDuration={400}>
    <motion.span
      className="relative inline-flex items-center"
      variants={stackVariants}
      initial="hidden"
      animate="visible"
      whileHover="spread"
    >
      <span className="flex items-center -space-x-3 md:-space-x-5 lg:-space-x-7">
        {retratosDe(entries).map((p, i, todos) => (
          <Tooltip key={p.label}>
            <TooltipTrigger asChild>
              <motion.span
                custom={i}
                variants={portraitVariants}
                whileTap={{
                  scale: 1.02,
                  transition: { duration: 0.12, ease: 'linear' },
                }}
                className="relative inline-flex"
                style={{ zIndex: todos.length - i }}
              >
                <Avatar className="ring-background size-[0.7em] ring-4 md:ring-[6px]">
                  <AvatarImage src={sizedImage(p.src, 96)} alt="" />
                  <AvatarFallback className="text-[0.25em]">
                    {p.label[0]?.toUpperCase()}
                  </AvatarFallback>
                </Avatar>
              </motion.span>
            </TooltipTrigger>
            <TooltipContent side="top">{p.label}</TooltipContent>
          </Tooltip>
        ))}
      </span>
    </motion.span>
  </TooltipProvider>
);

export default BlogMagazine;
