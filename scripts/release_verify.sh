#!/bin/zsh
# SPDX-License-Identifier: AGPL-3.0-or-later
# What a release has to PROVE from the internet before anyone calls it done.
#
# Usage: scripts/release_verify.sh <host>            (lowlevel.now | lowlevel.studio | aerset.app | aerset.com)
#
# Every line here is a check that once was NOT made and cost something real:
#   - `content-encoding`: production served 200 KB of uncompressed HTML and 175 KB
#     of CSS from day one until 2026-09-14 (waves 84c/85a). Nobody looked.
#   - `/_image`: the login picture answered 500 for months because the production
#     image ships no Sharp and the dev override hides it (wave 86a). Only the
#     built image, reached from outside, can show that.
#   - `/studio` must stay a 302 with `no-store` and NO `age:`: Cloud CDN is on
#     with USE_ORIGIN_HEADERS, and a cached private page is the worst outcome.
#   - The studio lives on `app.<host>` where APP_HOST_SPLIT is on (read from the apex): the
#     login and `/studio` are checked THERE. Checked on the apex they would read a
#     bodiless 301, and «login sin /_image» would pass by finding nothing at all.
#   - `HEAD` answers 405 on the API, so everything below is GET with the body
#     thrown away — `curl -I` would verify the headers of a method error.
# Exit code is the number of failed checks. Prints one line per check.
set -uo pipefail
host=${1:?host}
api="https://api.$host"; web="https://$host"; mcp="https://mcp.$host"
fail=0
check() { # name, expected-regex, actual
  if echo "$3" | grep -Eq "$2"; then printf "ok    %-34s %s\n" "$1" "$3"; else printf "FAIL  %-34s %s (esperaba /%s/)\n" "$1" "$3" "$2"; fail=$((fail+1)); fi
}
hdr() { curl -s -o /dev/null -D - -H 'Accept-Encoding: gzip, br' "$1" | tr -d '\r' | grep -i "^$2:" | head -1 | cut -d' ' -f2- ; }
code() { curl -s -o /dev/null -w '%{http_code}' -H 'Accept-Encoding: gzip, br' "$1"; }
# The split is read from the environment's answer, not assumed from the name: an
# environment flips APP_HOST_SPLIT in its overlay AFTER its image carries the code,
# so for a while an Aerset host still serves the studio on the apex.
studio="$web"; split=0
if hdr "$web/studio" location | grep -q "^https://app\.$host/studio"; then studio="https://app.$host"; split=1; fi
echo "estudio en: $studio (split=$split)"

check "api /healthz"            '^200$' "$(code $api/healthz)"
check "api /v1/tenant sin token" '^401$' "$(code $api/v1/tenant)"
check "api rules.json"          '^200$' "$(code $api/v1/public/rules.json)"
check "mcp /healthz"            '^200$' "$(code $mcp/healthz)"
check "web /"                   '^200$' "$(code $web/)"
check "web /robots.txt"         '^200$' "$(code $web/robots.txt)"
check "web /sitemap-index.xml"  '^200$' "$(code $web/sitemap-index.xml)"
# llms.txt answers 404 ON PURPOSE where drafts are visible (stg carries SANITY_TOKEN,
# so llms.txt.ts refuses to publish); only production must serve it. Measured 2026-09-14:
# pro 200, stg 404 — a check that expected 200 on both was permanent noise on stg.
case "$host" in lowlevel.studio|aerset.com) is_pro=1 ;; *) is_pro=0 ;; esac
if [ "$is_pro" = 1 ]; then llms_exp='^200$'; else llms_exp='^404$'; fi
check "web /llms.txt"           "$llms_exp" "$(code $web/llms.txt)"
check "web /normativa"          '^200$' "$(code $web/normativa)"
check "ld+json en /"            '^[1-9]' "$(curl -s $web/ | grep -c 'application/ld+json')"
check "login en 200"             '^200$' "$(code $studio/login)"
check "login sin /_image"       '^0$'    "$(curl -s $studio/login | grep -c '/_image?')"
firstimg=$(curl -s $studio/login | grep -o 'src="/_astro/[^"]*\.\(webp\|avif\|png\|jpg\)' | head -1 | sed 's/src="//')
[ -n "$firstimg" ] && check "login primera imagen" '^200$' "$(code $studio$firstimg)"
check "/studio → login"         '^302$' "$(code $studio/studio)"
check "/studio no-store"        'no-store' "$(hdr $studio/studio cache-control)"
check "/studio sin age"         '^$'     "$(hdr $studio/studio age)"
if [ "$split" = 1 ]; then
  check "ápex /studio → 301 app."   "^$studio/studio\$" "$(hdr $web/studio location)"
  check "ápex /login → 301"         '^301$'       "$(code $web/login)"
  check "app. / → 302 /studio"      '^302$'       "$(code $studio/)"
  check "app. /precios → 301 ápex"  "^$web/precios\$" "$(hdr $studio/precios location)"
  check "app. robots Disallow: /"   '^1$'         "$(curl -s $studio/robots.txt | grep -c '^Disallow: /$')"
fi
if [ "$is_pro" = 1 ]; then
  css=$(curl -s $web/ | grep -o '/_astro/[^"]*\.css' | head -1)
  check "html comprimido (br/gzip)" '^(br|gzip)$' "$(hdr $web/ content-encoding)"
  check "css comprimido"            '^(br|gzip)$' "$(hdr $web$css content-encoding)"
  check "h3 anunciado"              'h3='         "$(hdr $web/ alt-svc)"
  check "cookie idioma → 302 /en"   '^302$'       "$(curl -s -o /dev/null -w '%{http_code}' -H 'Cookie: ae_lang=en' $web/precios)"
fi
echo "--- $fail fallos"; exit $fail
