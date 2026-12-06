# Migraciones de Cloud que viven en `apps/api/alembic/versions/`

Una migración aplicada no se mueve (ADR-065, punto 6): la cadena de Alembic es una sola y las
bases de stg y pro ya la han recorrido. Estas son **de Cloud**: escriben planes, suscripciones,
comisiones o el libro de almacenamiento que solo `aerset_cloud` usa. Un núcleo sin Cloud las
aplica igual (las columnas y funciones existen y nadie las lee ni las escribe) y no hay que
quitarlas para que arranque.

| Migración | Qué es de Cloud |
| --- | --- |
| `0015_four_tier_plans` | La escalera `FREE/BASIC/PRO/EXPERT` y su `CHECK` en `tenant_settings.plan` |
| `0020_billing_grants` | Permiso de `app_apply_subscription()`, la única vía por la que el webhook escribe el plan |
| `0021_apply_subscription_rls` | `app_apply_subscription()` bajo RLS sin superusuario |
| `0045_partners` | Colaboradores y comisiones (se liquidan con los cobros de Stripe) |
| `0047_reverse_commission` | Deshacer una comisión cuando el cobro se deshace |
| `0048_attribution_lookup`, `0078_attribution_is_the_first_one`, `0103_attribution_is_the_founders` | Atribución de la comisión que resuelve el webhook |
| `0075_model_choices` | Modelo de IA distinto por plan |
| `0077_usage_period_totals` | Consumo del periodo para la contabilidad financiera (backoffice) |
| `0079_credits_are_retired` | Retirada de los créditos de la comunidad (el plan es el único tope) |
| `0087_subscription_status_vocabulary` | `CHECK` de `tenant_settings.subscription_status` |
| `0161_the_studio_keeps_its_media_by_plan` | Medios y libro de almacenamiento por plan |
| `0162_the_storage_addon_is_written_by_the_webhook` | El complemento de almacenamiento lo escribe el webhook de Stripe |

`0001_initial_schema` crea `tenant_settings` y es del núcleo: la tabla es compartida, lo que es de
Cloud son sus columnas de plan y suscripción. Cuando entre F3 (la puerta que publica el núcleo)
esta lista se convierte en una comprobación: toda migración nueva que toque esas columnas se
anota aquí.
