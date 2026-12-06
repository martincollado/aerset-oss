// SPDX-License-Identifier: AGPL-3.0-or-later
import { createClient } from '@sanity/client';
import { createImageUrlBuilder, type SanityImageSource } from '@sanity/image-url';
import { SANITY_DATASET, SANITY_PROJECT_ID, SANITY_TOKEN } from '@/lib/config';
import type { BlogEntry } from '@/lib/types';

/**
 * The blog, read from Sanity.
 *
 * ## It works with no CMS configured, and that is deliberate
 *
 * With no `SANITY_PROJECT_ID` there is no client and every query returns empty.
 * The blog is seen with no articles and the REST of the public web stays
 * standing. The alternative —blowing up at startup— would put the front page,
 * the pricing and every tenant's portfolio at the mercy of an optional CMS.
 *
 * ## Published only, unless there is a token
 *
 * `useCdn` with published content goes through Sanity's CDN: faster and without
 * spending API quota. The token is only needed to see drafts, so in production
 * it should not exist — a leaked read token shows what has not been published
 * yet.
 *
 * With a token, `perspective: 'drafts'` overlays the draft on top of what is
 * published and returns it deduplicated. **And there is the trap this file had
 * written down:** in that perspective Sanity RETURNS THE `_id` WITHOUT the
 * `drafts.` prefix, so the filter `!(_id in path("drafts.**"))` the queries
 * carried did not exclude a single draft — it looked like it protected them and
 * protected nothing. The day a token reached production, the drafts would have
 * come out published with the filter in place and in plain sight.
 *
 * What does tell a draft apart is `_originalId`, which only that perspective
 * fills in and which does keep the prefix. It is what feeds `borrador` on each
 * article, and it is what the web paints as a notice.
 *
 * With no token `perspective: 'published'` is set EXPLICITLY. It is the default
 * value of this version of the API, but a default is not a guarantee: the
 * frontier between what is seen and what is not deserves to be written down.
 *
 * ## No `sanity` and no `@sanity/astro`
 *
 * The Studio does NOT live in this application: `/studio` is the product. It is
 * hosted on sanity.io, which also avoids putting an admin panel on the same
 * domain that serves the clients' public portfolio.
 */
export const sanityEnabled = Boolean(SANITY_PROJECT_ID);

/**
 * Whether this web shows drafts. It is `true` ONLY where there is a read token,
 * which is local and stg — never production.
 *
 * It is exported because the interface has to say it out loud: a draft that
 * looks the same as a published article is worse than not being able to see it,
 * because a text gets reviewed while believing it is already out.
 */
export const verBorradores = Boolean(SANITY_TOKEN);

const client = sanityEnabled
  ? createClient({
      projectId: SANITY_PROJECT_ID,
      dataset: SANITY_DATASET,
      apiVersion: '2026-01-01',
      // With a token drafts are read, and then the CDN is in the way: it would
      // serve a cached copy of something that changes while it is being written.
      useCdn: !verBorradores,
      ...(verBorradores
        ? { token: SANITY_TOKEN, perspective: 'drafts' as const }
        : { perspective: 'published' as const }),
    })
  : null;

// `createImageUrlBuilder` and not the default export: the library deprecated
// that one and warns on the console at every startup.
const builder = client ? createImageUrlBuilder(client) : null;

/** URL of a Sanity image, or the empty string if there is no CMS. */
export function urlFor(source: SanityImageSource): string {
  if (!builder) return '';
  return builder.image(source).auto('format').fit('max').url();
}

export interface PostSummary {
  _id: string;
  /** Unpublished. It can only be `true` where there is a token: local and stg. */
  borrador: boolean;
  title: string;
  slug: string;
  excerpt: string | null;
  publishedAt: string;
  readingMinutes: number | null;
  /** The first paragraph in large type; only the featured article uses it. */
  lede: string | null;
  severity: 'info' | 'note' | 'warn' | null;
  cover: { url: string; alt: string | null } | null;
  categories: Array<{ _id: string; title: string; slug: string }>;
  author: { name: string; role: string | null; image: string | null } | null;
}

export interface Post extends PostSummary {
  body: unknown[];
}

//: The fields a CARD needs. They are asked for explicitly instead of bringing
//: the whole document because a long article's `body` is tens of kB per row,
//: and in a listing of twenty that is half a megabyte to paint titles.
//: The categories are wrapped in `coalesce(..., [])` ON PURPOSE: an article
//: with no categories does not return an empty list, it returns `null`, and
//: then the template's `.length` blows up with a 500. The Studio's schema does
//: not force them, so that document exists — the first one we wrote was one.
//: The cover may indeed stay `null`: there the template already treats it as
//: optional and there is nothing to walk over.
//: `publishedAt` falls back to `_updatedAt` because a draft may not have a
//: publication date yet, and `new Date(null)` is 1 January 1970: the card would
//: come out dated 1970 without anything failing.
const CARD_FIELDS = `
  _id,
  "borrador": defined(_originalId) && _originalId in path("drafts.**"),
  title,
  "slug": slug.current,
  "publishedAt": coalesce(publishedAt, _updatedAt),
  excerpt,
  readingMinutes,
  lede,
  severity,
  "cover": featuredImage{ "url": asset->url, "alt": coalesce(alt, ^.title) },
  "categories": coalesce(categories[]->{ _id, title, "slug": slug.current }, []),
  "author": author->{ name, role, "image": image.asset->url }
`;

/**
 * The «esto ya está publicado» filter, turned off where drafts are shown.
 *
 * Letting drafts in through the perspective is not enough: an article with no
 * date, or with a scheduled future date, does not pass `publishedAt <= now()`
 * and would still not be seen. It is the same as the `defined(slug.current)`
 * beside it —a freshly created draft has no slug either— except that one does
 * have to stay: with no slug there is no URL to lead to.
 *
 * It is interpolated into the GROQ and is NOT a parameter because it is not a
 * value, it is query structure; and it comes from a constant of the process,
 * never from anything coming from outside.
 */
const ALREADY_PUBLISHED = verBorradores ? '' : ' && publishedAt <= now()';

/** The archive's order, tolerant of drafts with no publication date. */
const BY_DATE = 'order(coalesce(publishedAt, _updatedAt) desc)';

/**
 * What goes into the public archive, written ONCE.
 *
 * Four things use it —the page's listing, the count that says how many pages
 * there are, the category index and each article's numbering— and the four have
 * to filter exactly the same thing. GROQ paginates with `[inicio...fin]`, so
 * the total comes out of a separate `count()`, and a `count()` that counts
 * something other than the listing does not fail: it LIES. With drafts in view
 * (local and stg) the listing brings eight articles and a count that had stayed
 * with `publishedAt <= now()` would say one: a single page for eight, and seven
 * unreachable without a single error anywhere. That it is one interpolated
 * constant and not two similar texts is what stops them from drifting apart
 * when one is edited.
 */
const FILTRO_ARCHIVO = `_type == "post" && defined(slug.current)${ALREADY_PUBLISHED}`;

/**
 * How many articles fit on one page of the blog.
 *
 * Twelve and not fifty, which was the cap hidden in the query's default value:
 * with fifty, article 51 simply stopped existing, with no error and no warning.
 * Twelve is what the layout's «ver más» already revealed, so the first screen
 * does not change density; what changes is that behind it there are now more
 * pages and each one has its own address.
 */
export const PER_PAGE = 12;

async function query<T>(groq: string, params: Record<string, unknown> = {}): Promise<T | null> {
  if (!client) return null;
  try {
    return await client.fetch<T>(groq, params);
  } catch (e) {
    // A CMS that is down cannot bring the page down. It is logged and we go on
    // with the empty list, what somebody sees the day before the first post.
    console.error('[sanity] consulta fallida', e);
    return null;
  }
}

/** A category that has at least one visible article. */
export interface ArchiveCategory {
  title: string;
  slug: string;
}

/** A page of the archive, with everything needed to paint the index. */
export interface ArchivePage {
  entries: BlogEntry[];
  /**
   * The requested page, returned as it is. If it goes past `paginas` the query
   * comes back empty and the page decides —today, a 404—: clamping it here in
   * silence would serve the last one instead, and that is another address.
   */
  pagina: number;
  paginas: number;
  /** Articles matching the requested filter: with a category, if there is one. */
  total: number;
  /** Articles of the whole archive. It is the numbering's denominator. */
  totalArchivo: number;
  /** How many people sign the archive. Sanity counts it, not the page. */
  firmas: number;
  categorias: ArchiveCategory[];
  /** The slug of the filtered category, or `null`. */
  categoria: string | null;
  /**
   * Whether the CMS answered. `false` is «no se sabe», never «no hay».
   *
   * Without this the two cases arrive the same —zero articles— and whoever
   * decides a 404 for a non-existent page would return it with Sanity down too:
   * a ten-minute outage turned into «esta dirección no existe» for anybody who
   * happened to be indexing it. Same discipline as the protected areas'
   * `available: false`.
   */
  disponible: boolean;
}

interface ArchiveRow extends PostSummary {
  /**
   * How many articles are NEWER than this one in the whole archive.
   *
   * It is the position in the archive, not in the page nor in the category, and
   * that is why Sanity computes it instead of it being deduced from the array
   * index. An article's № is its identity —the first published one is № 001 and
   * does not change when another is published on top— so it cannot depend on
   * where the pagination has got to nor on which category is selected.
   */
  rango: number;
}

/**
 * One page of the public archive.
 *
 * A single query with everything inside: the listing, the total of what is
 * filtered, the archive total, the signatures and the category index. In one
 * because that way all five see the SAME snapshot of the content —Sanity
 * resolves the whole query against the same perspective— and because five round
 * trips to paint one page would be five chances of one failing and lame page.
 *
 * `categoria` filters by slug and not by title: the title gets translated and
 * corrected, the slug is the address.
 */
export async function getArchivo({
  pagina = 1,
  categoria = null,
}: {
  pagina?: number;
  categoria?: string | null;
} = {}): Promise<ArchivePage> {
  const categoryFilter = categoria ? ' && $categoria in categories[]->slug.current' : '';
  const inicio = Math.max(0, (pagina - 1) * PER_PAGE);

  const data = await query<{
    posts: ArchiveRow[];
    total: number;
    totalArchivo: number;
    firmas: number;
    categorias: ArchiveCategory[];
  }>(
    `{
      "posts": *[${FILTRO_ARCHIVO}${categoryFilter}] | ${BY_DATE}[$inicio...$fin] {
        ${CARD_FIELDS},
        "rango": count(*[${FILTRO_ARCHIVO}
          && coalesce(publishedAt, _updatedAt) > coalesce(^.publishedAt, ^._updatedAt)])
      },
      "total": count(*[${FILTRO_ARCHIVO}${categoryFilter}]),
      "totalArchivo": count(*[${FILTRO_ARCHIVO}]),
      "firmas": count(array::unique(*[${FILTRO_ARCHIVO} && defined(author)].author._ref)),
      "categorias": *[_type == "category"
        && count(*[${FILTRO_ARCHIVO} && references(^._id)]) > 0
      ] { title, "slug": slug.current } | order(title asc)
    }`,
    { inicio, fin: inicio + PER_PAGE, ...(categoria ? { categoria } : {}) },
  );

  const total = data?.total ?? 0;
  const totalArchivo = data?.totalArchivo ?? 0;
  return {
    // The № is computed against the whole archive, not against what this page
    // brings: `rango` is global and so is `totalArchivo`.
    entries: (data?.posts ?? []).map((fila) => toEntry(fila, fila.rango, totalArchivo)),
    pagina,
    // There is always one page, even if it is empty: it is the one shown the
    // day before the first article, and saying «página 1 de 0» helps nobody.
    paginas: Math.max(1, Math.ceil(total / PER_PAGE)),
    total,
    totalArchivo,
    firmas: data?.firmas ?? 0,
    categorias: data?.categorias ?? [],
    categoria,
    disponible: data !== null,
  };
}

/** One article by its slug, with the body. `null` if it does not exist. */
export async function getPost(slug: string): Promise<Post | null> {
  return query<Post>(
    `*[_type == "post" && slug.current == $slug${ALREADY_PUBLISHED}][0] {
      ${CARD_FIELDS},
      body
    }`,
    { slug },
  );
}

/**
 * An article in the shape the template's magazine layout asks for.
 *
 * The template carried these fields written by hand —archive number, time,
 * month key—; here they are DERIVED from the publication date and the position
 * in the archive, so that publishing in the CMS does not force filling in
 * metadata that is a consequence of something else. `num` counts from the
 * oldest, so the first one published is № 001 and does not change afterwards.
 */
export function toEntry(post: PostSummary, indice: number, total: number): BlogEntry {
  const d = new Date(post.publishedAt);
  const dd = (n: number) => n.toString().padStart(2, '0');
  const anio = d.getFullYear();
  const month = dd(d.getMonth() + 1);

  return {
    slug: post.slug,
    borrador: post.borrador,
    num: (total - indice).toString().padStart(3, '0'),
    date: `${anio}.${month}.${dd(d.getDate())}`,
    time: `${dd(d.getHours())}:${dd(d.getMinutes())}`,
    monthKey: `${anio}.${month}`,
    title: post.title,
    dek: post.excerpt ?? '',
    author: post.author?.name ?? 'Aerset',
    authorRole: post.author?.role ?? 'Equipo',
    authorImage: post.author?.image ?? '',
    category: post.categories[0]?.title ?? 'Notas',
    severity: post.severity ?? 'note',
    readMin: post.readingMinutes ?? 5,
    coverImage: post.cover?.url ?? '',
    ...(post.lede ? { featuredLede: post.lede } : {}),
  };
}

/**
 * The whole archive, uncropped and on purpose.
 *
 * The article page (`blog/[slug].astro`) numbers the folio —«03 / XII»— and
 * that is not a page: it is an aggregate over the whole archive, so there is
 * nothing to paginate. Here there is NO cap, which is exactly what used to
 * fail: with fifty hidden in the default value, article 51 came out numbered
 * over a false total and the page said «ver los 50 artículos» with more there.
 *
 * And if one day Sanity returned fewer rows than its own `count()` says —an API
 * cap, a response that is too large— it is logged as an error. Cropping in
 * silence is exactly the failure this function comes out of; cropping while
 * shouting at least leaves a trace.
 *
 * The cost grows with the archive, and today it is eight documents. The day
 * they are hundreds, the folio has to come out of a `count()` in GROQ the way
 * `getArchivo` already does, instead of fetching the archive to measure a spot.
 */
export async function getEntries(): Promise<BlogEntry[]> {
  const data = await query<{ posts: PostSummary[]; total: number }>(
    `{
      "posts": *[${FILTRO_ARCHIVO}] | ${BY_DATE} { ${CARD_FIELDS} },
      "total": count(*[${FILTRO_ARCHIVO}])
    }`,
  );
  const posts = data?.posts ?? [];
  const total = data?.total ?? posts.length;
  if (posts.length !== total) {
    console.error(`[sanity] archivo truncado: ${posts.length} artículos de ${total}`);
  }
  return posts.map((p, i) => toEntry(p, i, total));
}

/**
 * Other articles from the same categories.
 *
 * It excludes the one being read — it looks obvious and it is the classic
 * failure of a «relacionados» block: showing the article itself as a suggestion.
 */
export async function getRelated(postId: string, categoryIds: string[], limit = 3) {
  if (categoryIds.length === 0) return [];
  const posts = await query<PostSummary[]>(
    `*[_type == "post" && _id != $postId${ALREADY_PUBLISHED}
       && count((categories[]._ref)[@ in $categoryIds]) > 0]
      | ${BY_DATE}[0...$limit] { ${CARD_FIELDS} }`,
    { postId, categoryIds, limit },
  );
  return posts ?? [];
}

/** The published slugs, for generating the static routes. */
export async function getPostSlugs(): Promise<string[]> {
  const slugs = await query<string[]>(`*[${FILTRO_ARCHIVO}].slug.current`);
  return slugs ?? [];
}

/**
 * WHAT THE SITEMAP NEEDS OF EACH POST, and nothing more (wave 83).
 *
 * `getPostSlugs()` was not enough and the difference is `<lastmod>`: a sitemap
 * entry with no date is an entry a crawler has no reason to re-fetch, and the
 * date a post was last edited is the one honest value for it — `publishedAt` is
 * when it went out, `_updatedAt` is when somebody touched it, and a sitemap asks
 * the second question.
 *
 * The two are returned separately rather than folded here, because the sitemap
 * wants the newest and the JSON-LD of a post wants both (`datePublished` and
 * `dateModified`), and folding them in the query would leave the second caller
 * with a value it cannot tell apart.
 *
 * **Same `FILTRO_ARCHIVO` as the listing**, so a post that is in the sitemap is a
 * post that answers: with drafts on (local and stg) that means the sitemap of
 * that deployment carries the drafts too, which is correct there and harmless —
 * `robots.txt` in an environment that shows drafts is `Disallow: /` for
 * everybody, and this sitemap is only reachable from it.
 *
 * Ordered by date so the sitemap's first entries are the freshest, which is the
 * only ordering signal a `<urlset>` has.
 */
export interface SitemapPost {
  slug: string;
  publishedAt: string;
  updatedAt: string;
}

export async function getSitemapPosts(): Promise<SitemapPost[] | null> {
  const rows = await query<SitemapPost[]>(
    `*[${FILTRO_ARCHIVO}] | ${BY_DATE} {
      "slug": slug.current,
      "publishedAt": coalesce(publishedAt, _updatedAt),
      "updatedAt": _updatedAt
    }`,
  );
  return rows;
}
