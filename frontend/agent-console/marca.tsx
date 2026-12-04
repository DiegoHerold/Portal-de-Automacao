import { useId } from "react";

/**
 * A marca do Portal Biason (o Agent): um "B" em blocos — a haste e a barriga de cima em branco, a de baixo em névoa —
 * num quadrado marinho→noite. A mesma geometria (grade de 64) está em agent/marca/portal-biason.svg e no Visual.cs
 * (ícone da bandeja e da janela). As cores são da marca e não mudam com o tema.
 */
export function MarcaPortalBiason({ className }: { className?: string }) {
  const id = useId();
  return (
    <svg viewBox="0 0 64 64" className={className} aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#1b3a63" />
          <stop offset="1" stopColor="#141e37" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="14" fill={`url(#${id})`} />
      <rect x="16" y="12" width="8" height="40" rx="2" fill="#fff" />
      <path d="M28 12H36A8 8 0 0 1 36 28H28Z" fill="#fff" />
      <path d="M28 32H38A10 10 0 0 1 38 52H28Z" fill="#b5ccde" />
    </svg>
  );
}

/** Só o "B" em blocos, sem o quadrado: marca d'água sobre fundos escuros. */
export function SimboloPortalBiason({ className }: { className?: string }) {
  return (
    <svg viewBox="16 12 32 40" className={className} aria-hidden="true" focusable="false">
      <rect x="16" y="12" width="8" height="40" rx="2" fill="currentColor" />
      <path d="M28 12H36A8 8 0 0 1 36 28H28Z" fill="currentColor" />
      <path d="M28 32H38A10 10 0 0 1 38 52H28Z" fill="currentColor" opacity="0.6" />
    </svg>
  );
}
