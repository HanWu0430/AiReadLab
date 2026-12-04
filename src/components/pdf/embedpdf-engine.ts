import { localEngine, type LocalEngine } from "@embedpdf/engine";

let sharedEngine: LocalEngine | null = null;

/**
 * Lazily construct and reuse one local PDFium Web Worker engine across the app
 * session so switching papers or tabs does not reboot WebAssembly every time.
 */
export function getSharedEmbedPdfEngine(): LocalEngine {
  if (!sharedEngine) {
    sharedEngine = localEngine({
      defaultFallbackFonts: true
    });
  }
  return sharedEngine;
}
