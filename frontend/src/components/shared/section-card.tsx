import type { PropsWithChildren, ReactNode } from "react";

import { cn } from "@/lib/utils";

type SectionCardProps = PropsWithChildren<{
  className?: string;
  title?: string;
  description?: string;
  actions?: ReactNode;
  bodyClassName?: string;
  /** Para um índice levar até a seção (com folga para o cabeçalho fixo). */
  id?: string;
  "data-testid"?: string;
}>;

export function SectionCard({ className, title, description, actions, bodyClassName, children, id, "data-testid": testid }: SectionCardProps) {
  return (
    <section id={id} className={cn("scroll-mt-24 rounded-xl border border-border bg-card text-card-foreground shadow-sm", className)} data-testid={testid}>
      {(title || actions) && (
        <div className="flex items-center justify-between gap-4 border-b border-border p-5">
          <div>
            {title && <h2 className="titulo-condensado text-xl">{title}</h2>}
            {description && <p className="mt-0.5 text-sm text-muted-foreground">{description}</p>}
          </div>
          {actions}
        </div>
      )}
      <div className={cn("p-5", bodyClassName)}>{children}</div>
    </section>
  );
}
