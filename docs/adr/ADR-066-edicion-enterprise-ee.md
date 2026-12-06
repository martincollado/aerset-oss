# ADR-066: La edición Enterprise vive en `ee/`: licencia Ed25519 sin conexión, SCIM de verdad y SAML como esqueleto

**Fecha**: 2026-12-04 · **Estado**: propuesta (rama `feat/open-core-f4-ee`, [#614](https://github.com/martincollado/aerset/issues/614), épica [#609](https://github.com/martincollado/aerset/issues/609)); el texto de la licencia comercial lo redacta el titular tras revisión legal ·
**Amplía**: [ADR-065](ADR-065-puntos-de-extension-open-core.md) (los puntos de extensión) · **Copia la forma de**:
ADR-046 de [Lightwake](https://github.com/martincollado/lightwake)

## Contexto

ADR-065 dejó al núcleo (AGPL-3.0) preguntando a interfaces pequeñas y a Cloud contestándolas. Falta la
tercera edición: **Enterprise**, que se vende como licencia a quien aloja Aerset por su cuenta y necesita
inicio de sesión corporativo (SAML), aprovisionamiento desde su directorio (SCIM), varias organizaciones
y exportar la auditoría. Lightwake ya resolvió lo mismo (`ee/lightwake_ee`); aquí se copia el patrón
adaptado a Aerset, cuyo modelo de pertenencia no es el de Lightwake: **un tenant es una organización de
Better Auth y `member`/`invitation` las escribe Node** (CLAUDE.md, «Invitar a alguien a TU estudio»).

## Decisión

1. **`ee/` con licencia comercial provisional** (`ee/LICENSE`, identificador SPDX propio de `ee/`, titular
   Martin Collado; el texto definitivo lo redacta el titular tras revisión legal). El resto del repositorio
   sigue AGPL-3.0 y **nunca importa `aerset_ee`**: se engancha por el grupo de entry points
   `aerset.extensions` (`enterprise = "aerset_ee:register"`). `ee/` **se queda privado** (decisión del titular, 2026-12-05): el corte público
   (`scripts/oss_cut.py`) lo excluye y `aerset-oss` no lo lleva ni se publica con licencia comercial.
2. **`aerset_ee` es miembro del workspace y NO dependencia de la raíz.** `uv sync` no lo instala: ni
   `python` ni `python-core` cambian por tenerlo en el repositorio. Un job `ee` lo sincroniza con
   `--all-packages` y corre sus tests contra una base real.
3. **Licencia = token `AS1.<payload>.<firma>`**, payload JSON (`customer`, `editor_seats`, `expires_at`,
   `features`, `issued_at`) y firma Ed25519 sobre esos bytes exactos, verificada **sin conexión** con la
   clave pública embebida en `aerset_ee/keys.py`. Se lee de `AERSET_LICENSE` (el token) o
   `AERSET_LICENSE_FILE` (un fichero). Funciones: `saml`, `scim`, `audit_export`.
4. **Sin licencia válida arranca como Community**, avisa por log con el motivo y **nunca bloquea ni toca
   datos del cliente**: pasarse de asientos solo impide añadir miembros. Es un límite legal y comercial,
   no técnico. El token no se escribe nunca en un log.
5. **Quién emite licencias: solo el dueño.** La clave privada vive fuera del repositorio
   (`ee/scripts/license_tool.py keygen` se niega a escribirla dentro) y, copiada, en Secret Manager
   (`aerset-license-signing-key`, proyecto `YOUR_PROJECT`). Perderla obliga a reemitir todas las
   licencias con una clave nueva y una versión nueva.
6. **Puntos que rellena Enterprise**: `Edition` (`enterprise`, asientos de la licencia, sin tope de
   organizaciones), `Entitlements` (`seat_limit` y `allows` salen de la licencia; define ELLA misma
   `account_deletion_blockers`, porque heredarla haría que el núcleo rechazase el borrado), `AuthProviders`
   (Community más `saml` y `scim` si la licencia los concede), `WorkspaceProvisioning` (varias
   organizaciones), `api_routers` (SCIM y su gestión de tokens) y un punto nuevo, **`AuditSink`**.
7. **`AuditSink`, mínimo, en el núcleo**: `AuditRecord`, el protocolo, `StructlogAuditSink` (Community:
   solo el log) y `emit_audit()`, que nunca propaga un fallo del destino. Enterprise con `audit_export`
   añade un fichero JSONL y/o un webhook firmado (`X-Aerset-Signature: sha256=<hmac del cuerpo>`, cola
   acotada y hilo propio: un destino caído no frena una petición). **Hoy lo emite SCIM**; el núcleo no
   tiene todavía un registro de auditoría propio, así que enganchar sus acciones (altas de miembro,
   cambios de rol, borrados) es trabajo pendiente y se dice en el README.
8. **SCIM 2.0 de verdad** (Users y Groups, PATCH, filtros `eq`, paginación), con un token por organización:
   `aes_<id de la organización>.<secreto>`, solo se guarda el SHA-256. La organización va dentro del
   token para que la búsqueda corra bajo la política de tenant normal y las cuatro tablas
   (migración 0173) puedan llevar **`ENABLE` y `FORCE`**, sin ninguna función `SECURITY DEFINER` por
   delante; la afirmación del token no se fía, solo elige la política, y el hash decide. Todo fallo es el
   mismo 401.
9. **La excepción con nombre: SCIM escribe `member` e `invitation`.** Un proveedor de identidad no tiene
   navegador ni sesión, así que no puede pasar por Better Auth. Se reproducen aquí, cada una con su
   fuente, las reglas de `organizationHooks`: asientos (miembros más invitaciones pendientes contra
   `Entitlements.seat_limit`), consentimiento (a quien no es miembro solo se le **invita**; aceptar se hace
   en el producto, donde Better Auth vuelve a comprobar los asientos), **un propietario no es de SCIM**
   (ni se crea, ni se baja, ni se degrada), **al último administrador no se le quita ni se degrada**, y las
   sesiones de quien sale se mueven a la organización más antigua que le quede o a NULL. SCIM nunca da
   `owner` (solo `member` y `admin`, también en el `CHECK` de la tabla).
10. **Los grupos son registros de directorio**: se guardan, se listan y se devuelven al IdP, y **no
    conceden nada**; un grupo no cambia el rol de nadie.
11. **SAML es un esqueleto documentado** (`aerset_ee/saml.py`): con licencia aparece en `methods()`, pero
    cada método levanta `NotImplementedFeatureError`. No se inventa una implementación a medias que
    parezca segura: el inicio de sesión es de la web (Better Auth) y SAML exige configuración de IdP por
    organización, el plugin SSO, las rutas ACS y de metadatos, y pruebas contra un IdP real.

## Consecuencias

- **Los asientos de la licencia solo obligan hoy dentro de SCIM.** `Entitlements.seat_limit` todavía no
  tiene llamador en el núcleo: la tapa de miembros sigue siendo la de `membership.ts` (los planes de
  Cloud). Hasta que el núcleo la consulte, una instancia Enterprise puede pasarse de asientos invitando
  desde la app. Pendiente de la fase que mueva los planes detrás de `Entitlements`.
- La migración 0173 crea tablas de `ee/` en el esquema del producto aunque `aerset_ee` no esté (Alembic es
  dueño de TODAS las tablas); un núcleo sin `ee/` las lleva vacías y nadie las lee. Su número lo elige el
  humano al fusionar.
- `test_edition_in_force.py` ignora `entry-point:enterprise`: sin licencia se registra y no cambia nada.
- El correo de la invitación que crea SCIM sale con la plantilla del núcleo (importa
  `aerset_api.routes.invitations`, nunca al revés) y es de mejor esfuerzo, después de confirmar la
  transacción; la fila es la verdad y un administrador puede reenviarla desde Ajustes.
- Quien crea el token es el `inviterId` de las invitaciones que cree SCIM (columna NOT NULL con clave
  foránea a `user`); si esa persona borra su cuenta, el token se borra con ella y hay que crear otro.
- Lo que no hace SCIM (`bulk`, ordenar, ETag, filtros distintos de `eq`, cambiar `userName`) se
  contesta con el error SCIM que corresponde y está en `ee/README.md`.
