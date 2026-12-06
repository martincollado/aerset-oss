// SPDX-License-Identifier: AGPL-3.0-or-later
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';

/**
 * Tabs demo for /dev/tokens — and the reminder of WHY it exists.
 *
 * Radix's compound components share state through React context, and context
 * does NOT cross the Astro→React boundary: if the .astro page mounts
 * `<Tabs client:load>` and passes it `<TabsTrigger>` as children, each child
 * arrives as static HTML outside the parent's React tree and blows up with
 * «TabsContent must be used within Tabs». It happened here on day one.
 *
 * Rule for the WHOLE redesign: the Radix composition lives in .tsx; the .astro
 * mounts the finished piece.
 */
export function TokensTabsDemo() {
  return (
    <Tabs defaultValue="a">
      <TabsList>
        <TabsTrigger value="a">Operaciones</TabsTrigger>
        <TabsTrigger value="b">Rodaje</TabsTrigger>
      </TabsList>
      <TabsContent value="a" className="text-muted-foreground pt-2 text-sm">
        Legalizar el vuelo.
      </TabsContent>
      <TabsContent value="b" className="text-muted-foreground pt-2 text-sm">
        La producción, cuando todo está OK.
      </TabsContent>
    </Tabs>
  );
}
